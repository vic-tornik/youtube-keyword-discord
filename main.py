import os
import json
import time
import html
from pathlib import Path
from datetime import datetime, timezone

import requests

ROOT = Path(__file__).resolve().parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
SETTINGS = CONFIG.get("settings", {})

STATE_PATH = ROOT / SETTINGS.get("state_file", "data/seen.json")
QUEUE_PATH = ROOT / SETTINGS.get("queue_file", "data/queues.json")
STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)


def load_json(path, fallback):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, type(fallback)) else fallback
    except (OSError, json.JSONDecodeError):
        return fallback


def atomic_write_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


STATE = load_json(STATE_PATH, {
    "seen": [],
    "delivery_timestamps_by_keyword": {},
    "next_keyword_index": 0,
})
QUEUE_STATE = load_json(QUEUE_PATH, {"queues": {}, "last_discovered_at": {}})
if not isinstance(QUEUE_STATE.get("queues"), dict):
    QUEUE_STATE["queues"] = {}
if not isinstance(QUEUE_STATE.get("last_discovered_at"), dict):
    QUEUE_STATE["last_discovered_at"] = {}

seen_order = list(dict.fromkeys(str(x) for x in STATE.get("seen", []) if x))
seen = set(seen_order)
queues_by_keyword = QUEUE_STATE["queues"]
last_discovered_at = QUEUE_STATE["last_discovered_at"]

session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0 (compatible; YouTubeKeywordDiscord/5.0)",
    "Accept": "application/json",
})
DEFAULT_INSTANCES = [
    "https://yt.chocolatemoo53.com",
    "https://invidious.tiekoetter.com",
    "https://invidious.nerdvpn.de",
]


def log(message):
    print(message, flush=True)


def get_instances():
    configured = SETTINGS.get("invidious_instances", [])
    return [
        str(x).rstrip("/")
        for x in (configured or DEFAULT_INSTANCES)
        if str(x).startswith("https://")
    ]


def normalize_video(video):
    video_id = str(video.get("videoId") or "").strip()
    if not video_id:
        return None

    published = video.get("published")
    try:
        published_at = int(published) if published else 0
        published_text = (
            datetime.fromtimestamp(published_at, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            if published_at else "Unknown"
        )
    except (TypeError, ValueError, OSError, OverflowError):
        published_at = 0
        published_text = "Unknown"

    return {
        "id": video_id,
        "title": html.unescape(str(video.get("title") or "YouTube video")),
        "link": f"https://www.youtube.com/watch?v={video_id}",
        "author": str(video.get("author") or "YouTube"),
        "published": published_text,
        "published_at": published_at,
        "summary": str(video.get("description") or ""),
    }


def is_transient_error(exc):
    if isinstance(exc, (requests.exceptions.Timeout, requests.exceptions.ConnectionError)):
        return True
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    return status == 429 or (status is not None and status >= 500)


def search_page(keyword, page, instances, start_index=0):
    errors = []
    ordered = instances[start_index:] + instances[:start_index]
    retry_rounds = max(0, int(SETTINGS.get("invidious_retry_rounds", 2)))
    backoff = max(0.0, float(SETTINGS.get("invidious_retry_backoff_seconds", 2)))
    transient_seen = False

    for retry_round in range(retry_rounds + 1):
        for base in ordered:
            try:
                response = session.get(
                    f"{base}/api/v1/search",
                    params={"q": keyword, "type": "video", "page": page},
                    timeout=float(SETTINGS.get("invidious_request_timeout_seconds", 7)),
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
                return videos
            except Exception as exc:
                errors.append(f"{base}: {exc}")
                if is_transient_error(exc):
                    transient_seen = True
                log(f"[INSTANCE ERROR] page={page} {base}: {exc}")

        if not transient_seen or retry_round >= retry_rounds:
            break
        delay = backoff * (2 ** retry_round)
        if delay:
            log(
                f"[RETRY] {keyword} page {page}: transient API failure; "
                f"waiting {delay:g}s before retry round {retry_round + 1}/{retry_rounds}"
            )
            time.sleep(delay)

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
        timeout=20,
    )
    if response.status_code not in (200, 204):
        raise RuntimeError(f"Discord HTTP {response.status_code}: {response.text[:250]}")
    log(f"[DISCORD] accepted HTTP {response.status_code}")


def discover_for_keyword(item, keyword, instances, queue, queued_ids, counters):
    max_pages = max(1, int(SETTINGS.get("max_search_pages_per_keyword", 10)))
    max_candidates = max(1, int(SETTINGS.get("max_candidates_per_keyword", max_pages * 20)))
    search_terms = item.get("search_terms") or [keyword]
    search_terms = [str(term).strip() for term in search_terms if str(term).strip()]
    if not search_terms:
        search_terms = [keyword]

    eligible = []
    scanned_ids = set()
    keyword_candidates = keyword_duplicates = keyword_filtered = keyword_pages = 0

    per_query_limit = max(1, (max_candidates + len(search_terms) - 1) // len(search_terms))
    for search_term in search_terms:
        query_candidates = 0
        for page in range(1, max_pages + 1):
            if keyword_candidates >= max_candidates or query_candidates >= per_query_limit:
                break
            try:
                videos = search_page(
                    search_term,
                    page,
                    instances,
                    (counters["keyword_index"] + page - 1) % max(1, len(instances)),
                )
                counters["pages_fetched"] += 1
                keyword_pages += 1
            except Exception as exc:
                counters["search_errors"] += 1
                log(f"[SEARCH WARNING] {keyword!r} query {search_term!r} page {page}: {exc}")
                log(f"[SEARCH WARNING] Stopping this query for {keyword}; continuing with the next query.")
                break

            if not videos:
                log(f"[PAGINATION] {keyword} ({search_term}): page {page} empty; stopping query")
                break

            for entry in videos:
                if keyword_candidates >= max_candidates or query_candidates >= per_query_limit:
                    break
                video_id = entry["id"]
                if video_id in scanned_ids:
                    continue
                scanned_ids.add(video_id)
                keyword_candidates += 1
                query_candidates += 1
                counters["candidates_scanned"] += 1

                if video_id in seen or video_id in queued_ids:
                    keyword_duplicates += 1
                    counters["duplicates"] += 1
                    continue

                searchable_text = (entry["title"] + " " + entry["summary"]).lower()
                include = item.get("include_terms", [])
                exclude = item.get("exclude_terms", [])
                if (
                    (include and not any(str(term).lower() in searchable_text for term in include))
                    or any(str(term).lower() in searchable_text for term in exclude)
                ):
                    keyword_filtered += 1
                    counters["filtered"] += 1
                    continue
                eligible.append(entry)

            time.sleep(float(SETTINGS.get("page_delay_seconds", 1.0)))
        if keyword_candidates >= max_candidates:
            break

    # New discoveries are sorted newest-first, then appended behind existing
    # pending items so periodic refreshes cannot starve the older backlog.
    eligible.sort(key=lambda x: int(x.get("published_at", 0)), reverse=True)
    queue_limit = max(1, int(SETTINGS.get("max_queue_items_per_keyword", 200)))
    available = max(0, queue_limit - len(queue))
    additions = eligible[:available]
    queue.extend(additions)

    log(
        f"[DISCOVERY SUMMARY] {keyword}: queries={len(search_terms)}; pages={keyword_pages}; "
        f"scanned={keyword_candidates}; duplicates={keyword_duplicates}; filtered={keyword_filtered}; "
        f"newly_queued={len(additions)}; queue_size={len(queue)}"
    )
    if len(eligible) > len(additions):
        log(f"[QUEUE LIMIT] {keyword}: {len(eligible) - len(additions)} new results not queued (queue capacity reached).")
    return keyword_pages

def main():
    keywords = [
        x for x in CONFIG.get("keywords", [])
        if x.get("enabled", True) and (x.get("keyword") or "").strip()
    ]
    instances = get_instances()
    max_per_keyword = max(1, int(SETTINGS.get("max_videos_per_keyword_per_window", 1)))
    window_minutes = max(1, int(SETTINGS.get("delivery_window_minutes", 10)))
    refill_threshold = max(0, int(SETTINGS.get("queue_refill_threshold", 10)))
    discovery_interval = max(1, int(SETTINGS.get("queue_discovery_interval_minutes", 30)))
    discovery_batch_size = max(1, int(SETTINGS.get("discovery_keywords_per_run", 4)))
    now = time.time()

    legacy = [
        float(x) for x in STATE.get("delivery_timestamps", [])
        if now - float(x) < window_minutes * 60
    ]
    timestamps_by_keyword = STATE.get("delivery_timestamps_by_keyword", {})
    if not isinstance(timestamps_by_keyword, dict):
        timestamps_by_keyword = {}

    for item in keywords:
        key = item["keyword"].strip()
        existing = [
            float(x) for x in timestamps_by_keyword.get(key, [])
            if now - float(x) < window_minutes * 60
        ]
        timestamps_by_keyword[key] = sorted(set(existing + legacy))

    log("=== YouTube Keyword -> Discord ===")
    log("[MODE] Delivery-first; rotating bounded discovery")
    log(f"[CONFIG] enabled keywords={len(keywords)}; tracked_delivered_ids={len(seen)}")
    log(f"[DISCOVERY] batch_size={discovery_batch_size}; page_limit={max(1, int(SETTINGS.get('max_search_pages_per_keyword', 3)))}")
    if not keywords:
        log("[CONFIG ERROR] No enabled keywords.")
        return

    start_index = int(STATE.get("next_keyword_index", 0)) % len(keywords)
    ordered_keywords = keywords[start_index:] + keywords[:start_index]
    counters = {
        "pages_fetched": 0, "candidates_scanned": 0, "duplicates": 0,
        "filtered": 0, "search_errors": 0, "delivery_errors": 0,
        "missing": 0, "keyword_index": 0,
    }
    sent = 0
    active = []

    # Phase 1: sanitize every queue and deliver eligible items before doing any network discovery.
    for index, item in enumerate(ordered_keywords):
        keyword = item["keyword"].strip()
        secret_name = (item.get("webhook_secret") or "").strip()
        webhook = os.environ.get(secret_name, "").strip() if secret_name else ""
        queue = queues_by_keyword.setdefault(keyword, [])
        if not isinstance(queue, list):
            queue = []
            queues_by_keyword[keyword] = queue

        clean_queue, queued_ids = [], set()
        for entry in queue:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            video_id = str(entry["id"])
            if video_id in seen or video_id in queued_ids:
                continue
            clean_queue.append(entry)
            queued_ids.add(video_id)
        queue[:] = clean_queue
        active.append((item, keyword, webhook, queue, queued_ids))

        log(f"[KEYWORD] {keyword}: pending_queue={len(queue)}")
        if not webhook and not SETTINGS.get("dry_run", False):
            counters["missing"] += 1
            log(f"[SKIP] {keyword}: webhook secret {secret_name!r} is missing or empty; queue preserved.")
            continue
        if SETTINGS.get("dry_run", False):
            if queue:
                log(f"[DRY RUN] {keyword}: next video would be {queue[0]['title'][:120]}")
            continue

        used = len(timestamps_by_keyword.get(keyword, []))
        slots = max(0, max_per_keyword - used)
        if not queue:
            log(f"[QUEUE EMPTY] {keyword}: no queued video ready.")
            continue
        if slots <= 0:
            log(f"[RATE LIMIT] {keyword}: window full; {len(queue)} videos remain queued.")
            continue

        try:
            send(webhook, keyword, queue[0])
            entry = queue.pop(0)
            sent += 1
            timestamps_by_keyword.setdefault(keyword, []).append(time.time())
            seen.add(entry["id"])
            seen_order.append(entry["id"])
            log(f"[SENT] keyword={keyword}: {entry['title'][:120]}; remaining_queue={len(queue)}")
        except Exception as exc:
            counters["delivery_errors"] += 1
            log(f"[DELIVERY ERROR] keyword={keyword}: {exc}; item retained at queue head.")
        time.sleep(float(SETTINGS.get("request_delay_seconds", 0.2)))

    # Phase 2: refresh only a rotating batch. A slow public search endpoint can no longer
    # prevent already-queued videos from being delivered during this run.
    due_by_keyword = {}
    for item, keyword, webhook, queue, queued_ids in active:
        if not webhook and not SETTINGS.get("dry_run", False):
            continue
        last_discovery = float(last_discovered_at.get(keyword, 0) or 0)
        low_interval = max(1, int(SETTINGS.get("queue_low_refresh_interval_minutes", 20)))
        due = (
            not last_discovery
            or now - last_discovery >= discovery_interval * 60
            or (len(queue) <= refill_threshold and now - last_discovery >= low_interval * 60)
        )
        if due:
            due_by_keyword[keyword] = (item, keyword, queue, queued_ids)

    if due_by_keyword:
        cursor = int(QUEUE_STATE.get("next_discovery_keyword_index", 0)) % len(keywords)
        scan_order = keywords[cursor:] + keywords[:cursor]
        batch = []
        for candidate in scan_order:
            key = candidate["keyword"].strip()
            if key in due_by_keyword:
                batch.append(due_by_keyword[key])
                if len(batch) >= discovery_batch_size:
                    break
        log(f"[DISCOVERY PLAN] due={len(due_by_keyword)}; selected={len(batch)}; cursor={cursor}")
        for item, keyword, queue, queued_ids in batch:
            counters["keyword_index"] = keywords.index(item)
            log(f"[DISCOVERY] {keyword}: starting bounded refresh; queue_size={len(queue)}")
            try:
                discover_for_keyword(item, keyword, instances, queue, queued_ids, counters)
                last_discovered_at[keyword] = time.time()
            except Exception as exc:
                counters["search_errors"] += 1
                log(f"[DISCOVERY ERROR] {keyword}: {exc}")
        if batch:
            last_index = keywords.index(batch[-1][0])
            QUEUE_STATE["next_discovery_keyword_index"] = (last_index + 1) % len(keywords)
    else:
        log("[DISCOVERY PLAN] No keyword refresh is due.")

    STATE["seen"] = seen_order[-20000:]
    STATE["delivery_timestamps_by_keyword"] = {
        key: values[-max_per_keyword:]
        for key, values in timestamps_by_keyword.items()
    }
    STATE.pop("delivery_timestamps", None)
    STATE["next_keyword_index"] = (start_index + 1) % len(keywords)
    QUEUE_STATE["queues"] = queues_by_keyword
    QUEUE_STATE["last_discovered_at"] = last_discovered_at

    atomic_write_json(STATE_PATH, STATE)
    atomic_write_json(QUEUE_PATH, QUEUE_STATE)

    log("=== Summary ===")
    log(f"Keywords checked: {len(keywords)}")
    log(f"Discovery pages fetched: {counters['pages_fetched']}")
    log(f"Candidates scanned: {counters['candidates_scanned']}")
    log(f"Duplicates skipped: {counters['duplicates']}")
    log(f"Filtered: {counters['filtered']}")
    log(f"Keywords skipped (missing webhook): {counters['missing']}")
    log(f"Messages sent this run: {sent}")
    for item in keywords:
        key = item["keyword"].strip()
        log(f"Queue [{key}]: {len(queues_by_keyword.get(key, []))} pending")
    log(f"Search warnings: {counters['search_errors']}")
    log(f"Delivery errors: {counters['delivery_errors']}")

    if counters["delivery_errors"]:
        log("[RESULT] FAILED: one or more Discord deliveries failed; failed items remain queued.")
        raise SystemExit(1)
    if counters["search_errors"] and counters["pages_fetched"] == 0:
        log("[RESULT] FAILED: all discovery attempts failed; existing queues were still processed.")
        raise SystemExit(1)
    log("[RESULT] COMPLETED" + (" WITH WARNINGS" if counters["search_errors"] else " SUCCESS"))


if __name__ == "__main__":
    main()
