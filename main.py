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
    STATE = {"seen": [], "delivery_timestamps_by_keyword": {}, "next_keyword_index": 0}

seen_order = list(dict.fromkeys(STATE.get("seen", [])))
seen = set(seen_order)
session = requests.Session()
session.headers.update({"User-Agent": "Mozilla/5.0 (compatible; YouTubeKeywordDiscord/4.0)", "Accept": "application/json"})
DEFAULT_INSTANCES = ["https://invidious.nerdvpn.de", "https://yt.chocolatemoo53.com", "https://invidious.tiekoetter.com"]

def log(message):
    print(message, flush=True)

def get_instances():
    configured = SETTINGS.get("invidious_instances", [])
    return [str(x).rstrip("/") for x in (configured or DEFAULT_INSTANCES) if str(x).startswith("https://")]

def normalize_video(video):
    video_id = str(video.get("videoId") or "").strip()
    if not video_id:
        return None
    published = video.get("published")
    try:
        published_text = datetime.fromtimestamp(int(published), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if published else "Unknown"
    except (TypeError, ValueError, OSError):
        published_text = "Unknown"
    return {"id":video_id,"title":html.unescape(str(video.get("title") or "YouTube video")),"link":f"https://www.youtube.com/watch?v={video_id}","author":str(video.get("author") or "YouTube"),"published":published_text,"summary":str(video.get("description") or "")}

def search_page(keyword, page, instances, start_index=0):
    errors=[]
    ordered=instances[start_index:]+instances[:start_index]
    for base in ordered:
        try:
            response=session.get(f"{base}/api/v1/search",params={"q":keyword,"type":"video","page":page},timeout=25)
            log(f"[SEARCH API] page={page} {base}: HTTP {response.status_code}")
            response.raise_for_status()
            data=response.json()
            if not isinstance(data,list):
                raise RuntimeError("Unexpected API response (expected a JSON list)")
            videos=[]
            for item in data:
                if item.get("type")!="video":
                    continue
                normalized=normalize_video(item)
                if normalized:
                    videos.append(normalized)
            log(f"[PAGE RESULTS] {keyword}: page {page} returned {len(videos)} videos")
            return videos
        except Exception as exc:
            errors.append(f"{base}: {exc}")
            log(f"[INSTANCE ERROR] page={page} {base}: {exc}")
    raise RuntimeError(f"All Invidious instances failed for page {page}. "+" | ".join(errors))

def send(webhook, keyword, entry):
    content=(f"**{entry['title'][:250]}**\n**Keyword:** {keyword}\n**Channel:** {entry['author'][:150]}\n**Published:** {entry['published']}\n{entry['link']}")
    response=session.post(webhook,json={"content":content[:2000],"allowed_mentions":{"parse":[]}},timeout=20)
    if response.status_code not in (200,204):
        raise RuntimeError(f"Discord HTTP {response.status_code}: {response.text[:250]}")
    log(f"[DISCORD] accepted HTTP {response.status_code}")

def main():
    keywords=[x for x in CONFIG.get("keywords",[]) if x.get("enabled",True) and (x.get("keyword") or "").strip()]
    instances=get_instances()
    max_pages=max(1,int(SETTINGS.get("max_search_pages_per_keyword",10)))
    max_candidates=max(1,int(SETTINGS.get("max_candidates_per_keyword",max_pages*20)))
    max_per_keyword=max(1,int(SETTINGS.get("max_videos_per_keyword_per_window",1)))
    window_minutes=max(1,int(SETTINGS.get("delivery_window_minutes",10)))
    now=time.time()
    legacy=[float(x) for x in STATE.get("delivery_timestamps",[]) if now-float(x)<window_minutes*60]
    timestamps_by_keyword=STATE.get("delivery_timestamps_by_keyword",{})
    if not isinstance(timestamps_by_keyword,dict):
        timestamps_by_keyword={}
    # Conservatively carry forward any unexpired timestamps from the former global limiter.
    for item in keywords:
        key=item["keyword"].strip()
        existing=[float(x) for x in timestamps_by_keyword.get(key,[]) if now-float(x)<window_minutes*60]
        timestamps_by_keyword[key]=sorted(set(existing+legacy))
    log("=== YouTube Keyword -> Discord ===")
    log("[SOURCE] Paginated Invidious Search API with fixed per-keyword Discord destinations")
    log(f"[CONFIG] enabled keywords={len(keywords)}; tracked={len(seen)}")
    for item in keywords:
        key=item["keyword"].strip()
        used=len(timestamps_by_keyword.get(key,[]))
        log(f"[RATE LIMIT] {key}: {used}/{max_per_keyword} videos used in rolling {window_minutes}-minute window; slots available={max(0,max_per_keyword-used)}")
    log(f"[SEARCH LIMITS] pages_per_keyword={max_pages}; candidates_per_keyword={max_candidates}")
    if not keywords:
        log("[CONFIG ERROR] No enabled keywords.")
        return

    start_index=int(STATE.get("next_keyword_index",0))%len(keywords)
    ordered_keywords=keywords[start_index:]+keywords[:start_index]
    queues=[]
    pages_fetched=candidates_scanned=duplicates=filtered=errors=missing=0

    # Scan all keywords first, then deliver round-robin so one keyword cannot monopolise the queue.
    for index,item in enumerate(ordered_keywords):
        keyword=item["keyword"].strip()
        secret_name=(item.get("webhook_secret") or "").strip()
        webhook=os.environ.get(secret_name,"").strip() if secret_name else ""
        log(f"[SEARCH] {keyword} -> secret {secret_name or '(not configured)'}")
        if not webhook and not SETTINGS.get("dry_run",False):
            missing+=1
            log(f"[SKIP] keyword={keyword}: webhook secret {secret_name!r} is missing or empty; no videos will be searched or sent for this keyword.")
            queues.append({"keyword":keyword,"webhook":"","items":[]})
            continue

        eligible=[]
        scanned_ids=set()
        keyword_pages=keyword_candidates=keyword_duplicates=keyword_filtered=0
        for page in range(1,max_pages+1):
            if keyword_candidates>=max_candidates:
                break
            try:
                videos=search_page(keyword,page,instances,(start_index+index+page-1)%max(1,len(instances)))
                pages_fetched+=1
                keyword_pages+=1
            except Exception as exc:
                errors+=1
                log(f"[SEARCH ERROR] {keyword!r} page {page}: {exc}")
                break
            if not videos:
                log(f"[PAGINATION] {keyword}: page {page} empty; stopping")
                break
            for entry in videos:
                if keyword_candidates>=max_candidates:
                    break
                video_id=entry["id"]
                if video_id in scanned_ids:
                    continue
                scanned_ids.add(video_id)
                keyword_candidates+=1
                candidates_scanned+=1
                if video_id in seen:
                    keyword_duplicates+=1
                    duplicates+=1
                    continue
                searchable_text=(entry["title"]+" "+entry["summary"]).lower()
                include=item.get("include_terms",[])
                exclude=item.get("exclude_terms",[])
                if (include and not any(str(term).lower() in searchable_text for term in include)) or any(str(term).lower() in searchable_text for term in exclude):
                    keyword_filtered+=1
                    filtered+=1
                    continue
                eligible.append(entry)
            time.sleep(float(SETTINGS.get("page_delay_seconds",1.0)))
        log(f"[KEYWORD SUMMARY] {keyword}: pages={keyword_pages}; scanned={keyword_candidates}; duplicates={keyword_duplicates}; filtered={keyword_filtered}; eligible={len(eligible)}")
        queues.append({"keyword":keyword,"webhook":webhook,"items":eligible})

    sent=0
    if SETTINGS.get("dry_run",False):
        for queue in queues:
            for entry in queue["items"][:max_per_keyword]:
                log(f"[DRY RUN] would send to {queue['keyword']} destination: {entry['title'][:120]}")
    else:
        # Every keyword gets its own independent rolling-window quota.
        for queue in queues:
            keyword=queue["keyword"]
            used=len(timestamps_by_keyword.get(keyword,[]))
            slots=max(0,max_per_keyword-used)
            if not queue["webhook"] or not queue["items"] or slots==0:
                continue
            for entry in queue["items"][:slots]:
                try:
                    send(queue["webhook"],keyword,entry)
                    sent+=1
                    timestamps_by_keyword.setdefault(keyword,[]).append(time.time())
                    seen.add(entry["id"])
                    seen_order.append(entry["id"])
                    log(f"[SENT] keyword={keyword}: {entry['title'][:120]}")
                except Exception as exc:
                    errors+=1
                    log(f"[DELIVERY ERROR] keyword={keyword}: {exc}; video not marked seen")
                time.sleep(float(SETTINGS.get("request_delay_seconds",0.5)))

    STATE["seen"]=seen_order[-5000:]
    STATE["delivery_timestamps_by_keyword"]={k:v[-max_per_keyword:] for k,v in timestamps_by_keyword.items()}
    STATE.pop("delivery_timestamps",None)
    STATE["next_keyword_index"]=(start_index+1)%len(keywords)
    STATE_PATH.write_text(json.dumps(STATE,indent=2),encoding="utf-8")
    log("=== Summary ===")
    log(f"Keywords checked: {len(keywords)}")
    log(f"Search pages fetched: {pages_fetched}")
    log(f"Candidates scanned: {candidates_scanned}")
    log(f"Duplicates skipped: {duplicates}")
    log(f"Filtered: {filtered}")
    log(f"Keywords skipped (missing webhook): {missing}")
    log(f"Messages sent this run: {sent}")
    for item in keywords:
        key=item["keyword"].strip()
        log(f"Rolling-window usage [{key}]: {len(timestamps_by_keyword.get(key,[]))}/{max_per_keyword} in {window_minutes} minutes")
    log(f"Errors: {errors}")
    log(f"Tracked video IDs: {len(STATE['seen'])}")
    if errors:
        raise SystemExit(1)

if __name__=="__main__":
    main()
