from __future__ import annotations

import json
import os
import re
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

DEFAULT_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"


def _env(name: str, default: str = "") -> str:
    return str(os.getenv(name, default) or "").strip()


def semantic_ai_status() -> dict:
    key = _env("GEMINI_API_KEY")
    provider = _env("CORTAAI_AI_PROVIDER", "gemini" if key else "heuristic").lower()
    model = _env("GEMINI_MODEL", "gemini-3.7-flash")
    return {
        "provider": provider,
        "model": model,
        "enabled": provider == "gemini" and bool(key),
    }


def _extract_json(text: str):
    value = str(text or "").strip()
    if value.startswith("```"):
        value = re.sub(r"^```(?:json)?\s*", "", value, flags=re.I)
        value = re.sub(r"\s*```$", "", value)
    try:
        return json.loads(value)
    except Exception:
        start = value.find("{")
        end = value.rfind("}")
        if start >= 0 and end > start:
            return json.loads(value[start:end + 1])
        raise


def _compact_candidate(candidate: dict, index: int) -> dict:
    text = re.sub(r"\s+", " ", str(candidate.get("text") or "")).strip()
    if len(text) > 900:
        text = text[:900] + "..."
    return {
        "id": index,
        "start": round(float(candidate.get("start") or 0), 2),
        "end": round(float(candidate.get("end") or 0), 2),
        "duration": round(
            max(0.0, float(candidate.get("end") or 0) - float(candidate.get("start") or 0)),
            2,
        ),
        "heuristic_score": round(float(candidate.get("score") or 0), 2),
        "arc_bonus": round(float(candidate.get("arc_bonus") or 0), 2),
        "voice_energy_bonus": round(float(candidate.get("voice_energy_bonus") or 0), 2),
        "text": text,
    }


def rerank_candidates_with_ai(
    candidates: list[dict],
    count: int,
    target_duration: int,
    mode: str = "best",
) -> list[dict] | None:
    status = semantic_ai_status()
    if not status["enabled"]:
        print(
            f"[semantic-ai] IA externa desativada; usando ranking local. "
            f"provider={status['provider']}",
            flush=True,
        )
        return None

    key = _env("GEMINI_API_KEY")
    model = status["model"]
    url = _env("GEMINI_API_URL", DEFAULT_GEMINI_URL)
    timeout = max(10, min(120, int(_env("CORTAAI_AI_TIMEOUT", "45") or 45)))

    max_pool = max(12, min(30, max(int(count) * 6, 12)))
    pool = candidates[:max_pool]
    compact = [_compact_candidate(row, idx) for idx, row in enumerate(pool)]

    mode_hint = {
        "hooks": "priorize abertura irresistivel e curiosidade imediata",
        "educational": "priorize clareza, aprendizado concreto e valor pratico",
        "funny": "priorize humor, surpresa e payoff rapido",
        "best": "priorize retencao, clareza, emocao, surpresa e payoff",
    }.get(str(mode or "best").lower(), "priorize retencao, clareza e payoff")

    system = (
        "Voce e o seletor semantico do CortaAI. "
        "Escolha trechos curtos que funcionem sozinhos como Shorts/Reels/TikTok. "
        "Avalie significado e contexto, nao apenas palavras-chave. "
        "Nao revele raciocinio interno; retorne somente JSON com notas e motivos curtos."
    )

    user = {
        "task": "Ranquear candidatos de cortes de video",
        "requested_count": int(count),
        "target_duration_seconds": int(target_duration),
        "mode": str(mode or "best"),
        "mode_goal": mode_hint,
        "criteria": [
            "gancho compreensivel nos primeiros segundos",
            "ideia completa sem depender do trecho anterior",
            "tensao, curiosidade, surpresa, emocao ou utilidade",
            "payoff ou conclusao clara",
            "boa chance de reter atencao",
            "evitar candidatos repetitivos ou quase iguais",
            "penalizar trechos que comecam no meio de uma ideia",
        ],
        "output_schema": {
            "ranking": [
                {
                    "id": "inteiro correspondente ao candidato",
                    "score": "0 a 100",
                    "reason": "motivo curto em portugues, maximo 120 caracteres",
                }
            ]
        },
        "candidates": compact,
    }

    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": json.dumps(user, ensure_ascii=False, separators=(",", ":")),
            },
        ],
        "temperature": 0.2,
    }

    try:
        response = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=timeout,
        )
        response.raise_for_status()
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        parsed = _extract_json(content)
        ranking = parsed.get("ranking") if isinstance(parsed, dict) else None
        if not isinstance(ranking, list):
            raise ValueError("Resposta sem ranking.")

        clean = []
        seen = set()
        for row in ranking:
            if not isinstance(row, dict):
                continue
            try:
                idx = int(row.get("id"))
            except Exception:
                continue
            if idx < 0 or idx >= len(pool) or idx in seen:
                continue
            seen.add(idx)
            score = max(0.0, min(100.0, float(row.get("score") or 0)))
            reason = re.sub(r"\s+", " ", str(row.get("reason") or "")).strip()[:160]
            clean.append({"id": idx, "score": round(score, 1), "reason": reason})

        if not clean:
            raise ValueError("Ranking vazio depois da validacao.")

        print(
            f"[semantic-ai] Gemini OK: modelo={model}, "
            f"avaliados={len(pool)}, ranking={len(clean)}",
            flush=True,
        )
        return clean

    except Exception as exc:
        print(
            f"[semantic-ai] Falha na IA ({type(exc).__name__}: {exc}). "
            "Continuando com ranking local.",
            flush=True,
        )
        return None
