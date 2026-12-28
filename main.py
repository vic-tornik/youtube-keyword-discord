import os, json, time, hashlib, html
from pathlib import Path
from urllib.parse import quote
import requests, feedparser

ROOT = Path(__file__).resolve().parent
CONFIG = json.loads((ROOT / 'config.json').read_text(encoding='utf-8'))
STATE_PATH = ROOT / CONFIG.get('settings', {}).get('state_file', 'data/seen.json')
STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
try: STATE = json.loads(STATE_PATH.read_text(encoding='utf-8'))
except (OSError, json.JSONDecodeError): STATE = {'seen': []}
seen_order = list(dict.fromkeys(STATE.get('seen', [])))
seen = set(seen_order)
s = requests.Session()
s.headers.update({'User-Agent': 'Mozilla/5.0 (compatible; YouTubeKeywordDiscord/1.0)'})

def log(msg): print(msg, flush=True)
def make_feed_url(keyword):
    search_url = 'https://www.youtube.com/results?search_query=' + quote(keyword)
    return 'https://openrss.org/' + search_url

def send(webhook, keyword, entry):
    title = html.unescape(entry.get('title', 'YouTube video'))[:250]
    link = entry.get('link', '')
    author = entry.get('author', 'YouTube')
    published = entry.get('published', '')
    thumb = next((x.get('url') for x in entry.get('media_thumbnail', []) if x.get('url')), None)
    embed = {'title': title, 'url': link, 'description': f'**Keyword:** {keyword}\n**Channel:** {author}\n**Published:** {published}'[:4000], 'color': 16711680, 'footer': {'text': 'YouTube keyword feed'}}
    if thumb: embed['thumbnail'] = {'url': thumb}
    r = s.post(webhook, json={'embeds': [embed], 'allowed_mentions': {'parse': []}}, timeout=20)
    if r.status_code not in (200, 204): raise RuntimeError(f'Discord HTTP {r.status_code}: {r.text[:250]}')
    log(f'[DISCORD] accepted HTTP {r.status_code}')

def main():
    settings = CONFIG.get('settings', {})
    keywords = CONFIG.get('keywords', [])
    log('=== YouTube Keyword -> Discord ===')
    log(f'[CONFIG] enabled keywords={sum(1 for x in keywords if x.get("enabled", True))}; tracked={len(seen)}')
    sent = errors = feeds = entries_total = filtered = missing = 0
    for item in keywords:
        if not item.get('enabled', True): continue
        keyword = (item.get('keyword') or '').strip()
        if not keyword: log('[SKIP] Empty keyword'); continue
        feeds += 1
        secret_name = item.get('webhook_secret', 'YOUTUBE_DISCORD_WEBHOOK')
        webhook = (os.environ.get(secret_name, '') or item.get('webhook_url', '')).strip()
        url = make_feed_url(keyword)
        log(f'[SEARCH] {keyword}: {url}')
        try:
            response = s.get(url, timeout=30)
            log(f'[FEED] HTTP {response.status_code} for keyword {keyword!r}')
            response.raise_for_status()
            parsed = feedparser.parse(response.content)
            if parsed.bozo and not parsed.entries: raise RuntimeError(str(parsed.bozo_exception))
            entries = parsed.entries[:int(settings.get('max_results_per_keyword', 15))]
            entries_total += len(entries)
            log(f'[FEED] parsed {len(parsed.entries)} entries')
        except Exception as exc:
            errors += 1; log(f'[FEED ERROR] {keyword!r}: {exc}'); continue
        if not webhook and not settings.get('dry_run', False):
            missing += 1; log(f'[MISSING WEBHOOK] Secret {secret_name!r} is empty; configure it in GitHub Actions.'); continue
        for entry in entries:
            vid = entry.get('yt_videoid') or entry.get('id') or entry.get('link') or hashlib.sha256(entry.get('title', '').encode()).hexdigest()
            vid = str(vid).rsplit(':', 1)[-1]
            if vid in seen: continue
            text = (entry.get('title', '') + ' ' + entry.get('summary', '')).lower()
            include, exclude = item.get('include_terms', []), item.get('exclude_terms', [])
            if (include and not any(x.lower() in text for x in include)) or any(x.lower() in text for x in exclude):
                filtered += 1; continue
            if settings.get('dry_run', False): log(f'[DRY RUN] would send: {entry.get("title", "")[:120]}'); continue
            try:
                send(webhook, keyword, entry)
                sent += 1; seen.add(vid); seen_order.append(vid)
                log(f'[SENT] {entry.get("title", "")[:120]}')
            except Exception as exc:
                errors += 1; log(f'[DELIVERY ERROR] {exc}; video not marked seen')
            time.sleep(1)
    STATE['seen'] = seen_order[-5000:]
    STATE_PATH.write_text(json.dumps(STATE, indent=2), encoding='utf-8')
    log('=== Summary ===')
    log(f'Keywords checked: {feeds}')
    log(f'Feed entries retrieved: {entries_total}')
    log(f'Filtered: {filtered}')
    log(f'Missing webhook configurations: {missing}')
    log(f'Errors: {errors}')
    log(f'Messages sent: {sent}')
    log(f'Tracked video IDs: {len(STATE["seen"])}')
    if errors: raise SystemExit(1)

if __name__ == '__main__': main()
