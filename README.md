# YouTube Keyword → Discord

Keyword-driven YouTube search relay using the Invidious Search API, GitHub Actions, Python and Discord webhooks. No YouTube Data API key required.

## How it works
- Each enabled keyword is searched through the Invidious Search API.
- The worker requests multiple result pages instead of stopping after the first page.
- It checks each unique video ID against persistent history and skips duplicates.
- Unseen videos are sent to Discord, and their IDs are saved only after Discord accepts the message.
- Messages contain the plain YouTube watch URL so Discord can generate its native preview/player when embeds are allowed.
- If an Invidious instance fails or rate-limits a page request, the worker tries the other configured instances.

## Search and delivery limits
The default configuration is deliberately bounded to avoid flooding Discord:
- 10 search pages per keyword.
- Up to 200 unique candidate videos scanned per keyword (normally 20 results per page, but page sizes vary).
- Up to 10 new videos sent per keyword per run.
- 1 second between page requests and 0.5 seconds between video deliveries.

These are per-run limits, not a claim that YouTube has only this many results. Search providers may return fewer results, repeat items across pages, or omit results. The bot cannot guarantee access to every result visible on YouTube.

Change these settings in `config.json`:
- `max_search_pages_per_keyword`
- `max_candidates_per_keyword`
- `max_new_videos_per_keyword`
- `page_delay_seconds`
- `request_delay_seconds`

## Duplicate behaviour
The persistent file `data/seen.json` stores successfully delivered video IDs. A video is not marked seen if the Discord webhook rejects the message. Repeated results across pages are also deduplicated during the same run.

**Note:** The history was recently reset, so the next run can repost videos that were previously sent. With three enabled keywords and a limit of 10 new videos each, the next run may send up to 30 messages if enough unseen results are returned. Reduce `max_new_videos_per_keyword` if you want a smaller initial batch.

## Important limitations
- This is not an official YouTube API integration.
- Public Invidious instances are community-operated and may block, rate-limit, or become unavailable. Failover reduces but does not eliminate this dependency.
- Search pagination is not guaranteed to expose every YouTube result or provide chronological ordering.
- Native inline video previews are rendered by Discord, not by this bot. They depend on Discord's embed settings and client behaviour.
- GitHub Actions schedules can be delayed; the ten-minute schedule is best-effort.

## Setup
1. Add a repository secret named `YOUTUBE_DISCORD_WEBHOOK` containing your Discord webhook URL.
2. Settings → Actions → General → Workflow permissions → select **Read and write permissions**.
3. Open `dashboard/index.html` locally in a browser. Add keywords and download the updated `config.json`.
4. Replace the repository's `config.json` with the downloaded file and commit it.
5. Open Actions → YouTube Keyword Relay → Run workflow.
6. Inspect logs for pages fetched, candidates scanned, duplicates skipped, and messages sent.

## Custom Invidious instances
Optionally set `settings.invidious_instances` to an array of HTTPS base URLs. The worker uses this list instead of built-in defaults. Use trusted instances and review their privacy/security posture.

## Multiple Discord destinations
Create extra repository secrets, e.g. `ONE_PIECE_WEBHOOK`. Add each secret to the workflow `env` block using `${{ secrets.ONE_PIECE_WEBHOOK }}`, then set that keyword's `webhook_secret` to `ONE_PIECE_WEBHOOK` in config.json.

## Local validation
```bash
python -m pip install -r requirements.txt
python -m py_compile main.py
python -m json.tool config.json
python main.py
```

The dashboard edits a local JSON file; it does not directly commit to GitHub. Never put webhook URLs in config.json.
