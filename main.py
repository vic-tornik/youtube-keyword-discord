import os, json, time, html
from pathlib import Path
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
    "User-Agent": "Mozilla/5.0 (compatible; YouTubeKeywordDiscord/3.0)",
    "Accept": "application/json"
})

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
    published = video.get("published")
    try:
        published_text = datetime.fromtimestamp(
            int(published), tz=timezone.utc
        ).strftime("%Y-%m-%d %H:%M UTC") if published else "Unknown"
    except (TypeError, ValueError, OSError):
        published_text = "Unknown"
    title = html.unescape(str(video.get("title") or "YouTube video"))
    return {
        "id": video_id,
        "title": title,
        "link": f"https://www.youtube.com/watch?v={video_id}",
        "author": str(video.get("author") or "YouTube"),
        "published": published_text,
        "summary": str(video.get("description") or "")
    }

def search_page(keyword, page, instances, start_index=0):
    errors = []
    ordered = instances[start_index:] + instances[:start_index]
    for base in ordered:
        try:
            response = session.get(
                f"{base}/api/v1/search",
                params={"q": keyword, "type": "video", "page": page},
                timeout=25
            )
            log(f"[SEARCH API] page={page} {base}: HTTP {response.status_code}")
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
            log(f"[PAGE RESULTS] {keyword}: page {page} returned {len(videos)} videos")
            return videos, base
        except Exception as exc:
            errors.append(f"{base}: {exc}")
            log(f"[INSTANCE ERROR] page={page} {base}: {exc}")
    raise RuntimeError(f"All Invidious instances failed for page {page}. " + " | ".join(errors))

def send(webhook, keyword, entry):
    content = (
        f"**{entry['title'][:250]}**\n"
        f"**Keyword:** {keyword}\n"
        f"**Channel:** {entry['author'][:150]}\n"
        f"**Published:** {entry['published']}\n"
        f"{entry['link']}"
    )
    response = session.post(
        webhook,
        json={"content": content[:2000], "allowed_mentions": {"parse": []}},
        timeout=20
    )
    if response.status_code not in (200, 204):
        raise RuntimeError(f"Discord HTTP {response.status_code}: {response.text[:250]}")
    log(f"[DISCORD] accepted HTTP {response.status_code}")

def main():
    keywords = CONFIG.get("keywords", [])
    instances = get_instances()
    max_pages = max(1, int(SETTINGS.get("max_search_pages_per_keyword", 10)))
    max_candidates = max(1, int(SETTINGS.get("max_candidates_per_keyword", max_pages * 20)))
    max_new = max(1, int(SETTINGS.get("max_new_videos_per_keyword", 10)))

    log("=== YouTube Keyword -> Discord ===")
    log("[SOURCE] Invidious Search API with paginated search and instance failover")
    log(f"[CONFIG] enabled keywords={sum(1 for x in keywords if x.get('enabled', True))}; tracked={len(seen)}")
    log(f"[CONFIG] instances={len(instances)}; max_pages={max_pages}; max_candidates={max_candidates}; max_new_per_keyword={max_new}")

    keywords_checked = pages_fetched = candidates_scanned = duplicates = sent = errors = filtered = missing = 0

    for index, item in enumerate(keywords):
        if not item.get("enabled", True):
            continue
        keyword = (item.get("keyword") or "").strip()
        if not keyword:
            log("[SKIP] Empty keyword")
            continue
        keywords_checked += 1
        secret_name = item.get("webhook_secret", "YOUTUBE_DISCORD_WEBHOOK")
        webhook = (os.environ.get(secret_name, "") or item.get("webhook_url", "")).strip()
        log(f"[SEARCH] {keyword}")

        if not webhook and not SETTINGS.get("dry_run", False):
            missing += 1
            log(f"[MISSING WEBHOOK] Secret {secret_name!r} is empty.")
            continue

        keyword_candidates = keyword_duplicates = keyword_sent = keyword_filtered = keyword_pages = 0
        scanned_ids = set()
        stop_search = False

        for page in range(1, max_pages + 1):
            if keyword_candidates >= max_candidates or keyword_sent >= max_new:
                break
            try:
                videos, source = search_page(
                    keyword, page, instances,
                    start_index=(index + page - 1) % max(1, len(instances))
                )
                pages_fetched += 1
                keyword_pages += 1
            except Exception as exc:
                errors += 1
                log(f"[SEARCH ERROR] {keyword!r} page {page}: {exc}")
                break

            if not videos:
                log(f"[PAGINATION] {keyword}: page {page} empty; stopping")
                break

            for entry in videos:
                if keyword_candidates >= max_candidates or keyword_sent >= max_new:
                    stop_search = True
                    break
                video_id = entry["id"]
                if video_id in scanned_ids:
                    continue
                scanned_ids.add(video_id)
                keyword_candidates += 1
                candidates_scanned += 1

                if video_id in seen:
                    keyword_duplicates += 1
                    duplicates += 1
                    continue

                searchable_text = (entry["title"] + " " + entry["summary"]).lower()
                include = item.get("include_terms", [])
                exclude = item.get("exclude_terms", [])
                if (include and not any(str(term).lower() in searchable_text for term in include)) or any(
                    str(term).lower() in searchable_text for term in exclude
                ):
                    keyword_filtered += 1
                    filtered += 1
                    continue

                if SETTINGS.get("dry_run", False):
                    log(f"[DRY RUN] would send: {entry['title'][:120]}")
                    continue

                try:
                    send(webhook, keyword, entry)
                    sent += 1
                    keyword_sent += 1
                    seen.add(video_id)
                    seen_order.append(video_id)
                    log(f"[SENT] {entry['title'][:120]}")
                except Exception as exc:
                    errors += 1
                    log(f"[DELIVERY ERROR] {exc}; video not marked seen")
                time.sleep(float(SETTINGS.get("request_delay_seconds", 0.5)))

            if stop_search:
                break
            time.sleep(float(SETTINGS.get("page_delay_seconds", 1.0)))

        log(
            f"[KEYWORD SUMMARY] {keyword}: pages={keyword_pages}; "
            f"scanned={keyword_candidates}; duplicates={keyword_duplicates}; "
            f"filtered={keyword_filtered}; sent={keyword_sent}"
        )

    STATE["seen"] = seen_order[-5000:]
    STATE_PATH.write_text(json.dumps(STATE, indent=2), encoding="utf-8")
    log("=== Summary ===")
    log(f"Keywords checked: {keywords_checked}")
    log(f"Search pages fetched: {pages_fetched}")
    log(f"Candidates scanned: {candidates_scanned}")
    log(f"Duplicates skipped: {duplicates}")
    log(f"Filtered: {filtered}")
    log(f"Missing webhook configurations: {missing}")
    log(f"Errors: {errors}")
    log(f"Messages sent: {sent}")
    log(f"Tracked video IDs: {len(STATE['seen'])}")
    if errors:
        raise SystemExit(1)

if __name__ == "__main__":
    main()
