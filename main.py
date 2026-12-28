import os, json, time, hashlib, html
from pathlib import Path
from urllib.parse import quote
from datetime import datetime, timezone
import requests

ROOT = Path(__file__).resolve().parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
SETTINGS = CONFIG.get("settings", {})
STATE_PATH = ROOT / SETTINGS.get("state_file", "data/seen.json")
STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
try:
    STATE = json.loads(STATE_PATH.read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError):
    STATE = {"seen": []}

seen_order = list(dict.fromkeys(STATE.get("seen", [])))
seen = set(seen_order)
session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0 (compatible; YouTubeKeywordDiscord/2.0)",
    "Accept": "application/json"
})

# Public instances listed by the official Invidious documentation.
# Instances can become unavailable; the worker automatically fails over.
DEFAULT_INSTANCES = [
    "https://invidious.nerdvpn.de",
    "https://yt.chocolatemoo53.com",
    "https://invidious.tiekoetter.com"
]

def log(message):
    print(message, flush=True)

def get_instances():
    configured = SETTINGS.get("invidious_instances", [])
    instances = configured if configured else DEFAULT_INSTANCES
    return [str(x).rstrip("/") for x in instances if str(x).startswith("https://")]

def normalize_video(video):
    video_id = str(video.get("videoId") or "").strip()
    if not video_id:
        return None
    thumbnails = video.get("videoThumbnails") or []
    thumb = None
    if thumbnails:
        thumb = max(
            (x for x in thumbnails if x.get("url")),
            key=lambda x: int(x.get("width") or 0),
            default={}
        ).get("url")
    published = video.get("published")
    published_text = datetime.fromtimestamp(
        int(published), tz=timezone.utc
    ).strftime("%Y-%m-%d %H:%M UTC") if published else "Unknown"
    title = html.unescape(str(video.get("title") or "YouTube video"))
    author = str(video.get("author") or "YouTube")
    description = str(video.get("description") or "")
    return {
        "id": video_id,
        "title": title,
        "link": f"https://www.youtube.com/watch?v={video_id}",
        "author": author,
        "published": published_text,
        "summary": description,
        "thumbnail": thumb
    }

def search_videos(keyword, instances, start_index=0):
    errors = []
    ordered = instances[start_index:] + instances[:start_index]
    for base in ordered:
        url = f"{base}/api/v1/search"
        try:
            response = session.get(
                url,
                params={"q": keyword, "type": "video", "page": 1},
                timeout=25
            )
            log(f"[SEARCH API] {base}: HTTP {response.status_code}")
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, list):
                raise RuntimeError("Unexpected API response (expected a JSON list)")
            videos = []
            for item in data:
                if item.get("type") != "video":
                    continue
                normalized = normalize_video(item)
                if normalized:
                    videos.append(normalized)
            log(f"[SEARCH API] {base}: {len(videos)} video results")
            return videos, base
        except Exception as exc:
            errors.append(f"{base}: {exc}")
            log(f"[INSTANCE ERROR] {base}: {exc}")
    raise RuntimeError("All Invidious instances failed. " + " | ".join(errors))

def send(webhook, keyword, entry):
    embed = {
        "title": entry["title"][:250],
        "url": entry["link"],
        "description": (
            f"**Keyword:** {keyword}\n"
            f"**Channel:** {entry['author']}\n"
            f"**Published:** {entry['published']}"
        )[:4000],
        "color": 16711680,
        "footer": {"text": "YouTube keyword feed"}
    }
    if entry.get("thumbnail"):
        embed["thumbnail"] = {"url": entry["thumbnail"]}
    response = session.post(
        webhook,
        json={"embeds": [embed], "allowed_mentions": {"parse": []}},
        timeout=20
    )
    if response.status_code not in (200, 204):
        raise RuntimeError(f"Discord HTTP {response.status_code}: {response.text[:250]}")
    log(f"[DISCORD] accepted HTTP {response.status_code}")

def main():
    keywords = CONFIG.get("keywords", [])
    instances = get_instances()
    log("=== YouTube Keyword -> Discord ===")
    log("[SOURCE] Invidious Search API with automatic instance failover")
    log(f"[CONFIG] enabled keywords={sum(1 for x in keywords if x.get('enabled', True))}; tracked={len(seen)}")
    log(f"[CONFIG] available instance endpoints={len(instances)}")
    sent = errors = feeds = entries_total = filtered = missing = 0

    for index, item in enumerate(keywords):
        if not item.get("enabled", True):
            continue
        keyword = (item.get("keyword") or "").strip()
        if not keyword:
            log("[SKIP] Empty keyword")
            continue
        feeds += 1
        secret_name = item.get("webhook_secret", "YOUTUBE_DISCORD_WEBHOOK")
        webhook = (os.environ.get(secret_name, "") or item.get("webhook_url", "")).strip()
        log(f"[SEARCH] {keyword}")

        try:
            videos, source = search_videos(
                keyword, instances, start_index=index % max(1, len(instances))
            )
            videos = videos[:int(SETTINGS.get("max_results_per_keyword", 15))]
            entries_total += len(videos)
            log(f"[RESULTS] {keyword}: {len(videos)} videos via {source}")
        except Exception as exc:
            errors += 1
            log(f"[SEARCH ERROR] {keyword!r}: {exc}")
            continue

        if not webhook and not SETTINGS.get("dry_run", False):
            missing += 1
            log(f"[MISSING WEBHOOK] Secret {secret_name!r} is empty.")
            continue

        for entry in videos:
            video_id = entry["id"]
            if video_id in seen:
                continue
            searchable_text = (entry["title"] + " " + entry["summary"]).lower()
            include = item.get("include_terms", [])
            exclude = item.get("exclude_terms", [])
            if (include and not any(str(term).lower() in searchable_text for term in include)) or any(
                str(term).lower() in searchable_text for term in exclude
            ):
                filtered += 1
                continue
            if SETTINGS.get("dry_run", False):
                log(f"[DRY RUN] would send: {entry['title'][:120]}")
                continue
            try:
                send(webhook, keyword, entry)
                sent += 1
                seen.add(video_id)
                seen_order.append(video_id)
                log(f"[SENT] {entry['title'][:120]}")
            except Exception as exc:
                errors += 1
                log(f"[DELIVERY ERROR] {exc}; video not marked seen")
            time.sleep(1)

    STATE["seen"] = seen_order[-5000:]
    STATE_PATH.write_text(json.dumps(STATE, indent=2), encoding="utf-8")
    log("=== Summary ===")
    log(f"Keywords checked: {feeds}")
    log(f"Feed entries retrieved: {entries_total}")
    log(f"Filtered: {filtered}")
    log(f"Missing webhook configurations: {missing}")
    log(f"Errors: {errors}")
    log(f"Messages sent: {sent}")
    log(f"Tracked video IDs: {len(STATE['seen'])}")
    if errors:
        raise SystemExit(1)

if __name__ == "__main__":
    main()
