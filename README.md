# Telegram Bot Backend

FastAPI webhook backend for a Telegram bot on Render Free, implementing `PRD.md`.

## What it does

- Receives Telegram updates over HTTPS at `POST /webhook`.
- Replies to `/start`, `/help` (including `/start@BotUsername`), and `Hi` / `Hello`.
- Ignores non-text messages, bot messages, and users outside `ALLOWED_USER_IDS`.
- Deduplicates by Telegram `update_id`.
- Returns `502` on transient Telegram failures so Telegram retries the update.
- Exposes `GET /health` for health checks.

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
3. Add environment variables: `BOT_TOKEN`, `WEBHOOK_SECRET`, and `WEBHOOK_URL=https://<service-name>.onrender.com`.
4. Add `ALLOWED_USER_IDS` if the bot should be private.
5. Deploy, then confirm `/health` returns 200.

### Register the webhook

With the same `BOT_TOKEN`, `WEBHOOK_SECRET`, and `WEBHOOK_URL` available in a shell:

```powershell
py -m app.set_webhook
```

Add `--drop-pending-updates` to discard updates queued while the service was asleep/deploying. Then send `/start` to the bot in Telegram.

If you change `WEBHOOK_PATH`, the script appends it to `WEBHOOK_URL` automatically; re-run the script after changing it.

## Security

- The bot token is read only from environment variables, is validated at startup, and is never printed. `httpx`/`httpcore` log levels are pinned to `WARNING` so outbound request URLs (which contain the token) are not logged.
- The webhook secret is compared in constant time with `secrets.compare_digest`. Requests without the correct `X-Telegram-Bot-Api-Secret-Token` receive `401`.
- `ALLOWED_USER_IDS` restricts processing to authorized users when set.
- Logs contain only update IDs and outcomes, never message text or chat IDs.
- Request bodies are capped at 64 KB, payloads are validated with Pydantic, and API docs/OpenAPI are disabled.
- Webhook registration requires an HTTPS URL. Missing or invalid configuration fails fast at startup instead of running insecurely.
- `.env` is git-ignored; keep real tokens in Render environment variables or a local ignored `.env`.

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