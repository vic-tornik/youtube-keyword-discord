# YouTube Keyword → Discord

Keyword-driven YouTube search relay using the Invidious Search API, GitHub Actions, Python and Discord webhooks. No YouTube Data API key required.

## Keyword-to-channel routing

Every keyword has its own `webhook_secret` in `config.json`. The corresponding GitHub Actions secret contains the Discord webhook URL for that keyword's fixed destination channel.

Current routing:
- `Doraemon` → `DORAEMON_DISCORD_WEBHOOK`
- `One Piece` → `ONE_PIECE_DISCORD_WEBHOOK`
- `Ben 10` → `BEN10_DISCORD_WEBHOOK`

The bot does not choose channels dynamically. It sends a keyword's videos only to the Discord channel represented by that keyword's configured webhook secret.

## Configure Discord destinations

For each destination channel:
1. In Discord, open the channel's **Edit Channel → Integrations → Webhooks**.
2. Create or copy a webhook for that channel.
3. In GitHub, open **Settings → Secrets and variables → Actions → New repository secret**.
4. Create the exact secret name used in `config.json` and the workflow:
   - `DORAEMON_DISCORD_WEBHOOK`
   - `ONE_PIECE_DISCORD_WEBHOOK`
   - `BEN10_DISCORD_WEBHOOK`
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

## Search and duplicate handling

- The worker requests multiple Invidious search pages per keyword.
- It scans unique candidates and checks their video IDs against persistent `data/seen.json` history.
- Previously delivered videos are skipped.
- New videos are marked seen only after Discord accepts the webhook request.
- Duplicate IDs repeated across pages are ignored.
- Search depth is configurable through `max_search_pages_per_keyword` and `max_candidates_per_keyword`.

Search pagination cannot guarantee access to every result shown on YouTube. Public Invidious instances are community-operated and may block, rate-limit, or become unavailable; automatic instance failover reduces but does not eliminate this dependency.

## Discord video previews

Messages include a plain YouTube watch URL so Discord can generate its native preview/player. Preview and playback are controlled by Discord and YouTube, including channel embed settings and client behaviour.

## Setup and operation

1. Add the three repository secrets listed above, each containing the webhook URL for its corresponding channel.
2. In GitHub, open **Settings → Actions → General → Workflow permissions** and select **Read and write permissions**.
3. Open `dashboard/index.html` locally if you want to edit keywords or rate limits, then download and commit the generated `config.json`.
4. Open **Actions → YouTube Keyword Relay → Run workflow** for a manual test.
5. Inspect the logs for per-keyword routing, scanned candidates, duplicates skipped, rolling-window usage, and messages sent.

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

The dashboard edits a local JSON file; it does not directly commit to GitHub. Never store webhook URLs in the dashboard configuration or repository files.
