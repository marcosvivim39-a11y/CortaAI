from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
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
    if os.name == "nt":
        return Path(r"D:\CortaAI\radar")
    return ROOT / "radar_data"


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
    "max_youtube_per_topic": 1,
}

GOOGLE_TRENDS_RSS = "https://trends.google.com/trending/rss?geo={region}"
YOUTUBE_SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
YOUTUBE_VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"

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

_store_lock = threading.RLock()
_cycle_lock = threading.Lock()
_scheduler_started = False
_scheduler_guard = threading.Lock()
_scheduler_stop = threading.Event()

app = FastAPI(title="CortaAI Radar Viral API", version="1.0.0")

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
    max_youtube_per_topic: int | None = None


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


def load_settings() -> dict:
    with _store_lock:
        raw = _read_json(SETTINGS_FILE, {})
        current = {**DEFAULT_SETTINGS, **(raw if isinstance(raw, dict) else {})}
        current["interval_minutes"] = max(15, min(1440, _safe_int(current.get("interval_minutes"), 60)))
        current["max_active_items"] = max(10, min(500, _safe_int(current.get("max_active_items"), 100)))
        current["max_new_items_per_cycle"] = max(1, min(100, _safe_int(current.get("max_new_items_per_cycle"), 24)))
        current["expiry_hours"] = max(6, min(168, _safe_int(current.get("expiry_hours"), 48)))
        current["max_youtube_per_topic"] = max(1, min(3, _safe_int(current.get("max_youtube_per_topic"), 1)))
        return current


def save_settings(settings: dict) -> dict:
    with _store_lock:
        _write_json(SETTINGS_FILE, settings)
    return settings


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
    raw = re.sub(r"[^0-9KMBkmb,.]", "", str(text or ""))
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
        headers={"User-Agent": "Mozilla/5.0 CortaAI-Radar/1.0"},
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


def _youtube_search(topic: str, api_key: str, max_results: int) -> list[dict]:
    search = requests.get(
        YOUTUBE_SEARCH_URL,
        params={
            "part": "snippet",
            "q": topic,
            "type": "video",
            "order": "viewCount",
            "maxResults": max_results,
            "regionCode": "BR",
            "relevanceLanguage": "pt",
            "key": api_key,
        },
        timeout=15,
    )
    search.raise_for_status()
    raw = search.json().get("items") or []
    ids = [str((item.get("id") or {}).get("videoId") or "") for item in raw]
    ids = [value for value in ids if value]
    if not ids:
        return []

    stats_response = requests.get(
        YOUTUBE_VIDEOS_URL,
        params={"part": "snippet,statistics,contentDetails", "id": ",".join(ids), "key": api_key},
        timeout=15,
    )
    stats_response.raise_for_status()
    details = {str(item.get("id")): item for item in (stats_response.json().get("items") or [])}

    result: list[dict] = []
    for row in raw:
        video_id = str((row.get("id") or {}).get("videoId") or "")
        detail = details.get(video_id) or {}
        snippet = detail.get("snippet") or row.get("snippet") or {}
        statistics = detail.get("statistics") or {}
        thumbnails = snippet.get("thumbnails") or {}
        thumb = (thumbnails.get("maxres") or thumbnails.get("high") or thumbnails.get("medium") or {}).get("url")
        result.append({
            "video_id": video_id,
            "title": str(snippet.get("title") or topic),
            "channel_title": str(snippet.get("channelTitle") or "YouTube"),
            "published_at": snippet.get("publishedAt"),
            "thumbnail": thumb,
            "views": _safe_int(statistics.get("viewCount"), 0),
            "likes": _safe_int(statistics.get("likeCount"), 0),
            "comments": _safe_int(statistics.get("commentCount"), 0),
            "source_url": f"https://www.youtube.com/watch?v={video_id}",
        })
    return result


def _viral_score(rank: int, traffic: int, views: int = 0, published_at: str | None = None) -> int:
    rank_component = max(0.0, 45.0 - ((max(1, rank) - 1) * 1.35))
    traffic_component = min(28.0, 6.0 * (0 if traffic <= 0 else max(1.0, __import__("math").log10(traffic))))
    view_component = min(17.0, 2.6 * (0 if views <= 0 else max(1.0, __import__("math").log10(views))))
    freshness = 7.0
    if published_at:
        try:
            created = datetime.fromisoformat(str(published_at).replace("Z", "+00:00"))
            age_h = max(0.0, (_now() - created).total_seconds() / 3600)
            freshness = max(0.0, 10.0 - min(10.0, age_h / 12.0))
        except Exception:
            pass
    return int(round(max(1.0, min(99.0, rank_component + traffic_component + view_component + freshness))))


def _dedupe_key(source_type: str, source_id: str, title: str) -> str:
    if source_id:
        return f"{source_type}:{source_id}"
    compact = re.sub(r"[^a-z0-9]+", "-", _normalize(title)).strip("-")
    return f"{source_type}:{compact[:120]}"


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
    used = [row for row in kept if row.get("status") == "used"]
    active = [row for row in kept if row.get("status") != "used"][:max_active]
    removed += max(0, len([row for row in kept if row.get("status") != "used"]) - len(active))
    return active + used[-100:], removed


def run_cycle(trigger: str = "scheduler") -> dict:
    if not _cycle_lock.acquire(blocking=False):
        return {"ok": False, "busy": True, "message": "Radar já está executando."}
    started = _now()
    settings = load_settings()
    status = load_status()
    status.update({"state": "running", "started_at": _iso(started), "trigger": trigger, "last_error": None})
    save_status(status)
    try:
        topics = fetch_google_trends(str(settings.get("region") or "BR"))
        existing = load_items()
        existing, cleaned = cleanup_items(existing, settings)
        known = {str(row.get("dedupe_key") or "") for row in existing}
        api_key = _env("YOUTUBE_DATA_API_KEY")
        new_items: list[dict] = []

        for topic in topics:
            if len(new_items) >= settings["max_new_items_per_cycle"]:
                break
            category = classify_category(topic["title"])
            base = {
                "topic": topic["title"],
                "category": category,
                "traffic": topic.get("traffic") or 0,
                "traffic_text": topic.get("traffic_text") or "",
                "trend_rank": topic.get("rank") or 100,
            }

            candidates: list[dict] = []
            if settings.get("youtube_enabled") and api_key:
                try:
                    candidates = _youtube_search(topic["title"], api_key, settings["max_youtube_per_topic"])
                except Exception as exc:
                    print(f"[radar] YouTube indisponível para {topic['title']!r}: {exc}", flush=True)

            if not candidates:
                candidates = [{
                    "video_id": "",
                    "title": topic["title"],
                    "channel_title": "Google Trends",
                    "published_at": None,
                    "thumbnail": topic.get("thumbnail") or "",
                    "views": 0,
                    "likes": 0,
                    "comments": 0,
                    "source_url": "https://trends.google.com/trending?geo=BR",
                }]

            for candidate in candidates:
                source_type = "youtube" if candidate.get("video_id") else "trend"
                key = _dedupe_key(source_type, str(candidate.get("video_id") or ""), str(candidate.get("title") or ""))
                if key in known:
                    continue
                known.add(key)
                now = _now()
                score = _viral_score(
                    int(topic.get("rank") or 100),
                    int(topic.get("traffic") or 0),
                    int(candidate.get("views") or 0),
                    candidate.get("published_at"),
                )
                new_items.append({
                    "id": str(uuid.uuid4()),
                    "dedupe_key": key,
                    "source_type": source_type,
                    "source_id": candidate.get("video_id") or "",
                    "source_url": candidate.get("source_url") or "",
                    "title": candidate.get("title") or topic["title"],
                    "headline": candidate.get("title") or topic["title"],
                    "channel_title": candidate.get("channel_title") or "",
                    "thumbnail": candidate.get("thumbnail") or topic.get("thumbnail") or "",
                    "published_at": candidate.get("published_at"),
                    "views": candidate.get("views") or 0,
                    "likes": candidate.get("likes") or 0,
                    "comments": candidate.get("comments") or 0,
                    "viral_score": score,
                    "corta_score": None,
                    "status": "ready",
                    "trend_status": "subindo" if score >= 75 else "em_alta",
                    "created_at": _iso(now),
                    "updated_at": _iso(now),
                    "expires_at": _iso(now + timedelta(hours=settings["expiry_hours"])),
                    "used_at": None,
                    **base,
                })
                if len(new_items) >= settings["max_new_items_per_cycle"]:
                    break

        merged, removed_after = cleanup_items(new_items + existing, settings)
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
            "items_added": len(new_items),
            "items_active": len([row for row in merged if row.get("status") != "used"]),
            "items_removed": cleaned + removed_after,
            "youtube_provider": "enabled" if (api_key and settings.get("youtube_enabled")) else "not_configured",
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
    return {
        "ok": True,
        "status": status,
        "settings": settings,
        "provider": {
            "google_trends": "enabled",
            "youtube": "enabled" if _env("YOUTUBE_DATA_API_KEY") and settings.get("youtube_enabled") else "not_configured",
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
    if not selected:
        raise HTTPException(status_code=404, detail="Item do Radar não encontrado.")
    save_items(items)
    return {"ok": True, "item": selected}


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
    return {"ok": True, "settings": save_settings(load_settings() | current)}
