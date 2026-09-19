import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import modal
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent
WORKER = ROOT / "worker"

_frontend = dotenv_values(ROOT / ".env")
_build_args = {
    "VITE_SUPABASE_URL": str(_frontend.get("VITE_SUPABASE_URL") or ""),
    "VITE_SUPABASE_ANON_KEY": str(_frontend.get("VITE_SUPABASE_ANON_KEY") or ""),
}

app = modal.App("cortaai-online")
runtime_secret = modal.Secret.from_name("cortaai-runtime")
data_volume = modal.Volume.from_name("cortaai-data")

image = modal.Image.from_dockerfile(
    ROOT / "Dockerfile",
    context_dir=ROOT,
    build_args=_build_args,
)

COMMON_ENV = {
    "CORTAAI_DATA_DIR": "/data",
    "CORTAAI_RUNTIME_DIR": "/data/runtime",
    "CORTAAI_SERVERLESS_ENGINE": "1",
    "HF_HOME": "/data/huggingface",
    "WORKER_HEARTBEAT_SECONDS": "30",
}


def _commit_volume_forever(interval: int = 8) -> None:
    while True:
        time.sleep(interval)
        try:
            data_volume.commit()
        except Exception as exc:
            print(f"[modal] volume commit pendente: {exc}", flush=True)


def _prepare_worker_imports() -> None:
    worker_path = str(WORKER)
    if worker_path not in sys.path:
        sys.path.insert(0, worker_path)
    os.chdir(WORKER)


def _wait_for_job_video(engine, job, timeout_seconds: int = 45) -> None:
    video_id = str(job.get("video_id") or "")
    if not video_id:
        return

    rows = (
        engine.sb.table("videos")
        .select("storage_path,size_bytes,user_id,project_id")
        .eq("id", video_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    if not rows:
        return

    video = rows[0]
    storage_path = str(video.get("storage_path") or "")
    if not storage_path.startswith("local://"):
        return

    expected_size = max(0, int(video.get("size_bytes") or 0))
    deadline = time.time() + max(5, int(timeout_seconds))
    last_size = -1

    while True:
        try:
            data_volume.reload()
        except Exception as exc:
            print(f"[modal-engine] Volume reload pendente: {exc}", flush=True)

        try:
            source = engine._owned_local_video_path(
                storage_path[8:],
                video.get("user_id"),
                video.get("project_id"),
            )
            if source.exists() and source.is_file():
                current_size = int(source.stat().st_size)
                last_size = current_size
                if current_size > 0 and (
                    expected_size <= 0 or current_size >= expected_size
                ):
                    print(
                        f"[modal-engine] Video sincronizado: {current_size} bytes.",
                        flush=True,
                    )
                    return
        except Exception as exc:
            print(f"[modal-engine] Aguardando video sincronizar: {exc}", flush=True)

        if time.time() >= deadline:
            raise RuntimeError(
                "O vídeo ainda não terminou de sincronizar com o armazenamento "
                f"persistente (esperado={expected_size}, atual={last_size}). "
                "Tente iniciar a análise novamente em alguns segundos."
            )

        time.sleep(3)


@app.function(
    image=image,
    secrets=[runtime_secret],
    volumes={"/data": data_volume},
    env={
        **COMMON_ENV,
        "PORT": "8080",
        "CORTAAI_SCHEDULER_ENABLED": "0",
    },
    cpu=0.5,
    memory=2048,
    max_containers=1,
    scaledown_window=300,
    timeout=3600,
)
@modal.web_server(8080, startup_timeout=240)
def web():
    data_volume.reload()
    threading.Thread(
        target=_commit_volume_forever,
        name="cortaai-volume-commit",
        daemon=True,
    ).start()

    subprocess.Popen(
        ["/opt/venv/bin/python", "worker/start_modal_web.py"],
        cwd="/app",
        env=os.environ.copy(),
    )


@app.function(
    image=image,
    secrets=[runtime_secret],
    volumes={"/data": data_volume},
    env={
        **COMMON_ENV,
        "CORTAAI_SCHEDULER_ENABLED": "0",
    },
    cpu=1.0,
    memory=4096,
    max_containers=1,
    timeout=7200,
    schedule=modal.Cron("* * * * *"),
)
def engine_tick():
    data_volume.reload()
    _prepare_worker_imports()

    import engine

    job = None
    try:
        job = engine.claim_next_job()
        if not job:
            engine._set_worker_state("idle")
            engine._write_status_file("idle", None)
            data_volume.commit()
            return {"ok": True, "job": None}

        engine.start_worker_heartbeat()
        engine._set_worker_state("busy", job.get("id"))
        engine.update_job(
            job["id"],
            status="preparing",
            progress=max(2, int(job.get("progress") or 0)),
            current_step="Sincronizando vídeo para processamento online",
        )
        _wait_for_job_video(engine, job)

        threading.Thread(
            target=_commit_volume_forever,
            args=(15,),
            name="cortaai-engine-volume-commit",
            daemon=True,
        ).start()

        engine.process_job(job)
        return {"ok": True, "job": str(job.get("id"))}
    except Exception as exc:
        print(f"[modal-engine] ERRO: {exc}", flush=True)
        if job and job.get("id"):
            try:
                engine.update_job(
                    job["id"],
                    status="failed",
                    progress=0,
                    current_step="Falha",
                    error_message=str(exc)[:1500],
                )
                engine.update_project(job["project_id"], "failed")
            except Exception as inner:
                print(f"[modal-engine] Falha ao registrar erro: {inner}", flush=True)
        return {"ok": False, "error": str(exc)[:1500]}
    finally:
        try:
            engine._set_worker_state("idle")
            engine._write_status_file("idle", None)
        except Exception:
            pass
        try:
            data_volume.commit()
        except Exception as exc:
            print(f"[modal-engine] Falha no commit do volume: {exc}", flush=True)


@app.function(
    image=image,
    secrets=[runtime_secret],
    volumes={"/data": data_volume},
    env={
        **COMMON_ENV,
        "CORTAAI_SCHEDULER_ENABLED": "0",
    },
    cpu=0.25,
    memory=1024,
    max_containers=1,
    timeout=1800,
    schedule=modal.Cron("* * * * *"),
)
def scheduler_tick():
    data_volume.reload()
    _prepare_worker_imports()

    import api

    now = datetime.now(timezone.utc)
    processed = []

    for item in api.load_schedules():
        if item.get("status") != "scheduled":
            continue

        try:
            due = api.parse_iso(item.get("scheduled_at"))
        except Exception:
            continue

        if due <= now:
            result = api.process_schedule_by_id(item["id"])
            processed.append(
                {
                    "id": result.get("id"),
                    "status": result.get("status"),
                }
            )

    data_volume.commit()
    return {"ok": True, "processed": processed}
