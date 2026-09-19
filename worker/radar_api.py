from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse
from xml.etree import ElementTree

import requests
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from supabase import create_client

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

SUPABASE_URL = str(os.getenv("SUPABASE_URL", "") or "").strip()
SUPABASE_KEY = str(os.getenv("SUPABASE_SERVICE_ROLE_KEY", "") or "").strip()
if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError("SUPABASE_URL/SUPABASE_SERVICE_ROLE_KEY ausentes em worker/.env")

sb = create_client(SUPABASE_URL, SUPABASE_KEY)


def _env(name: str, default: str = "") -> str:
    return str(os.getenv(name, default) or "").strip()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None = None) -> str:
    return (value or _now()).isoformat()


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _default_data_dir() -> Path:
    configured = _env("CORTAAI_RADAR_DIR")
    if configured:
        return Path(configured)

    data_dir = _env("CORTAAI_DATA_DIR")
    if data_dir:
        return Path(data_dir) / "radar"

    if os.name == "nt":
        return Path(r"D:\CortaAI\radar")

    return Path("/data/radar")


RADAR_DIR = _default_data_dir()
RADAR_DIR.mkdir(parents=True, exist_ok=True)
ITEMS_FILE = RADAR_DIR / "items.json"
SETTINGS_FILE = RADAR_DIR / "settings.json"
STATUS_FILE = RADAR_DIR / "status.json"

DEFAULT_SETTINGS = {
    "enabled": True,
    "interval_minutes": 60,
    "max_active_items": 100,
    "max_new_items_per_cycle": 24,
    "expiry_hours": 48,
    "region": "BR",
    "youtube_enabled": True,
    "youtube_popular_limit": 25,
    "min_items_per_category": 4,
    "youtube_seed_limit": 6,
}

GOOGLE_TRENDS_RSS = "https://trends.google.com/trending/rss?geo={region}"
YOUTUBE_VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
YOUTUBE_SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
YOUTUBE_PLAYLIST_ITEMS_URL = "https://www.googleapis.com/youtube/v3/playlistItems"
GEMINI_OPENAI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"

CATEGORY_RULES = {
    "futebol": {
        "futebol", "flamengo", "corinthians", "palmeiras", "santos", "vasco",
        "botafogo", "gremio", "internacional", "cruzeiro", "atletico", "brasileirao",
        "libertadores", "champions", "copa", "gol", "jogo", "neymar", "vinicius",
        "real madrid", "barcelona", "arsenal", "chelsea",
    },
    "games": {
        "game", "games", "gta", "minecraft", "fortnite", "roblox", "valorant",
        "playstation", "xbox", "nintendo", "steam", "ps5", "free fire",
        "league of legends", "counter strike", "cs2",
    },
    "noticias": {
        "noticia", "noticias", "urgente", "governo", "cidade", "brasil", "mundo",
        "acidente", "economia", "dolar", "chuva", "tempo", "eleicao", "supremo",
        "congresso", "presidente", "ministro",
    },
    "podcasts": {
        "podcast", "entrevista", "flow", "podpah", "inteligencia ltda", "conversa",
        "episodio", "mesa", "talk", "cast",
    },
    "entretenimento": {
        "filme", "serie", "novela", "cantor", "cantora", "atriz", "ator",
        "celebridade", "reality", "bbb", "musica", "show", "netflix", "disney",
        "marvel", "cinema", "famoso", "famosa",
    },
}
CATEGORY_ORDER = ("futebol", "games", "noticias", "podcasts", "entretenimento")
VALID_CATEGORIES = set(CATEGORY_ORDER)

CATEGORY_SEED_QUERIES = {
    "futebol": "futebol brasil melhores momentos",
    "games": "games brasil gameplay novidades",
    "noticias": "notícias brasil hoje",
    "podcasts": "podcast brasil entrevista",
    "entretenimento": "entretenimento brasil famosos",
}

_store_lock = threading.RLock()
_cycle_lock = threading.Lock()
_scheduler_started = False
_scheduler_guard = threading.Lock()
_scheduler_stop = threading.Event()

app = FastAPI(title="CortaAI Radar Viral API", version="1.1.0")

_configured_origins = [
    item.strip()
    for item in _env("CORTAAI_ALLOWED_ORIGINS").split(",")
    if item.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_configured_origins,
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


class RadarSettingsPayload(BaseModel):
    enabled: bool | None = None
    interval_minutes: int | None = None
    max_active_items: int | None = None
    max_new_items_per_cycle: int | None = None
    expiry_hours: int | None = None
    youtube_enabled: bool | None = None
    youtube_popular_limit: int | None = None
    min_items_per_category: int | None = None
    youtube_seed_limit: int | None = None


def _read_json(path: Path, fallback: Any) -> Any:
    try:
        if not path.exists():
            return fallback
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return fallback


def _write_json(path: Path, payload: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _normalize_settings(raw: dict | None) -> dict:
    current = {**DEFAULT_SETTINGS, **(raw or {})}
    current["enabled"] = bool(current.get("enabled"))
    current["interval_minutes"] = max(15, min(1440, _safe_int(current.get("interval_minutes"), 60)))
    current["max_active_items"] = max(10, min(500, _safe_int(current.get("max_active_items"), 100)))
    current["max_new_items_per_cycle"] = max(1, min(100, _safe_int(current.get("max_new_items_per_cycle"), 24)))
    current["expiry_hours"] = max(6, min(168, _safe_int(current.get("expiry_hours"), 48)))
    current["youtube_enabled"] = bool(current.get("youtube_enabled"))
    current["youtube_popular_limit"] = max(5, min(50, _safe_int(current.get("youtube_popular_limit"), 25)))
    current["min_items_per_category"] = max(0, min(12, _safe_int(current.get("min_items_per_category"), 4)))
    current["youtube_seed_limit"] = max(1, min(12, _safe_int(current.get("youtube_seed_limit"), 6)))
    current["region"] = str(current.get("region") or "BR").strip().upper()[:2] or "BR"
    return current


def load_settings() -> dict:
    with _store_lock:
        raw = _read_json(SETTINGS_FILE, {})
        return _normalize_settings(raw if isinstance(raw, dict) else {})


def save_settings(settings: dict) -> dict:
    normalized = _normalize_settings(settings)
    with _store_lock:
        _write_json(SETTINGS_FILE, normalized)
    return normalized


def load_items() -> list[dict]:
    with _store_lock:
        data = _read_json(ITEMS_FILE, [])
        return data if isinstance(data, list) else []


def save_items(items: list[dict]) -> None:
    with _store_lock:
        _write_json(ITEMS_FILE, items)


def load_status() -> dict:
    with _store_lock:
        data = _read_json(STATUS_FILE, {})
        return data if isinstance(data, dict) else {}


def save_status(status: dict) -> None:
    with _store_lock:
        _write_json(STATUS_FILE, status)


def _get_user_id(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Token ausente.")
    token = authorization.split(" ", 1)[1].strip()
    response = requests.get(
        f"{SUPABASE_URL}/auth/v1/user",
        headers={"apikey": SUPABASE_KEY, "Authorization": f"Bearer {token}"},
        timeout=20,
    )
    if response.status_code != 200:
        raise HTTPException(status_code=401, detail="Sessão inválida.")
    user_id = response.json().get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Usuário não identificado.")
    return str(user_id)


def _require_admin(authorization: str | None) -> str:
    user_id = _get_user_id(authorization)
    try:
        result = sb.table("profiles").select("role").eq("id", user_id).limit(1).execute()
        rows = result.data or []
        role = str((rows[0] if rows else {}).get("role") or "").lower()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Falha ao validar administrador: {exc}")
    if role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Ação disponível somente para administradores.")
    return user_id


def _asciiish(text: str) -> str:
    value = str(text or "").lower()
    replacements = str.maketrans("áàâãéêíóôõúç", "aaaaeeiooouc")
    return value.translate(replacements)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", _asciiish(text)).strip()


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", _normalize(text)))


def classify_category(text: str) -> str:
    value = _normalize(text)
    scores: list[tuple[int, str]] = []
    for category, words in CATEGORY_RULES.items():
        score = sum(1 for word in words if _normalize(word) in value)
        scores.append((score, category))
    scores.sort(reverse=True)
    if scores and scores[0][0] > 0:
        return scores[0][1]
    return "entretenimento"


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child_text(item: ElementTree.Element, name: str) -> str:
    for child in list(item):
        if _local_name(child.tag) == name:
            return str(child.text or "").strip()
    return ""


def _traffic_number(text: str) -> int:
    raw = str(text or "").replace("+", "").strip()
    match = re.search(r"([0-9]+(?:[.,][0-9]+)?)\s*([KMBkmb]?)", raw)
    if not match:
        return 0
    value = float(match.group(1).replace(",", "."))
    suffix = match.group(2).upper()
    factor = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get(suffix, 1)
    return int(value * factor)


def fetch_google_trends(region: str) -> list[dict]:
    response = requests.get(
        GOOGLE_TRENDS_RSS.format(region=region),
        headers={"User-Agent": "Mozilla/5.0 CortaAI-Radar/1.1"},
        timeout=15,
    )
    response.raise_for_status()
    root = ElementTree.fromstring(response.content)
    result: list[dict] = []
    for rank, item in enumerate(root.findall(".//item"), start=1):
        title = _child_text(item, "title")
        if not title:
            continue
        traffic_text = _child_text(item, "approx_traffic")
        picture = _child_text(item, "picture")
        result.append({
            "title": title,
            "rank": rank,
            "traffic_text": traffic_text,
            "traffic": _traffic_number(traffic_text),
            "thumbnail": picture,
        })
    return result[:100]


def fetch_youtube_popular(api_key: str, region: str, limit: int) -> list[dict]:
    response = requests.get(
        YOUTUBE_VIDEOS_URL,
        params={
            "part": "snippet,statistics,contentDetails",
            "chart": "mostPopular",
            "regionCode": region,
            "maxResults": limit,
            "key": api_key,
        },
        timeout=20,
    )
    response.raise_for_status()
    result: list[dict] = []
    for item in response.json().get("items") or []:
        snippet = item.get("snippet") or {}
        statistics = item.get("statistics") or {}
        thumbnails = snippet.get("thumbnails") or {}
        thumb = (thumbnails.get("maxres") or thumbnails.get("high") or thumbnails.get("medium") or {}).get("url")
        video_id = str(item.get("id") or "")
        if not video_id:
            continue
        result.append({
            "video_id": video_id,
            "title": str(snippet.get("title") or "Vídeo em alta"),
            "channel_title": str(snippet.get("channelTitle") or "YouTube"),
            "published_at": snippet.get("publishedAt"),
            "thumbnail": thumb or "",
            "views": _safe_int(statistics.get("viewCount"), 0),
            "likes": _safe_int(statistics.get("likeCount"), 0),
            "comments": _safe_int(statistics.get("commentCount"), 0),
            "source_url": f"https://www.youtube.com/watch?v={video_id}",
        })
    return result




_YOUTUBE_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YOUTUBE_CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{20,}$")


def _youtube_url(value: str):
    raw = str(value or "").strip()
    if not raw:
        return None
    candidate = raw
    if "://" not in candidate and (
        candidate.startswith("youtube.com/")
        or candidate.startswith("www.youtube.com/")
        or candidate.startswith("m.youtube.com/")
        or candidate.startswith("youtu.be/")
    ):
        candidate = "https://" + candidate
    if "://" not in candidate:
        return None
    try:
        return urlparse(candidate)
    except Exception:
        return None


def _youtube_video_id_from_text(value: str) -> str:
    raw = str(value or "").strip()
    if _YOUTUBE_VIDEO_ID_RE.fullmatch(raw):
        return raw

    parsed = _youtube_url(raw)
    if not parsed:
        return ""

    host = parsed.netloc.lower().split(":")[0]
    path = parsed.path.strip("/")

    if host in {"youtu.be", "www.youtu.be"}:
        candidate = path.split("/", 1)[0]
        return candidate if _YOUTUBE_VIDEO_ID_RE.fullmatch(candidate) else ""

    if "youtube.com" not in host:
        return ""

    query = parse_qs(parsed.query)
    watch_id = str((query.get("v") or [""])[0]).strip()
    if _YOUTUBE_VIDEO_ID_RE.fullmatch(watch_id):
        return watch_id

    parts = [part for part in path.split("/") if part]
    if len(parts) >= 2 and parts[0].lower() in {"shorts", "live", "embed"}:
        candidate = parts[1]
        if _YOUTUBE_VIDEO_ID_RE.fullmatch(candidate):
            return candidate

    return ""


def _youtube_playlist_id_from_text(value: str) -> str:
    parsed = _youtube_url(value)
    if not parsed or "youtube.com" not in parsed.netloc.lower():
        return ""
    query = parse_qs(parsed.query)
    return str((query.get("list") or [""])[0]).strip()


def _youtube_channel_id_from_text(value: str) -> str:
    raw = str(value or "").strip()
    if _YOUTUBE_CHANNEL_ID_RE.fullmatch(raw):
        return raw

    parsed = _youtube_url(raw)
    if not parsed or "youtube.com" not in parsed.netloc.lower():
        return ""

    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) >= 2 and parts[0].lower() == "channel":
        candidate = parts[1]
        return candidate if _YOUTUBE_CHANNEL_ID_RE.fullmatch(candidate) else ""
    return ""


def _youtube_handle_from_text(value: str) -> str:
    raw = str(value or "").strip()
    if raw.startswith("@") and len(raw) > 1:
        return raw[1:].strip()

    parsed = _youtube_url(raw)
    if not parsed or "youtube.com" not in parsed.netloc.lower():
        return ""

    parts = [part for part in parsed.path.split("/") if part]
    if parts and parts[0].startswith("@"):
        return parts[0][1:].strip()
    return ""


def _youtube_details_as_items(
    api_key: str,
    ids: list[str],
    query: str,
    expiry_hours: int,
    rank_offset: int = 0,
) -> list[dict]:
    clean_ids = []
    for video_id in ids:
        value = str(video_id or "").strip()
        if value and value not in clean_ids:
            clean_ids.append(value)

    if not clean_ids:
        return []

    response = requests.get(
        YOUTUBE_VIDEOS_URL,
        params={
            "part": "snippet,statistics,contentDetails",
            "id": ",".join(clean_ids[:50]),
            "key": api_key,
        },
        timeout=25,
    )
    response.raise_for_status()

    details = {
        str(row.get("id") or ""): row
        for row in (response.json().get("items") or [])
    }

    normalized_query = _normalize(query)
    podcast_search = any(
        term in normalized_query
        for term in (
            "podcast", "podpah", "flow", "inteligencia ltda",
            "cast", "entrevista", "mesa", "talk",
        )
    )

    result: list[dict] = []
    for index, video_id in enumerate(clean_ids, start=1):
        row = details.get(video_id)
        if not row:
            continue

        snippet = row.get("snippet") or {}
        stats = row.get("statistics") or {}
        thumbs = snippet.get("thumbnails") or {}

        title = str(snippet.get("title") or "Vídeo")
        channel = str(snippet.get("channelTitle") or "YouTube")
        thumbnail = (
            (thumbs.get("maxres") or {}).get("url")
            or (thumbs.get("standard") or {}).get("url")
            or (thumbs.get("high") or {}).get("url")
            or (thumbs.get("medium") or {}).get("url")
            or ""
        )

        category = (
            "podcasts"
            if podcast_search
            else classify_category(f"{query} {title} {channel}")
        )

        result.append(
            _make_item(
                title=title,
                category=category,
                source_type="youtube",
                source_id=video_id,
                source_url=f"https://www.youtube.com/watch?v={video_id}",
                thumbnail=thumbnail,
                channel_title=channel,
                published_at=snippet.get("publishedAt"),
                views=_safe_int(stats.get("viewCount"), 0),
                likes=_safe_int(stats.get("likeCount"), 0),
                comments=_safe_int(stats.get("commentCount"), 0),
                topic=query or title,
                traffic=0,
                traffic_text="Busca direta",
                trend_rank=max(1, rank_offset + index),
                expiry_hours=expiry_hours,
            )
        )

    return result


def _resolve_youtube_handle(api_key: str, handle: str) -> str:
    handle = str(handle or "").strip().lstrip("@")
    if not handle:
        return ""

    response = requests.get(
        YOUTUBE_SEARCH_URL,
        params={
            "part": "snippet",
            "q": handle,
            "type": "channel",
            "maxResults": 5,
            "key": api_key,
        },
        timeout=25,
    )
    response.raise_for_status()

    rows = response.json().get("items") or []
    if not rows:
        return ""

    normalized = _normalize(handle)
    for row in rows:
        snippet = row.get("snippet") or {}
        title = _normalize(snippet.get("title") or "")
        channel_id = str((row.get("id") or {}).get("channelId") or "")
        if channel_id and normalized in title:
            return channel_id

    return str((rows[0].get("id") or {}).get("channelId") or "")


def fetch_youtube_search(
    api_key: str,
    query: str,
    region: str,
    limit: int = 24,
    expiry_hours: int = 48,
    page_token: str = "",
) -> dict:
    query = re.sub(r"\s+", " ", str(query or "")).strip()
    if len(query) < 2:
        return {
            "items": [],
            "next_page_token": "",
            "prev_page_token": "",
            "mode": "search",
        }

    limit = max(1, min(50, int(limit or 24)))
    page_token = str(page_token or "").strip()

    # Link ou ID exato: consulta videos.list diretamente.
    video_id = _youtube_video_id_from_text(query)
    if video_id:
        return {
            "items": _youtube_details_as_items(
                api_key, [video_id], query, expiry_hours
            ),
            "next_page_token": "",
            "prev_page_token": "",
            "mode": "video",
        }

    # Playlist: percorre os vídeos da playlist com paginação.
    playlist_id = _youtube_playlist_id_from_text(query)
    if playlist_id:
        params = {
            "part": "contentDetails,snippet",
            "playlistId": playlist_id,
            "maxResults": limit,
            "key": api_key,
        }
        if page_token:
            params["pageToken"] = page_token

        response = requests.get(
            YOUTUBE_PLAYLIST_ITEMS_URL,
            params=params,
            timeout=25,
        )
        response.raise_for_status()
        payload = response.json()
        ids = [
            str((row.get("contentDetails") or {}).get("videoId") or "")
            for row in (payload.get("items") or [])
        ]
        ids = [value for value in ids if value]

        return {
            "items": _youtube_details_as_items(
                api_key, ids, query, expiry_hours
            ),
            "next_page_token": str(payload.get("nextPageToken") or ""),
            "prev_page_token": str(payload.get("prevPageToken") or ""),
            "mode": "playlist",
        }

    # Canal exato por /channel/ID ou @handle.
    channel_id = _youtube_channel_id_from_text(query)
    handle = _youtube_handle_from_text(query)
    if not channel_id and handle:
        channel_id = _resolve_youtube_handle(api_key, handle)

    params = {
        "part": "snippet",
        "type": "video",
        "maxResults": limit,
        "key": api_key,
        "safeSearch": "moderate",
        "videoEmbeddable": "true",
    }

    if region:
        params["regionCode"] = region

    if channel_id:
        params["channelId"] = channel_id
        params["order"] = "date"
    else:
        params["q"] = query
        params["order"] = "relevance"

    if page_token:
        params["pageToken"] = page_token

    search_response = requests.get(
        YOUTUBE_SEARCH_URL,
        params=params,
        timeout=25,
    )
    search_response.raise_for_status()
    payload = search_response.json()

    ids = []
    for row in payload.get("items") or []:
        candidate = str((row.get("id") or {}).get("videoId") or "").strip()
        if candidate and candidate not in ids:
            ids.append(candidate)

    items = _youtube_details_as_items(
        api_key,
        ids,
        query,
        expiry_hours,
    )
    items.sort(
        key=lambda row: (
            int(row.get("viral_score") or 0),
            int(row.get("views") or 0),
        ),
        reverse=True,
    )

    return {
        "items": items,
        "next_page_token": str(payload.get("nextPageToken") or ""),
        "prev_page_token": str(payload.get("prevPageToken") or ""),
        "mode": "channel" if channel_id else "search",
    }


def fetch_youtube_category_seed(
    api_key: str,
    category: str,
    region: str,
    limit: int,
    expiry_hours: int,
) -> list[dict]:
    query = CATEGORY_SEED_QUERIES.get(category) or category
    published_after = (_now() - timedelta(days=7)).isoformat().replace("+00:00", "Z")
    response = requests.get(
        YOUTUBE_SEARCH_URL,
        params={
            "part": "snippet",
            "q": query,
            "type": "video",
            "order": "viewCount",
            "publishedAfter": published_after,
            "regionCode": region,
            "maxResults": max(1, min(12, int(limit or 6))),
            "safeSearch": "moderate",
            "videoEmbeddable": "true",
            "key": api_key,
        },
        timeout=25,
    )
    response.raise_for_status()
    payload = response.json()

    ids = []
    for row in payload.get("items") or []:
        candidate = str((row.get("id") or {}).get("videoId") or "").strip()
        if candidate and candidate not in ids:
            ids.append(candidate)

    items = _youtube_details_as_items(
        api_key,
        ids,
        query,
        expiry_hours,
    )
    for item in items:
        item["category"] = category
        item["traffic_text"] = "Radar automático"
        item["topic"] = query
    return items


def _balanced_limit(items: list[dict], limit: int, min_per_category: int) -> list[dict]:
    ranked = sorted(
        items,
        key=lambda row: (
            int(row.get("viral_score") or 0),
            str(row.get("created_at") or ""),
        ),
        reverse=True,
    )
    if limit <= 0:
        return []

    selected: list[dict] = []
    selected_ids: set[str] = set()

    for category in CATEGORY_ORDER:
        rows = [row for row in ranked if row.get("category") == category]
        for row in rows[:max(0, min_per_category)]:
            row_id = str(row.get("id") or id(row))
            if row_id in selected_ids:
                continue
            selected.append(row)
            selected_ids.add(row_id)
            if len(selected) >= limit:
                return selected

    for row in ranked:
        row_id = str(row.get("id") or id(row))
        if row_id in selected_ids:
            continue
        selected.append(row)
        selected_ids.add(row_id)
        if len(selected) >= limit:
            break

    return selected


def _match_topic(title: str, topics: list[dict]) -> dict | None:
    title_tokens = _tokens(title)
    if not title_tokens:
        return None
    best: tuple[int, dict] | None = None
    for topic in topics:
        overlap = len(title_tokens.intersection(_tokens(topic.get("title") or "")))
        if overlap <= 0:
            continue
        if best is None or overlap > best[0]:
            best = (overlap, topic)
    return best[1] if best else None


def _viral_score(rank: int, traffic: int, views: int = 0, published_at: str | None = None) -> int:
    rank_component = max(0.0, 38.0 - ((max(1, rank) - 1) * 1.1))
    traffic_component = min(24.0, 4.8 * (0 if traffic <= 0 else max(1.0, math.log10(traffic))))
    view_component = min(26.0, 3.8 * (0 if views <= 0 else max(1.0, math.log10(views))))
    freshness = 8.0
    if published_at:
        try:
            created = datetime.fromisoformat(str(published_at).replace("Z", "+00:00"))
            age_h = max(0.0, (_now() - created).total_seconds() / 3600)
            freshness = max(1.0, 11.0 - min(10.0, age_h / 10.0))
        except Exception:
            pass
    return int(round(max(1.0, min(99.0, rank_component + traffic_component + view_component + freshness))))


def _dedupe_key(source_type: str, source_id: str, title: str) -> str:
    if source_id:
        return f"{source_type}:{source_id}"
    compact = re.sub(r"[^a-z0-9]+", "-", _normalize(title)).strip("-")
    return f"{source_type}:{compact[:120]}"


def _extract_json(text: str) -> Any:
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


def apply_ai_curator(items: list[dict]) -> tuple[list[dict], str]:
    provider = _env("CORTAAI_AI_PROVIDER", "gemini").lower()
    key = _env("GEMINI_API_KEY")
    if provider != "gemini" or not key or not items:
        return items, "heuristic"

    model = _env("GEMINI_MODEL", "gemini-3.7-flash")
    timeout = max(10, min(120, _safe_int(_env("CORTAAI_AI_TIMEOUT", "45"), 45)))
    compact = [
        {
            "id": row["id"],
            "title": row.get("title"),
            "topic": row.get("topic"),
            "channel": row.get("channel_title"),
            "base_viral_score": row.get("viral_score"),
            "views": row.get("views"),
            "traffic": row.get("traffic_text"),
        }
        for row in items[:40]
    ]

    payload = {
        "task": "Curadoria automática da biblioteca Em Alta do CortaAI",
        "categories": ["futebol", "games", "noticias", "podcasts", "entretenimento"],
        "rules": [
            "classifique pelo assunto principal",
            "headline curta em português, sem inventar fatos",
            "quality de 0 a 100 mede potencial de interesse e clareza",
            "não dê instruções nem raciocínio, somente JSON",
        ],
        "schema": {"items": [{"id": "string", "category": "categoria", "headline": "string", "quality": 0}]},
        "items": compact,
    }

    try:
        response = requests.post(
            _env("GEMINI_API_URL", GEMINI_OPENAI_URL),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": "Você é a curadoria editorial automática do CortaAI. Retorne somente JSON válido."},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
                ],
                "temperature": 0.15,
            },
            timeout=timeout,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        parsed = _extract_json(content)
        curated = parsed.get("items") if isinstance(parsed, dict) else None
        if not isinstance(curated, list):
            raise ValueError("Curadoria sem items.")

        by_id = {str(row.get("id")): row for row in curated if isinstance(row, dict)}
        for item in items:
            row = by_id.get(str(item.get("id")))
            if not row:
                continue
            category = str(row.get("category") or "").lower().strip()
            if category in VALID_CATEGORIES:
                item["category"] = category
            headline = re.sub(r"\s+", " ", str(row.get("headline") or "")).strip()
            if headline:
                item["headline"] = headline[:120]
            try:
                quality = max(0.0, min(100.0, float(row.get("quality") or 0)))
                item["ai_quality"] = round(quality, 1)
                item["viral_score"] = int(round((float(item.get("viral_score") or 0) * 0.78) + (quality * 0.22)))
            except Exception:
                pass
            item["curator"] = f"gemini:{model}"
        return items, f"gemini:{model}"
    except Exception as exc:
        print(f"[radar] Curadoria Gemini indisponível: {exc}", flush=True)
        return items, "heuristic_fallback"


def cleanup_items(items: list[dict], settings: dict) -> tuple[list[dict], int]:
    now = _now()
    kept: list[dict] = []
    removed = 0
    for item in items:
        if item.get("status") == "used":
            kept.append(item)
            continue
        try:
            expires = datetime.fromisoformat(str(item.get("expires_at") or "").replace("Z", "+00:00"))
        except Exception:
            expires = now + timedelta(hours=settings["expiry_hours"])
        if expires <= now:
            removed += 1
            continue
        kept.append(item)

    kept.sort(key=lambda row: (int(row.get("viral_score") or 0), str(row.get("created_at") or "")), reverse=True)
    max_active = settings["max_active_items"]
    used = [row for row in kept if row.get("status") == "used"][-100:]
    active_all = [row for row in kept if row.get("status") != "used"]
    active = _balanced_limit(
        active_all,
        max_active,
        settings.get("min_items_per_category", 4),
    )
    removed += max(0, len(active_all) - len(active))
    return active + used, removed


def _make_item(
    *,
    title: str,
    category: str,
    source_type: str,
    source_id: str = "",
    source_url: str = "",
    thumbnail: str = "",
    channel_title: str = "",
    published_at: str | None = None,
    views: int = 0,
    likes: int = 0,
    comments: int = 0,
    topic: str = "",
    traffic: int = 0,
    traffic_text: str = "",
    trend_rank: int = 100,
    expiry_hours: int = 48,
) -> dict:
    now = _now()
    score = _viral_score(trend_rank, traffic, views, published_at)
    return {
        "id": str(uuid.uuid4()),
        "dedupe_key": _dedupe_key(source_type, source_id, title),
        "source_type": source_type,
        "source_id": source_id,
        "source_url": source_url,
        "title": title,
        "headline": title,
        "channel_title": channel_title,
        "thumbnail": thumbnail,
        "published_at": published_at,
        "views": views,
        "likes": likes,
        "comments": comments,
        "viral_score": score,
        "corta_score": None,
        "status": "ready",
        "trend_status": "subindo" if score >= 75 else "em_alta",
        "created_at": _iso(now),
        "updated_at": _iso(now),
        "expires_at": _iso(now + timedelta(hours=expiry_hours)),
        "used_at": None,
        "topic": topic or title,
        "category": category,
        "traffic": traffic,
        "traffic_text": traffic_text,
        "trend_rank": trend_rank,
    }


def run_cycle(trigger: str = "scheduler") -> dict:
    if not _cycle_lock.acquire(blocking=False):
        return {"ok": False, "busy": True, "message": "Radar já está executando."}

    started = _now()
    settings = load_settings()
    status = load_status()
    status.update({"state": "running", "started_at": _iso(started), "trigger": trigger, "last_error": None})
    save_status(status)

    try:
        topics = fetch_google_trends(settings["region"])
        existing = [
            row for row in load_items()
            if row.get("source_type") == "youtube"
        ]
        existing, cleaned = cleanup_items(existing, settings)
        known = {str(row.get("dedupe_key") or "") for row in existing}
        candidates: list[dict] = []

        # Google Trends é sinal de ranking/assunto. A biblioteca visível é só YouTube.
        api_key = _env("YOUTUBE_DATA_API_KEY")
        youtube_count = 0
        youtube_seed_count = 0
        youtube_seed_queries = 0
        if settings.get("youtube_enabled") and api_key:
            try:
                videos = fetch_youtube_popular(api_key, settings["region"], settings["youtube_popular_limit"])
                for index, video in enumerate(videos, start=1):
                    matched = _match_topic(video["title"], topics)
                    topic_title = str((matched or {}).get("title") or video["title"])
                    item = _make_item(
                        title=video["title"],
                        category=classify_category(f"{video['title']} {video.get('channel_title') or ''} {topic_title}"),
                        source_type="youtube",
                        source_id=video["video_id"],
                        source_url=video["source_url"],
                        thumbnail=video.get("thumbnail") or "",
                        channel_title=video.get("channel_title") or "YouTube",
                        published_at=video.get("published_at"),
                        views=int(video.get("views") or 0),
                        likes=int(video.get("likes") or 0),
                        comments=int(video.get("comments") or 0),
                        topic=topic_title,
                        traffic=int((matched or {}).get("traffic") or 0),
                        traffic_text=str((matched or {}).get("traffic_text") or ""),
                        trend_rank=int((matched or {}).get("rank") or min(50, index + 10)),
                        expiry_hours=settings["expiry_hours"],
                    )
                    if item["dedupe_key"] not in known:
                        candidates.append(item)
                        known.add(item["dedupe_key"])
                        youtube_count += 1
            except Exception as exc:
                print(f"[radar] YouTube popular indisponível: {exc}", flush=True)

            # Garante conteúdo real em todas as categorias sem repetir buscas
            # quando a biblioteca já possui o mínimo configurado.
            active_for_counts = [
                row for row in (existing + candidates)
                if row.get("status") != "used" and row.get("source_type") == "youtube"
            ]
            counts = {
                category: sum(1 for row in active_for_counts if row.get("category") == category)
                for category in CATEGORY_ORDER
            }

            for category in CATEGORY_ORDER:
                minimum = settings.get("min_items_per_category", 4)
                needed = max(0, minimum - counts.get(category, 0))
                if needed <= 0:
                    continue

                youtube_seed_queries += 1
                try:
                    seeded = fetch_youtube_category_seed(
                        api_key=api_key,
                        category=category,
                        region=settings["region"],
                        limit=max(needed, settings.get("youtube_seed_limit", 6)),
                        expiry_hours=settings["expiry_hours"],
                    )
                    for item in seeded:
                        if item["dedupe_key"] in known:
                            continue
                        candidates.append(item)
                        known.add(item["dedupe_key"])
                        youtube_count += 1
                        youtube_seed_count += 1
                        counts[category] = counts.get(category, 0) + 1
                        if counts[category] >= minimum:
                            break
                except requests.HTTPError as exc:
                    print(f"[radar] Seed YouTube {category} indisponível: {exc}", flush=True)
                    response = getattr(exc, "response", None)
                    if response is not None and response.status_code == 403:
                        break
                except Exception as exc:
                    print(f"[radar] Seed YouTube {category} indisponível: {exc}", flush=True)

        candidates.sort(key=lambda row: int(row.get("viral_score") or 0), reverse=True)
        candidates = _balanced_limit(
            candidates,
            settings["max_new_items_per_cycle"],
            settings.get("min_items_per_category", 4),
        )
        candidates, curator = apply_ai_curator(candidates)
        candidates = _balanced_limit(
            candidates,
            settings["max_new_items_per_cycle"],
            settings.get("min_items_per_category", 4),
        )

        merged, removed_after = cleanup_items(candidates + existing, settings)
        save_items(merged)
        finished = _now()
        result = {
            "ok": True,
            "busy": False,
            "state": "idle",
            "started_at": _iso(started),
            "finished_at": _iso(finished),
            "next_run_at": _iso(finished + timedelta(minutes=settings["interval_minutes"])),
            "topics_found": len(topics),
            "items_added": len(candidates),
            "youtube_items_added": youtube_count,
            "youtube_seed_items_added": youtube_seed_count,
            "youtube_seed_queries": youtube_seed_queries,
            "items_active": len([row for row in merged if row.get("status") != "used"]),
            "items_removed": cleaned + removed_after,
            "youtube_provider": "enabled" if (api_key and settings.get("youtube_enabled")) else "not_configured",
            "curator": curator,
            "last_error": None,
            "trigger": trigger,
        }
        save_status(result)
        return result
    except Exception as exc:
        failed = {
            **status,
            "ok": False,
            "state": "error",
            "finished_at": _iso(),
            "last_error": f"{type(exc).__name__}: {exc}",
        }
        save_status(failed)
        print(f"[radar] ciclo falhou: {exc}", flush=True)
        return failed
    finally:
        _cycle_lock.release()


def _scheduler_loop() -> None:
    time.sleep(2)
    while not _scheduler_stop.is_set():
        settings = load_settings()
        if settings.get("enabled"):
            status = load_status()
            last = status.get("finished_at")
            due = True
            if last:
                try:
                    finished = datetime.fromisoformat(str(last).replace("Z", "+00:00"))
                    due = _now() >= finished + timedelta(minutes=settings["interval_minutes"])
                except Exception:
                    due = True
            if due:
                run_cycle("scheduler")
        _scheduler_stop.wait(30)


def start_scheduler_once() -> None:
    global _scheduler_started
    with _scheduler_guard:
        if _scheduler_started:
            return
        _scheduler_started = True
        thread = threading.Thread(target=_scheduler_loop, name="cortaai-radar", daemon=True)
        thread.start()


@app.on_event("startup")
def _startup() -> None:
    start_scheduler_once()


@app.on_event("shutdown")
def _shutdown() -> None:
    _scheduler_stop.set()


@app.get("/health")
def health():
    return {"ok": True, "service": "cortaai-radar", "time": _iso()}



@app.get("/radar/search")
def radar_search(
    q: str = Query(..., min_length=2, max_length=500),
    limit: int = Query(default=24, ge=1, le=50),
    page_token: str = Query(default="", max_length=500),
    authorization: str | None = Header(default=None),
):
    _get_user_id(authorization)
    settings = load_settings()
    api_key = _env("YOUTUBE_DATA_API_KEY")

    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="YOUTUBE_DATA_API_KEY não configurada no Radar.",
        )

    if not settings.get("youtube_enabled"):
        raise HTTPException(
            status_code=503,
            detail="Busca do YouTube está desativada nas configurações do Radar.",
        )

    try:
        result = fetch_youtube_search(
            api_key=api_key,
            query=q,
            region=settings["region"],
            limit=limit,
            expiry_hours=settings["expiry_hours"],
            page_token=page_token,
        )
        found = result.get("items") or []
    except requests.HTTPError as exc:
        detail = str(exc)
        response = getattr(exc, "response", None)
        if response is not None:
            try:
                payload = response.json()
                detail = str(
                    (payload.get("error") or {}).get("message")
                    or response.text
                    or exc
                )
            except Exception:
                detail = str(response.text or exc)
        raise HTTPException(
            status_code=502,
            detail=f"Busca do YouTube falhou: {detail[:400]}",
        )
    except requests.RequestException as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Falha de rede ao pesquisar no YouTube: {exc}",
        )

    # Persiste os resultados encontrados na biblioteca, sem duplicar vídeos.
    existing = load_items()
    found_keys = {
        str(row.get("dedupe_key") or "")
        for row in found
    }
    active_existing = [
        row for row in existing
        if row.get("status") != "used"
        and str(row.get("dedupe_key") or "") not in found_keys
    ]
    used_existing = [
        row for row in existing
        if row.get("status") == "used"
        and str(row.get("dedupe_key") or "") not in found_keys
    ]

    merged_active = (found + active_existing)[:settings["max_active_items"]]
    save_items(merged_active + used_existing[-100:])

    return {
        "ok": True,
        "query": q,
        "items": found,
        "total": len(found),
        "next_page_token": result.get("next_page_token") or "",
        "prev_page_token": result.get("prev_page_token") or "",
        "has_more": bool(result.get("next_page_token")),
        "mode": result.get("mode") or "search",
    }


@app.get("/radar/items")
def radar_items(
    authorization: str | None = Header(default=None),
    category: str | None = Query(default=None),
    sort: str = Query(default="hot"),
    limit: int = Query(default=100, ge=1, le=200),
):
    _get_user_id(authorization)
    settings = load_settings()
    items, removed = cleanup_items(load_items(), settings)
    if removed:
        save_items(items)
    if category and category not in {"todos", "all"}:
        items = [row for row in items if row.get("category") == category]
    if sort == "new":
        items.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    elif sort == "today":
        today = _now().date()
        items = [row for row in items if str(row.get("created_at") or "")[:10] == str(today)]
        items.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    else:
        items.sort(key=lambda row: int(row.get("viral_score") or 0), reverse=True)
    return {"ok": True, "items": items[:limit], "total": len(items)}


@app.get("/radar/status")
def radar_status(authorization: str | None = Header(default=None)):
    _get_user_id(authorization)
    settings = load_settings()
    status = load_status()
    ai_enabled = _env("CORTAAI_AI_PROVIDER", "gemini").lower() == "gemini" and bool(_env("GEMINI_API_KEY"))
    return {
        "ok": True,
        "status": status,
        "settings": settings,
        "provider": {
            "google_trends": "enabled",
            "youtube": "enabled" if _env("YOUTUBE_DATA_API_KEY") and settings.get("youtube_enabled") else "not_configured",
            "curator": "gemini" if ai_enabled else "heuristic",
        },
    }


@app.post("/radar/items/{item_id}/use")
def use_item(item_id: str, authorization: str | None = Header(default=None)):
    _get_user_id(authorization)
    items = load_items()
    selected = None

    for item in items:
        if str(item.get("id")) == item_id:
            item["status"] = "used"
            item["used_at"] = _iso()
            item["updated_at"] = _iso()
            selected = item
            break

    # Esta rota é apenas bookkeeping do Radar.
    # A varredura automática pode renovar a biblioteca enquanto um vídeo
    # está sendo importado/processado. Nesse caso, marcar como usado deve
    # ser idempotente e nunca cancelar o fluxo principal do CortaAI.
    if not selected:
        return {
            "ok": True,
            "item": None,
            "already_missing": True,
            "message": "Item já não estava mais na biblioteca do Radar.",
        }

    save_items(items)
    return {
        "ok": True,
        "item": selected,
        "already_missing": False,
    }


@app.post("/radar/run")
def radar_run(authorization: str | None = Header(default=None)):
    _require_admin(authorization)
    return run_cycle("manual")


@app.post("/radar/cleanup")
def radar_cleanup(authorization: str | None = Header(default=None)):
    _require_admin(authorization)
    settings = load_settings()
    items, removed = cleanup_items(load_items(), settings)
    save_items(items)
    return {"ok": True, "removed": removed, "remaining": len(items)}


@app.put("/radar/settings")
def radar_settings(payload: RadarSettingsPayload, authorization: str | None = Header(default=None)):
    _require_admin(authorization)
    current = load_settings()
    incoming = payload.model_dump(exclude_none=True) if hasattr(payload, "model_dump") else payload.dict(exclude_none=True)
    current.update(incoming)
    return {"ok": True, "settings": save_settings(current)}
