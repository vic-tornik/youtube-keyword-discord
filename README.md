# YouTube Keyword → Discord

Keyword-driven YouTube search relay using the Invidious Search API, GitHub Actions, Python and Discord webhooks. No YouTube Data API key required.

## Keyword-to-channel routing

Every keyword has its own `webhook_secret` in `config.json`. The corresponding GitHub Actions secret contains the Discord webhook URL for that keyword's fixed destination channel.

Current routing (all 16 keywords are enabled; create only the webhook secrets you want to use):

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

### Missing webhook behaviour

A keyword whose configured secret is missing or empty is **skipped independently**. The worker logs the skipped keyword, does not search or send videos for it, and continues processing every other keyword with a valid webhook. A skipped keyword does not consume a delivery slot or mark any video as seen. You can add its repository secret later without changing the keyword list.

The bot does not choose channels dynamically. It sends a keyword's videos only to the Discord channel represented by that keyword's configured webhook secret.

## Configure Discord destinations

For each destination channel:
1. In Discord, open the channel's **Edit Channel → Integrations → Webhooks**.
2. Create or copy a webhook for that channel.
3. In GitHub, open **Settings → Secrets and variables → Actions → New repository secret**.
4. Create the exact secret name used in `config.json` and the workflow.
5. Paste the matching channel's webhook URL as the secret value.

Do not paste webhook URLs into `config.json`, source code, issues, or chat. A webhook URL grants posting access to its channel.

## Delivery rate limit

Default behaviour:
- GitHub Actions checks every 10 minutes.
- At most **1 successful video post per keyword in any rolling 10-minute window**.
- Each keyword has an independent limit. With three configured keywords, up to 3 videos total may be sent in a 10-minute window (one to each keyword's fixed channel).
- Delivery history is persisted per keyword in `data/seen.json`, so manual workflow runs cannot bypass the rolling-window limit.
- If a Discord webhook fails, that video is not marked as seen and does not consume that keyword's successful-delivery slot.

Change these values in `config.json`:
- `settings.max_videos_per_keyword_per_window`: number of successful posts allowed per keyword in the window.
- `settings.delivery_window_minutes`: rolling window length in minutes.

The Actions schedule is separately configured in `.github/workflows/youtube-relay.yml` using the cron expression. The dashboard can edit the rate-limit values, but changing the cron schedule requires editing the workflow file.

## Search, retries and duplicate handling

- The worker requests multiple Invidious search pages per keyword.
- Each page tries the configured public Invidious instances in failover order.
- HTTP 429 rate limits, HTTP 5xx server errors and network timeouts trigger bounded retry rounds with exponential backoff. HTTP 403 responses are treated as instance-level blocks and do not by themselves trigger another retry round.
- If every instance fails for a page, pagination stops for that keyword and the worker continues to the next keyword.
- A failed keyword search is reported as a warning if at least one search page was successfully retrieved elsewhere in the run. This prevents one temporarily unavailable keyword/API instance from marking otherwise productive runs as failed.
- GitHub Actions still reports failure if any Discord delivery fails, or if every attempted keyword search fails before retrieving a single page.
- It scans unique candidates and checks their video IDs against persistent `data/seen.json` history.
- Previously delivered videos are skipped.
- New videos are marked seen only after Discord accepts the webhook request.
- Duplicate IDs repeated across pages are ignored.
- Search depth is configurable through `max_search_pages_per_keyword` and `max_candidates_per_keyword`.

Retry settings in `config.json` (optional):
- `settings.invidious_retry_rounds`: additional retry rounds after the initial failover pass; default `2`.
- `settings.invidious_retry_backoff_seconds`: initial delay before retries; default `2` seconds, doubling each round.

Public Invidious instances are community-operated and may block, rate-limit, or become unavailable. Retries and instance failover reduce interruptions but cannot guarantee access to every YouTube result.

## Discord video previews

Messages include a plain YouTube watch URL so Discord can generate its native preview/player. Preview and playback are controlled by Discord and YouTube, including channel embed settings and client behaviour.

## Setup and operation

1. Add repository secrets for the channels you want active. You do not need to create all 16 immediately; keywords without a secret are skipped automatically.
2. In GitHub, open **Settings → Actions → General → Workflow permissions** and select **Read and write permissions**.
3. Open `dashboard/index.html` locally if you want to edit keywords or rate limits, then download and commit the generated `config.json`.
4. Open **Actions → YouTube Keyword Relay → Run workflow** for a manual test.
5. Inspect the logs for per-keyword routing, scanned candidates, duplicates skipped, rolling-window usage, retry warnings, and messages sent.

The workflow runs automatically every 10 minutes. GitHub Actions schedules are best-effort and can be delayed.

## Custom Invidious instances

Optionally set `settings.invidious_instances` to an array of HTTPS base URLs. The worker uses this list instead of the built-in defaults. Use trusted instances and review their privacy/security posture.

## Local validation

```bash
python -m pip install -r requirements.txt
python -m py_compile main.py
python -m json.tool config.json
python main.py
```

The dashboard edits a local JSON file; it does not directly commit to GitHub. A keyword may be added without a webhook secret name; it will be skipped until a matching secret is configured. Never store webhook URLs in the dashboard configuration or repository files.
