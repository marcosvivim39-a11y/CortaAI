
import os
import re
import sys
import time
import json
import math
import shutil
import socket
import threading
import uuid
import tempfile
import subprocess
import wave
import audioop
from pathlib import Path
from trend_ai import analyze_clip_trends, clip_text_from_segments, generate_clip_copy
from semantic_ai import rerank_candidates_with_ai, semantic_ai_status
from smart_reframe import analyze_vertical_reframe, vertical_blur_filter, vertical_crop_filter
from datetime import datetime, timezone

from dotenv import load_dotenv
from supabase import create_client
from faster_whisper import WhisperModel

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def _default_data_dir() -> Path:
    configured = os.getenv("CORTAAI_DATA_DIR", "").strip()
    if configured:
        return Path(configured)
    if os.name == "nt":
        return Path(r"D:\CortaAI")
    return Path("/data")


DATA_DIR = _default_data_dir()
VIDEOS_DIR = DATA_DIR / "videos"
CUTS_DIR = DATA_DIR / "cortes"
CUTS_DIR.mkdir(parents=True, exist_ok=True)

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip()
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base").strip()
POLL_SECONDS = int(os.getenv("POLL_SECONDS", "4"))

WHISPER_MODEL_NAMES = {
    "tiny.en", "tiny", "base.en", "base", "small.en", "small",
    "medium.en", "medium", "large-v1", "large-v2", "large-v3", "large",
    "distil-large-v2", "distil-medium.en", "distil-small.en",
    "distil-large-v3", "distil-large-v3.5", "large-v3-turbo", "turbo",
}


def resolve_whisper_model(value: str) -> str:
    raw = (value or "base").strip() or "base"

    # Mantem o modelo local configurado no Windows quando a pasta existe.
    candidate = Path(raw)
    if candidate.exists():
        return str(candidate)

    # No deploy Linux/Modal, um caminho local do Windows salvo no .env nao existe.
    # Nesse caso recupera o tamanho do modelo pelo nome da pasta, por exemplo:
    # D:\\CortaAI\\models\\faster-whisper-base -> base
    normalized = raw.replace("\\", "/").rstrip("/")
    leaf = normalized.rsplit("/", 1)[-1].lower()

    for prefix in ("faster-whisper-", "whisper-"):
        if leaf.startswith(prefix):
            inferred = leaf[len(prefix):]
            if inferred in WHISPER_MODEL_NAMES:
                print(
                    f"[engine] Modelo local '{raw}' indisponivel neste ambiente; "
                    f"usando '{inferred}' pelo catalogo do faster-whisper.",
                    flush=True,
                )
                return inferred

    if raw in WHISPER_MODEL_NAMES:
        return raw

    # Mantem o engine online mesmo quando o .env aponta para um caminho
    # pertencente a outra maquina.
    if (
        re.match(r"^[A-Za-z]:[\\/]", raw)
        or raw.startswith(("/", "\\"))
    ):
        print(
            f"[engine] Caminho de Whisper '{raw}' indisponivel; usando 'base'.",
            flush=True,
        )
        return "base"

    return raw

HEARTBEAT_SECONDS = max(3, int(os.getenv("WORKER_HEARTBEAT_SECONDS", "5")))
STALE_JOB_SECONDS = max(60, int(os.getenv("WORKER_STALE_JOB_SECONDS", "120")))
WORKER_ID = (
    f"{socket.gethostname()}-{os.getpid()}-"
    f"{uuid.uuid4().hex[:8]}"
)
_runtime_dir = os.getenv("CORTAAI_RUNTIME_DIR", "").strip()
RUNTIME_DIR = Path(_runtime_dir) if _runtime_dir else ROOT / "runtime"
RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
ENGINE_STATUS_FILE = RUNTIME_DIR / "engine_status.json"

_CURRENT_JOB_ID = None
_CURRENT_STATE = "starting"
_CURRENT_LOCK = threading.Lock()
_LAST_RECOVERY_AT = 0.0

if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError("SUPABASE_URL/SUPABASE_SERVICE_ROLE_KEY ausentes em worker/.env")

sb = create_client(SUPABASE_URL, SUPABASE_KEY)

MODEL = None

def now_iso():
    return datetime.now(timezone.utc).isoformat()


def _set_worker_state(state, job_id=None):
    global _CURRENT_JOB_ID, _CURRENT_STATE
    with _CURRENT_LOCK:
        _CURRENT_STATE = str(state or "idle")
        _CURRENT_JOB_ID = str(job_id) if job_id else None


def _write_status_file(state, job_id):
    payload = {
        "worker_id": WORKER_ID,
        "pid": os.getpid(),
        "state": state,
        "busy": bool(job_id),
        "updated_at": now_iso(),
        "updated_epoch": time.time(),
    }
    temp = ENGINE_STATUS_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    temp.replace(ENGINE_STATUS_FILE)


def _heartbeat_loop():
    last_db_error_log = 0.0
    # Cliente separado: o heartbeat roda em outra thread.
    heartbeat_sb = create_client(SUPABASE_URL, SUPABASE_KEY)

    while True:
        with _CURRENT_LOCK:
            state = _CURRENT_STATE
            job_id = _CURRENT_JOB_ID

        try:
            _write_status_file(state, job_id)
        except Exception as exc:
            print(f"[worker] Falha ao gravar heartbeat local: {exc}", flush=True)

        if job_id:
            try:
                stamp = now_iso()
                heartbeat_sb.table("jobs").update({
                    "worker_id": WORKER_ID,
                    "heartbeat_at": stamp,
                    "updated_at": stamp,
                }).eq("id", job_id).execute()
            except Exception as exc:
                now = time.time()
                if now - last_db_error_log >= 60:
                    print(
                        "[worker] Heartbeat do banco ainda indisponivel "
                        f"(aplique o SQL do Patch 07): {exc}",
                        flush=True,
                    )
                    last_db_error_log = now

        time.sleep(HEARTBEAT_SECONDS)


def start_worker_heartbeat():
    _set_worker_state("idle")
    thread = threading.Thread(
        target=_heartbeat_loop,
        name="cortaai-worker-heartbeat",
        daemon=True,
    )
    thread.start()


def recover_stale_jobs():
    global _LAST_RECOVERY_AT
    now = time.time()

    if now - _LAST_RECOVERY_AT < 30:
        return 0

    _LAST_RECOVERY_AT = now

    try:
        response = sb.rpc(
            "cortaai_requeue_stale_jobs",
            {"p_stale_seconds": STALE_JOB_SECONDS},
        ).execute()
        value = getattr(response, "data", 0)
        recovered = int(value or 0)
        if recovered:
            print(
                f"[queue] {recovered} job(s) abandonado(s) voltaram para a fila.",
                flush=True,
            )
        return recovered
    except Exception:
        return 0


def acquire_engine_lock():
    lock_path = RUNTIME_DIR / "engine.lock"
    handle = lock_path.open("a+b")
    handle.seek(0)
    if handle.read(1) == b"":
        handle.seek(0)
        handle.write(b"1")
        handle.flush()
    handle.seek(0)

    if os.name == "nt":
        import msvcrt
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            handle.close()
            raise RuntimeError(
                "Ja existe outro CortaAI Engine ativo nesta maquina."
            )
    else:
        import fcntl
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            raise RuntimeError(
                "Ja existe outro CortaAI Engine ativo nesta maquina."
            )

    return handle

def ensure_model():
    global MODEL
    if MODEL is None:
        model_ref = resolve_whisper_model(WHISPER_MODEL)
        print(f"[engine] Carregando Whisper '{model_ref}' (primeira vez pode baixar o modelo)...", flush=True)
        MODEL = WhisperModel(model_ref, device="cpu", compute_type="int8")
    return MODEL

def update_job(job_id, **fields):
    fields["updated_at"] = now_iso()
    sb.table("jobs").update(fields).eq("id", job_id).execute()

def update_project(project_id, status):
    sb.table("projects").update({"status": status, "updated_at": now_iso()}).eq("id", project_id).execute()

def safe_name(value):
    value = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value))
    return value[:120] or "clip"


def _owned_local_video_path(raw_path, user_id, project_id):
    root = (
        VIDEOS_DIR
        / str(user_id)
        / str(project_id)
    ).resolve()

    raw = str(raw_path or "").strip().replace("\\", "/")
    legacy_prefix = (
        "D:/CortaAI/videos/"
        f"{user_id}/{project_id}/"
    )

    if raw.lower().startswith(legacy_prefix.lower()):
        relative = raw[len(legacy_prefix):]
        parts = [part for part in relative.split("/") if part]

        if not parts or any(part in (".", "..") for part in parts):
            raise RuntimeError(
                "Caminho local fora da pasta permitida."
            )

        candidate = root.joinpath(*parts).resolve()
    else:
        candidate = Path(str(raw_path)).resolve()

    try:
        candidate.relative_to(root)
    except ValueError:
        raise RuntimeError(
            "Caminho local fora da pasta permitida."
        )

    return candidate


def _owned_storage_path(storage_path, user_id, project_id):
    path = str(storage_path or "").strip().replace("\\", "/")

    expected = f"{user_id}/{project_id}/"

    if not path.startswith(expected):
        raise RuntimeError(
            "Caminho de Storage fora da pasta permitida."
        )

    parts = [part for part in path.split("/") if part]

    if any(part in (".", "..") for part in parts):
        raise RuntimeError("Caminho de Storage invalido.")

    return path


def run(cmd):
    print("[ffmpeg]", " ".join(str(x) for x in cmd), flush=True)
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if p.returncode != 0:
        print(p.stdout, flush=True)
        raise RuntimeError("FFmpeg falhou.")
    return p.stdout

def duration_seconds(video_path):
    p = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        return float(p.stdout.strip())
    except Exception:
        return 0.0


# CORTAAI_YOUTUBE_HYBRID_TRANSCRIPT_V1

def _youtube_caption_sidecar(source_video):
    source = Path(source_video)

    candidates = [
        source.with_name(
            source.stem + ".cortaai.pt.json3"
        ),
        source.with_name(
            source.stem + ".cortaai.pt.vtt"
        ),
    ]

    for candidate in candidates:
        try:
            if (
                candidate.exists()
                and candidate.is_file()
                and candidate.stat().st_size > 0
            ):
                return candidate
        except Exception:
            continue

    return None


def _parse_json3_caption(path):
    data = json.loads(
        Path(path).read_text(
            encoding="utf-8",
            errors="replace",
        )
    )

    out = []

    for event in data.get("events") or []:
        pieces = event.get("segs") or []

        text = "".join(
            str(piece.get("utf8") or "")
            for piece in pieces
        )

        text = (
            text.replace("\n", " ")
            .replace("\r", " ")
            .strip()
        )

        if not text:
            continue

        start = (
            float(event.get("tStartMs") or 0)
            / 1000.0
        )

        duration = (
            float(event.get("dDurationMs") or 0)
            / 1000.0
        )

        end = start + max(0.0, duration)

        if end <= start:
            continue

        out.append({
            "start": start,
            "end": end,
            "text": text,
        })

    return out


def _parse_vtt_timestamp(value):
    value = str(value or "").strip()
    value = value.replace(",", ".")

    parts = value.split(":")

    if len(parts) == 3:
        hours = float(parts[0])
        minutes = float(parts[1])
        seconds = float(parts[2])
    elif len(parts) == 2:
        hours = 0.0
        minutes = float(parts[0])
        seconds = float(parts[1])
    else:
        raise ValueError("timestamp VTT invalido")

    return (
        hours * 3600.0
        + minutes * 60.0
        + seconds
    )


def _parse_vtt_caption(path):
    raw = Path(path).read_text(
        encoding="utf-8",
        errors="replace",
    )

    lines = raw.splitlines()
    out = []

    index = 0

    while index < len(lines):
        line = lines[index].strip()

        if "-->" not in line:
            index += 1
            continue

        try:
            left, right = line.split("-->", 1)

            start = _parse_vtt_timestamp(
                left.strip().split()[0]
            )

            end = _parse_vtt_timestamp(
                right.strip().split()[0]
            )
        except Exception:
            index += 1
            continue

        index += 1
        text_lines = []

        while (
            index < len(lines)
            and lines[index].strip()
        ):
            item = lines[index].strip()

            item = re.sub(
                r"<[^>]+>",
                "",
                item,
            )

            if item:
                text_lines.append(item)

            index += 1

        text = " ".join(text_lines).strip()

        if text and end > start:
            out.append({
                "start": start,
                "end": end,
                "text": text,
            })

        index += 1

    return out


def _load_youtube_caption(path):
    suffix = Path(path).suffix.lower()

    if suffix == ".json3":
        return _parse_json3_caption(path)

    if suffix == ".vtt":
        return _parse_vtt_caption(path)

    return []


def _clip_caption_segments(
    segments,
    analysis_start,
    analysis_end,
):
    out = []

    for item in segments:
        start = float(item.get("start") or 0)
        end = float(item.get("end") or 0)
        text = str(item.get("text") or "").strip()

        if not text:
            continue

        if end <= analysis_start:
            continue

        if start >= analysis_end:
            continue

        clipped_start = max(
            analysis_start,
            start,
        )

        clipped_end = min(
            analysis_end,
            end,
        )

        if clipped_end <= clipped_start:
            continue

        out.append({
            "start": clipped_start,
            "end": clipped_end,
            "text": text,
        })

    out.sort(
        key=lambda item: (
            item["start"],
            item["end"],
        )
    )

    return out


def _caption_gaps(
    segments,
    analysis_start,
    analysis_end,
):
    intervals = []

    for item in segments:
        start = max(
            analysis_start,
            float(item["start"]),
        )

        end = min(
            analysis_end,
            float(item["end"]),
        )

        if end > start:
            intervals.append(
                (start, end)
            )

    intervals.sort()

    merged = []

    for start, end in intervals:
        if (
            not merged
            or start > merged[-1][1]
        ):
            merged.append(
                [start, end]
            )
        else:
            merged[-1][1] = max(
                merged[-1][1],
                end,
            )

    gaps = []
    cursor = analysis_start

    for start, end in merged:
        if start > cursor:
            gaps.append(
                (cursor, start)
            )

        cursor = max(
            cursor,
            end,
        )

    if cursor < analysis_end:
        gaps.append(
            (cursor, analysis_end)
        )

    return gaps, merged


def _group_caption_gaps(
    gaps,
    analysis_start,
    analysis_end,
    max_distance=90.0,
    padding=1.0,
):
    groups = []

    for gap_start, gap_end in gaps:
        if not groups:
            groups.append({
                "start": gap_start,
                "end": gap_end,
                "gaps": [
                    (gap_start, gap_end)
                ],
            })
            continue

        previous = groups[-1]

        distance = (
            gap_start
            - previous["end"]
        )

        if distance <= max_distance:
            previous["end"] = gap_end

            previous["gaps"].append(
                (gap_start, gap_end)
            )
        else:
            groups.append({
                "start": gap_start,
                "end": gap_end,
                "gaps": [
                    (gap_start, gap_end)
                ],
            })

    for group in groups:
        group["extract_start"] = max(
            analysis_start,
            group["start"] - padding,
        )

        group["extract_end"] = min(
            analysis_end,
            group["end"] + padding,
        )

    return groups


def _time_inside_any_gap(
    timestamp,
    gaps,
    tolerance=0.75,
):
    for start, end in gaps:
        if (
            timestamp >= start - tolerance
            and timestamp <= end + tolerance
        ):
            return True

    return False


def transcribe_hybrid_youtube(
    source_video,
    analysis_audio,
    job_id,
    analysis_start,
    analysis_end,
):
    """
    Usa legenda PT do YouTube quando disponivel e
    Whisper Base apenas nas regioes sem legenda.

    Qualquer falha devolve automaticamente para
    o Whisper completo ja existente.
    """

    caption_path = _youtube_caption_sidecar(
        source_video
    )

    if caption_path is None:
        print(
            "[hybrid] Sem legenda YouTube. "
            "Usando Whisper completo.",
            flush=True,
        )

        return transcribe(
            analysis_audio,
            job_id,
            timeline_offset=analysis_start,
        )

    try:
        all_caption_segments = (
            _load_youtube_caption(
                caption_path
            )
        )

        caption_segments = (
            _clip_caption_segments(
                all_caption_segments,
                analysis_start,
                analysis_end,
            )
        )

        if not caption_segments:
            raise RuntimeError(
                "legenda sem segmentos no trecho"
            )

        gaps, merged = _caption_gaps(
            caption_segments,
            analysis_start,
            analysis_end,
        )

        analysis_duration = max(
            0.001,
            analysis_end - analysis_start,
        )

        covered = sum(
            end - start
            for start, end in merged
        )

        coverage = (
            covered
            / analysis_duration
        )

        print(
            "[hybrid] "
            f"Legenda={caption_path.name} "
            f"segmentos={len(caption_segments)} "
            f"cobertura={coverage*100:.1f}% "
            f"buracos={len(gaps)}",
            flush=True,
        )

        # Legenda cobre tudo.
        if not gaps:
            update_job(
                job_id,
                status="transcribing",
                progress=44,
                current_step=(
                    "Legenda do YouTube utilizada. "
                    "Whisper dispensado."
                ),
            )

            return caption_segments

        groups = _group_caption_gaps(
            gaps,
            analysis_start,
            analysis_end,
            max_distance=90.0,
            padding=1.0,
        )

        window_seconds = sum(
            max(
                0.0,
                group["extract_end"]
                - group["extract_start"],
            )
            for group in groups
        )

        # Se as janelas praticamente cobrirem tudo,
        # o hibrido nao oferece vantagem real.
        if (
            window_seconds
            >= analysis_duration * 0.90
        ):
            print(
                "[hybrid] Janelas cobrem quase "
                "todo o trecho. Whisper completo.",
                flush=True,
            )

            return transcribe(
                analysis_audio,
                job_id,
                timeline_offset=analysis_start,
            )

        update_job(
            job_id,
            status="transcribing",
            progress=21,
            current_step=(
                "Legenda do YouTube encontrada. "
                "Completando trechos sem legenda..."
            ),
        )

        model = ensure_model()

        whisper_segments = []

        work_dir = Path(
            analysis_audio
        ).parent

        for index, group in enumerate(
            groups,
            1,
        ):
            wav = (
                work_dir
                / f"youtube_gap_{index:03d}.wav"
            )

            try:
                extract_analysis_audio(
                    source_video,
                    wav,
                    group["extract_start"],
                    group["extract_end"],
                )

                segments, _ = model.transcribe(
                    str(wav),
                    language="pt",
                    vad_filter=True,
                    beam_size=3,
                    word_timestamps=False,
                )

                for segment in segments:
                    text = (
                        segment.text or ""
                    ).strip()

                    if not text:
                        continue

                    original_start = (
                        group["extract_start"]
                        + float(segment.start)
                    )

                    original_end = (
                        group["extract_start"]
                        + float(segment.end)
                    )

                    midpoint = (
                        original_start
                        + original_end
                    ) / 2.0

                    if not _time_inside_any_gap(
                        midpoint,
                        group["gaps"],
                    ):
                        continue

                    whisper_segments.append({
                        "start": original_start,
                        "end": original_end,
                        "text": text,
                    })

            finally:
                try:
                    wav.unlink(
                        missing_ok=True
                    )
                except Exception:
                    pass

            fraction = (
                index
                / max(1, len(groups))
            )

            progress = (
                21
                + int(fraction * 23)
            )

            update_job(
                job_id,
                status="transcribing",
                progress=max(
                    21,
                    min(44, progress),
                ),
                current_step=(
                    "Completando trechos sem "
                    f"legenda... "
                    f"{int(fraction*100)}%"
                ),
            )

        combined = (
            caption_segments
            + whisper_segments
        )

        combined.sort(
            key=lambda item: (
                float(item["start"]),
                float(item["end"]),
            )
        )

        if not combined:
            raise RuntimeError(
                "transcricao hibrida vazia"
            )

        print(
            "[hybrid] CONCLUIDO "
            f"youtube={len(caption_segments)} "
            f"whisper={len(whisper_segments)} "
            f"total={len(combined)}",
            flush=True,
        )

        update_job(
            job_id,
            status="transcribing",
            progress=44,
            current_step=(
                "Transcricao hibrida concluida."
            ),
        )

        return combined

    except Exception as exc:
        print(
            "[hybrid] Falha no modo hibrido: "
            f"{exc}. "
            "Fallback Whisper completo.",
            flush=True,
        )

        return transcribe(
            analysis_audio,
            job_id,
            timeline_offset=analysis_start,
        )


def transcribe(video_path, job_id, timeline_offset=0.0):
    update_job(
        job_id,
        status="transcribing",
        progress=20,
        current_step="Preparando transcrição do trecho selecionado",
    )

    model = ensure_model()

    update_job(
        job_id,
        status="transcribing",
        progress=21,
        current_step="Whisper carregado. Iniciando transcrição",
    )

    segments, info = model.transcribe(
        str(video_path),
        language="pt",
        vad_filter=True,
        beam_size=3,
        word_timestamps=False,
    )

    out = []
    total_duration = float(getattr(info, "duration", 0) or 0)
    last_progress = 21
    last_update = time.time()
    offset = max(0.0, float(timeline_offset or 0))

    for segment in segments:
        text = (segment.text or "").strip()

        if text:
            out.append({
                "start": float(segment.start) + offset,
                "end": float(segment.end) + offset,
                "text": text,
            })

        if total_duration > 0:
            fraction = max(0.0, min(1.0, float(segment.end) / total_duration))
            progress = 21 + int(fraction * 23)
            progress = max(21, min(44, progress))
            now = time.time()

            if progress > last_progress or (now - last_update) >= 2.0:
                video_percent = int(fraction * 100)
                update_job(
                    job_id,
                    status="transcribing",
                    progress=progress,
                    current_step=f"Transcrevendo trecho selecionado... {video_percent}%",
                )
                last_progress = progress
                last_update = now

    if not out:
        raise RuntimeError("Nenhuma fala foi detectada no trecho selecionado.")

    update_job(
        job_id,
        status="transcribing",
        progress=44,
        current_step="Transcrição do trecho concluída",
    )

    return out


def extract_analysis_audio(src, dst, start, end):
    start = max(0.0, float(start or 0))
    end = max(start + 0.25, float(end or 0))
    duration = end - start
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{start:.3f}",
        "-i", str(src),
        "-t", f"{duration:.3f}",
        "-vn",
        "-ac", "1",
        "-ar", "16000",
        "-c:a", "pcm_s16le",
        str(dst),
    ]
    run(cmd)


def build_audio_energy_profile(wav_path, timeline_offset=0.0, window_seconds=1.5):
    profile = []
    try:
        with wave.open(str(wav_path), "rb") as audio:
            rate = max(1, int(audio.getframerate()))
            width = max(1, int(audio.getsampwidth()))
            channels = max(1, int(audio.getnchannels()))
            frames_per_window = max(1, int(rate * float(window_seconds)))
            cursor = 0.0

            while True:
                data = audio.readframes(frames_per_window)
                if not data:
                    break
                rms = float(audioop.rms(data, width))
                db = 20.0 * math.log10(max(1.0, rms))
                profile.append({
                    "start": timeline_offset + cursor,
                    "end": timeline_offset + cursor + window_seconds,
                    "db": db,
                })
                cursor += window_seconds
    except Exception as exc:
        print(f"[engine] Energia de áudio indisponível: {exc}", flush=True)
        return []

    if not profile:
        return []

    values = sorted(row["db"] for row in profile)
    low = values[max(0, int(len(values) * 0.10) - 1)]
    high = values[min(len(values) - 1, int(len(values) * 0.92))]
    span = max(1.0, high - low)

    for row in profile:
        row["energy"] = max(0.0, min(1.0, (row["db"] - low) / span))

    return profile


def audio_energy_score(profile, start, end):
    rows = [
        row for row in profile
        if row["end"] > start and row["start"] < end
    ]
    if not rows:
        return 0.0
    values = [float(row.get("energy", 0)) for row in rows]
    peak = max(values)
    average = sum(values) / max(1, len(values))
    return min(18.0, peak * 11.0 + average * 7.0)


HOOK_WORDS = {
    "agora", "olha", "presta", "atencao", "escuta", "veja", "imagina",
    "segredo", "verdade", "mentira", "ninguem", "nunca", "sempre",
    "como", "porque", "por que", "descobri", "aconteceu", "urgente",
}

CONFLICT_WORDS = {
    "absurdo", "mentira", "errado", "erro", "culpa", "contra", "briga",
    "discussao", "debate", "responde", "resposta", "acusou", "acusacao",
    "nao", "discordo", "prova", "provar", "calma", "espera", "pare",
    "problema", "critica", "confronto", "polemica", "vergonha",
}

SURPRISE_WORDS = {
    "incrivel", "surpresa", "surpreendente", "chocante", "mudou", "virada",
    "inesperado", "revelou", "revelacao", "descoberta", "finalmente",
    "primeira", "exclusivo", "jamais", "impressionante",
}

RESOLUTION_WORDS = {
    "entao", "por isso", "resultado", "conclusao", "resumindo", "fim",
    "resolve", "solucao", "aconteceu", "ficou", "conseguiu", "decidiu",
    "mostrou", "provou", "confirmou", "explicou", "concluiu",
}

EDUCATIONAL_WORDS = {
    "dica", "passo", "aprendi", "explica", "explicando", "funciona",
    "motivo", "exemplo", "significa", "entenda", "forma", "metodo",
}

FUNNY_WORDS = {
    "engracado", "risada", "rindo", "piada", "zoeira", "comedia",
    "kkkk", "haha", "doido", "loucura",
}

CONTINUATION_STARTS = {
    "e", "mas", "ai", "aí", "entao", "então", "isso", "ele", "ela",
    "porque", "so", "só", "tambem", "também", "tipo", "daí",
}


def normalize_text(value):
    import unicodedata
    text = unicodedata.normalize("NFKD", str(value or "").lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def word_hits(normalized_text, words):
    return sum(1 for word in words if word in normalized_text)


def text_score(text, mode="best"):
    raw = str(text or "").strip()
    normalized = normalize_text(raw)
    words = re.findall(r"[a-z0-9]+", normalized)
    if not words:
        return 0.0

    score = min(len(words), 55) * 0.55
    score += word_hits(normalized, HOOK_WORDS) * 5.5
    score += word_hits(normalized, CONFLICT_WORDS) * 7.0
    score += word_hits(normalized, SURPRISE_WORDS) * 7.5
    score += word_hits(normalized, RESOLUTION_WORDS) * 3.0
    score += 7.0 if "?" in raw else 0.0
    score += 4.0 if "!" in raw else 0.0
    score += 3.0 if re.search(r"\b\d+[\d.,%]*\b", normalized) else 0.0

    if 7 <= len(words) <= 42:
        score += 7.0

    if mode == "hooks":
        score += word_hits(normalized, HOOK_WORDS) * 5.0
        score += 5.0 if "?" in raw else 0.0
    elif mode == "educational":
        score += word_hits(normalized, EDUCATIONAL_WORDS) * 6.0
    elif mode == "funny":
        score += word_hits(normalized, FUNNY_WORDS) * 8.0

    return score


def starts_like_continuation(text):
    normalized = normalize_text(text)
    words = re.findall(r"[a-z0-9]+", normalized)
    return bool(words and words[0] in {normalize_text(x) for x in CONTINUATION_STARTS})


def ends_cleanly(text):
    value = str(text or "").strip()
    if not value:
        return False
    if value[-1:] in ".?!":
        return True
    normalized = normalize_text(value)
    return any(normalized.endswith(word) for word in ("pronto", "fim", "entendeu", "resultado", "aconteceu"))


def candidate_from_anchor(segments, anchor_index, target_duration, range_start, range_end, mode, energy_profile=None):
    anchor = segments[anchor_index]
    target = max(12.0, float(target_duration or 30))
    min_duration = max(8.0, target * 0.58)
    max_duration = min(max(target + 12.0, target * 1.28), max(8.0, range_end - range_start))

    context_before = min(12.0, max(3.0, target * 0.24))
    desired_start = max(range_start, float(anchor["start"]) - context_before)

    start_idx = anchor_index
    while start_idx > 0 and float(segments[start_idx]["start"]) > desired_start:
        gap = float(segments[start_idx]["start"]) - float(segments[start_idx - 1]["end"])
        if gap > 2.0:
            break
        start_idx -= 1

    # Evita começar no meio de uma resposta quando há contexto imediatamente antes.
    while start_idx > 0 and starts_like_continuation(segments[start_idx]["text"]):
        previous = segments[start_idx - 1]
        if float(anchor["start"]) - float(previous["start"]) > context_before + 6.0:
            break
        start_idx -= 1

    start = max(range_start, float(segments[start_idx]["start"]))
    end_idx = max(start_idx, anchor_index)

    while end_idx < len(segments) - 1:
        current_end = min(range_end, float(segments[end_idx]["end"]))
        duration = current_end - start

        if duration >= min_duration and ends_cleanly(segments[end_idx]["text"]):
            break
        if duration >= max_duration:
            break

        next_seg = segments[end_idx + 1]
        gap = float(next_seg["start"]) - float(segments[end_idx]["end"])
        if duration >= min_duration and gap > 1.8:
            break
        if float(next_seg["start"]) >= range_end:
            break
        end_idx += 1

    end = min(range_end, float(segments[end_idx]["end"]) + 0.25)
    if end - start < 6:
        return None

    selected_segments = segments[start_idx:end_idx + 1]
    joined = " ".join(seg["text"] for seg in selected_segments).strip()
    if not joined:
        return None

    local_scores = [text_score(seg["text"], mode) for seg in selected_segments]
    peak = max(local_scores or [0.0])
    average = sum(local_scores) / max(1, len(local_scores))
    duration = end - start
    density = len(re.findall(r"\w+", joined, re.UNICODE)) / max(1.0, duration)

    first_text = " ".join(seg["text"] for seg in selected_segments[:2])
    last_text = " ".join(seg["text"] for seg in selected_segments[-2:])
    normalized_joined = normalize_text(joined)

    hook_bonus = min(18.0, text_score(first_text, "hooks") * 0.28)
    conflict_bonus = min(22.0, word_hits(normalized_joined, CONFLICT_WORDS) * 3.8)
    surprise_bonus = min(18.0, word_hits(normalized_joined, SURPRISE_WORDS) * 4.0)
    resolution_bonus = min(12.0, word_hits(normalize_text(last_text), RESOLUTION_WORDS) * 3.0)
    clean_end_bonus = 9.0 if ends_cleanly(last_text) else 0.0
    bad_start_penalty = 7.0 if starts_like_continuation(selected_segments[0]["text"]) else 0.0

    target_fit = 1.0 - min(1.0, abs(duration - target) / max(target, 1.0))
    fit_bonus = target_fit * 10.0
    density_bonus = min(10.0, density * 2.2)
    voice_energy_bonus = audio_energy_score(energy_profile or [], start, end)

    # Um arco simples: conflito/pergunta no início + explicação/resultado no fim.
    first_half = normalize_text(" ".join(seg["text"] for seg in selected_segments[:max(1, len(selected_segments)//2)]))
    second_half = normalize_text(" ".join(seg["text"] for seg in selected_segments[max(1, len(selected_segments)//2):]))
    has_setup = word_hits(first_half, CONFLICT_WORDS | HOOK_WORDS | SURPRISE_WORDS) > 0
    has_payoff = word_hits(second_half, RESOLUTION_WORDS | SURPRISE_WORDS) > 0 or ends_cleanly(last_text)
    arc_bonus = 12.0 if has_setup and has_payoff else 0.0

    score = (
        peak * 1.25
        + average * 0.72
        + hook_bonus
        + conflict_bonus
        + surprise_bonus
        + resolution_bonus
        + clean_end_bonus
        + fit_bonus
        + density_bonus
        + voice_energy_bonus
        + arc_bonus
        - bad_start_penalty
    )

    return {
        "start": round(start, 3),
        "end": round(end, 3),
        "text": joined,
        "score": round(score, 3),
        "peak_score": round(peak, 3),
        "arc_bonus": round(arc_bonus, 3),
        "voice_energy_bonus": round(voice_energy_bonus, 3),
    }


def candidate_windows(segments, target_duration, range_start, range_end, mode="best", energy_profile=None):
    candidates = []
    seen = set()

    anchor_order = sorted(
        range(len(segments)),
        key=lambda index: text_score(segments[index]["text"], mode),
        reverse=True,
    )

    for anchor_index in anchor_order:
        candidate = candidate_from_anchor(
            segments,
            anchor_index,
            target_duration,
            range_start,
            range_end,
            mode,
            energy_profile=energy_profile,
        )
        if not candidate:
            continue

        key = (round(candidate["start"], 1), round(candidate["end"], 1))
        if key in seen:
            continue
        seen.add(key)
        candidates.append(candidate)

    candidates.sort(key=lambda row: row["score"], reverse=True)
    return candidates


def overlap_ratio(a, b):
    intersection = max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))
    return intersection / max(0.001, min(a["end"] - a["start"], b["end"] - b["start"]))


def gap_between(a, b):
    if a["end"] <= b["start"]:
        return b["start"] - a["end"]
    if b["end"] <= a["start"]:
        return a["start"] - b["end"]
    return -min(a["end"], b["end"]) + max(a["start"], b["start"])


def select_best(segments, count, target_duration, range_start, range_end, mode="best", energy_profile=None):
    count = max(1, int(count))
    target_duration = max(8, int(target_duration))
    range_start = max(0.0, float(range_start or 0))
    range_end = max(range_start + 0.25, float(range_end or range_start + target_duration))

    relevant = [
        seg for seg in segments
        if float(seg["end"]) > range_start and float(seg["start"]) < range_end
    ]
    if not relevant:
        return []

    candidates = candidate_windows(
        relevant,
        target_duration,
        range_start,
        range_end,
        mode,
        energy_profile=energy_profile,
    )

    chosen = []
    min_gap = min(8.0, max(2.0, target_duration * 0.08))

    # Primeira passada: eventos bem separados e sem sobreposição relevante.
    for candidate in candidates:
        if all(
            overlap_ratio(candidate, existing) < 0.12
            and gap_between(candidate, existing) >= min_gap
            for existing in chosen
        ):
            chosen.append(candidate)
            if len(chosen) >= count:
                break

    # Segunda passada: relaxa a distância, mas continua evitando cortes repetidos.
    if len(chosen) < count:
        for candidate in candidates:
            if candidate in chosen:
                continue
            if all(overlap_ratio(candidate, existing) < 0.28 for existing in chosen):
                chosen.append(candidate)
                if len(chosen) >= count:
                    break

    # Se o trecho tiver poucos picos, usa âncoras distribuídas da própria fala,
    # sempre montando uma janela coerente ao redor do segmento em vez de fatiar
    # o vídeo em blocos contínuos.
    if len(chosen) < count and relevant:
        wanted = count - len(chosen)
        for index in range(wanted * 3):
            if len(chosen) >= count:
                break
            fraction = (index + 1) / (wanted * 3 + 1)
            anchor_index = min(len(relevant) - 1, int(fraction * len(relevant)))
            candidate = candidate_from_anchor(
                relevant,
                anchor_index,
                target_duration,
                range_start,
                range_end,
                mode,
                energy_profile=energy_profile,
            )
            if not candidate:
                continue
            if all(overlap_ratio(candidate, existing) < 0.35 for existing in chosen):
                chosen.append(candidate)

    chosen = chosen[:count]

    # A seleção é feita por interesse; a entrega é cronológica para manter a
    # sequência dos acontecimentos compreensível para o usuário.
    chosen.sort(key=lambda row: row["start"])
    return chosen


def select_best_with_ai(segments, count, target_duration, range_start, range_end, mode="best", energy_profile=None):
    # Ranking local continua sendo o fallback seguro.
    heuristic = select_best(
        segments,
        count,
        target_duration,
        range_start,
        range_end,
        mode=mode,
        energy_profile=energy_profile,
    )

    relevant = [
        seg for seg in segments
        if float(seg["end"]) > range_start and float(seg["start"]) < range_end
    ]
    if not relevant:
        return heuristic

    candidates = candidate_windows(
        relevant,
        target_duration,
        range_start,
        range_end,
        mode,
        energy_profile=energy_profile,
    )
    if not candidates:
        return heuristic

    max_pool = max(12, min(30, max(int(count) * 6, 12)))
    pool = candidates[:max_pool]

    ai_ranking = rerank_candidates_with_ai(
        pool,
        count=count,
        target_duration=target_duration,
        mode=mode,
    )
    if not ai_ranking:
        for row in heuristic:
            row["selection_source"] = "heuristic"
        return heuristic

    chosen = []
    used_ids = set()

    for ranked in ai_ranking:
        idx = int(ranked["id"])
        if idx in used_ids or idx < 0 or idx >= len(pool):
            continue
        candidate = dict(pool[idx])

        if any(overlap_ratio(candidate, existing) >= 0.28 for existing in chosen):
            continue

        candidate["semantic_score"] = float(ranked.get("score") or 0)
        candidate["semantic_reason"] = str(ranked.get("reason") or "")
        candidate["selection_source"] = "gemini"
        chosen.append(candidate)
        used_ids.add(idx)

        if len(chosen) >= int(count):
            break

    # Se a IA nao entregar candidatos suficientes, completa com o ranking local.
    if len(chosen) < int(count):
        for candidate in heuristic:
            if any(overlap_ratio(candidate, existing) >= 0.28 for existing in chosen):
                continue
            fallback = dict(candidate)
            fallback["selection_source"] = "heuristic"
            chosen.append(fallback)
            if len(chosen) >= int(count):
                break

    # A quantidade escolhida pelo usuario deve ser respeitada sempre que houver
    # candidatos suficientes. As passadas anteriores priorizam diversidade; esta
    # ultima apenas relaxa a sobreposicao para nao entregar, por exemplo, 3 cortes
    # quando foram solicitados 5.
    if len(chosen) < int(count):
        for candidate in pool:
            if any(
                abs(float(candidate["start"]) - float(existing["start"])) < 0.05
                and abs(float(candidate["end"]) - float(existing["end"])) < 0.05
                for existing in chosen
            ):
                continue

            fallback = dict(candidate)
            fallback["selection_source"] = "heuristic_fill"
            chosen.append(fallback)

            if len(chosen) >= int(count):
                break

    chosen = chosen[:max(1, int(count))]
    chosen.sort(key=lambda row: row["start"])

    semantic_count = sum(1 for row in chosen if row.get("selection_source") == "gemini")
    print(
        f"[semantic-ai] Selecao final: {semantic_count}/{len(chosen)} pela IA semantica.",
        flush=True,
    )
    return chosen

def srt_time(seconds):
    ms = int(round(seconds * 1000))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

def write_srt(path, segments, clip_start, clip_end):
    lines = []
    idx = 1
    for seg in segments:
        if seg["end"] <= clip_start or seg["start"] >= clip_end:
            continue
        st = max(0.0, seg["start"] - clip_start)
        en = min(clip_end - clip_start, seg["end"] - clip_start)
        if en <= st:
            continue
        text = seg["text"].strip()
        lines += [str(idx), f"{srt_time(st)} --> {srt_time(en)}", text, ""]
        idx += 1
    path.write_text("\n".join(lines), encoding="utf-8")

def filter_for_format(fmt):
    if fmt == "1:1":
        return "scale=1080:1080:force_original_aspect_ratio=increase,crop=1080:1080"
    if fmt == "16:9":
        return "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080"
    if fmt == "original":
        return "scale='min(1920,iw)':-2"
    # 9:16 e tratado pelo Smart Reframe em render_clip.
    return "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2"

def ffmpeg_subtitle_path(path):
    p = str(path.resolve()).replace("\\", "/")
    p = p.replace(":", r"\:")
    p = p.replace("'", r"\'")
    return p

def subtitle_filter(srt):
    if not srt.exists() or not srt.stat().st_size:
        return None
    sp = ffmpeg_subtitle_path(srt)
    return (
        f"subtitles='{sp}':"
        "force_style='FontName=Arial,FontSize=18,Bold=1,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=0,Alignment=2,MarginV=80'"
    )

def preview_filter_for_format(fmt):
    # Preview rapido: baixa resolucao, sem Smart Reframe e sem legenda queimada.
    # O enquadramento final continua sendo feito somente na exportacao do Editor.
    if fmt == "1:1":
        return "scale=540:540:force_original_aspect_ratio=decrease,pad=540:540:(ow-iw)/2:(oh-ih)/2,setsar=1"
    if fmt == "16:9":
        return "scale=960:540:force_original_aspect_ratio=decrease,pad=960:540:(ow-iw)/2:(oh-ih)/2,setsar=1"
    if fmt == "original":
        return "scale='trunc(min(960,iw)/2)*2':-2,setsar=1"
    # 9:16: preview leve e centralizada; Smart Reframe fica para o export final.
    return "scale=540:960:force_original_aspect_ratio=decrease,pad=540:960:(ow-iw)/2:(oh-ih)/2,setsar=1"


def render_preview_clip(src, dst, start, end, fmt):
    """Gera apenas uma previa leve para a tela de resultados.

    Nao executa detector facial, Smart Reframe, blur, captions ou template.
    Tenta NVENC primeiro e cai para x264 ultrafast quando necessario.
    """
    duration = max(0.10, float(end) - float(start))
    vf = preview_filter_for_format(fmt)

    base = [
        "ffmpeg", "-y",
        "-ss", f"{float(start):.3f}",
        "-t", f"{duration:.3f}",
        "-i", str(src),
        "-map", "0:v:0",
        "-map", "0:a?",
        "-sn", "-dn",
        "-vf", vf,
    ]

    common = [
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "96k",
        "-movflags", "+faststart",
        str(dst),
    ]

    nvenc = base + [
        "-c:v", "h264_nvenc",
        "-preset", "p4",
        "-rc", "vbr",
        "-cq", "30",
        "-b:v", "1500k",
        "-maxrate", "2500k",
        "-bufsize", "5M",
    ] + common

    try:
        print("[engine] Preview rapido -> NVIDIA NVENC", flush=True)
        run(nvenc)
        return
    except Exception as exc:
        print(
            f"[engine] NVENC da previa indisponivel: {exc}. Fallback CPU ultrafast.",
            flush=True,
        )

    cpu = base + [
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "30",
        "-maxrate", "1800k",
        "-bufsize", "3600k",
    ] + common
    run(cpu)


def render_clip(src, dst, srt, start, end, fmt, captions):
    # CORTAAI: transcricao e SRT continuam ativos.
    # A legenda visual NAO e queimada no corte base.
    sub = None

    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{start:.3f}",
        "-to", f"{end:.3f}",
        "-i", str(src),
    ]

    if fmt == "9:16":
        decision = analyze_vertical_reframe(src, start, end)

        if decision.mode == "crop" and decision.center_x is not None:
            vf = vertical_crop_filter(decision)
            if sub:
                vf += "," + sub
            cmd += ["-vf", vf]
        else:
            fc, video_map = vertical_blur_filter(sub)
            cmd += [
                "-filter_complex", fc,
                "-map", video_map,
                "-map", "0:a?",
            ]
    else:
        vf = filter_for_format(fmt)
        if sub:
            vf += "," + sub
        cmd += ["-vf", vf]

    cmd += [
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-maxrate", "4800k",
        "-bufsize", "9600k",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        str(dst),
    ]
    run(cmd)

def _storage_upload_once(bucket, storage_path, local_path, content_type):
    with open(local_path, "rb") as f:
        data = f.read()
    try:
        sb.storage.from_(bucket).upload(
            path=storage_path,
            file=data,
            file_options={"content-type": content_type, "upsert": "true"},
        )
    except TypeError:
        sb.storage.from_(bucket).upload(
            storage_path,
            data,
            {"content-type": content_type, "upsert": "true"},
        )


def _is_storage_size_error(exc):
    message = str(exc).lower()
    return (
        "413" in message
        or "payload too large" in message
        or "maximum allowed size" in message
        or "entitytoolarge" in message
    )


def _compress_video_for_storage(source, target_mb):
    source = Path(source)
    duration = max(1.0, duration_seconds(source))
    # Reserva margem para container + audio e fica abaixo do limite escolhido.
    total_kbps = max(500, int((target_mb * 8192 * 0.90) / duration))
    audio_kbps = 96
    video_kbps = max(350, total_kbps - audio_kbps)
    target = source.with_name(f"{source.stem}_storage_{target_mb}mb.mp4")

    cmd = [
        "ffmpeg", "-y",
        "-i", str(source),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-b:v", f"{video_kbps}k",
        "-maxrate", f"{video_kbps}k",
        "-bufsize", f"{video_kbps * 2}k",
        "-c:a", "aac",
        "-b:a", f"{audio_kbps}k",
        "-movflags", "+faststart",
        str(target),
    ]
    run(cmd)
    return target


def upload_bytes(bucket, storage_path, local_path, content_type):
    source = Path(local_path)

    # No Supabase Free o limite global pode chegar a 50 MB; deixamos margem.
    # Se o bucket estiver configurado com limite menor, o retry reduz mais.
    attempts = [None, 45, 30, 18, 9]
    last_error = None
    candidate = source

    for target_mb in attempts:
        if content_type == "video/mp4":
            should_compress = False
            if target_mb is not None:
                should_compress = True
            elif source.stat().st_size > 47 * 1024 * 1024:
                target_mb = 45
                should_compress = True

            if should_compress:
                candidate = _compress_video_for_storage(source, int(target_mb))
                print(
                    f"[storage] Video preparado para upload: "
                    f"{candidate.stat().st_size / 1024 / 1024:.1f} MB",
                    flush=True,
                )

        try:
            _storage_upload_once(bucket, storage_path, candidate, content_type)
            return
        except Exception as exc:
            last_error = exc
            if content_type != "video/mp4" or not _is_storage_size_error(exc):
                raise
            print(
                f"[storage] Supabase recusou por tamanho. Tentando arquivo menor... {exc}",
                flush=True,
            )

    raise last_error or RuntimeError("Falha ao enviar video para o Storage.")

def process_job(job):
    job_id = job["id"]
    project_id = job["project_id"]
    video_id = job["video_id"]
    user_id = job["user_id"]
    settings = job.get("settings") or {}

    # ---------------------------------------------------------
    # CortaAI - protecao de limite do plano Free
    # Owner / Unlimited nao possuem este limite.
    # A validacao aqui impede manipular clips_count pelo cliente.
    # ---------------------------------------------------------

    profile_rows = (
        sb.table("profiles")
        .select("role,plan,credits_balance,is_active")
        .eq("id", user_id)
        .limit(1)
        .execute()
        .data
        or []
    )

    profile = profile_rows[0] if profile_rows else {}

    role = str(profile.get("role") or "user").lower()
    plan = str(profile.get("plan") or "free").lower()

    credits_unlimited = role == "owner" or plan == "unlimited"
    is_free = plan == "free" and not credits_unlimited

    requested_clips = max(1, int(settings.get("clips_count", 5)))

    # CortaAI - limite de cortes pelo saldo
    credits_balance = max(0, int(profile.get("credits_balance") or 0))

    if not credits_unlimited:
        if credits_balance <= 0:
            raise RuntimeError(
                "Você não possui créditos disponíveis para gerar cortes."
            )

        # Se o usuário pediu mais cortes do que possui em créditos,
        # reduz automaticamente para o saldo disponível.
        if requested_clips > credits_balance:
            print(
                f"[credits] Solicitados {requested_clips} cortes, "
                f"mas o saldo permite {credits_balance}. "
                f"Quantidade ajustada automaticamente.",
                flush=True,
            )
            requested_clips = credits_balance


    # ---------------------------------------------------------
    # CortaAI - máximo de 2 processamentos no plano Free
    # Conta processamentos concluídos do usuário.
    # Owner / Unlimited são isentos.
    # ---------------------------------------------------------

    clips_count = requested_clips
    target_duration = int(settings.get("clip_duration", 30))
    fmt = str(settings.get("format", "9:16"))
    captions = bool(settings.get("captions", True))
    mode = str(settings.get("mode", "best") or "best")
    requested_start = float(settings.get("analysis_start", 0) or 0)
    requested_end = settings.get("analysis_end")

    print(f"\n[engine] Job {job_id} iniciado.", flush=True)
    update_job(job_id, status="preparing", progress=5, current_step="Baixando vídeo")
    update_project(project_id, "processing")

    v = sb.table("videos").select("*").eq("id", video_id).single().execute().data
    if not v:
        raise RuntimeError("Registro do vídeo não encontrado.")

    if (
        str(v.get("user_id")) != str(user_id)
        or str(v.get("project_id")) != str(project_id)
    ):
        raise RuntimeError(
            "Video nao pertence ao usuario/projeto deste job."
        )

    storage_path = v["storage_path"]
    original_name = v.get("original_filename") or "video.mp4"

    work = Path(tempfile.mkdtemp(prefix="cortaai_"))
    try:
        ext = Path(original_name).suffix or ".mp4"
        temp_src = work / f"original{ext}"
        src = temp_src

        # CORTAAI_LAZY_RENDER_V1
        # Videos locais/YouTube ja estao em D:\CortaAI\videos.
        # Usa o arquivo diretamente e evita uma segunda copia completa no disco.
        hybrid_source = src

        if str(storage_path).startswith("local://"):
            local_source = _owned_local_video_path(
                str(storage_path)[8:],
                user_id,
                project_id,
            )
            if not local_source.exists():
                raise RuntimeError(f"Vídeo local não encontrado: {local_source}")
            src = local_source
            hybrid_source = local_source
            print(f"[engine] Fonte local direta: {src}", flush=True)
        else:
            storage_path = _owned_storage_path(
                storage_path,
                user_id,
                project_id,
            )
            raw = sb.storage.from_("original-videos").download(storage_path)
            temp_src.write_bytes(raw)
            src = temp_src
            hybrid_source = src

        total_duration = duration_seconds(src)

        # Salva a duração real antes de validar o plano.
        sb.table("videos").update(
            {"duration": total_duration}
        ).eq("id", video_id).execute()

        # ---------------------------------------------------------
        # CortaAI - limite de duração do plano Free
        # Owner / Unlimited são isentos.
        # ---------------------------------------------------------

        # CortaAI - sem limite fixo de duracao do video por plano.
        # A duracao agora pode usar o video completo; continuam valendo
        # as regras de creditos, quantidade de cortes e demais protecoes.

        sb.table("videos").update(
            {"status": "processing"}
        ).eq("id", video_id).execute()

        analysis_start = max(0.0, min(requested_start, max(0.0, total_duration - 0.25)))
        if requested_end is None:
            analysis_end = total_duration
        else:
            analysis_end = max(analysis_start + 0.25, min(float(requested_end), total_duration))

        if analysis_end - analysis_start < 3.0:
            raise RuntimeError("O trecho selecionado é curto demais para análise.")

        analysis_audio = work / "analysis_selected.wav"
        update_job(
            job_id,
            status="preparing",
            progress=14,
            current_step=(
                f"Preparando trecho {analysis_start/60:.1f}–{analysis_end/60:.1f} min"
            ),
        )
        extract_analysis_audio(src, analysis_audio, analysis_start, analysis_end)
        energy_profile = build_audio_energy_profile(analysis_audio, timeline_offset=analysis_start)
        segments = transcribe_hybrid_youtube(
            hybrid_source,
            analysis_audio,
            job_id,
            analysis_start,
            analysis_end,
        )

        update_job(
            job_id,
            status="analyzing",
            progress=45,
            current_step="Analisando contexto, hooks, emoção e conclusão",
        )
        ai_state = semantic_ai_status()
        if ai_state.get("enabled"):
            update_job(
                job_id,
                status="analyzing",
                progress=46,
                current_step=f"IA semântica analisando os melhores momentos ({ai_state.get('model')})",
            )

        selected = select_best_with_ai(
            segments,
            clips_count,
            target_duration,
            analysis_start,
            analysis_end,
            mode=mode,
            energy_profile=energy_profile,
        )
        update_job(
            job_id,
            status="analyzing",
            progress=49,
            current_step="Momentos distintos selecionados em ordem cronológica",
        )
        if not selected:
            raise RuntimeError("Não foi possível selecionar cortes.")

        cuts_dir = (
            CUTS_DIR
            / str(user_id)
            / str(project_id)
            / str(job_id)
        )
        cuts_dir.mkdir(parents=True, exist_ok=True)

        metadata_items = []

        for idx, item in enumerate(selected, start=1):
            base_progress = 50 + int((idx-1) / max(1, len(selected)) * 43)
            update_job(
                job_id,
                status="rendering",
                progress=base_progress,
                current_step=f"Preparando previa {idx} de {len(selected)}",
            )

            clip_file = work / f"clip_{idx:02d}.mp4"
            srt_file = work / f"clip_{idx:02d}.srt"

            write_srt(
                srt_file,
                segments,
                item["start"],
                item["end"]
            )

            # CORTAAI_LAZY_RENDER_V1
            # Nesta etapa geramos SOMENTE uma previa leve para os resultados.
            # Smart Reframe, blur, legenda, template e qualidade final ficam
            # para a exportacao do corte escolhido no Editor.
            render_preview_clip(
                src,
                clip_file,
                item["start"],
                item["end"],
                fmt,
            )

            # -------------------------------------------------
            # C?PIA LOCAL PERMANENTE
            # -------------------------------------------------

            permanent_clip = (
                cuts_dir / f"corte_{idx:02d}.mp4"
            )

            permanent_srt = (
                cuts_dir / f"corte_{idx:02d}.srt"
            )

            shutil.copy2(
                clip_file,
                permanent_clip
            )

            if (
                srt_file.exists()
                and srt_file.stat().st_size
            ):
                shutil.copy2(
                    srt_file,
                    permanent_srt
                )

            print(
                f"[engine] Previa leve salva: {permanent_clip}",
                flush=True
            )

            # -------------------------------------------------
            # SUPABASE CONTINUA NORMAL
            # -------------------------------------------------

            remote_base = (
                f"{user_id}/{project_id}/{job_id}"
            )

            remote_clip = (
                f"{remote_base}/clip_{idx:02d}.mp4"
            )

            remote_srt = (
                f"{remote_base}/clip_{idx:02d}.srt"
            )

            upload_bytes(
                "clips",
                remote_clip,
                permanent_clip,
                "video/mp4"
            )

            if (
                permanent_srt.exists()
                and permanent_srt.stat().st_size
            ):
                upload_bytes(
                    "clips",
                    remote_srt,
                    permanent_srt,
                    "application/x-subrip"
                )

            normalized = min(
                99.0,
                55.0 + item["score"] / 3.0
            )

            semantic_score = item.get("semantic_score")
            if semantic_score is not None:
                score_base = round(
                    min(
                        99.0,
                        normalized * 0.45 + float(semantic_score) * 0.55,
                    ),
                    1,
                )
            else:
                score_base = round(
                    normalized,
                    1
                )

            clip_text = clip_text_from_segments(
                segments,
                item["start"],
                item["end"],
            )

            trend_result = analyze_clip_trends(
                clip_text=clip_text,
                base_score=score_base,
                region="BR",
            )

            score_viral = trend_result[
                "score_viral"
            ]

            copy_result = generate_clip_copy(
                clip_text=clip_text,
                hashtags=trend_result["hashtags"],
            )
            title = copy_result["title"]
            description = copy_result["description"]

            print(
                (
                    f"[trend-ai] Corte {idx}: "
                    f"score={score_viral} "
                    f"status={trend_result['trend_status']} "
                    f"hashtags="
                    f"{' '.join(trend_result['hashtags'])}"
                ),
                flush=True,
            )

            metadata_items.append({
                "corte": idx,
                "titulo": title,
                "descricao": description,
                "arquivo": permanent_clip.name,
                "storage_path": remote_clip,
                "preview_only": True,
                "render_strategy": "lazy_final_v1",
                "legenda": (
                    permanent_srt.name
                    if permanent_srt.exists()
                    else None
                ),
                "inicio": round(
                    item["start"],
                    3,
                ),
                "fim": round(
                    item["end"],
                    3,
                ),
                "duracao": round(
                    item["end"] - item["start"],
                    3,
                ),
                "score_base": trend_result[
                    "score_base"
                ],
                "semantic_score": item.get("semantic_score"),
                "semantic_reason": item.get("semantic_reason"),
                "selection_source": item.get("selection_source", "heuristic"),
                "score_viral": trend_result[
                    "score_viral"
                ],
                "trend_boost": trend_result[
                    "trend_boost"
                ],
                "formato": fmt,
                "hashtags": trend_result[
                    "hashtags"
                ],
                "trend_status": trend_result[
                    "trend_status"
                ],
                "trend_source": trend_result[
                    "trend_source"
                ],
                "trend_checked_at": trend_result[
                    "trend_checked_at"
                ],
                "trend_matches": trend_result[
                    "trend_matches"
                ],
                "keywords": trend_result[
                    "keywords"
                ],
            })

            insert_result = sb.table("clips").insert({
                "project_id": project_id,
                "video_id": video_id,
                "job_id": job_id,
                "user_id": user_id,
                "title": title,
                "storage_path": remote_clip,
                "subtitle_path": remote_srt,
                "start_seconds": item["start"],
                "end_seconds": item["end"],
                "duration_seconds": (
                    item["end"] - item["start"]
                ),
                "score": score_viral,
                "score_base": trend_result["score_base"],
                "trend_boost": trend_result["trend_boost"],
                "hashtags": trend_result["hashtags"],
                "trend_status": trend_result["trend_status"],
                "trend_matches": trend_result["trend_matches"],
                "trend_checked_at": trend_result["trend_checked_at"],
                "format": fmt,
            }).execute()

            inserted_rows = getattr(insert_result, "data", None) or []
            if inserted_rows:
                metadata_items[-1]["clip_id"] = inserted_rows[0].get("id")

        metadata_file = cuts_dir / "metadata.json"

        metadata_file.write_text(
            json.dumps(
                {
                    "user_id": str(user_id),
                    "project_id": str(project_id),
                    "job_id": str(job_id),
                    "total_cortes": len(metadata_items),
                    "analysis_start": round(analysis_start, 3),
                    "analysis_end": round(analysis_end, 3),
                    "analysis_mode": mode,
                    "cortes": metadata_items,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        print(
            f"[engine] Metadata salvo: {metadata_file}",
            flush=True
        )

        update_job(
            job_id,
            status="rendering",
            progress=97,
            current_step="Finalizando arquivos e metadados",
        )
        # ---------------------------------------------------------
        # CortaAI - 1 corte gerado = 1 crédito
        # A RPC é idempotente por job_id:
        # se o mesmo job rodar novamente, não cobra duas vezes.
        # ---------------------------------------------------------
        credits_to_charge = len(selected)

        update_job(
            job_id,
            status="rendering",
            progress=98,
            current_step=f"Confirmando {credits_to_charge} crédito(s)",
        )

        charge_response = sb.rpc(
            "spend_credits_for_job",
            {
                "p_user_id": user_id,
                "p_job_id": job_id,
                "p_amount": credits_to_charge,
                "p_description": (
                    f"CortaAI - {credits_to_charge} corte(s) - job {job_id}"
                ),
            },
        ).execute()

        charge_data = charge_response.data or {}

        print(
            f"[credits] Job {job_id}: "
            f"cobrados={charge_data.get('charged', 0)}, "
            f"saldo={charge_data.get('balance')}, "
            f"unlimited={charge_data.get('unlimited', False)}, "
            f"ja_cobrado={charge_data.get('already_charged', False)}",
            flush=True,
        )

        sb.table("videos").update({"status": "completed"}).eq("id", video_id).execute()
        update_project(project_id, "completed")
        update_job(
            job_id,
            status="completed",
            progress=100,
            current_step="Concluído",
            completed_at=now_iso(),
            error_message=None,
        )
        print(f"[engine] Job {job_id} concluído.", flush=True)

    finally:
        shutil.rmtree(work, ignore_errors=True)

def claim_next_job():
    recover_stale_jobs()

    try:
        response = sb.rpc(
            "cortaai_claim_next_job",
            {"p_worker_id": WORKER_ID},
        ).execute()
        rows = getattr(response, "data", None) or []
        return rows[0] if rows else None
    except Exception as exc:
        if not getattr(claim_next_job, "_warned_fallback", False):
            print(
                "[queue] Claim atomica indisponivel; usando modo compativel. "
                "Aplique supabase/patch_20260831_fila_worker_robusto.sql. "
                f"Detalhe: {exc}",
                flush=True,
            )
            claim_next_job._warned_fallback = True

        r = (
            sb.table("jobs")
            .select("*")
            .eq("status", "queued")
            .order("created_at")
            .limit(1)
            .execute()
        )
        rows = r.data or []
        return rows[0] if rows else None

def main():
    engine_lock = acquire_engine_lock()

    print("==============================================", flush=True)
    print(" CortaAI Engine - worker local", flush=True)
    print(" Whisper + FFmpeg + Supabase", flush=True)
    print("==============================================", flush=True)
    print(f"Worker ID: {WORKER_ID}", flush=True)
    print("Aguardando jobs...", flush=True)

    start_worker_heartbeat()

    while True:
        job = None
        try:
            job = claim_next_job()
            if not job:
                _set_worker_state("idle")
                time.sleep(POLL_SECONDS)
                continue

            _set_worker_state("busy", job.get("id"))
            try:
                process_job(job)
            finally:
                _set_worker_state("idle")
        except KeyboardInterrupt:
            _set_worker_state("offline")
            try:
                _write_status_file("offline", None)
            except Exception:
                pass
            print("\n[engine] Encerrado.", flush=True)
            break
        except Exception as e:
            print(f"[engine] ERRO: {e}", flush=True)
            if job and job.get("id"):
                try:
                    update_job(
                        job["id"],
                        status="failed",
                        progress=0,
                        current_step="Falha",
                        error_message=str(e)[:1500],
                    )
                    update_project(job["project_id"], "failed")
                except Exception as inner:
                    print(f"[engine] Falha ao registrar erro: {inner}", flush=True)
            time.sleep(3)

if __name__ == "__main__":
    main()






