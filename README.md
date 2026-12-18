# Telegram Bot Backend

FastAPI webhook backend for a Telegram bot on Render Free, implementing `PRD.md`.

## What it does

- Receives Telegram updates over HTTPS at `POST /webhook`.
- Replies to `/start`, `/help` (including `/start@BotUsername`), and `Hi` / `Hello`.
- Ignores non-text messages, bot messages, and users outside `ALLOWED_USER_IDS`.
- Deduplicates by Telegram `update_id`.
- Returns `502` on transient Telegram failures so Telegram retries the update.
- Exposes `GET /health` for health checks.

## How it starts working

The bot does not poll Telegram. Telegram calls your HTTPS endpoint when someone sends it a message.

```text
Telegram user -> Telegram Bot API -> HTTPS POST /webhook -> FastAPI on Render
                                                     |
                                                     +--> Telegram sendMessage --> user
```

At startup, Render runs Uvicorn and `GET /health` returns 200. You register the public HTTPS URL with Telegram once. After that, each message becomes an HTTPS POST to `/webhook` with an `X-Telegram-Bot-Api-Secret-Token` header. The app validates the secret, parses the update, checks `ALLOWED_USER_IDS`, checks for duplicate `update_id` values, sends the reply through the Telegram Bot API, and returns 200. If the send fails transiently, it returns 502 so Telegram retries; permanent errors return 200 to stop retries.

## Stack

Python 3.13, FastAPI, Uvicorn, httpx, Pydantic. `python-dotenv` is used only to load `.env` locally; Render injects environment variables directly.

## Project layout

```
app/
  config.py       environment validation and settings
  models.py       Telegram update/message schemas
  dedupe.py       update_id deduplication
  telegram.py     Telegram sendMessage client and error classification
  main.py         FastAPI app, webhook endpoint, replies
  set_webhook.py  registers the webhook with Telegram
tests/
  test_webhook.py
render.yaml       Render web service definition
requirements.txt
requirements-dev.txt
.env.example
```

## Configuration

| Variable | Required | Description |
|---|---|---|
| `BOT_TOKEN` | Yes | Telegram bot token from BotFather. Never commit it. |
| `WEBHOOK_SECRET` | Yes | Random secret sent by Telegram in `X-Telegram-Bot-Api-Secret-Token`. 32-256 chars from `A-Z a-z 0-9 _ -`. |
| `WEBHOOK_URL` | No | Public HTTPS base URL, used only by `set_webhook.py`. |
| `ALLOWED_USER_IDS` | No | Comma-separated Telegram user IDs allowed to use the bot. Empty means anyone who knows the bot can use it. |
| `WEBHOOK_PATH` | No | Webhook path, default `/webhook`. Use a random path for defense in depth. |

Generate a webhook secret:

```powershell
py -c "import secrets; print(secrets.token_urlsafe(32))"
```

## Activate it end-to-end

If your Render service is already Live and `/health` returns 200, you are at the final stage: register the webhook and test. Logs like `GET /health` 200, `POST /webhook` 200 from Telegram, and `update ... handled` mean the service is receiving updates and replies are being sent.

1. Keep the token private. If it was shared in chat, a screenshot, or a commit, revoke it in BotFather with `/revoke` and use the new token.
2. Generate `WEBHOOK_SECRET` if you do not have one (command above).
3. In Render, open the service's **Environment Variables** and set:
   - `BOT_TOKEN` = current token
   - `WEBHOOK_SECRET` = the same secret used locally
   - `ALLOWED_USER_IDS` = `802433819` (your numeric account ID; add more as a comma-separated list if needed)

   Save and redeploy if the service is already running. `WEBHOOK_URL` is not read by the app; you only need it locally in step 5.

   `ALLOWED_USER_IDS` takes your Telegram account ID, not the `update_id` shown in logs. If `802433819` came from a log line, verify it with `@userinfobot` before using it.

4. Open `https://<service>/health` in a browser or run:

   ```powershell
   Invoke-RestMethod https://<service>/health
   ```

   It must return `status ok`.

5. Register the webhook from `C:\web\telegram-bot`. Put the token, secret, and URL in `.env` (or export them in PowerShell); the script loads `.env` automatically:

   ```powershell
   BOT_TOKEN=<token>
   WEBHOOK_SECRET=<secret>
   WEBHOOK_URL=https://<service>.onrender.com
   ```

   Then run:

   ```powershell
   py -m app.set_webhook
   ```

   Expected: `Webhook registered: https://<service>.onrender.com/webhook`. Add `--drop-pending-updates` to clear queued updates.

6. Send `/start`, then `Hi`, to `t.me/ayush0512_n8n_bot`. You should get the welcome message and `Hello!`.

If the service is not deployed yet, complete steps 1-4 on Render first, then continue at step 5.

## Local run

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

Fill `BOT_TOKEN` and `WEBHOOK_SECRET` in `.env`, then:

```powershell
py -m pytest -q
uvicorn app.main:app --reload
```

Health check: <http://127.0.0.1:8000/health>

A local server cannot receive Telegram webhooks without a public HTTPS URL. Use the test suite for local verification, or deploy to Render first and register the webhook there.

## Deploy on Render

### Option A: Blueprint

1. Push this repository to GitHub (ensure `.env` is not included).
2. In Render, create a new Web Service from the repository and use `render.yaml`, or create it manually with:
   - Build: `pip install -r requirements.txt`
   - Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - Health check path: `/health`
3. Add environment variables: `BOT_TOKEN`, `WEBHOOK_SECRET`, and, if private, `ALLOWED_USER_IDS` (for example `802433819`). `WEBHOOK_URL` is not read by the app; set it locally when registering the webhook.
4. Deploy, then confirm `/health` returns 200.

### Register the webhook

With the same `BOT_TOKEN`, `WEBHOOK_SECRET`, and `WEBHOOK_URL` available in a shell:

```powershell
py -m app.set_webhook
```

Add `--drop-pending-updates` to discard updates queued while the service was asleep/deploying. Then send `/start` to the bot in Telegram.

If you change `WEBHOOK_PATH`, the script appends it to `WEBHOOK_URL` automatically; re-run the script after changing it.

## Log reference

The application logs update IDs and outcomes, never message text or chat IDs. Uvicorn's access log also includes the source IP.

| Log line | Meaning | What to do |
|---|---|---|
| `GET /health ... 200 OK` | The service is reachable. This is not a bot reply. | Continue if testing deployment. |
| `POST /webhook ... 200 OK` from Telegram's IP | Telegram delivered an update. | Check the following `update` line. |
| `update <id> handled` | The update was allowed, not a duplicate, and the reply was sent successfully. | Confirm the reply in the Telegram chat. |
| `update <id> ignored: duplicate` | The same update was already processed. | No action; this prevents duplicate replies. |
| `update <id> ignored: user not allowed` | The sender is not in `ALLOWED_USER_IDS`. | Add their numeric ID or leave the variable empty for an open bot. |
| `webhook rejected: invalid secret token` | The request did not include the correct secret (HTTP 401). | Make sure Render and local `.env` use the same `WEBHOOK_SECRET`. |
| `update <id> failed transiently` | Telegram was unreachable or rate-limited (HTTP 502). | Telegram should retry; check logs and Telegram status. |
| `update <id> rejected by telegram` | Telegram permanently rejected the send (for example, the user blocked the bot). | No retry; check the bot/chat status. |

If you see no `POST /webhook` lines when messaging the bot, the webhook is probably not registered or the URL is wrong. Re-run `py -m app.set_webhook` and compare the printed URL with the Render service URL. If you see `401` but the webhook is registered, the secret differs between environments.

Note: the number after `update` is a Telegram `update_id`, not your user ID. Your user ID is the numeric ID of your Telegram account.

## Common failures

- Render service never becomes Live or exits during startup: check the logs for `ConfigError`; `BOT_TOKEN` and `WEBHOOK_SECRET` are required, and the secret must be 32-256 characters from `A-Z a-z 0-9 _ -`.
- `/health` returns 500/502: the app is not running correctly; read the Render logs.
- `set_webhook` reports Telegram rejected the request: check that the token is valid and not revoked, that `WEBHOOK_URL` is HTTPS, and that the secret matches Render.
- The bot does not reply to you: confirm your numeric user ID is in `ALLOWED_USER_IDS`, and send `/start` to the correct bot.
- Render Free slept: the first request may take a few seconds to wake the service; Telegram retries unsuccessful deliveries.

## Security

- The bot token is read only from environment variables, is validated at startup, and is never printed. `httpx`/`httpcore` log levels are pinned to `WARNING` so outbound request URLs (which contain the token) are not logged.
- The webhook secret is compared in constant time with `secrets.compare_digest`. Requests without the correct `X-Telegram-Bot-Api-Secret-Token` receive `401`.
- `ALLOWED_USER_IDS` restricts processing to authorized users when set.
- Logs contain only update IDs and outcomes, never message text or chat IDs.
- Request bodies are capped at 64 KB, payloads are validated with Pydantic, and API docs/OpenAPI are disabled.
- Webhook registration requires an HTTPS URL. Missing or invalid configuration fails fast at startup instead of running insecurely.
- `.env` is git-ignored; keep real tokens in Render environment variables or a local ignored `.env`.
- If a bot token has been shared in chat, a screenshot, or a commit, revoke it in BotFather (`/revoke`) and update the environment variable rather than trying to keep it private.

## Behavior and limits

- Duplicate `update_id` protection is in-memory and resets on sleep/restart. Render Free has ephemeral storage, so a duplicate arriving after a restart could receive a second reply. Strict cross-restart deduplication requires Redis or a database (future scope).
- Render Free sleeps after inactivity. Cold-start delays mean Telegram delivery is not immediate, and Telegram retries unsuccessful deliveries for up to 24 hours; timing is not guaranteed (PRD section 6).
- Permanent Telegram errors (for example, the user blocked the bot) are acknowledged with `200` to stop retries. Transient errors return `502` so Telegram retries.
- Only `message` updates are handled; edited messages, callbacks, and other update types are acknowledged without a reply.

## Tests

```powershell
py -m pytest -q
```

Covers secret validation, command replies, duplicate suppression, non-text/bot/blocked-user handling, malformed JSON, oversized bodies, and transient retry semantics.