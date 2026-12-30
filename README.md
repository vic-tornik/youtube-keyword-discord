# YouTube Keyword → Discord

Keyword-driven YouTube search relay using the Invidious Search API, GitHub Actions, Python and Discord webhooks. No YouTube Data API key required.

## Keyword-to-channel routing

Every keyword has its own `webhook_secret` in `config.json`. The matching GitHub Actions secret contains the Discord webhook URL for that keyword's fixed destination channel. A category may also define multiple `search_terms`; the worker distributes its candidate scan budget across those queries.

All 18 configured keywords remain enabled:

- `One Piece` → `ONE_PIECE_DISCORD_WEBHOOK`
- `Omniscient Reader` → `OMNISCIENT_READER_DISCORD_WEBHOOK`
- `Harry Potter` → `HARRY_POTTER_DISCORD_WEBHOOK`
- `Marvel` → `MARVEL_DISCORD_WEBHOOK`
- `Academy Genius Blinker` → `ACADEMY_GENIUS_BLINKER_DISCORD_WEBHOOK`
- `Reverend Insanity` → `REVEREND_INSANITY_DISCORD_WEBHOOK`
- `Lord of the Mysteries` → `LORD_OF_THE_MYSTERIES_DISCORD_WEBHOOK`
- `Roblox` → `ROBLOX_DISCORD_WEBHOOK`
- `Minecraft` → `MINECRAFT_DISCORD_WEBHOOK`
- `Wuthering Waves` → `WUTHERING_WAVES_DISCORD_WEBHOOK`
- `Doraemon` → `DORAEMON_DISCORD_WEBHOOK`
- `Ben 10` → `BEN10_DISCORD_WEBHOOK`
- `Pokémon` → `POKEMON_DISCORD_WEBHOOK`
- `Tensura` → `TENSURA_DISCORD_WEBHOOK`
- `Oshi no Ko` → `OSHI_NO_KO_DISCORD_WEBHOOK`
- `Sword of Coming` → `SWORD_OF_COMING_DISCORD_WEBHOOK`
- `Power Rangers` → `POWER_RANGERS_DISCORD_WEBHOOK`
- `Short Drama` → `SHORT_DRAMA_DISCORD_WEBHOOK` (illustrated manhwa/manga/webtoon recaps and dubbed comics only; searches `manhwa recap`, `manga recap`, `webtoon recap`, `manhwa dub`, and `manga dub`)

### Missing webhook behaviour

A keyword whose configured secret is missing or empty is skipped independently. Its queue is preserved, no search or delivery is attempted for that keyword, and all other configured keywords continue. Missing webhooks do not consume delivery quota or mark videos as delivered.

Never put actual webhook URLs in configuration, source code, issues, or chat. A webhook URL grants posting access to its Discord channel.

## Persistent feed queue

The worker separates content discovery from delivery. Each keyword has an independent persistent queue stored in `data/queues.json`.

1. **Discover:** Search multiple Invidious pages when the keyword's discovery refresh is due.
2. **Filter:** Apply include/exclude terms and remove IDs already delivered or already waiting in that keyword's queue.
3. **Queue:** Sort each new discovery batch newest-first, then append it behind existing pending items. This preserves the backlog and prevents repeated refreshes from continually pushing older pending videos out of reach.
4. **Deliver:** Send the queue head when the keyword has a free rolling-window delivery slot.
5. **Acknowledge:** Remove the item from the queue and add its ID to `data/seen.json` only after Discord accepts the webhook request.
6. **Retry:** If Discord delivery fails, keep the item at the head of the queue for the next run.

The queue is not marked as delivered merely because a video was discovered. Existing pending items survive new searches and workflow restarts. Duplicate checks cover both delivered IDs and pending queue IDs.

### Queue settings

Configure these in `config.json` (the dashboard also exposes them):

- `queue_file`: persistent queue file; default `data/queues.json`.
- `queue_refill_threshold`: queue size considered low; default `10`.
- `queue_discovery_interval_minutes`: normal discovery refresh interval; default `30` minutes.
- `queue_low_refresh_interval_minutes`: minimum refresh interval while the queue is at or below the low threshold; default `20` minutes.
- `max_queue_items_per_keyword`: maximum pending videos per keyword; default `200`.

Discovery is periodic even when a queue still has pending videos, so fresh results can be appended behind the backlog. If the queue is full, the worker does not discard pending videos to make room; it logs that new results could not be queued and tries again on a later discovery pass.

## Delivery rate limit

Default behaviour:

- GitHub Actions runs the relay every 10 minutes (best-effort schedule).
- At most **1 successful video post per keyword in any rolling 60-minute window**.
- Every keyword has an independent limit. With 18 configured keywords, the theoretical maximum is 18 posts per delivery window if every keyword has a webhook and queued content.
- Delivery timestamps are persisted per keyword in `data/seen.json`; manual workflow runs cannot bypass the rolling-window limit.
- A failed Discord delivery does not consume the successful-delivery slot.

Change these values in `config.json`:

- `settings.max_videos_per_keyword_per_window`
- `settings.delivery_window_minutes` (currently `60`).

The Actions schedule is configured separately in `.github/workflows/youtube-relay.yml`. The current cron is staggered at minutes `3,13,23,33,43,53` each hour. GitHub schedule events are best-effort and may be delayed or skipped. The workflow has a 20-minute job timeout and sends a failure alert when `FEED_ALERTS_DISCORD_WEBHOOK` is configured.

## Search, retries and duplicate handling

- The worker processes discovery in rotating batches after attempting all eligible queue deliveries. By default it discovers four keywords per run, with up to three pages per keyword. This keeps search outages from blocking videos already waiting in queues.
- Each page tries the configured public Invidious instances in failover order, starting with the most responsive known instance.
- HTTP 429, HTTP 5xx and network timeouts trigger bounded retry rounds with exponential backoff. HTTP 403 is treated as an instance-level block.
- If every instance fails for a page, pagination stops for that keyword and the worker continues to the next keyword.
- Partial search outages are warnings when another page was retrieved during the run. A run fails when every attempted search fails before retrieving any page, or when a Discord delivery fails.
- Search depth is controlled by `max_search_pages_per_keyword` and `max_candidates_per_keyword`.
- Delivered IDs are retained in `data/seen.json` (up to the most recent 20,000 IDs).

Retry settings:

- `settings.invidious_retry_rounds`: additional retry rounds; default `0` to prevent a single blocked instance from consuming the run budget.
- `settings.invidious_retry_backoff_seconds`: initial retry delay; default `2` seconds, doubling each round.
- `settings.invidious_request_timeout_seconds`: per-instance request timeout; default `7` seconds.
- `settings.discovery_keywords_per_run`: rotating discovery batch size; default `4`.

Public Invidious instances are community-operated and may block, rate-limit, or become unavailable. Failover and retries reduce interruptions but cannot guarantee access to every YouTube result.

## Discord video previews

Messages include a plain YouTube watch URL so Discord can generate its native preview/player. Preview and playback are controlled by Discord and YouTube, including channel embed settings and client behaviour.

## Setup and operation

1. Add repository secrets for the Discord channels you want active. Keywords without configured secrets are skipped automatically.
2. Add `FEED_ALERTS_DISCORD_WEBHOOK` under **Settings → Secrets and variables → Actions** to receive workflow failure alerts.
3. In **Settings → Actions → General → Workflow permissions**, select **Read and write permissions** so Actions can commit `data/seen.json` and `data/queues.json`.
4. Open `dashboard/index.html` locally to edit keywords, rate limits, search depth and queue settings. Download the generated `config.json` and commit it to the repository.
5. Use **Actions → YouTube Keyword Relay → Run workflow** for a manual run. A manual run still respects the rolling-window quota.

The workflow saves queue and delivery state after every run, including when the relay step fails. Inspect the Actions logs for discovery, queue size, duplicate filtering, delivery and retry details.

## Custom Invidious instances

Optionally set `settings.invidious_instances` to an array of HTTPS base URLs. The worker uses this list instead of the built-in defaults. Use trusted instances and review their privacy/security posture.

## Local validation

```bash
python -m pip install -r requirements.txt
python -m py_compile main.py
python -m json.tool config.json
python -u main.py
```

The dashboard edits a local JSON file; it does not directly commit to GitHub. Never store webhook URLs in `config.json` or the repository.


## Independent schedule watchdog

The `External Schedule Watchdog` workflow is triggered externally by cron-job.org through GitHub's workflow-dispatch API. It checks only runs whose event is `schedule`, so manual runs and watchdog runs do not count as feed activity.

- Expected relay cadence: every 10 minutes.
- Stale/missing threshold: 25 minutes.
- It alerts through `FEED_ALERTS_DISCORD_WEBHOOK` when no scheduled run is recent, or when the latest scheduled run remains queued/in progress beyond the threshold.
- The existing relay workflow continues to alert directly when a started relay run fails.
- Repeated watchdog checks can send repeated reminders while the schedule remains unhealthy.

### cron-job.org setup

Create a cron job with the following request:

- URL: `https://api.github.com/repos/vic-tornik/youtube-keyword-discord/actions/workflows/schedule-watchdog.yml/dispatches`
- Method: `POST`
- Schedule: every 10 minutes
- Headers:
  - `Accept: application/vnd.github+json`
  - `Authorization: Bearer YOUR_FINE_GRAINED_GITHUB_TOKEN`
  - `X-GitHub-Api-Version: 2022-11-28`
  - `Content-Type: application/json`
- Request body: `{"ref":"main"}`

Create a **fine-grained personal access token** scoped to only `vic-tornik/youtube-keyword-discord`, with **Actions: Read and write** permission. GitHub requires Actions write permission to dispatch a workflow. Do not grant Contents, Administration, or other permissions. Set an expiration and rotate the token when it expires. Store it only in cron-job.org's custom Authorization header; never put it in the URL, repository, Discord, or chat.

cron-job.org supports custom headers and POST request bodies. Its execution history stores response headers and bodies, so keep the request body free of secrets and do not enable any unnecessary response logging. The GitHub token is sent only in the HTTPS Authorization header.

