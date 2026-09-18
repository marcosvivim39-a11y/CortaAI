from __future__ import annotations

import json
import math
import os
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

DEFAULT_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
MIN_SEMANTIC_SCORE = 60.0
MIN_FALLBACK_SCORE = 60.0
MIN_NARRATIVE_AXIS_SCORE = 45.0


def _env(name: str, default: str = "") -> str:
    return str(os.getenv(name, default) or "").strip()


def semantic_ai_status() -> dict:
    key = _env("GEMINI_API_KEY")
    provider = _env("CORTAAI_AI_PROVIDER", "gemini" if key else "heuristic").lower()
    model = _env("GEMINI_MODEL", "gemini-3.5-flash")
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


def _narrative_excerpts(text: str) -> dict[str, str]:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return {"opening": "", "middle": "", "ending": ""}

    words = clean.split()
    if len(words) <= 3:
        return {"opening": clean, "middle": "", "ending": clean}

    if len(words) <= 18:
        # Em candidatos curtos, repetir o texto inteiro nos tres campos fazia a IA
        # enxergar um arco artificialmente completo. Dividir o trecho deixa explicito
        # o que realmente existe como abertura, desenvolvimento e fechamento.
        first_end = max(1, len(words) // 3)
        second_end = max(first_end + 1, (len(words) * 2) // 3)
        second_end = min(second_end, len(words) - 1)
        return {
            "opening": " ".join(words[:first_end]),
            "middle": " ".join(words[first_end:second_end]),
            "ending": " ".join(words[second_end:]),
        }

    edge = min(28, max(8, len(words) // 4))
    middle_size = min(34, max(10, len(words) // 3))
    middle_start = max(0, (len(words) - middle_size) // 2)

    return {
        "opening": " ".join(words[:edge]),
        "middle": " ".join(words[middle_start:middle_start + middle_size]),
        "ending": " ".join(words[-edge:]),
    }


def _compact_candidate(candidate: dict, index: int) -> dict:
    text = re.sub(r"\s+", " ", str(candidate.get("text") or "")).strip()
    if len(text) > 900:
        text = text[:900] + "..."
    excerpts = _narrative_excerpts(text)
    return {
        "id": index,
        "start": round(float(candidate.get("start") or 0), 2),
        "end": round(float(candidate.get("end") or 0), 2),
        "duration": round(max(0.0, float(candidate.get("end") or 0) - float(candidate.get("start") or 0)), 2),
        "heuristic_score": round(float(candidate.get("score") or 0), 2),
        "arc_bonus": round(float(candidate.get("arc_bonus") or 0), 2),
        "voice_energy_bonus": round(float(candidate.get("voice_energy_bonus") or 0), 2),
        "opening": excerpts["opening"],
        "middle": excerpts["middle"],
        "ending": excerpts["ending"],
        "text": text,
    }


def _normalized_for_similarity(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", str(value or "").lower())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9]+", normalized))


def _content_tokens(value: str) -> set[str]:
    normalized = _normalized_for_similarity(value)
    words = normalized.split()
    stop = {
        "a", "o", "e", "de", "da", "do", "das", "dos", "em", "um", "uma",
        "que", "para", "por", "com", "no", "na", "nos", "nas", "eu", "voce",
        "ele", "ela", "isso", "esse", "essa", "ai", "entao", "mas", "como",
        "nao", "sim", "foi", "ser", "ter", "tem", "ta", "esta", "sao",
    }
    return {word for word in words if len(word) > 2 and word not in stop}


def _temporal_overlap_ratio(a: dict, b: dict) -> float:
    try:
        a_start = float(a.get("start") or 0)
        a_end = float(a.get("end") or 0)
        b_start = float(b.get("start") or 0)
        b_end = float(b.get("end") or 0)
    except (TypeError, ValueError):
        return 0.0

    a_duration = a_end - a_start
    b_duration = b_end - b_start
    if a_duration <= 0 or b_duration <= 0:
        return 0.0

    intersection = max(0.0, min(a_end, b_end) - max(a_start, b_start))
    shortest = min(a_duration, b_duration)
    return intersection / shortest if shortest > 0 else 0.0


def _looks_semantically_repeated(a: dict, b: dict) -> bool:
    # Dois candidatos que reaproveitam quase todo o mesmo intervalo sao o mesmo
    # momento para o usuario, mesmo se a transcricao ou o titulo variar um pouco.
    # Barrar aqui evita inclusive renderizar duas versoes quase identicas.
    if _temporal_overlap_ratio(a, b) >= 0.72:
        return True

    left_text = _normalized_for_similarity(a.get("text") or "")
    right_text = _normalized_for_similarity(b.get("text") or "")

    if left_text and right_text:
        sequence_similarity = SequenceMatcher(None, left_text, right_text).ratio()
        if sequence_similarity >= 0.74:
            return True

    left = _content_tokens(left_text)
    right = _content_tokens(right_text)
    if not left or not right:
        return False
    intersection = len(left & right)
    containment = intersection / max(1, min(len(left), len(right)))
    union = len(left | right)
    jaccard = intersection / max(1, union)
    return containment >= 0.72 or jaccard >= 0.58


def _safe_ranking_score(row: object) -> float:
    if not isinstance(row, dict):
        return -1.0
    try:
        score = float(row.get("score") or 0)
        if not math.isfinite(score):
            return -1.0
        return max(0.0, min(100.0, score))
    except (TypeError, ValueError):
        return -1.0


def _safe_axis_score(row: dict, key: str) -> float | None:
    if key not in row or row.get(key) is None:
        return None
    try:
        score = float(row.get(key))
        if not math.isfinite(score):
            return -1.0
        return max(0.0, min(100.0, score))
    except (TypeError, ValueError):
        # Campo presente, mas invalido: trate como eixo fraco em vez de ignora-lo.
        return -1.0


def _has_weak_narrative_axis(row: dict) -> bool:
    axis_scores = [
        _safe_axis_score(row, "hook_score"),
        _safe_axis_score(row, "development_score"),
        _safe_axis_score(row, "conclusion_score"),
    ]
    available_scores = [score for score in axis_scores if score is not None]
    # Mantem compatibilidade quando o provedor antigo omite completamente os
    # novos campos. Se ele enviar qualquer eixo, porem, uma nota fraca ou invalida
    # nao pode ser escondida pela ausencia dos demais nem pela nota geral.
    return bool(available_scores) and min(available_scores) < MIN_NARRATIVE_AXIS_SCORE


def rerank_candidates_with_ai(
    candidates: list[dict],
    count: int,
    target_duration: int,
    mode: str = "best",
) -> list[dict] | None:
    status = semantic_ai_status()
    if not status["enabled"]:
        print(
            f"[semantic-ai] IA externa desativada; usando ranking local. provider={status['provider']}",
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
    ranking_limit = min(len(pool), max(int(count) * 3, int(count) + 4))

    mode_hint = {
        "hooks": "priorize abertura irresistivel e curiosidade imediata",
        "educational": "priorize clareza, aprendizado concreto e valor pratico",
        "funny": "priorize humor, surpresa e payoff rapido",
        "best": "priorize retencao, clareza, emocao, surpresa e payoff",
    }.get(str(mode or "best").lower(), "priorize retencao, clareza e payoff")

    system = (
        "Voce e o diretor de narrativa e seletor semantico do CortaAI. "
        "Escolha trechos curtos que funcionem sozinhos como Shorts/Reels/TikTok. "
        "Cada corte forte deve parecer uma mini-historia completa: gancho no inicio, "
        "desenvolvimento compreensivel no meio e payoff ou conclusao no final. "
        "Use os campos opening, middle e ending para julgar explicitamente se o arco "
        "se sustenta do primeiro ao ultimo segundo. "
        "Avalie significado e contexto, nao apenas palavras-chave. "
        "Nao selecione dois candidatos que contem essencialmente o mesmo momento, "
        "mesmo quando usam palavras ou titulos diferentes. "
        "Nao revele raciocinio interno; retorne somente JSON com notas e motivos curtos."
    )

    user = {
        "task": "Ranquear candidatos de cortes de video com arco narrativo completo",
        "requested_count": int(count),
        "ranking_limit": ranking_limit,
        "target_duration_seconds": int(target_duration),
        "mode": str(mode or "best"),
        "mode_goal": mode_hint,
        "selection_rules": [
            "avalie separadamente opening, middle e ending antes da nota final",
            "avalie o corte inteiro, nao somente a frase mais chamativa",
            "o inicio precisa contextualizar rapidamente e gerar curiosidade",
            "o meio precisa desenvolver a ideia sem depender do video anterior",
            "o final precisa entregar resposta, consequencia, virada ou conclusao",
            "prefira um corte completo a um corte mais chamativo que termina sem payoff",
            "entre candidatos que contam o mesmo acontecimento, mantenha somente o melhor",
            "os cortes finais devem representar momentos diferentes do video",
            "retorne ate ranking_limit alternativas fortes e distintas em ordem de qualidade para permitir substituicao segura de sobreposicoes",
        ],
        "criteria": [
            "gancho compreensivel nos primeiros segundos",
            "ideia completa sem depender do trecho anterior",
            "desenvolvimento com contexto suficiente para entender o assunto",
            "tensao, curiosidade, surpresa, emocao ou utilidade",
            "payoff ou conclusao clara",
            "boa chance de reter atencao ate o final",
            "evitar candidatos repetitivos, equivalentes ou quase iguais",
            "penalizar trechos que comecam no meio de uma ideia",
            "penalizar trechos cujo middle apenas repete o opening sem desenvolver",
            "penalizar trechos que terminam antes da resposta ou conclusao",
        ],
        "score_guide": {
            "90-100": "mini-historia muito forte com gancho, desenvolvimento e payoff claros",
            "75-89": "bom corte independente, com arco quase completo",
            "60-74": "interessante, mas com contexto, inicio ou final mais fraco",
            "0-59": "dependente de contexto, repetitivo, incompleto ou sem payoff",
        },
        "output_schema": {
            "ranking": [{
                "id": "inteiro correspondente ao candidato",
                "score": "0 a 100",
                "hook_score": "0 a 100 para forca e clareza da abertura",
                "development_score": "0 a 100 para progressao e contexto do meio",
                "conclusion_score": "0 a 100 para payoff, resposta ou fechamento",
                "reason": "motivo curto em portugues, maximo 120 caracteres",
            }]
        },
        "candidates": compact,
    }

    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(user, ensure_ascii=False, separators=(",", ":"))},
        ],
        "temperature": 0.2,
    }

    try:
        response = requests.post(
            url,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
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

        # Nao confia na ordem devolvida pelo modelo: primeiro considera as maiores notas.
        # Assim, quando dois itens representam o mesmo momento, o melhor sobrevive ao dedupe.
        ranking = sorted(ranking, key=_safe_ranking_score, reverse=True)

        clean = []
        seen = set()
        selected_candidates = []
        duplicate_skips = 0
        weak_skips = 0
        narrative_skips = 0
        for row in ranking:
            if len(clean) >= ranking_limit:
                break
            if not isinstance(row, dict):
                continue
            try:
                idx = int(row.get("id"))
            except Exception:
                continue
            if idx < 0 or idx >= len(pool) or idx in seen:
                continue
            seen.add(idx)
            candidate = pool[idx]
            if any(_looks_semantically_repeated(candidate, previous) for previous in selected_candidates):
                duplicate_skips += 1
                continue
            score = _safe_ranking_score(row)
            if score < MIN_SEMANTIC_SCORE:
                weak_skips += 1
                continue
            if _has_weak_narrative_axis(row):
                narrative_skips += 1
                continue
            reason = re.sub(r"\s+", " ", str(row.get("reason") or "")).strip()[:160]
            clean.append({"id": idx, "score": round(score, 1), "reason": reason})
            selected_candidates.append(candidate)

        # A IA pode devolver poucos itens ou perder candidatos ao remover repetidos.
        # Como o pool ja chega em ordem de forca heuristica, completamos somente com
        # candidatos ainda nao avaliados, semanticamente distintos e com arco local.
        # Um corte abaixo do piso minimo nao entra apenas para preencher quantidade.
        fallback_added = 0
        if len(clean) < ranking_limit:
            for idx, candidate in enumerate(pool):
                if len(clean) >= ranking_limit:
                    break
                if idx in seen:
                    continue
                seen.add(idx)
                if any(_looks_semantically_repeated(candidate, previous) for previous in selected_candidates):
                    duplicate_skips += 1
                    continue
                if float(candidate.get("arc_bonus") or 0) <= 0:
                    continue
                score = max(0.0, min(100.0, float(candidate.get("score") or 0)))
                if score < MIN_FALLBACK_SCORE:
                    weak_skips += 1
                    continue
                clean.append({
                    "id": idx,
                    "score": round(score, 1),
                    "reason": "Complemento local: candidato distinto com arco narrativo detectado.",
                })
                selected_candidates.append(candidate)
                fallback_added += 1

        if not clean:
            raise ValueError("Ranking vazio depois da validacao.")

        print(
            f"[semantic-ai] Gemini OK: modelo={model}, avaliados={len(pool)}, "
            f"ranking={len(clean)}, fracos_descartados={weak_skips}, "
            f"arco_fraco_descartados={narrative_skips}, repetidos_descartados={duplicate_skips}, "
            f"complementos_locais={fallback_added}",
            flush=True,
        )
        return clean

    except Exception as exc:
        print(
            f"[semantic-ai] Falha na IA ({type(exc).__name__}: {exc}). Continuando com ranking local.",
            flush=True,
        )
        return None