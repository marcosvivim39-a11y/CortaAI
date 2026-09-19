import time
from typing import Any, Callable

import yt_dlp


def classify_youtube_error(error: Exception | str) -> dict[str, Any]:
    text = str(error or "")
    lower = text.lower()

    if "sign in to confirm you" in lower and "not a bot" in lower:
        return {
            "code": "antibot",
            "retryable": False,
            "message": (
                "O YouTube bloqueou a importação automática deste vídeo "
                "no servidor com uma verificação anti-bot."
            ),
        }

    if "video unavailable" in lower:
        return {
            "code": "unavailable",
            "retryable": False,
            "message": (
                "Este vídeo está indisponível para importação "
                "pelo servidor do CortaAI."
            ),
        }

    if "private video" in lower:
        return {
            "code": "private",
            "retryable": False,
            "message": "Este vídeo é privado e não pode ser importado.",
        }

    if "members-only" in lower or "members only" in lower:
        return {
            "code": "members_only",
            "retryable": False,
            "message": (
                "Este vídeo é exclusivo para membros "
                "e não pode ser importado."
            ),
        }

    transient_markers = (
        "timed out",
        "timeout",
        "temporary failure",
        "connection reset",
        "connection aborted",
        "remote end closed connection",
        "network is unreachable",
        "http error 408",
        "http error 425",
        "http error 429",
        "http error 500",
        "http error 502",
        "http error 503",
        "http error 504",
    )

    if any(marker in lower for marker in transient_markers):
        return {
            "code": "transient",
            "retryable": True,
            "message": (
                "O YouTube respondeu com uma falha temporária. "
                "O CortaAI fará uma nova tentativa."
            ),
        }

    return {
        "code": "unknown",
        "retryable": False,
        "message": (
            "A importação do YouTube falhou no servidor. "
            "Consulte os logs para ver o erro técnico."
        ),
    }


def download_with_retry(
    url: str,
    options: dict[str, Any],
    *,
    attempts: int = 2,
    retry_delay_seconds: float = 4.0,
    on_retry: Callable[[int, dict[str, Any]], None] | None = None,
):
    total_attempts = max(1, int(attempts))
    last_error: Exception | None = None

    for attempt in range(1, total_attempts + 1):
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                return ydl.extract_info(url, download=True)
        except Exception as exc:
            last_error = exc
            classified = classify_youtube_error(exc)

            if (
                not classified.get("retryable")
                or attempt >= total_attempts
            ):
                raise

            if on_retry:
                on_retry(attempt + 1, classified)

            time.sleep(max(0.0, float(retry_delay_seconds)))

    if last_error:
        raise last_error

    raise RuntimeError("Falha inesperada ao importar vídeo do YouTube.")
