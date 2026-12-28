# YouTube Keyword → Discord

Keyword-driven YouTube search relay using the Invidious Search API, GitHub Actions, Python and Discord webhooks. No YouTube Data API key required.

## How it works
- Each enabled keyword is searched through a public Invidious instance.
- If an instance is unavailable or rate-limits the request, the worker tries the next configured instance.
- Matching videos are sent with the plain YouTube watch URL in message content so Discord can generate its native YouTube preview/player (subject to Discord client and server embed settings).
- Video IDs are stored in `data/seen.json` to prevent duplicate posts.
- The default instance list is based on the official Invidious documentation. Public instances are community-operated and can become unavailable; failover reduces but does not eliminate this dependency.

## Important limitations
- This is not an official YouTube API integration.
- Public Invidious instances may rate-limit, block, or change availability. A run can still fail if every configured instance is unavailable.
- Search results are not guaranteed to include every result or update immediately.
- Native inline video previews are rendered by Discord, not by this bot. They may be unavailable if link embeds are disabled or the client/YouTube does not provide playback.
- GitHub Actions schedules can be delayed; the ten-minute schedule is best-effort.
- First run may send several currently visible matching results. Start with one keyword to test.

## Setup
1. Add a repository secret named `YOUTUBE_DISCORD_WEBHOOK` containing your Discord webhook URL.
2. Settings → Actions → General → Workflow permissions → select **Read and write permissions**.
3. Open `dashboard/index.html` locally in a browser. Add keywords and download the updated `config.json`.
4. Replace the repository's `config.json` with the downloaded file and commit it.
5. Actions → YouTube Keyword Relay → Run workflow.
6. Inspect logs. A successful Discord POST is logged as HTTP 204.

## Custom Invidious instances
You can optionally set `settings.invidious_instances` in `config.json` to an array of HTTPS base URLs. The worker uses this list instead of the built-in defaults. Use trusted instances and review their privacy/security posture before relying on them.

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
