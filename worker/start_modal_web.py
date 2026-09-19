import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "worker"
PORT = str(os.getenv("PORT", "8080") or "8080")

env = os.environ.copy()
env.setdefault("CORTAAI_DATA_DIR", "/data")
env.setdefault("CORTAAI_RUNTIME_DIR", "/data/runtime")
env.setdefault("CORTAAI_SCHEDULER_ENABLED", "0")
env.setdefault("HF_HOME", "/data/huggingface")

processes: list[tuple[str, subprocess.Popen]] = []
stopping = False


def start(name: str, command: list[str], cwd: Path) -> None:
    print(f"[modal-web] iniciando {name}: {' '.join(command)}", flush=True)
    process = subprocess.Popen(command, cwd=str(cwd), env=env)
    processes.append((name, process))


def stop_all() -> None:
    global stopping
    if stopping:
        return
    stopping = True

    for name, process in reversed(processes):
        if process.poll() is None:
            print(f"[modal-web] encerrando {name}...", flush=True)
            process.terminate()

    deadline = time.time() + 12
    for _, process in reversed(processes):
        if process.poll() is None:
            remaining = max(0.0, deadline - time.time())
            try:
                process.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                process.kill()


def handle_signal(signum, _frame):
    print(f"[modal-web] sinal {signum} recebido.", flush=True)
    stop_all()
    raise SystemExit(0)


signal.signal(signal.SIGTERM, handle_signal)
signal.signal(signal.SIGINT, handle_signal)

try:
    start(
        "api",
        [sys.executable, "-m", "uvicorn", "api:app", "--host", "127.0.0.1", "--port", "8000"],
        WORKER,
    )
    start(
        "radar",
        [sys.executable, "-m", "uvicorn", "radar_api:app", "--host", "127.0.0.1", "--port", "8001"],
        WORKER,
    )
    start(
        "frontend",
        ["npm", "run", "preview", "--", "--host", "0.0.0.0", "--port", PORT],
        ROOT,
    )

    while True:
        for name, process in processes:
            code = process.poll()
            if code is not None:
                raise RuntimeError(f"{name} encerrou com codigo {code}")
        time.sleep(2)
finally:
    stop_all()
