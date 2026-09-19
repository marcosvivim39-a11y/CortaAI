import base64
import json
import mimetypes
import secrets
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests
import yt_dlp
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from supabase import create_client
from smart_reframe import analyze_vertical_reframe, vertical_blur_filter, vertical_crop_filter

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip()
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()

if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError("SUPABASE_URL/SUPABASE_SERVICE_ROLE_KEY ausentes em worker/.env")

sb = create_client(SUPABASE_URL, SUPABASE_KEY)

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
EDITOR_STATES_DIR = DATA_DIR / "editor_states"
SCHEDULES_DIR = DATA_DIR / "schedules"
SCHEDULES_FILE = SCHEDULES_DIR / "schedules.json"
PREVIEW_CACHE_DIR = DATA_DIR / "preview_cache"
_runtime_dir = os.getenv("CORTAAI_RUNTIME_DIR", "").strip()
ENGINE_STATUS_FILE = (
    Path(_runtime_dir) / "engine_status.json"
    if _runtime_dir
    else ROOT / "runtime" / "engine_status.json"
)
ENGINE_STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)

for directory in (VIDEOS_DIR, CUTS_DIR, EDITOR_STATES_DIR, SCHEDULES_DIR, PREVIEW_CACHE_DIR):
    directory.mkdir(parents=True, exist_ok=True)

MAX_UPLOAD_MB = max(1, int(os.getenv("CORTAAI_MAX_UPLOAD_MB", "4096")))
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}

_configured_origins = [
    item.strip()
    for item in os.getenv("CORTAAI_ALLOWED_ORIGINS", "").split(",")
    if item.strip()
]

app = FastAPI(title="CortaAI Local API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_configured_origins,
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

_schedule_lock = threading.Lock()
_scheduler_started = False
_preview_tokens = {}
_preview_tokens_lock = threading.Lock()

_youtube_import_jobs = {}
_youtube_import_jobs_lock = threading.Lock()


class EditorStatePayload(BaseModel):
    start: float = 0
    end: float = 30
    format: str = "9:16"
    zoom: float = 1
    volume: float = 1
    captions: bool = True
    captionText: str = ""
    captionStyle: str = "classic"
    captionPosition: str = "bottom"
    captionSize: int = 22
    captionY: float = 82
    captionWidth: float = 84
    templateStudioEnabled: bool = False
    templateSurface: str = "glass"
    templateHeaderX: float = 50
    templateHeaderY: float = 13
    templateHeaderScale: float = 1
    templateAvatar: bool = True
    templateAvatarDataUrl: str = ""
    templateAvatarSize: float = 1
    templateProfileName: bool = True
    templateProfileNameSize: float = 1
    templateProfileNameText: str = "Seu nome"
    templateUsername: bool = True
    templateUsernameText: str = "@seuusuario"
    templateUsernameSize: float = 1
    templateHeadline: bool = True
    templateHeadlineText: str = "Digite aqui sua headline"
    templateHeadlineSize: float = 1
    templateCta: bool = True
    templateCtaText: str = "Clique em seguir"
    templateCtaSize: float = 1
    templateCtaX: float = 50
    templateCtaY: float = 91
    templateWatermark: bool = False
    templateWatermarkText: str = "CortaAI"
    templateWatermarkSize: float = 1
    templateWatermarkX: float = 84
    templateWatermarkY: float = 6
    text: str = ""
    last_export_storage_path: str | None = None


class ScheduleCreatePayload(BaseModel):
    project_id: str
    clip_id: str
    platform: str
    scheduled_at: str
    caption: str = ""


class ProviderNotConfigured(RuntimeError):
    pass


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def model_dict(model):
    if hasattr(model, "model_dump"):
        return model.model_dump()
    return model.dict()


def safe_name(name: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name or "video.mp4")
    return name[:180] or "video.mp4"


def validate_project_id(project_id: str) -> str:
    value = (project_id or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", value):
        raise HTTPException(status_code=400, detail="project_id inválido.")
    return value


def _local_storage_uri(path: Path, user_id, project_id) -> str:
    filename = Path(path).name
    return (
        "local://D:/CortaAI/videos/"
        f"{user_id}/{project_id}/{filename}"
    )


def _owned_local_video_path(raw_path, user_id, project_id) -> Path:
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
            raise HTTPException(
                status_code=403,
                detail="Caminho local fora da pasta permitida.",
            )

        candidate = root.joinpath(*parts).resolve()
    else:
        candidate = Path(str(raw_path)).resolve()

    try:
        candidate.relative_to(root)
    except ValueError:
        raise HTTPException(
            status_code=403,
            detail="Caminho local fora da pasta permitida.",
        )

    return candidate


def _owned_storage_path(storage_path, user_id, project_id) -> str:
    path = str(storage_path or "").strip().replace("\\", "/")

    expected = f"{user_id}/{project_id}/"

    if not path.startswith(expected):
        raise HTTPException(
            status_code=403,
            detail="Caminho de Storage fora da pasta permitida.",
        )

    parts = [part for part in path.split("/") if part]

    if any(part in (".", "..") for part in parts):
        raise HTTPException(
            status_code=403,
            detail="Caminho de Storage invalido.",
        )

    return path



def validate_youtube_url(url: str) -> str:
    value = (url or "").strip()
    try:
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()
    except Exception:
        raise HTTPException(status_code=400, detail="Link do YouTube inválido.")

    valid_host = (
        host == "youtube.com"
        or host.endswith(".youtube.com")
        or host == "youtu.be"
    )

    if parsed.scheme not in ("http", "https") or not valid_host:
        raise HTTPException(status_code=400, detail="Informe um link válido do YouTube.")

    return value


def youtube_id_from_url(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path_parts = [part for part in parsed.path.split("/") if part]

    if host == "youtu.be" and path_parts:
        return path_parts[0]

    if host == "youtube.com" or host.endswith(".youtube.com"):
        query_id = (parse_qs(parsed.query).get("v") or [""])[0].strip()
        if query_id:
            return query_id

        if len(path_parts) >= 2 and path_parts[0] in {"shorts", "embed", "live"}:
            return path_parts[1]

    return ""


def youtube_oembed_info(url: str) -> dict | None:
    try:
        response = requests.get(
            "https://www.youtube.com/oembed",
            params={"url": url, "format": "json"},
            timeout=15,
        )
        if response.status_code != 200:
            return None

        data = response.json()
        video_id = youtube_id_from_url(url)
        return {
            "id": video_id,
            "title": data.get("title") or "Vídeo do YouTube",
            "duration": None,
            "thumbnail": data.get("thumbnail_url")
                or (f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg" if video_id else None),
            "channel": data.get("author_name"),
            "webpage_url": url,
        }
    except Exception:
        return None


def get_user_id(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Token ausente.")

    token = authorization.split(" ", 1)[1].strip()

    r = requests.get(
        f"{SUPABASE_URL}/auth/v1/user",
        headers={
            "apikey": SUPABASE_KEY,
            "Authorization": f"Bearer {token}",
        },
        timeout=30,
    )

    if r.status_code != 200:
        raise HTTPException(status_code=401, detail="Sessão inválida.")

    data = r.json()
    user_id = data.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Usuário não identificado.")

    return user_id


def get_project_for_user(project_id: str, user_id: str):
    result = (
        sb.table("projects")
        .select("id,user_id")
        .eq("id", project_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    rows = result.data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Projeto não encontrado.")
    return rows[0]


def get_clip_for_user(clip_id: str, user_id: str):
    result = (
        sb.table("clips")
        .select("*")
        .eq("id", clip_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    rows = result.data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Corte não encontrado.")
    return rows[0]


def editor_state_path(user_id: str, clip_id: str):
    user_dir = EDITOR_STATES_DIR / safe_name(user_id)
    user_dir.mkdir(parents=True, exist_ok=True)
    return user_dir / f"{safe_name(clip_id)}.json"


def load_editor_state(user_id: str, clip_id: str):
    path = editor_state_path(user_id, clip_id)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_editor_state_file(user_id: str, clip_id: str, state: dict):
    path = editor_state_path(user_id, clip_id)
    path.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def ffmpeg_path(path: Path):
    value = str(path.resolve()).replace("\\", "/")
    value = value.replace(":", r"\:")
    value = value.replace("'", r"\'")
    return value



# ===== CORTAAI PATCH 05: LEGENDAS V2 =====
def _caption_output_dimensions(state: dict):
    fmt = str(state.get("format") or "9:16")
    if fmt == "1:1":
        return 1080, 1080, 520
    if fmt == "16:9":
        return 1920, 1080, 405
    return 1080, 1920, 570


def _caption_font_size(state: dict) -> int:
    _width, height, preview_height = _caption_output_dimensions(state)
    ui_size = max(16, min(42, int(state.get("captionSize") or 22)))
    return max(28, min(150, int(round(ui_size * height / preview_height))))


def _caption_y_percent(state: dict) -> float:
    position = str(state.get("captionPosition") or "bottom").lower()
    defaults = {"top": 16.0, "center": 50.0, "bottom": 82.0}
    raw = state.get("captionY")
    if position != "custom" and position in defaults:
        raw = defaults[position]
    try:
        return max(6.0, min(94.0, float(raw if raw is not None else 82)))
    except Exception:
        return 82.0


def _caption_width_percent(state: dict) -> float:
    try:
        return max(50.0, min(94.0, float(state.get("captionWidth") or 84)))
    except Exception:
        return 84.0


def _srt_seconds(value: str) -> float:
    clean = str(value or "").strip().replace(",", ".")
    parts = clean.split(":")
    if len(parts) != 3:
        return 0.0
    try:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    except Exception:
        return 0.0


def _read_srt_events(path: Path):
    text = path.read_text(encoding="utf-8-sig", errors="replace").replace("\r", "").strip()
    if not text:
        return []
    events = []
    for block in re.split(r"\n\s*\n", text):
        lines = [line for line in block.split("\n") if line.strip()]
        time_index = next((i for i, line in enumerate(lines) if "-->" in line), -1)
        if time_index < 0:
            continue
        left, right = [part.strip().split()[0] for part in lines[time_index].split("-->", 1)]
        start = _srt_seconds(left)
        end = _srt_seconds(right)
        caption = " ".join(lines[time_index + 1:]).strip()
        if caption and end > start:
            events.append((start, end, caption))
    return events


def _ass_time(seconds: float) -> str:
    total_cs = max(0, int(round(float(seconds) * 100)))
    hours, rem = divmod(total_cs, 360000)
    minutes, rem = divmod(rem, 6000)
    secs, cs = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def _ass_escape(text: str) -> str:
    value = str(text or "").replace("\\", r"\\")
    value = value.replace("{", r"\{").replace("}", r"\}")
    return value.replace("\n", r"\N")


def _wrap_caption_text(text: str, state: dict) -> str:
    width, _height, _preview_height = _caption_output_dimensions(state)
    font_size = _caption_font_size(state)
    usable = width * (_caption_width_percent(state) / 100.0)
    max_chars = max(10, int(usable / max(1.0, font_size * 0.56)))
    words = str(text or "").split()
    if not words:
        return ""
    lines = []
    current = []
    current_len = 0
    for word in words:
        extra = len(word) + (1 if current else 0)
        if current and current_len + extra > max_chars:
            lines.append(" ".join(current))
            current = [word]
            current_len = len(word)
        else:
            current.append(word)
            current_len += extra
    if current:
        lines.append(" ".join(current))
    return r"\N".join(_ass_escape(line) for line in lines)


def editor_caption_force_style(state: dict) -> str:
    style = str(state.get("captionStyle") or "classic").strip().lower()
    size = _caption_font_size(state)
    position = str(state.get("captionPosition") or "bottom").lower()
    alignment = {"bottom": 2, "center": 5, "top": 8}.get(position, 2)
    margin_v = {"bottom": 95, "center": 40, "top": 95}.get(position, 95)
    common = f"FontName=Arial,FontSize={size},Alignment={alignment},MarginV={margin_v},"
    if style == "clean":
        return common + "Bold=1,PrimaryColour=&H00FFFFFF,BorderStyle=3,BackColour=&H80000000,Outline=0,Shadow=0"
    if style == "impact":
        return common + "Bold=1,PrimaryColour=&H0000FFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=4,Shadow=1"
    return common + "Bold=1,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=3,Shadow=0"


def editor_caption_ass(srt_path: Path, state: dict) -> Path | None:
    if srt_path.suffix.lower() != ".srt":
        return None
    events = _read_srt_events(srt_path)
    if not events:
        return None

    width, height, _preview_height = _caption_output_dimensions(state)
    font_size = _caption_font_size(state)
    y = int(round(height * (_caption_y_percent(state) / 100.0)))
    x = width // 2
    style = str(state.get("captionStyle") or "classic").strip().lower()

    primary = "&H00FFFFFF"
    outline = "&H00000000"
    back = "&H00000000"
    border_style = 1
    outline_size = 3
    shadow = 0
    if style == "clean":
        back = "&H80000000"
        border_style = 3
        outline_size = 0
    elif style == "impact":
        primary = "&H0000FFFF"
        outline_size = 4
        shadow = 1

    ass_path = srt_path.with_name(srt_path.stem + "_cortaai_live.ass")
    header = f"""[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Live,Arial,{font_size},{primary},{primary},{outline},{back},-1,0,0,0,100,100,0,0,{border_style},{outline_size},{shadow},5,0,0,0,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"""
    rows = [header]
    for start, end, text in events:
        wrapped = _wrap_caption_text(text, state)
        if not wrapped:
            continue
        rows.append(
            f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Live,,0,0,0,,"
            f"{{\\an5\\pos({x},{y})}}{wrapped}\n"
        )
    ass_path.write_text("".join(rows), encoding="utf-8-sig")
    return ass_path


def editor_subtitle_filter(path: Path, state: dict) -> str | None:
    if not path.exists() or path.stat().st_size <= 0:
        return None
    ass_path = editor_caption_ass(path, state)
    if ass_path is not None and ass_path.exists() and ass_path.stat().st_size > 0:
        return "subtitles='" + ffmpeg_path(ass_path) + "'"
    return (
        "subtitles='" + ffmpeg_path(path) + "':force_style='"
        + editor_caption_force_style(state) + "'"
    )



# ===== CORTAAI PATCH 09B: TEMPLATE STUDIO =====
def _studio_percent(value, default, low=0.0, high=100.0):
    try:
        return max(low, min(high, float(value)))
    except Exception:
        return float(default)


def _studio_scale(value):
    try:
        return max(0.65, min(1.7, float(value)))
    except Exception:
        return 1.0


def _studio_text_file(work: Path, name: str, value: str) -> Path:
    path = work / f"studio_{safe_name(name)}.txt"
    path.write_text(str(value or ""), encoding="utf-8")
    return path


def _studio_size(value, default=1.0):
    try:
        return max(0.50, min(2.00, float(value)))
    except Exception:
        return float(default)


def _studio_avatar_geometry(state: dict, width: int, height: int):
    scale = _studio_scale(state.get("templateHeaderScale"))
    hx = int(width * _studio_percent(state.get("templateHeaderX"), 50, 8, 92) / 100)
    hy = int(height * _studio_percent(state.get("templateHeaderY"), 13, 5, 40) / 100)
    hw = min(int(width * .96), max(int(width * .48), int(width * .86 * scale)))
    hh = min(int(height * .26), max(int(height * .09), int(height * .14 * scale)))
    left = max(0, min(width - hw, hx - hw // 2))
    top = max(0, min(height - hh, hy - hh // 2))
    pad = max(14, int(hw * .035))
    avatar_size = max(
        28,
        int(max(34, hh * .27) * _studio_size(state.get("templateAvatarSize"))),
    )
    avatar_x = left + pad
    avatar_y = top + max(10, int(hh * .12))
    return left, top, hw, hh, pad, avatar_x, avatar_y, avatar_size


def editor_template_avatar_asset(work: Path, state: dict, width: int, height: int):
    if not bool(state.get("templateStudioEnabled", False)):
        return None
    if not bool(state.get("templateAvatar", True)):
        return None

    data_url = str(state.get("templateAvatarDataUrl") or "").strip()
    if not data_url.startswith("data:image/") or ";base64," not in data_url:
        return None

    header, encoded = data_url.split(",", 1)
    mime = header[5:].split(";", 1)[0].lower()
    suffix = ".png" if mime == "image/png" else ".jpg"

    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        return None

    # O front reduz para 320x320. Limite defensivo para não aceitar payload gigante.
    if not raw or len(raw) > 2_000_000:
        return None

    path = work / f"studio_avatar{suffix}"
    path.write_bytes(raw)
    _, _, _, _, _, x, y, size = _studio_avatar_geometry(state, width, height)
    return {
        "path": path,
        "x": x,
        "y": y,
        "size": size,
    }


def append_avatar_to_complex(chain: str, current: str, input_index: int, avatar: dict):
    size = int(avatar["size"])
    x = int(avatar["x"])
    y = int(avatar["y"])
    avatar_label = "[cortaai_studio_avatar]"
    output = "[cortaai_studio_avatar_out]"
    chain += (
        f";[{input_index}:v]scale={size}:{size},format=rgba{avatar_label}"
        f";{current}{avatar_label}overlay=x={x}:y={y}:shortest=1{output}"
    )
    return chain, output


def editor_template_filters(work: Path, state: dict, width: int, height: int) -> list[str]:
    if not bool(state.get("templateStudioEnabled", False)):
        return []

    surface = str(state.get("templateSurface") or "glass").strip().lower()
    if surface not in {"white", "black", "glass", "transparent"}:
        surface = "glass"

    if surface == "white":
        panel_color, font_color, secondary = "white@0.96", "black", "0x555555"
    elif surface == "black":
        panel_color, font_color, secondary = "black@0.94", "white", "0xDDDDDD"
    elif surface == "transparent":
        panel_color, font_color, secondary = None, "white", "white"
    else:
        panel_color, font_color, secondary = "black@0.58", "white", "0xDDDDDD"

    scale = _studio_scale(state.get("templateHeaderScale"))
    hx = int(width * _studio_percent(state.get("templateHeaderX"), 50, 8, 92) / 100)
    hy = int(height * _studio_percent(state.get("templateHeaderY"), 13, 5, 40) / 100)
    hw = min(int(width * .96), max(int(width * .48), int(width * .86 * scale)))
    hh = min(int(height * .26), max(int(height * .09), int(height * .14 * scale)))
    left = max(0, min(width - hw, hx - hw // 2))
    top = max(0, min(height - hh, hy - hh // 2))

    font_file = Path(r"C:\Windows\Fonts\arial.ttf")
    font_part = f"fontfile='{ffmpeg_path(font_file)}':" if font_file.exists() else ""
    border = "borderw=2:bordercolor=black@0.70:" if surface == "transparent" else ""
    filters: list[str] = []

    header_visible = any([
        bool(state.get("templateAvatar", True)),
        bool(state.get("templateProfileName", True)),
        bool(state.get("templateUsername", True)),
        bool(state.get("templateHeadline", True)),
    ])

    if header_visible and panel_color:
        filters.append(f"drawbox=x={left}:y={top}:w={hw}:h={hh}:color={panel_color}:t=fill")

    _, _, _, _, pad, avatar_x, avatar_y, avatar = _studio_avatar_geometry(state, width, height)
    text_x = avatar_x

    if header_visible and bool(state.get("templateAvatar", True)):
        if not str(state.get("templateAvatarDataUrl") or "").startswith("data:image/"):
            filters.append(f"drawbox=x={avatar_x}:y={avatar_y}:w={avatar}:h={avatar}:color=0xD8DEE6@1:t=fill")
        text_x = avatar_x + avatar + max(12, int(hw * .025))

    name_size = max(18, int(height * .017 * scale * _studio_size(state.get("templateProfileNameSize"))))
    user_size = max(16, int(height * .012 * scale * _studio_size(state.get("templateUsernameSize"))))
    headline_size = max(20, int(height * .022 * scale * _studio_size(state.get("templateHeadlineSize"))))

    if header_visible and bool(state.get("templateProfileName", True)):
        p = _studio_text_file(work, "profile_name", state.get("templateProfileNameText") or "Seu nome")
        filters.append("drawtext=" + font_part + f"textfile='{ffmpeg_path(p)}':fontcolor={font_color}:fontsize={name_size}:{border}x={text_x}:y={top + max(8, int(hh * .10))}")

    if header_visible and bool(state.get("templateUsername", True)):
        p = _studio_text_file(work, "username", state.get("templateUsernameText") or "@seuusuario")
        filters.append("drawtext=" + font_part + f"textfile='{ffmpeg_path(p)}':fontcolor={secondary}:fontsize={user_size}:{border}x={text_x}:y={top + max(38, int(hh * .34))}")

    if header_visible and bool(state.get("templateHeadline", True)):
        p = _studio_text_file(work, "headline", state.get("templateHeadlineText") or "Digite aqui sua headline")
        filters.append("drawtext=" + font_part + f"textfile='{ffmpeg_path(p)}':fontcolor={font_color}:fontsize={headline_size}:{border}x={left + pad}:y={top + int(hh * .62)}")

    if bool(state.get("templateCta", True)):
        cx = int(width * _studio_percent(state.get("templateCtaX"), 50, 10, 90) / 100)
        cy = int(height * _studio_percent(state.get("templateCtaY"), 91, 55, 96) / 100)
        cw, ch = int(width * .56), max(60, int(height * .052))
        cl = max(0, min(width - cw, cx - cw // 2))
        ct = max(0, min(height - ch, cy - ch // 2))
        filters.append(f"drawbox=x={cl}:y={ct}:w={cw}:h={ch}:color={(panel_color or 'black@0.45')}:t=fill")
        p = _studio_text_file(work, "cta", state.get("templateCtaText") or "Clique em seguir")
        cta_size = max(18, int(height * .018 * _studio_size(state.get("templateCtaSize"))))
        filters.append("drawtext=" + font_part + f"textfile='{ffmpeg_path(p)}':fontcolor={font_color}:fontsize={cta_size}:x=(w-text_w)/2:y={ct}+({ch}-text_h)/2")

    if bool(state.get("templateWatermark", False)):
        p = _studio_text_file(work, "watermark", state.get("templateWatermarkText") or "CortaAI")
        x = _studio_percent(state.get("templateWatermarkX"), 84, 4, 96) / 100
        y = _studio_percent(state.get("templateWatermarkY"), 6, 4, 96) / 100
        watermark_size = max(16, int(height * .016 * _studio_size(state.get("templateWatermarkSize"))))
        filters.append("drawtext=" + font_part + f"textfile='{ffmpeg_path(p)}':fontcolor=white@0.88:borderw=2:bordercolor=black@0.55:fontsize={watermark_size}:x=w*{x:.4f}-text_w/2:y=h*{y:.4f}-text_h/2")

    return filters

def chain_complex_filters(base_chain: str, base_map: str, extra_filters: list[str]):
    chain = base_chain
    current = base_map
    for index, item in enumerate(extra_filters):
        output = f"[cortaai_post_{index}]"
        chain += f";{current}{item}{output}"
        current = output
    return chain, current

def format_dimensions(fmt: str):
    if fmt == "1:1":
        return 1080, 1080
    if fmt == "16:9":
        return 1920, 1080
    return 1080, 1920


def run_ffmpeg(cmd):
    print("[api/ffmpeg]", " ".join(str(x) for x in cmd), flush=True)
    result = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        print(result.stdout[-6000:], flush=True)
        detail = (result.stdout or "Erro desconhecido do FFmpeg.")[-3000:]
        raise RuntimeError("FFmpeg falhou ao renderizar o corte:`n" + detail)


def download_storage(bucket: str, storage_path: str, target: Path):
    raw = sb.storage.from_(bucket).download(storage_path)
    target.write_bytes(raw)


def _storage_upload_once(bucket: str, storage_path: str, local_path: Path, content_type: str):
    data = local_path.read_bytes()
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


def _compress_storage_video(source: Path, target_mb: int):
    duration = max(1.0, probe_duration(source))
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
    run_ffmpeg(cmd)
    return target


def upload_storage(bucket: str, storage_path: str, local_path: Path, content_type: str):
    source = Path(local_path)
    attempts = [None, 45, 30, 18, 9]
    candidate = source
    last_error = None

    for target_mb in attempts:
        if content_type == "video/mp4":
            should_compress = False
            if target_mb is not None:
                should_compress = True
            elif source.stat().st_size > 47 * 1024 * 1024:
                target_mb = 45
                should_compress = True

            if should_compress:
                candidate = _compress_storage_video(source, int(target_mb))

        try:
            _storage_upload_once(bucket, storage_path, candidate, content_type)
            return
        except Exception as exc:
            last_error = exc
            if content_type != "video/mp4" or not _is_storage_size_error(exc):
                raise
            print(f"[storage] Arquivo grande demais. Tentando versao menor: {exc}", flush=True)

    raise last_error or RuntimeError("Falha ao enviar video para o Storage.")


def original_video_file(video_row: dict, work: Path):
    storage_path = str(video_row.get("storage_path") or "")
    original_name = video_row.get("original_filename") or "video.mp4"
    ext = Path(original_name).suffix or ".mp4"
    target = work / f"original{ext}"

    if storage_path.startswith("local://"):
        source = _owned_local_video_path(
            storage_path[8:],
            video_row.get("user_id"),
            video_row.get("project_id"),
        )
        if not source.exists():
            raise RuntimeError(f"Vídeo original local não encontrado: {source}")
        # CORTAAI_LAZY_RENDER_V1: evita copiar novamente um arquivo que ja e local.
        print(f"[editor/render] Fonte original local direta: {source}", flush=True)
        return source
    else:
        storage_path = _owned_storage_path(
            storage_path,
            video_row.get("user_id"),
            video_row.get("project_id"),
        )
        download_storage("original-videos", storage_path, target)

    return target


def metadata_file_for_clip(clip: dict):
    return (
        CUTS_DIR
        / str(clip.get("user_id"))
        / str(clip.get("project_id"))
        / str(clip.get("job_id"))
        / "metadata.json"
    )


def metadata_item_for_clip(clip: dict):
    path = metadata_file_for_clip(clip)
    if not path.exists():
        return None

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        rows = payload.get("cortes") or []

        for candidate in rows:
            if str(candidate.get("clip_id") or "") == str(clip.get("id") or ""):
                return candidate

        remote_name = Path(str(clip.get("storage_path") or "")).name
        match = re.search(r"clip_(\d+)\.mp4$", remote_name, re.I)
        if match:
            wanted = int(match.group(1))
            return next(
                (row for row in rows if int(row.get("corte") or -1) == wanted),
                None,
            )
    except Exception:
        return None

    return None


def clip_preview_is_lightweight(clip: dict) -> bool:
    item = metadata_item_for_clip(clip)
    return bool((item or {}).get("preview_only"))


def metadata_for_clip(clip: dict):
    path = metadata_file_for_clip(clip)
    item = None

    if path.exists():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            rows = payload.get("cortes") or []
            for candidate in rows:
                if candidate.get("clip_id") == clip.get("id"):
                    item = candidate
                    break

            if item is None:
                remote_name = Path(str(clip.get("storage_path") or "")).name
                match = re.search(r"clip_(\d+)\.mp4$", remote_name, re.I)
                if match:
                    wanted = int(match.group(1))
                    item = next((row for row in rows if int(row.get("corte") or -1) == wanted), None)
        except Exception:
            item = None

    hashtags = list(clip.get("hashtags") or [])
    title = str((item or {}).get("titulo") or clip.get("title") or "Corte").strip()
    description = str((item or {}).get("descricao") or "").strip()
    keywords = list((item or {}).get("keywords") or [])

    if not description:
        if keywords:
            description = "Trecho sobre " + ", ".join(keywords[:5]) + "."
        else:
            description = "Corte selecionado automaticamente pelo CortaAI."

    return {
        "clip_id": clip.get("id"),
        "title": title,
        "description": description,
        "hashtags": hashtags or list((item or {}).get("hashtags") or []),
        "keywords": keywords,
        "preview_only": bool((item or {}).get("preview_only")),
        "render_strategy": (item or {}).get("render_strategy"),
        "trend_status": clip.get("trend_status") or (item or {}).get("trend_status"),
        "trend_matches": list(clip.get("trend_matches") or (item or {}).get("trend_matches") or []),
    }


def load_schedules():
    with _schedule_lock:
        if not SCHEDULES_FILE.exists():
            return []
        try:
            return json.loads(SCHEDULES_FILE.read_text(encoding="utf-8"))
        except Exception:
            return []


def save_schedules(items):
    with _schedule_lock:
        temp = SCHEDULES_FILE.with_suffix(".tmp")
        temp.write_text(
            json.dumps(items, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temp.replace(SCHEDULES_FILE)


def parse_iso(value: str):
    text = str(value or "").strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)



def local_clip_preview_source(clip: dict) -> Path:
    job_dir = (
        CUTS_DIR
        / str(clip.get("user_id"))
        / str(clip.get("project_id"))
        / str(clip.get("job_id"))
    ).resolve()

    metadata_path = job_dir / "metadata.json"
    filename = None

    if metadata_path.exists():
        try:
            payload = json.loads(metadata_path.read_text(encoding="utf-8"))

            for item in payload.get("cortes") or []:
                if str(item.get("clip_id") or "") == str(clip.get("id") or ""):
                    filename = Path(str(item.get("arquivo") or "")).name
                    break
        except Exception:
            filename = None

    # Fallback para jobs antigos que nao tenham clip_id no metadata.
    if not filename:
        remote_name = Path(str(clip.get("storage_path") or "")).name
        match = re.fullmatch(r"clip_(\d+)\.mp4", remote_name, flags=re.I)

        if match:
            filename = f"corte_{int(match.group(1)):02d}.mp4"

    if not filename:
        raise HTTPException(
            status_code=404,
            detail="Preview local deste corte nao foi encontrado."
        )

    source = (job_dir / filename).resolve()

    # Protecao contra caminho fora da pasta do job.
    if source.parent != job_dir:
        raise HTTPException(status_code=403, detail="Caminho de preview invalido.")

    if not source.exists() or not source.is_file():
        raise HTTPException(
            status_code=404,
            detail="Arquivo local do corte nao esta disponivel."
        )

    return source

def schedule_clip_storage(clip: dict):
    state = load_editor_state(
        str(clip.get("user_id")),
        str(clip.get("id")),
    ) or {}

    exported = str(state.get("last_export_storage_path") or "").strip()
    if exported:
        return _owned_storage_path(
            exported,
            clip.get("user_id"),
            clip.get("project_id"),
        )

    # CORTAAI_LAZY_RENDER_V1: nunca publica a previa leve por engano.
    if clip_preview_is_lightweight(clip):
        raise RuntimeError(
            "Este corte ainda e uma previa rapida. Abra no Editor e exporte "
            "o video final antes de agendar ou publicar."
        )

    storage_path = clip.get("storage_path")
    if not storage_path:
        return storage_path

    return _owned_storage_path(
        storage_path,
        clip.get("user_id"),
        clip.get("project_id"),
    )


def local_clip_file(clip: dict, work: Path):
    storage_path = schedule_clip_storage(clip)
    if not storage_path:
        raise RuntimeError("Arquivo do corte não encontrado.")

    target = work / "clip.mp4"
    download_storage("clips", storage_path, target)
    return target


def publish_tiktok(clip: dict, caption: str):
    token = os.getenv("TIKTOK_ACCESS_TOKEN", "").strip()
    if not token:
        raise ProviderNotConfigured("Defina TIKTOK_ACCESS_TOKEN no worker/.env.")

    work = Path(tempfile.mkdtemp(prefix="cortaai_tiktok_"))
    try:
        video = local_clip_file(clip, work)
        size = video.stat().st_size
        privacy = os.getenv("TIKTOK_PRIVACY_LEVEL", "SELF_ONLY").strip() or "SELF_ONLY"

        creator = requests.post(
            "https://open.tiktokapis.com/v2/post/publish/creator_info/query/",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            json={},
            timeout=30,
        )
        creator.raise_for_status()
        creator_data = creator.json()
        creator_error = (creator_data.get("error") or {}).get("code")
        if creator_error and creator_error != "ok":
            raise RuntimeError((creator_data.get("error") or {}).get("message") or creator_error)

        options = ((creator_data.get("data") or {}).get("privacy_level_options") or [])
        if options and privacy not in options:
            privacy = "SELF_ONLY" if "SELF_ONLY" in options else options[0]

        init = requests.post(
            "https://open.tiktokapis.com/v2/post/publish/video/init/",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            json={
                "post_info": {
                    "title": caption[:2200],
                    "privacy_level": privacy,
                    "disable_duet": False,
                    "disable_comment": False,
                    "disable_stitch": False,
                },
                "source_info": {
                    "source": "FILE_UPLOAD",
                    "video_size": size,
                    "chunk_size": size,
                    "total_chunk_count": 1,
                },
            },
            timeout=30,
        )
        init.raise_for_status()
        body = init.json()
        error = body.get("error") or {}
        if error.get("code") not in (None, "", "ok"):
            raise RuntimeError(error.get("message") or error.get("code"))

        data = body.get("data") or {}
        upload_url = data.get("upload_url")
        publish_id = data.get("publish_id")
        if not upload_url or not publish_id:
            raise RuntimeError("TikTok não retornou upload_url/publish_id.")

        with video.open("rb") as handle:
            upload = requests.put(
                upload_url,
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(size),
                    "Content-Range": f"bytes 0-{size - 1}/{size}",
                },
                data=handle,
                timeout=300,
            )
        upload.raise_for_status()

        poll_seconds = max(
            3.0,
            min(30.0, float(os.getenv("TIKTOK_PUBLISH_POLL_SECONDS", "5") or "5")),
        )
        timeout_seconds = max(
            30,
            min(3600, int(os.getenv("TIKTOK_PUBLISH_TIMEOUT_SECONDS", "900") or "900")),
        )
        deadline = time.time() + timeout_seconds
        last_status = "PROCESSING_UPLOAD"
        transient_failures = 0

        while time.time() < deadline:
            try:
                status_response = requests.post(
                    "https://open.tiktokapis.com/v2/post/publish/status/fetch/",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/json; charset=UTF-8",
                    },
                    json={"publish_id": publish_id},
                    timeout=30,
                )

                if status_response.status_code == 429:
                    time.sleep(max(10.0, poll_seconds))
                    continue

                if status_response.status_code >= 500:
                    transient_failures += 1
                    if transient_failures <= 3:
                        time.sleep(poll_seconds)
                        continue

                status_response.raise_for_status()
                transient_failures = 0

                status_body = status_response.json() or {}
                status_error = status_body.get("error") or {}
                status_error_code = status_error.get("code")
                if status_error_code not in (None, "", "ok"):
                    raise RuntimeError(
                        status_error.get("message")
                        or status_error_code
                    )

                status_data = status_body.get("data") or {}
                last_status = str(status_data.get("status") or "").strip().upper()

                if last_status == "PUBLISH_COMPLETE":
                    public_ids = (
                        status_data.get("publicaly_available_post_id")
                        or status_data.get("publicly_available_post_id")
                        or []
                    )
                    if public_ids:
                        return str(public_ids[0])
                    return str(publish_id)

                if last_status == "FAILED":
                    reason = str(
                        status_data.get("fail_reason")
                        or "TikTok não informou o motivo."
                    )
                    raise RuntimeError(
                        f"TikTok falhou ao publicar: {reason}"
                    )

            except requests.RequestException as exc:
                transient_failures += 1
                if transient_failures > 3:
                    raise RuntimeError(
                        f"Falha ao consultar o status da publicação no TikTok: {exc}"
                    ) from exc

            time.sleep(poll_seconds)

        raise RuntimeError(
            "TikTok ainda não confirmou a publicação "
            f"(último status: {last_status or 'desconhecido'})."
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)


def signed_clip_url(storage_path: str, expires=3600):
    result = sb.storage.from_("clips").create_signed_url(storage_path, expires)
    if isinstance(result, dict):
        return result.get("signedURL") or result.get("signedUrl") or (result.get("data") or {}).get("signedUrl")
    data = getattr(result, "data", None)
    if isinstance(data, dict):
        return data.get("signedUrl") or data.get("signedURL")
    return None


def publish_instagram(clip: dict, caption: str):
    token = os.getenv("INSTAGRAM_ACCESS_TOKEN", "").strip()
    ig_user_id = os.getenv("INSTAGRAM_USER_ID", "").strip()
    graph_version = os.getenv("INSTAGRAM_GRAPH_VERSION", "").strip()
    graph_base = os.getenv("INSTAGRAM_GRAPH_BASE", "https://graph.instagram.com").strip().rstrip("/")

    if not token or not ig_user_id or not graph_version:
        raise ProviderNotConfigured(
            "Defina INSTAGRAM_ACCESS_TOKEN, INSTAGRAM_USER_ID e INSTAGRAM_GRAPH_VERSION no worker/.env."
        )

    storage_path = schedule_clip_storage(clip)
    video_url = signed_clip_url(storage_path, 3600)
    if not video_url:
        raise RuntimeError("Não foi possível criar URL temporária para o Instagram.")

    create = requests.post(
        f"{graph_base}/{graph_version}/{ig_user_id}/media",
        data={
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption[:2200],
            "access_token": token,
        },
        timeout=30,
    )
    create.raise_for_status()
    creation_id = (create.json() or {}).get("id")
    if not creation_id:
        raise RuntimeError("Instagram não retornou o ID do container.")

    deadline = time.time() + 180
    while time.time() < deadline:
        status = requests.get(
            f"{graph_base}/{graph_version}/{creation_id}",
            params={
                "fields": "status_code",
                "access_token": token,
            },
            timeout=30,
        )
        status.raise_for_status()
        status_code = str((status.json() or {}).get("status_code") or "").upper()
        if status_code in ("FINISHED", "PUBLISHED"):
            break
        if status_code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram retornou status {status_code}.")
        time.sleep(5)
    else:
        raise RuntimeError("Instagram ainda está processando o vídeo.")

    publish = requests.post(
        f"{graph_base}/{graph_version}/{ig_user_id}/media_publish",
        data={
            "creation_id": creation_id,
            "access_token": token,
        },
        timeout=30,
    )
    publish.raise_for_status()
    media_id = (publish.json() or {}).get("id")
    if not media_id:
        raise RuntimeError("Instagram não retornou o ID da publicação.")
    return str(media_id)


def publish_youtube(clip: dict, caption: str):
    token = os.getenv("YOUTUBE_ACCESS_TOKEN", "").strip()
    if not token:
        raise ProviderNotConfigured("Defina YOUTUBE_ACCESS_TOKEN no worker/.env.")

    work = Path(tempfile.mkdtemp(prefix="cortaai_youtube_"))
    try:
        video = local_clip_file(clip, work)
        size = video.stat().st_size
        privacy = os.getenv("YOUTUBE_PRIVACY_STATUS", "private").strip() or "private"
        title = str(clip.get("title") or "CortaAI").strip()[:100]

        init = requests.post(
            "https://www.googleapis.com/upload/youtube/v3/videos",
            params={
                "part": "snippet,status",
                "uploadType": "resumable",
            },
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Length": str(size),
                "X-Upload-Content-Type": "video/mp4",
            },
            json={
                "snippet": {
                    "title": title,
                    "description": caption[:5000],
                },
                "status": {
                    "privacyStatus": privacy,
                    "selfDeclaredMadeForKids": False,
                },
            },
            timeout=30,
        )
        init.raise_for_status()
        upload_url = init.headers.get("Location")
        if not upload_url:
            raise RuntimeError("YouTube não retornou a URL de upload.")

        with video.open("rb") as handle:
            upload = requests.put(
                upload_url,
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(size),
                },
                data=handle,
                timeout=600,
            )
        upload.raise_for_status()
        video_id = (upload.json() or {}).get("id")
        if not video_id:
            raise RuntimeError("YouTube não retornou o ID do vídeo.")
        return str(video_id)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def publish_item(item: dict):
    clip_result = (
        sb.table("clips")
        .select("*")
        .eq("id", item["clip_id"])
        .eq("user_id", item["user_id"])
        .limit(1)
        .execute()
    )
    rows = clip_result.data or []
    if not rows:
        raise RuntimeError("Corte do agendamento não foi encontrado.")

    clip = rows[0]
    platform = item["platform"]
    caption = item.get("caption") or ""

    if platform == "tiktok":
        return publish_tiktok(clip, caption)
    if platform == "instagram":
        return publish_instagram(clip, caption)
    if platform == "youtube":
        return publish_youtube(clip, caption)

    raise RuntimeError("Plataforma inválida.")


def process_schedule_by_id(schedule_id: str):
    items = load_schedules()
    index = next((i for i, row in enumerate(items) if row.get("id") == schedule_id), None)
    if index is None:
        raise RuntimeError("Agendamento não encontrado.")

    item = dict(items[index])
    item["status"] = "publishing"
    item["updated_at"] = now_iso()
    item["error"] = None
    items[index] = item
    save_schedules(items)

    try:
        external_id = publish_item(item)
        item["status"] = "published"
        item["published_at"] = now_iso()
        item["external_id"] = external_id
        item["error"] = None
    except ProviderNotConfigured as exc:
        item["status"] = "waiting_connection"
        item["error"] = str(exc)
    except Exception as exc:
        item["status"] = "failed"
        item["error"] = str(exc)[:1200]

    item["updated_at"] = now_iso()

    items = load_schedules()
    index = next((i for i, row in enumerate(items) if row.get("id") == schedule_id), None)
    if index is not None:
        items[index] = item
        save_schedules(items)

    return item


def scheduler_loop():
    print("[scheduler] Agendador iniciado.", flush=True)
    while True:
        try:
            now = datetime.now(timezone.utc)
            for item in load_schedules():
                if item.get("status") != "scheduled":
                    continue
                try:
                    due = parse_iso(item.get("scheduled_at"))
                except Exception:
                    continue
                if due <= now:
                    process_schedule_by_id(item["id"])
        except Exception as exc:
            print(f"[scheduler] Erro: {exc}", flush=True)
        time.sleep(15)


@app.on_event("startup")
def start_scheduler():
    global _scheduler_started

    enabled = os.getenv("CORTAAI_SCHEDULER_ENABLED", "1").strip().lower()
    if enabled in {"0", "false", "no", "off"}:
        print("[scheduler] Agendador interno desativado.", flush=True)
        return

    if _scheduler_started:
        return
    _scheduler_started = True
    thread = threading.Thread(target=scheduler_loop, daemon=True)
    thread.start()


@app.get("/health")
def health():
    return {
        "ok": True,
        "service": "cortaai-local-api",
        "youtube_import": True,
        "editor_render": True,
        "scheduler": True,
        "visual_timeline": True,
    }


@app.get("/worker/status")
def worker_status(authorization: str | None = Header(default=None)):
    get_user_id(authorization)

    status = {
        "online": False,
        "state": "offline",
        "busy": False,
        "last_seen_seconds": None,
    }

    serverless_engine = os.getenv("CORTAAI_SERVERLESS_ENGINE", "").strip().lower()
    if serverless_engine in {"1", "true", "yes", "on"}:
        return {
            "online": True,
            "state": "serverless",
            "busy": False,
            "last_seen_seconds": 0,
        }

    try:
        if not ENGINE_STATUS_FILE.exists():
            return status

        data = json.loads(ENGINE_STATUS_FILE.read_text(encoding="utf-8"))
        updated_epoch = float(data.get("updated_epoch") or 0)
        age = max(0.0, time.time() - updated_epoch)
        online = age <= max(
            15,
            int(os.getenv("WORKER_HEARTBEAT_SECONDS", "5")) * 3,
        )

        return {
            "online": online,
            "state": str(data.get("state") or ("idle" if online else "offline")),
            "busy": bool(data.get("busy")),
            "last_seen_seconds": round(age, 1),
        }
    except Exception:
        return status


@app.post("/upload")
async def upload_video(
    file: UploadFile = File(...),
    project_id: str = Form(...),
    authorization: str | None = Header(default=None),
):
    user_id = get_user_id(authorization)
    project_id = validate_project_id(project_id)
    get_project_for_user(project_id, user_id)

    filename = safe_name(file.filename or "video.mp4")
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_VIDEO_EXTENSIONS:
        await file.close()
        raise HTTPException(
            status_code=415,
            detail="Formato de vídeo não suportado. Use MP4, MOV, MKV, WEBM, AVI ou M4V.",
        )

    content_type = (file.content_type or "").lower()
    if content_type and not (
        content_type.startswith("video/")
        or content_type in {"application/octet-stream", "application/x-matroska"}
    ):
        await file.close()
        raise HTTPException(status_code=415, detail="O arquivo enviado não parece ser um vídeo.")
    project_dir = VIDEOS_DIR / user_id / project_id
    project_dir.mkdir(parents=True, exist_ok=True)

    target = project_dir / filename
    stem = target.stem
    suffix = target.suffix
    counter = 1

    while target.exists():
        target = project_dir / f"{stem}_{counter}{suffix}"
        counter += 1

    size = 0
    try:
        with target.open("wb") as out:
            while True:
                chunk = await file.read(8 * 1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Arquivo acima do limite de {MAX_UPLOAD_MB} MB.",
                    )
                out.write(chunk)
    except Exception:
        if target.exists():
            target.unlink(missing_ok=True)
        raise
    finally:
        await file.close()

    return {
        "ok": True,
        "storage_path": _local_storage_uri(target, user_id, project_id),
        "filename": target.name,
        "size_bytes": size,
    }



def _set_youtube_import_job(job_id: str, **updates):
    with _youtube_import_jobs_lock:
        job = _youtube_import_jobs.get(job_id)
        if not job:
            return
        job.update(updates)
        job["updated_at"] = time.time()


def _get_youtube_import_job(job_id: str):
    with _youtube_import_jobs_lock:
        job = _youtube_import_jobs.get(job_id)
        return dict(job) if job else None



# CORTAAI_YOUTUBE_CAPTION_SIDECAR_V1
def _save_youtube_pt_caption_sidecar(info: dict, target: Path):
    """
    Tenta salvar uma legenda PT do YouTube ao lado do video.

    Regra de seguranca:
    - legenda manual primeiro;
    - automatica como fallback;
    - json3 preferido, VTT como fallback;
    - qualquer erro de legenda NAO pode quebrar o download do video.
    """
    try:
        if not isinstance(info, dict):
            return None

        catalogs = [
            ("manual", info.get("subtitles") or {}),
            ("automatica", info.get("automatic_captions") or {}),
        ]

        def language_rank(language):
            value = str(language or "").lower()

            if value == "pt-br":
                return 0
            if value == "pt":
                return 1
            if value == "pt-pt":
                return 2
            if value.startswith("pt-"):
                return 3

            return 99

        for source_kind, catalog in catalogs:
            if not isinstance(catalog, dict):
                continue

            languages = sorted(
                [
                    language
                    for language in catalog.keys()
                    if language_rank(language) < 99
                ],
                key=language_rank,
            )

            for language in languages:
                formats = catalog.get(language) or []

                if not isinstance(formats, list):
                    continue

                for wanted_ext in ("json3", "vtt"):
                    for item in formats:
                        if not isinstance(item, dict):
                            continue

                        extension = str(item.get("ext") or "").lower()

                        if extension != wanted_ext:
                            continue

                        subtitle_url = str(item.get("url") or "").strip()

                        if not subtitle_url:
                            continue

                        response = requests.get(
                            subtitle_url,
                            timeout=30,
                            headers={
                                "User-Agent": "Mozilla/5.0",
                            },
                        )

                        if response.status_code != 200:
                            continue

                        content = response.content

                        if not content:
                            continue

                        # Evita resposta absurda/acidental.
                        if len(content) > 20 * 1024 * 1024:
                            continue

                        if wanted_ext == "json3":
                            check = content.lstrip()
                            if not check.startswith(b"{"):
                                continue
                        else:
                            check = content.lstrip()
                            if not check.startswith(b"WEBVTT"):
                                continue

                        sidecar = target.with_name(
                            target.stem
                            + f".cortaai.pt.{wanted_ext}"
                        )

                        sidecar.write_bytes(content)

                        print(
                            "[youtube] Legenda PT salva: "
                            f"{sidecar.name} "
                            f"({source_kind}, {language}, "
                            f"{len(content)} bytes)",
                            flush=True,
                        )

                        return sidecar

        print(
            "[youtube] Nenhuma legenda PT utilizavel encontrada. "
            "Whisper permanecera como fallback.",
            flush=True,
        )

        return None

    except Exception as exc:
        print(
            f"[youtube] Legenda PT ignorada por erro: {exc}",
            flush=True,
        )
        return None


def _run_youtube_import_job(job_id: str, user_id: str, project_id: str, url: str):
    project_dir = VIDEOS_DIR / user_id / project_id
    project_dir.mkdir(parents=True, exist_ok=True)

    import_id = uuid.uuid4().hex[:10]
    output_template = str(project_dir / f"youtube_{import_id}.%(ext)s")
    info = None

    def progress_hook(data):
        status = data.get("status")

        if status == "downloading":
            downloaded = float(data.get("downloaded_bytes") or 0)
            total = float(data.get("total_bytes") or data.get("total_bytes_estimate") or 0)
            percent = (downloaded / total * 100.0) if total > 0 else 0.0
            speed = re.sub(r"\x1b\[[0-9;]*m", "", (data.get("_speed_str") or "")).strip()
            eta = data.get("eta")

            message = f"Baixando vídeo do YouTube... {percent:.0f}%"
            if speed:
                message += f" • {speed}"

            _set_youtube_import_job(
                job_id,
                status="downloading",
                progress=max(0.0, min(99.0, percent)),
                speed=speed,
                eta=eta,
                message=message,
            )

            print(f"[youtube:{job_id}] Download {percent:.1f}% {speed}", flush=True)

        elif status == "finished":
            _set_youtube_import_job(
                job_id,
                status="processing",
                progress=99.0,
                message="Download concluído. Finalizando vídeo...",
            )
            print(f"[youtube:{job_id}] Download concluído. Finalizando arquivo...", flush=True)

    options = {
        "format": (
            "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/"
            "bv*[height<=1080]+ba/"
            "b[height<=1080]/b"
        ),
        "merge_output_format": "mp4",
        "outtmpl": output_template,
        "noplaylist": True,
        "js_runtimes": {
            "node": {},
        },
        "remote_components": {
            "ejs:github",
        },
        "windowsfilenames": True,
        "socket_timeout": 30,
        "retries": 5,
        "fragment_retries": 5,
        "progress_hooks": [progress_hook],
        "quiet": True,
        "no_warnings": False,
    }

    try:
        _set_youtube_import_job(
            job_id,
            status="starting",
            progress=0.0,
            message="Preparando download do YouTube...",
        )

        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)

        candidates = []
        for candidate in project_dir.glob(f"youtube_{import_id}.*"):
            if not candidate.is_file():
                continue
            lower = candidate.name.lower()
            if lower.endswith(".part") or lower.endswith(".ytdl"):
                continue
            candidates.append(candidate)

        if not candidates:
            raise RuntimeError("O YouTube terminou, mas o arquivo final não foi encontrado.")

        target = max(candidates, key=lambda p: p.stat().st_size)

        _save_youtube_pt_caption_sidecar(info, target)

        result = {
            "ok": True,
            "storage_path": _local_storage_uri(target, user_id, project_id),
            "filename": target.name,
            "size_bytes": target.stat().st_size,
            "youtube_id": (info or {}).get("id"),
            "title": (info or {}).get("title") or "Vídeo do YouTube",
            "duration": (info or {}).get("duration"),
            "thumbnail": (info or {}).get("thumbnail"),
            "channel": (info or {}).get("channel") or (info or {}).get("uploader"),
            "source_url": (info or {}).get("webpage_url") or url,
        }

        _set_youtube_import_job(
            job_id,
            status="done",
            progress=100.0,
            message="Vídeo importado com sucesso.",
            result=result,
        )
        print(f"[youtube:{job_id}] Importação concluída: {target}", flush=True)

    except Exception as exc:
        print(f"[youtube:{job_id}] ERRO: {exc}", flush=True)

        for temporary in project_dir.glob(f"youtube_{import_id}.*"):
            try:
                temporary.unlink(missing_ok=True)
            except Exception:
                pass

        error_text = str(exc)
        error_lower = error_text.lower()

        if (
            "sign in to confirm you" in error_lower
            and "not a bot" in error_lower
        ):
            public_message = (
                "O YouTube bloqueou a importação automática deste vídeo "
                "no servidor com uma verificação anti-bot."
            )
        elif "video unavailable" in error_lower:
            public_message = (
                "Este vídeo está indisponível para importação pelo servidor do CortaAI."
            )
        elif "private video" in error_lower:
            public_message = "Este vídeo é privado e não pode ser importado."
        elif "members-only" in error_lower or "members only" in error_lower:
            public_message = "Este vídeo é exclusivo para membros e não pode ser importado."
        else:
            public_message = (
                "A importação do YouTube falhou no servidor. "
                "Consulte os logs para ver o erro técnico."
            )

        _set_youtube_import_job(
            job_id,
            status="error",
            message=public_message,
            error=error_text,
        )


@app.post("/youtube/import/start")
def youtube_import_start(
    url: str = Form(...),
    project_id: str = Form(...),
    authorization: str | None = Header(default=None),
):
    user_id = get_user_id(authorization)
    project_id = validate_project_id(project_id)
    get_project_for_user(project_id, user_id)
    url = validate_youtube_url(url)

    job_id = uuid.uuid4().hex

    with _youtube_import_jobs_lock:
        _youtube_import_jobs[job_id] = {
            "job_id": job_id,
            "user_id": user_id,
            "project_id": project_id,
            "status": "queued",
            "progress": 0.0,
            "speed": "",
            "eta": None,
            "message": "Download colocado na fila...",
            "created_at": time.time(),
            "updated_at": time.time(),
            "result": None,
            "error": None,
        }

    thread = threading.Thread(
        target=_run_youtube_import_job,
        args=(job_id, user_id, project_id, url),
        daemon=True,
    )
    thread.start()

    return {
        "ok": True,
        "job_id": job_id,
        "status": "queued",
        "progress": 0,
        "message": "Importação iniciada.",
    }


@app.get("/youtube/import/status/{job_id}")
def youtube_import_status(
    job_id: str,
    authorization: str | None = Header(default=None),
):
    user_id = get_user_id(authorization)
    job = _get_youtube_import_job(job_id)

    if not job or job.get("user_id") != user_id:
        raise HTTPException(status_code=404, detail="Importação não encontrada.")

    return {
        "ok": True,
        "job_id": job_id,
        "status": job.get("status"),
        "progress": job.get("progress", 0),
        "speed": job.get("speed") or "",
        "eta": job.get("eta"),
        "message": job.get("message") or "",
        "result": job.get("result"),
        "error": job.get("error"),
    }


@app.post("/youtube/info")
def youtube_info(
    url: str = Form(...),
    authorization: str | None = Header(default=None),
):
    get_user_id(authorization)
    url = validate_youtube_url(url)

    options = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "js_runtimes": {
            "node": {},
        },
        "remote_components": {
            "ejs:github",
        },
        "skip_download": True,
        "socket_timeout": 30,
        "retries": 3,
    }

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        print(f"[youtube] Falha ao obter informações via yt-dlp: {exc}", flush=True)

        # O carregamento da tela não precisa depender da extração do arquivo.
        # Quando o YouTube bloqueia o extractor no datacenter, tenta apenas os
        # metadados públicos via oEmbed para manter título/thumb/preview úteis.
        info = youtube_oembed_info(url)

        if not info:
            message = str(exc)
            if "Sign in to confirm you’re not a bot" in message or "Sign in to confirm you're not a bot" in message:
                detail = (
                    "O YouTube bloqueou a leitura automática deste vídeo no servidor. "
                    "Tente outro vídeo ou novamente mais tarde."
                )
            elif "Video unavailable" in message:
                detail = "Este vídeo está indisponível para o servidor do CortaAI."
            else:
                detail = "Não foi possível carregar esse vídeo do YouTube."

            raise HTTPException(status_code=400, detail=detail)

    if not info:
        raise HTTPException(status_code=400, detail="Vídeo não encontrado.")

    return {
        "ok": True,
        "youtube_id": info.get("id"),
        "title": info.get("title") or "Vídeo do YouTube",
        "duration": info.get("duration"),
        "thumbnail": info.get("thumbnail"),
        "channel": info.get("channel") or info.get("uploader"),
        "webpage_url": info.get("webpage_url") or url,
    }


@app.post("/youtube/import")
def youtube_import(
    url: str = Form(...),
    project_id: str = Form(...),
    authorization: str | None = Header(default=None),
):
    user_id = get_user_id(authorization)
    project_id = validate_project_id(project_id)
    get_project_for_user(project_id, user_id)
    url = validate_youtube_url(url)

    project_dir = VIDEOS_DIR / user_id / project_id
    project_dir.mkdir(parents=True, exist_ok=True)

    import_id = uuid.uuid4().hex[:10]
    output_template = str(project_dir / f"youtube_{import_id}.%(ext)s")

    def progress_hook(data):
        status = data.get("status")
        if status == "downloading":
            percent = data.get("_percent_str", "").replace("\x1b", "").strip()
            speed = data.get("_speed_str", "").strip()
            print(f"[youtube] Download {percent} {speed}", flush=True)
        elif status == "finished":
            print("[youtube] Download concluído. Finalizando arquivo...", flush=True)

    options = {
        "format": (
            "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/"
            "bv*[height<=1080]+ba/"
            "b[height<=1080]/b"
        ),
        "merge_output_format": "mp4",
        "outtmpl": output_template,
        "noplaylist": True,
        "js_runtimes": {
            "node": {},
        },
        "remote_components": {
            "ejs:github",
        },
        "windowsfilenames": True,
        "socket_timeout": 30,
        "retries": 5,
        "fragment_retries": 5,
        "progress_hooks": [progress_hook],
        "quiet": True,
        "no_warnings": False,
    }

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as exc:
        print(f"[youtube] ERRO: {exc}", flush=True)
        for temporary in project_dir.glob(f"youtube_{import_id}.*"):
            try:
                temporary.unlink(missing_ok=True)
            except Exception:
                pass
        raise HTTPException(
            status_code=400,
            detail="Não foi possível importar este vídeo do YouTube. Tente outro vídeo ou envie o arquivo.",
        )

    candidates = []
    for candidate in project_dir.glob(f"youtube_{import_id}.*"):
        if not candidate.is_file():
            continue
        lower = candidate.name.lower()
        if lower.endswith(".part") or lower.endswith(".ytdl"):
            continue
        candidates.append(candidate)

    if not candidates:
        raise HTTPException(status_code=500, detail="O YouTube terminou, mas o arquivo final não foi encontrado.")

    target = max(candidates, key=lambda p: p.stat().st_size)

    return {
        "ok": True,
        "storage_path": _local_storage_uri(target, user_id, project_id),
        "filename": target.name,
        "size_bytes": target.stat().st_size,
        "youtube_id": info.get("id"),
        "title": info.get("title") or "Vídeo do YouTube",
        "duration": info.get("duration"),
        "thumbnail": info.get("thumbnail"),
        "channel": info.get("channel") or info.get("uploader"),
        "source_url": info.get("webpage_url") or url,
    }


@app.get("/projects/{project_id}/clip-metadata")
def project_clip_metadata(
    project_id: str,
    authorization: str | None = Header(default=None),
):
    user_id = get_user_id(authorization)

    result = (
        sb.table("clips")
        .select("*")
        .eq("project_id", project_id)
        .eq("user_id", user_id)
        .order("score", desc=True)
        .execute()
    )

    return {
        "items": [metadata_for_clip(clip) for clip in (result.data or [])]
    }



@app.post("/clips/{clip_id}/preview-token")
def create_clip_preview_token(
    clip_id: str,
    authorization: str | None = Header(default=None),
):
    user_id = get_user_id(authorization)
    clip = get_clip_for_user(clip_id, user_id)

    # So cria token se o MP4 local realmente existir.
    local_clip_preview_source(clip)

    cleanup_preview_tokens()

    token = secrets.token_urlsafe(32)

    with _preview_tokens_lock:
        _preview_tokens[token] = {
            "clip_id": str(clip_id),
            "user_id": str(user_id),
            "expires": time.time() + 60 * 45,
        }

    return {
        "ok": True,
        "url": f"/clips/{clip_id}/preview?token={token}",
        "expires_in": 2700,
    }


@app.get("/clips/{clip_id}/preview")
def clip_preview(
    clip_id: str,
    token: str = Query(...),
):
    cleanup_preview_tokens()

    with _preview_tokens_lock:
        row = dict(_preview_tokens.get(token) or {})

    if not row or row.get("clip_id") != str(clip_id):
        raise HTTPException(
            status_code=401,
            detail="Preview expirado. Atualize a pagina."
        )

    clip = get_clip_for_user(clip_id, str(row.get("user_id")))
    source = local_clip_preview_source(clip)

    return FileResponse(
        path=str(source),
        media_type="video/mp4",
        headers={
            "Cache-Control": "private, max-age=600",
            "Accept-Ranges": "bytes",
        },
    )

@app.get("/editor/state/{clip_id}")
def editor_state(
    clip_id: str,
    authorization: str | None = Header(default=None),
):
    user_id = get_user_id(authorization)
    get_clip_for_user(clip_id, user_id)
    return {"state": load_editor_state(user_id, clip_id)}


@app.put("/editor/state/{clip_id}")
def editor_state_save(
    clip_id: str,
    payload: EditorStatePayload,
    authorization: str | None = Header(default=None),
):
    user_id = get_user_id(authorization)
    get_clip_for_user(clip_id, user_id)
    save_editor_state_file(user_id, clip_id, model_dict(payload))
    return {"ok": True}



def user_plan_info(user_id: str):
    try:
        result = (
            sb.table("profiles")
            .select("role,plan")
            .eq("id", user_id)
            .single()
            .execute()
        )
        row = result.data or {}
    except Exception:
        row = {}

    role = str(row.get("role") or "user").strip().lower()
    plan = str(row.get("plan") or "free").strip().lower()
    is_free = plan == "free" and role not in {"owner", "admin"}
    return {"role": role, "plan": plan, "is_free": is_free}


def free_cortaai_watermark_filter(work: Path, width: int, height: int) -> str:
    text_file = work / "cortaai_free_watermark.txt"
    text_file.write_text("CortaAI • Feito com CortaAI", encoding="utf-8")

    font_file = Path(r"C:\Windows\Fonts\arialbd.ttf")
    if not font_file.exists():
        font_file = Path(r"C:\Windows\Fonts\arial.ttf")
    font_part = f"fontfile='{ffmpeg_path(font_file)}':" if font_file.exists() else ""

    fontsize = max(22, int(height * 0.019))
    alpha = (
        "if(lt(mod(t,12),0.35),mod(t,12)/0.35,"
        "if(lt(mod(t,12),3.0),1,"
        "if(lt(mod(t,12),3.35),(3.35-mod(t,12))/0.35,0)))"
    )
    return (
        "drawtext=" + font_part
        + f"textfile='{ffmpeg_path(text_file)}':"
        + "fontcolor=white:"
        + f"fontsize={fontsize}:"
        + "borderw=2:bordercolor=black@0.60:"
        + f"alpha='{alpha}':"
        + "x=w*0.04:y=h*0.915"
    )


@app.post("/editor/render/{clip_id}")
def editor_render(
    clip_id: str,
    payload: EditorStatePayload,
    authorization: str | None = Header(default=None),
):
    user_id = get_user_id(authorization)
    clip = get_clip_for_user(clip_id, user_id)
    plan_info = user_plan_info(user_id)

    state = model_dict(payload)
    clip_duration = max(0.5, float(clip.get("duration_seconds") or 30))
    relative_start = max(0.0, min(float(state.get("start") or 0), clip_duration - 0.1))
    relative_end = max(relative_start + 0.1, min(float(state.get("end") or clip_duration), clip_duration))

    video_result = (
        sb.table("videos")
        .select("*")
        .eq("id", clip["video_id"])
        .eq("user_id", user_id)
        .single()
        .execute()
    )
    video = video_result.data
    if not video:
        raise HTTPException(status_code=404, detail="Vídeo original não encontrado.")

    work = Path(tempfile.mkdtemp(prefix="cortaai_editor_"))
    try:
        # CORTAAI: no Editor, reutiliza o corte local ja processado.
        # Evita refazer Smart Reframe / blur / crop quando o formato nao mudou.
        render_from_ready_clip = False
        try:
            ready_clip = local_clip_preview_source(clip)
            clip_format = str(clip.get("format") or "9:16").strip()
            requested_format = str(state.get("format") or clip_format).strip()

            preview_only = clip_preview_is_lightweight(clip)

            if (
                ready_clip.exists()
                and ready_clip.stat().st_size > 0
                and requested_format == clip_format
                and not preview_only
            ):
                source = ready_clip
                render_from_ready_clip = True
                print(
                    f"[editor/render] FAST PATH legado: usando corte final pronto: {source}",
                    flush=True,
                )
            else:
                if preview_only:
                    print(
                        "[editor/render] LAZY FINAL: previa leve detectada; "
                        "renderizando uma unica vez a partir do original.",
                        flush=True,
                    )
                source = original_video_file(video, work)
        except Exception as exc:
            print(
                f"[editor/render] FAST PATH indisponivel; usando fluxo original: {exc}",
                flush=True,
            )
            source = original_video_file(video, work)
        absolute_start = max(0.0, float(clip.get("start_seconds") or 0) + relative_start)
        absolute_end = max(absolute_start + 0.1, float(clip.get("start_seconds") or 0) + relative_end)

        fmt = str(state.get("format") or clip.get("format") or "9:16")
        width, height = format_dimensions(fmt)
        zoom = max(1.0, min(2.0, float(state.get("zoom") or 1.0)))

        post_filters: list[str] = ["setsar=1"]

        if bool(state.get("captions", True)):
            caption_text = str(state.get("captionText") or "").strip()

            if caption_text:
                subtitle_file = work / "caption.srt"
                duration = absolute_end - absolute_start
                subtitle_file.write_text(
                    "1\n00:00:00,000 --> "
                    + f"{int(duration//3600):02d}:{int((duration%3600)//60):02d}:{int(duration%60):02d},{int((duration%1)*1000):03d}"
                    + "\n"
                    + caption_text
                    + "\n",
                    encoding="utf-8",
                )
            else:
                subtitle_path = str(clip.get("subtitle_path") or "")
                suffix = Path(subtitle_path).suffix.lower()
                if suffix not in {".srt", ".ass", ".ssa", ".vtt"}:
                    suffix = ".srt"
                subtitle_file = work / ("caption" + suffix)

                if subtitle_path:
                    try:
                        download_storage("clips", subtitle_path, subtitle_file)
                    except Exception:
                        subtitle_file.write_text("", encoding="utf-8")
                else:
                    subtitle_file.write_text("", encoding="utf-8")

            subtitle = editor_subtitle_filter(subtitle_file, state)
            if subtitle:
                post_filters.append(subtitle)

        post_filters.extend(editor_template_filters(work, state, width, height))

        # Marca CortaAI obrigatoria no Free. Regra no backend.
        if plan_info["is_free"]:
            post_filters.append(free_cortaai_watermark_filter(work, width, height))

        overlay = str(state.get("text") or "").strip()
        if overlay:
            overlay_file = work / "overlay.txt"
            overlay_file.write_text(overlay, encoding="utf-8")
            font_file = Path(r"C:\Windows\Fonts\arial.ttf")
            font_part = f"fontfile='{ffmpeg_path(font_file)}':" if font_file.exists() else ""
            post_filters.append(
                "drawtext="
                + font_part
                + f"textfile='{ffmpeg_path(overlay_file)}':"
                + "fontcolor=white:fontsize=52:borderw=3:bordercolor=black:"
                + "x=(w-text_w)/2:y=h*0.08"
            )

        if zoom > 1.001:
            post_filters.insert(
                0,
                f"scale=ceil(iw*{zoom:.4f}/2)*2:ceil(ih*{zoom:.4f}/2)*2,"
                f"crop={width}:{height}"
            )

        output = work / "edited.mp4"
        volume = max(0.0, min(1.0, float(state.get("volume") or 1.0)))
        studio_avatar = editor_template_avatar_asset(work, state, width, height)

        ffmpeg_start = relative_start if render_from_ready_clip else absolute_start
        ffmpeg_end = relative_end if render_from_ready_clip else absolute_end

        cmd = [
            "ffmpeg", "-y",
            "-ss", f"{ffmpeg_start:.3f}",
            "-to", f"{ffmpeg_end:.3f}",
            "-i", str(source),
        ]
        avatar_input_index = None
        if studio_avatar:
            avatar_input_index = 1
            cmd += ["-loop", "1", "-i", str(studio_avatar["path"])]

        if render_from_ready_clip:
            # O corte ja saiu do Engine enquadrado/processado.
            # Aqui aplicamos somente alteracoes do Editor.
            if avatar_input_index is None:
                if post_filters:
                    cmd += ["-vf", ",".join(post_filters)]
            else:
                complex_chain = "[0:v]null[cortaai_base]"
                video_map = "[cortaai_base]"

                if post_filters:
                    complex_chain, video_map = chain_complex_filters(
                        complex_chain,
                        video_map,
                        post_filters,
                    )

                complex_chain, video_map = append_avatar_to_complex(
                    complex_chain,
                    video_map,
                    avatar_input_index,
                    studio_avatar,
                )

                cmd += [
                    "-filter_complex", complex_chain,
                    "-map", video_map,
                    "-map", "0:a?",
                ]

        elif fmt == "9:16":
            decision = analyze_vertical_reframe(source, absolute_start, absolute_end)
            print(
                f"[editor/reframe] modo={decision.mode} motivo={decision.reason} "
                f"confianca={decision.confidence:.0%}",
                flush=True,
            )

            if decision.mode == "crop" and decision.center_x is not None:
                vf = vertical_crop_filter(decision)
                if avatar_input_index is None:
                    if post_filters:
                        vf += "," + ",".join(post_filters)
                    cmd += ["-vf", vf]
                else:
                    complex_chain = f"[0:v]{vf}[cortaai_base]"
                    video_map = "[cortaai_base]"
                    if post_filters:
                        complex_chain, video_map = chain_complex_filters(
                            complex_chain,
                            video_map,
                            post_filters,
                        )
                    complex_chain, video_map = append_avatar_to_complex(
                        complex_chain,
                        video_map,
                        avatar_input_index,
                        studio_avatar,
                    )
                    cmd += [
                        "-filter_complex", complex_chain,
                        "-map", video_map,
                        "-map", "0:a?",
                    ]
            else:
                complex_chain, video_map = vertical_blur_filter(None)
                if post_filters:
                    complex_chain, video_map = chain_complex_filters(
                        complex_chain,
                        video_map,
                        post_filters,
                    )
                if avatar_input_index is not None:
                    complex_chain, video_map = append_avatar_to_complex(
                        complex_chain,
                        video_map,
                        avatar_input_index,
                        studio_avatar,
                    )
                cmd += [
                    "-filter_complex", complex_chain,
                    "-map", video_map,
                    "-map", "0:a?",
                ]
        else:
            scaled_w = int(width * zoom)
            scaled_h = int(height * zoom)
            filters = [
                f"scale={scaled_w}:{scaled_h}:force_original_aspect_ratio=increase",
                f"crop={width}:{height}",
            ]
            filters.extend(post_filters)

            if avatar_input_index is None:
                cmd += ["-vf", ",".join(filters)]
            else:
                complex_chain = "[0:v]" + ",".join(filters) + "[cortaai_base]"
                video_map = "[cortaai_base]"
                complex_chain, video_map = append_avatar_to_complex(
                    complex_chain,
                    video_map,
                    avatar_input_index,
                    studio_avatar,
                )
                cmd += [
                    "-filter_complex", complex_chain,
                    "-map", video_map,
                    "-map", "0:a?",
                ]

        # CORTAAI_FAST_EXPORT_V2
        # O template continua sendo apenas composicao visual.
        # Tentamos codificar pela NVIDIA; se falhar, voltamos para CPU.
        # Saida H.264 preservando o FPS/cadencia do video de entrada.

        common_export = [
            "-pix_fmt", "yuv420p",
            "-tag:v", "avc1",
            "-profile:v", "main",
            "-bf", "0",
            "-g", "60",
            "-c:a", "aac",
            "-b:a", "128k",
            "-ar", "48000",
            "-movflags", "+faststart",
            str(output),
        ]

        nvenc_cmd = cmd + [
            "-af", f"volume={volume:.3f}",
            "-c:v", "h264_nvenc",
            "-preset", "p4",
            "-rc", "vbr",
            "-cq", "23",
            "-b:v", "5M",
            "-maxrate", "8M",
            "-bufsize", "16M",
        ] + common_export

        try:
            print(
                "[editor/render] FAST EXPORT V2 -> NVIDIA NVENC",
                flush=True,
            )
            run_ffmpeg(nvenc_cmd)

        except Exception as nvenc_error:
            print(
                f"[editor/render] NVENC falhou: {nvenc_error}. "
                "Fallback libx264.",
                flush=True,
            )

            cpu_cmd = cmd + [
                "-af", f"volume={volume:.3f}",
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "23",
                "-maxrate", "4800k",
                "-bufsize", "9600k",
                "-keyint_min", "60",
                "-sc_threshold", "0",
            ] + common_export

            run_ffmpeg(cpu_cmd)

        remote = (
            f"{user_id}/{clip['project_id']}/{clip['job_id']}/edited/"
            f"{clip_id}_{uuid.uuid4().hex[:10]}.mp4"
        )
        upload_storage("clips", remote, output, "video/mp4")

        state["last_export_storage_path"] = remote
        save_editor_state_file(user_id, clip_id, state)

        return {
            "ok": True,
            "storage_path": remote,
            "filename": Path(remote).name,
            "free_watermark_applied": bool(plan_info["is_free"]),
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    finally:
        shutil.rmtree(work, ignore_errors=True)



# ===== CORTAAI: exclusao completa de projeto =====
def _cortaai_remove_storage_paths(
    bucket: str,
    paths: list[str],
    user_id: str,
    project_id: str,
):
    clean = []
    seen = set()

    for raw in paths:
        path = str(raw or "").strip()
        if not path or path.startswith("local://") or path in seen:
            continue

        path = _owned_storage_path(
            path,
            user_id,
            project_id,
        )

        seen.add(path)
        clean.append(path)

    removed = 0
    warnings = []

    for offset in range(0, len(clean), 100):
        batch = clean[offset:offset + 100]
        try:
            sb.storage.from_(bucket).remove(batch)
            removed += len(batch)
        except Exception as exc:
            # Tenta individualmente para que um arquivo ausente nao impeça
            # a limpeza dos demais.
            for path in batch:
                try:
                    sb.storage.from_(bucket).remove([path])
                    removed += 1
                except Exception as item_exc:
                    warnings.append(f"{bucket}/{path}: {item_exc}")

    return removed, warnings


def _cortaai_unlink_local(
    path: Path,
    user_id: str,
    project_id: str,
):
    try:
        path = _owned_local_video_path(
            path,
            user_id,
            project_id,
        )

        if path.exists() and path.is_file():
            path.unlink()
            return 1
    except Exception:
        pass
    return 0


@app.delete("/projects/{project_id}")
def delete_project_complete(
    project_id: str,
    authorization: str | None = Header(default=None),
):
    project_id = validate_project_id(project_id)
    user_id = get_user_id(authorization)

    projects = (
        sb.table("projects")
        .select("*")
        .eq("id", project_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
        .data
        or []
    )

    if not projects:
        raise HTTPException(status_code=404, detail="Projeto não encontrado.")

    project = projects[0]
    busy_statuses = {
        "uploading",
        "queued",
        "preparing",
        "transcribing",
        "analyzing",
        "rendering",
        "processing",
    }

    jobs = (
        sb.table("jobs")
        .select("*")
        .eq("project_id", project_id)
        .eq("user_id", user_id)
        .execute()
        .data
        or []
    )

    if str(project.get("status") or "").lower() in busy_statuses or any(
        str(job.get("status") or "").lower() in busy_statuses for job in jobs
    ):
        raise HTTPException(
            status_code=409,
            detail="Este projeto ainda está sendo processado. Aguarde terminar antes de excluir.",
        )

    schedules = load_schedules()
    project_schedules = [
        row for row in schedules
        if row.get("user_id") == user_id and row.get("project_id") == project_id
    ]

    if any(str(row.get("status") or "").lower() == "publishing" for row in project_schedules):
        raise HTTPException(
            status_code=409,
            detail="Existe uma publicação em andamento neste projeto. Aguarde terminar antes de excluir.",
        )

    videos = (
        sb.table("videos")
        .select("*")
        .eq("project_id", project_id)
        .eq("user_id", user_id)
        .execute()
        .data
        or []
    )

    clips = (
        sb.table("clips")
        .select("*")
        .eq("project_id", project_id)
        .eq("user_id", user_id)
        .execute()
        .data
        or []
    )

    original_storage = []
    clip_storage = []
    local_files_deleted = 0
    editor_states_deleted = 0

    for video in videos:
        storage_path = str(video.get("storage_path") or "")
        if storage_path.startswith("local://"):
            local_files_deleted += _cortaai_unlink_local(
                Path(storage_path[8:]),
                user_id,
                project_id,
            )
        elif storage_path:
            original_storage.append(storage_path)

    for clip in clips:
        for field in ("storage_path", "subtitle_path", "thumbnail_path"):
            value = str(clip.get(field) or "")
            if value:
                clip_storage.append(value)

        state_path = editor_state_path(user_id, str(clip.get("id")))
        state = load_editor_state(user_id, str(clip.get("id"))) or {}
        export_path = str(state.get("last_export_storage_path") or "")
        if export_path:
            clip_storage.append(export_path)

        try:
            if state_path.exists():
                state_path.unlink()
                editor_states_deleted += 1
        except Exception:
            pass

    storage_files_deleted = 0
    storage_warnings = []

    removed, warnings = _cortaai_remove_storage_paths(
        "original-videos",
        original_storage,
        user_id,
        project_id,
    )
    storage_files_deleted += removed
    storage_warnings.extend(warnings)

    removed, warnings = _cortaai_remove_storage_paths(
        "clips",
        clip_storage,
        user_id,
        project_id,
    )
    storage_files_deleted += removed
    storage_warnings.extend(warnings)

    # Remove todos os cortes/cache locais deste projeto.
    local_project_cuts = CUTS_DIR / str(user_id) / str(project_id)
    try:
        if local_project_cuts.exists():
            shutil.rmtree(local_project_cuts, ignore_errors=True)
    except Exception:
        pass

    # Remove agendamentos somente deste projeto.
    new_schedules = [
        row for row in schedules
        if not (row.get("user_id") == user_id and row.get("project_id") == project_id)
    ]
    schedules_deleted = len(schedules) - len(new_schedules)
    if schedules_deleted:
        save_schedules(new_schedules)

    # Apaga registros filhos antes do projeto para funcionar mesmo sem CASCADE.
    if clips:
        sb.table("clips").delete().eq("project_id", project_id).eq("user_id", user_id).execute()

    if jobs:
        sb.table("jobs").delete().eq("project_id", project_id).eq("user_id", user_id).execute()

    if videos:
        sb.table("videos").delete().eq("project_id", project_id).eq("user_id", user_id).execute()

    sb.table("projects").delete().eq("id", project_id).eq("user_id", user_id).execute()

    return {
        "ok": True,
        "project_id": project_id,
        "deleted": {
            "projects": 1,
            "videos": len(videos),
            "jobs": len(jobs),
            "clips": len(clips),
            "schedules": schedules_deleted,
            "editor_states": editor_states_deleted,
            "local_files": local_files_deleted,
            "storage_files": storage_files_deleted,
        },
        "storage_warnings": storage_warnings[:30],
    }
# ===== /CORTAAI: exclusao completa de projeto =====

@app.get("/schedules")
def schedules_list(
    authorization: str | None = Header(default=None),
):
    user_id = get_user_id(authorization)
    items = [row for row in load_schedules() if row.get("user_id") == user_id]
    items.sort(key=lambda row: row.get("scheduled_at") or "", reverse=True)
    return {"items": items}


@app.post("/schedules")
def schedules_create(
    payload: ScheduleCreatePayload,
    authorization: str | None = Header(default=None),
):
    user_id = get_user_id(authorization)
    clip = get_clip_for_user(payload.clip_id, user_id)

    if str(clip.get("project_id")) != str(payload.project_id):
        raise HTTPException(status_code=400, detail="O corte não pertence a este projeto.")

    platform = payload.platform.strip().lower()
    if platform not in ("tiktok", "instagram", "youtube"):
        raise HTTPException(status_code=400, detail="Plataforma inválida.")

    try:
        scheduled = parse_iso(payload.scheduled_at)
    except Exception:
        raise HTTPException(status_code=400, detail="Data de agendamento inválida.")

    item = {
        "id": uuid.uuid4().hex,
        "user_id": user_id,
        "project_id": payload.project_id,
        "clip_id": payload.clip_id,
        "platform": platform,
        "scheduled_at": scheduled.isoformat(),
        "caption": payload.caption[:5000],
        "status": "scheduled",
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "published_at": None,
        "external_id": None,
        "error": None,
    }

    items = load_schedules()
    items.append(item)
    save_schedules(items)
    return {"item": item}


@app.delete("/schedules/{schedule_id}")
def schedules_delete(
    schedule_id: str,
    authorization: str | None = Header(default=None),
):
    user_id = get_user_id(authorization)
    items = load_schedules()
    before = len(items)
    items = [
        row for row in items
        if not (row.get("id") == schedule_id and row.get("user_id") == user_id)
    ]
    if len(items) == before:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado.")
    save_schedules(items)
    return {"ok": True}


@app.post("/schedules/{schedule_id}/run")
def schedules_run(
    schedule_id: str,
    authorization: str | None = Header(default=None),
):
    user_id = get_user_id(authorization)
    item = next(
        (row for row in load_schedules() if row.get("id") == schedule_id and row.get("user_id") == user_id),
        None,
    )
    if not item:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado.")

    result = process_schedule_by_id(schedule_id)
    return {"item": result}


# -----------------------------------------------------------------------------
# Preview + timeline visual do video original
# -----------------------------------------------------------------------------

def get_video_for_user(video_id: str, user_id: str):
    result = (
        sb.table("videos")
        .select("*")
        .eq("id", video_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    rows = result.data or []
    if not rows:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado.")
    return rows[0]


def probe_video_duration(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        return max(0.0, float((result.stdout or "0").strip()))
    except Exception:
        return 0.0


def preview_source_for_video(video: dict) -> Path:
    storage_path = str(video.get("storage_path") or "")
    if storage_path.startswith("local://"):
        source = _owned_local_video_path(
            storage_path[8:],
            video.get("user_id"),
            video.get("project_id"),
        )
        if not source.exists():
            raise HTTPException(status_code=404, detail="Arquivo de vídeo não encontrado no servidor.")
        return source

    original_name = safe_name(video.get("original_filename") or "video.mp4")
    ext = Path(original_name).suffix or ".mp4"
    user_dir = PREVIEW_CACHE_DIR / safe_name(str(video.get("user_id") or "user"))
    user_dir.mkdir(parents=True, exist_ok=True)
    target = user_dir / f"{safe_name(str(video.get('id') or 'video'))}{ext}"

    if not target.exists() or target.stat().st_size <= 0:
        try:
            storage_path = _owned_storage_path(
                storage_path,
                video.get("user_id"),
                video.get("project_id"),
            )
            download_storage("original-videos", storage_path, target)
        except Exception as exc:
            target.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail=f"Não foi possível preparar o preview: {exc}")

    return target


def cleanup_preview_tokens():
    cutoff = time.time()
    with _preview_tokens_lock:
        expired = [token for token, row in _preview_tokens.items() if row.get("expires", 0) <= cutoff]
        for token in expired:
            _preview_tokens.pop(token, None)


@app.post("/videos/{video_id}/preview-token")
def create_video_preview_token(
    video_id: str,
    authorization: str | None = Header(default=None),
):
    user_id = get_user_id(authorization)
    get_video_for_user(video_id, user_id)
    cleanup_preview_tokens()

    token = secrets.token_urlsafe(32)
    with _preview_tokens_lock:
        _preview_tokens[token] = {
            "video_id": str(video_id),
            "user_id": str(user_id),
            "expires": time.time() + 60 * 45,
        }

    return {
        "ok": True,
        "url": f"/videos/{video_id}/preview?token={token}",
        "expires_in": 2700,
    }


@app.get("/videos/{video_id}/preview")
def video_preview(
    video_id: str,
    token: str = Query(...),
):
    cleanup_preview_tokens()
    with _preview_tokens_lock:
        row = dict(_preview_tokens.get(token) or {})

    if not row or row.get("video_id") != str(video_id):
        raise HTTPException(status_code=401, detail="Preview expirado. Atualize a página.")

    video = get_video_for_user(video_id, str(row.get("user_id")))
    source = preview_source_for_video(video)
    media_type = mimetypes.guess_type(source.name)[0] or "video/mp4"

    return FileResponse(
        path=str(source),
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=600"},
    )


@app.get("/videos/{video_id}/storyboard")
def video_storyboard(
    video_id: str,
    start: float = Query(default=0, ge=0),
    end: float | None = Query(default=None, ge=0),
    count: int = Query(default=24, ge=8, le=40),
    authorization: str | None = Header(default=None),
):
    user_id = get_user_id(authorization)
    video = get_video_for_user(video_id, user_id)
    source = preview_source_for_video(video)

    duration = float(video.get("duration") or 0) or probe_video_duration(source)
    if duration <= 0:
        raise HTTPException(status_code=400, detail="Não foi possível identificar a duração do vídeo.")

    if not video.get("duration"):
        try:
            sb.table("videos").update({"duration": duration}).eq("id", video_id).execute()
        except Exception:
            pass

    window_start = max(0.0, min(float(start or 0), max(0.0, duration - 0.25)))
    requested_end = float(end) if end is not None else duration
    window_end = max(window_start + 0.25, min(duration, requested_end))
    span = max(0.25, window_end - window_start)

    work = Path(tempfile.mkdtemp(prefix="cortaai_storyboard_"))
    try:
        frame_pattern = work / "frame_%03d.jpg"
        fps = max(0.0001, float(count) / span)
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{window_start:.3f}",
            "-i", str(source),
            "-t", f"{span:.3f}",
            "-vf", f"fps={fps:.8f},scale=240:-2",
            "-frames:v", str(count),
            "-q:v", "7",
            str(frame_pattern),
        ]

        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

        if result.returncode != 0:
            print("[storyboard]", result.stdout[-4000:], flush=True)
            raise HTTPException(status_code=500, detail="Não foi possível gerar os frames da timeline.")

        paths = sorted(work.glob("frame_*.jpg"))[:count]
        frames = []
        total_frames = max(1, len(paths))

        for index, frame_path in enumerate(paths):
            fraction = (index + 0.5) / total_frames
            timestamp = min(window_end, window_start + fraction * span)
            encoded = base64.b64encode(frame_path.read_bytes()).decode("ascii")
            frames.append({
                "time": round(timestamp, 3),
                "image": "data:image/jpeg;base64," + encoded,
            })

        return {
            "ok": True,
            "video_id": str(video_id),
            "duration": round(duration, 3),
            "window_start": round(window_start, 3),
            "window_end": round(window_end, 3),
            "frames": frames,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)



# ============================================================
# CORTAAI_MAINTENANCE_V1
# ============================================================

def require_cortaai_admin(
    authorization: str | None
):
    user_id = get_user_id(authorization)

    rows = (
        sb.table("profiles")
        .select("id,role")
        .eq("id", user_id)
        .limit(1)
        .execute()
        .data
        or []
    )

    if not rows:
        raise HTTPException(
            status_code=403,
            detail="Perfil administrativo não encontrado.",
        )

    role = str(rows[0].get("role") or "").lower()

    if role not in {"owner", "admin"}:
        raise HTTPException(
            status_code=403,
            detail="Acesso restrito à administração.",
        )

    return user_id


@app.get("/admin/maintenance/overview")
def admin_maintenance_overview(
    authorization: str | None = Header(default=None),
):
    require_cortaai_admin(authorization)

    import shutil as _shutil
    from datetime import datetime as _datetime, timezone as _timezone

    try:
        worker = worker_status(authorization)
    except Exception:
        worker = {
            "online": False,
            "state": "offline",
            "busy": False,
            "last_seen_seconds": None,
        }

    try:
        jobs = (
            sb.table("jobs")
            .select("*")
            .limit(500)
            .execute()
            .data
            or []
        )
    except Exception:
        jobs = []

    def job_status(row):
        return str(row.get("status") or "").strip().lower()

    queued_states = {
        "queued",
        "waiting",
        "pending",
    }

    active_states = {
        "preparing",
        "processing",
        "transcribing",
        "analyzing",
        "rendering",
        "running",
    }

    completed_states = {
        "completed",
        "done",
        "success",
    }

    failed_states = {
        "failed",
        "error",
    }

    queued = sum(
        1 for row in jobs
        if job_status(row) in queued_states
    )

    active = sum(
        1 for row in jobs
        if job_status(row) in active_states
    )

    completed = sum(
        1 for row in jobs
        if job_status(row) in completed_states
    )

    failed = sum(
        1 for row in jobs
        if job_status(row) in failed_states
    )

    failed_rows = [
        row for row in jobs
        if job_status(row) in failed_states
    ]

    failed_rows.sort(
        key=lambda row: str(
            row.get("updated_at")
            or row.get("created_at")
            or ""
        ),
        reverse=True,
    )

    recent_errors = []

    now_utc = _datetime.now(_timezone.utc)

    recent_failed_rows = []
    for row in failed_rows:
        raw_date = row.get("updated_at") or row.get("created_at")
        try:
            dt = _datetime.fromisoformat(str(raw_date).replace("Z", "+00:00"))
            age_hours = (now_utc - dt).total_seconds() / 3600
            if age_hours <= 48:
                recent_failed_rows.append(row)
        except Exception:
            continue

    for row in recent_failed_rows[:10]:
        recent_errors.append({
            "id": str(row.get("id") or ""),
            "project_id": row.get("project_id"),
            "status": row.get("status"),
            "progress": row.get("progress"),
            "current_step": row.get("current_step"),
            "error_message": row.get("error_message"),
            "updated_at": (
                row.get("updated_at")
                or row.get("created_at")
            ),
        })

    try:
        disk = _shutil.disk_usage(
            VIDEOS_DIR.anchor or str(VIDEOS_DIR)
        )

        total_gb = disk.total / (1024 ** 3)
        used_gb = disk.used / (1024 ** 3)
        free_gb = disk.free / (1024 ** 3)

        used_percent = (
            (disk.used / disk.total) * 100
            if disk.total
            else 0
        )

    except Exception:
        total_gb = 0
        used_gb = 0
        free_gb = 0
        used_percent = 0

    return {
        "ok": True,
        "generated_at": _datetime.now(
            _timezone.utc
        ).isoformat(),

        "api": {
            "online": True,
            "service": "cortaai-local-api",
        },

        "worker": worker,

        "jobs": {
            "total": len(jobs),
            "queued": queued,
            "active": active,
            "completed": completed,
            "failed": failed,
        },

        "disk": {
            "total_gb": round(total_gb, 2),
            "used_gb": round(used_gb, 2),
            "free_gb": round(free_gb, 2),
            "used_percent": round(used_percent, 2),
        },

        "recent_errors": recent_errors,
    }


# ============================================================
# /CORTAAI_MAINTENANCE_V1
# ============================================================