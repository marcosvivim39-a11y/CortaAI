import json
import os
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree

import requests


def _default_trends_dir() -> Path:
    configured = str(os.getenv("CORTAAI_TRENDS_DIR", "") or "").strip()
    if configured:
        return Path(configured)

    data_dir = str(os.getenv("CORTAAI_DATA_DIR", "") or "").strip()
    if data_dir:
        return Path(data_dir) / "trends"

    if os.name == "nt":
        return Path(r"D:\CortaAI\trends")

    return Path("/data/trends")


TRENDS_DIR = _default_trends_dir()

TRENDS_DIR.mkdir(
    parents=True,
    exist_ok=True,
)

CACHE_FILE = TRENDS_DIR / "google_trends_br.json"

CACHE_MINUTES = 15

GOOGLE_TRENDS_RSS = (
    "https://trends.google.com/trending/rss?geo=BR"
)


LOW_VALUE_WORDS = {
    "vamos", "falar", "fala", "falando",
    "deixa", "deixar", "deixou",
    "pessoa", "pessoas",
    "tudo", "outro", "outra", "outros", "outras",
    "lembra", "lembrar",
    "sei", "sabe", "sabia",
    "gente",
    "assim",
    "aqui", "ali", "la",
    "pode", "podem", "podia",
    "dar", "deu",
    "esta", "estao",
    "entra", "entrar", "entrou",
    "passa", "passar", "passou",
    "coisa", "coisas",
    "agora",
    "entao",
    "tipo",
    "mesmo", "mesma",
    "cara",
    "mano",
    "olha",
    "quer", "quero", "queria",
    "fica", "ficar", "ficou",
    "faz", "fazer", "feito",
    "tem", "tinha",
    "vai", "vou",
    "bem",
    "muito", "muita",
    "zero",
}

STOPWORDS = {
    "a", "o", "as", "os", "de", "da", "do", "das", "dos",
    "e", "em", "no", "na", "nos", "nas", "um", "uma",
    "uns", "umas", "para", "por", "com", "sem", "que",
    "como", "mais", "menos", "muito", "muita", "muitos",
    "muitas", "isso", "isto", "esse", "essa", "esses",
    "essas", "aquele", "aquela", "ele", "ela", "eles",
    "elas", "eu", "voce", "voces", "meu", "minha",
    "seu", "sua", "seus", "suas", "ser", "estar",
    "foi", "era", "sao", "tem", "ter", "vai", "vou",
    "nao", "sim", "ja", "tambem", "ainda", "quando",
    "onde", "porque", "qual", "quem", "sobre", "entre",
    "the", "and", "for", "with", "that", "this", "from",
    "you", "your", "are", "was", "were", "have", "has",
}


def _now():
    return datetime.now(timezone.utc)


def _iso_now():
    return _now().isoformat()


def _normalize(text):
    text = unicodedata.normalize(
        "NFKD",
        str(text or ""),
    )

    text = "".join(
        c for c in text
        if not unicodedata.combining(c)
    )

    return text.lower()


def _tokens(text):
    normalized = _normalize(text)

    words = re.findall(
        r"[a-z0-9]{3,}",
        normalized,
    )

    return [
        word
        for word in words
        if word not in STOPWORDS
        and not word.isdigit()
    ]


def _keywords(text, limit=12):
    words = [
        word
        for word in _tokens(text)
        if word not in LOW_VALUE_WORDS
        and len(word) >= 4
    ]

    counts = Counter(words)

    return [
        word
        for word, _ in counts.most_common(limit)
    ]


def _hashtag(text):
    value = _normalize(text)

    value = re.sub(
        r"[^a-z0-9]+",
        "",
        value,
    )

    if len(value) < 3:
        return None

    return "#" + value[:40]


def clip_text_from_segments(
    segments,
    start,
    end,
):
    parts = []

    for segment in segments:
        if isinstance(segment, dict):
            seg_start = float(
                segment.get("start", 0) or 0
            )

            seg_end = float(
                segment.get("end", 0) or 0
            )

            text = str(
                segment.get("text", "") or ""
            )
        else:
            seg_start = float(
                getattr(segment, "start", 0) or 0
            )

            seg_end = float(
                getattr(segment, "end", 0) or 0
            )

            text = str(
                getattr(segment, "text", "") or ""
            )

        if (
            seg_end >= float(start)
            and seg_start <= float(end)
        ):
            parts.append(
                text.strip()
            )

    return " ".join(
        part
        for part in parts
        if part
    )


def _read_cache():
    if not CACHE_FILE.exists():
        return None

    try:
        data = json.loads(
            CACHE_FILE.read_text(
                encoding="utf-8"
            )
        )

        fetched_at = datetime.fromisoformat(
            data["fetched_at"]
        )

        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(
                tzinfo=timezone.utc
            )

        return {
            "data": data,
            "age": _now() - fetched_at,
        }

    except Exception:
        return None


def _save_cache(topics):
    payload = {
        "fetched_at": _iso_now(),
        "region": "BR",
        "topics": topics,
    }

    CACHE_FILE.write_text(
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    return payload


def fetch_google_trends():
    cached = _read_cache()

    if (
        cached
        and cached["age"]
        <= timedelta(minutes=CACHE_MINUTES)
    ):
        return (
            cached["data"].get("topics", []),
            "cache",
        )

    try:
        response = requests.get(
            GOOGLE_TRENDS_RSS,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 CortaAI-TrendAI/1.0"
                )
            },
            timeout=12,
        )

        response.raise_for_status()

        root = ElementTree.fromstring(
            response.content
        )

        topics = []

        for item in root.findall(".//item"):
            title_node = item.find("title")

            if (
                title_node is None
                or not title_node.text
            ):
                continue

            title = title_node.text.strip()

            if (
                title
                and title not in topics
            ):
                topics.append(title)

        topics = topics[:100]

        if topics:
            _save_cache(topics)

            return topics, "live"

    except Exception as exc:
        print(
            f"[trend-ai] Google Trends indisponível: {exc}",
            flush=True,
        )

    if cached:
        return (
            cached["data"].get("topics", []),
            "cache_old",
        )

    return [], "local"


def _find_related_trends(
    clip_text,
    trends,
):
    clip_words = set(
        _keywords(
            clip_text,
            limit=20,
        )
    )

    if not clip_words:
        return []

    matches = []

    for topic in trends:
        topic_words = set(
            _keywords(
                topic,
                limit=12,
            )
        )

        overlap = clip_words.intersection(
            topic_words
        )

        if not overlap:
            continue

        score = len(overlap)

        matches.append({
            "topic": topic,
            "overlap": sorted(overlap),
            "score": score,
        })

    matches.sort(
        key=lambda x: x["score"],
        reverse=True,
    )

    return matches[:5]


def _content_quality(clip_text, keywords):
    words = _tokens(clip_text)

    unique_keywords = len(set(keywords))
    word_count = len(words)

    keyword_score = min(
        10.0,
        unique_keywords * 1.25,
    )

    if 25 <= word_count <= 120:
        length_score = 8.0
    elif 15 <= word_count < 25:
        length_score = 6.0
    elif 8 <= word_count < 15:
        length_score = 4.0
    elif word_count > 120:
        length_score = 5.0
    else:
        length_score = 2.0

    return round(
        keyword_score + length_score,
        1,
    )



def _compact_text(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _shorten_at_word(text, limit):
    value = _compact_text(text)
    if len(value) <= limit:
        return value
    cut = value[: max(1, limit - 1)].rsplit(" ", 1)[0].strip()
    return (cut or value[: max(1, limit - 1)]).rstrip(" ,.;:-") + "…"


def generate_clip_copy(clip_text, hashtags=None):
    """Gera título e descrição curtos usando somente o conteúdo real do corte."""
    clean = _compact_text(clip_text)
    tags = list(hashtags or [])

    sentences = [
        _compact_text(part)
        for part in re.split(r"(?<=[.!?])\s+|\n+", clean)
        if len(_compact_text(part).split()) >= 4
    ]

    strong = (
        "segredo", "ninguém", "nunca", "melhor", "pior", "erro",
        "verdade", "descobri", "aprendi", "problema", "solução",
        "como", "por que", "porque", "atenção", "resultado",
    )

    def sentence_rank(sentence):
        lower = _normalize(sentence)
        score = min(20, len(sentence.split()))
        if "?" in sentence:
            score += 8
        if "!" in sentence:
            score += 4
        score += sum(3 for word in strong if word in lower)
        if len(sentence) <= 90:
            score += 4
        return score

    if sentences:
        best = max(sentences[:8], key=sentence_rank)
        title = _shorten_at_word(best, 72)
    else:
        keys = _keywords(clean, limit=6)
        if keys:
            title = " • ".join(word.replace("_", " ").title() for word in keys[:4])
        else:
            title = "Momento em destaque"

    title = title.strip(" \"'“”‘’-.")
    if not title:
        title = "Momento em destaque"

    if clean:
        description = _shorten_at_word(clean, 240)
    else:
        description = "Trecho selecionado automaticamente pelo CortaAI."

    # Evita repetir hashtags na descrição; elas são exibidas separadamente.
    for tag in tags:
        description = description.replace(str(tag), "")
    description = _compact_text(description)

    return {
        "title": title,
        "description": description,
    }


def analyze_clip_trends(
    clip_text,
    base_score,
    region="BR",
):
    trends, source_status = fetch_google_trends()

    keywords = _keywords(
        clip_text,
        limit=12,
    )

    matches = _find_related_trends(
        clip_text,
        trends,
    )

    hashtags = []

    # Primeiro: palavras das tendências que
    # realmente aparecem no assunto do corte.
    for match in matches:
        for word in match["overlap"]:
            tag = _hashtag(word)

            if tag and tag not in hashtags:
                hashtags.append(tag)

    # Depois: assunto principal do próprio corte.
    for word in keywords:
        tag = _hashtag(word)

        if tag and tag not in hashtags:
            hashtags.append(tag)

        if len(hashtags) >= 5:
            break

    # Tags de formato somente como complemento.
    for fallback in (
        "#shorts",
        "#reels",
        "#cortes",
    ):
        if (
            len(hashtags) < 8
            and fallback not in hashtags
        ):
            hashtags.append(fallback)

    trend_boost = min(
        10.0,
        len(matches) * 2.5,
    )

    content_quality = _content_quality(
        clip_text,
        keywords,
    )

    # O score antigo frequentemente chegava a 99
    # antes mesmo de analisar tend?ncia.
    #
    # Agora o score-base representa no m?ximo 72 pontos.
    # Conte?do e tend?ncia completam o restante.
    base_component = (
        max(
            0.0,
            min(100.0, float(base_score)),
        )
        * 0.72
    )

    score_viral = min(
        99.0,
        max(
            0.0,
            round(
                base_component
                + content_quality
                + trend_boost,
                1,
            ),
        ),
    )

    if matches and source_status == "live":
        trend_status = "live"
    elif matches:
        trend_status = "cached"
    elif source_status.startswith("cache"):
        trend_status = "no_match"
    else:
        trend_status = "local"

    return {
        "score_viral": score_viral,
        "score_base": round(
            float(base_score),
            1,
        ),
        "trend_boost": trend_boost,
        "content_quality": content_quality,
        "hashtags": hashtags[:8],
        "trend_status": trend_status,
        "trend_source": "google_trends_br",
        "trend_checked_at": _iso_now(),
        "trend_matches": [
            match["topic"]
            for match in matches
        ],
        "keywords": keywords[:8],
        "region": region,
    }