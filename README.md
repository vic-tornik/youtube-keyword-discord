# YouTube Keyword → Discord

Keyword-driven YouTube search feed relay using OpenRSS search feeds, GitHub Actions, Python and Discord webhooks. No YouTube API key required.

## Important limitations
- Search feeds depend on OpenRSS (a third-party service) and YouTube search-page compatibility; this is not an official YouTube API integration.
- Search results are not guaranteed to include every result or update immediately.
- GitHub Actions schedules can be delayed; the ten-minute schedule is best-effort.
- This initial version does not enforce a strict upload-age filter; the feed provider controls which results appear.
- First run may send several currently visible matching results. Start with one keyword to test.

## Setup
1. Add a repository secret named `YOUTUBE_DISCORD_WEBHOOK` containing your Discord webhook URL.
2. Settings → Actions → General → Workflow permissions → select **Read and write permissions**.
3. Open `dashboard/index.html` locally in a browser. Add keywords and download the updated `config.json`.
4. Replace the repository's `config.json` with the downloaded file and commit it.
5. Actions → YouTube Keyword Relay → Run workflow.
6. Inspect logs. A successful Discord POST is logged as HTTP 204.

## Multiple Discord destinations
Create extra repository secrets, e.g. `ONE_PIECE_WEBHOOK`. Add each secret to the workflow `env` block using `${{ secrets.ONE_PIECE_WEBHOOK }}`, then set that keyword's `webhook_secret` to `ONE_PIECE_WEBHOOK` in config.json.

## Local validation
```bash
python -m pip install -r requirements.txt
python -m py_compile main.py
python -m json.tool config.json
python main.py
```

The dashboard edits a local JSON file; it does not directly commit to GitHub. Never place webhook URLs in config.json.
