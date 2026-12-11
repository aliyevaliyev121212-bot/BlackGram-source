# BlackGram server

FastAPI API for BlackGram. Telegram is used only as the delivery channel for one-time login codes. Internal numbers are app identifiers, not phone lines or SIMs.

## Account and login flow
1. The user opens the official BlackGram Numbers bot and chooses one of the free regions: `+1`, `+222`, or `+52`.
2. The bot calls `POST /internal/bot/register` with the authenticated Telegram user ID and private chat ID. The API creates one account per Telegram identity and returns the same number on repeat starts.
3. The user manually enters that number in BlackGram and requests a login code with `POST /v1/auth/request-code`.
4. The API generates the code, sends it directly to the user's bound Telegram chat using the bot token, and stores only a keyed hash for verification. Codes expire after five minutes and can be used once.
5. `POST /v1/auth/verify` returns a bearer token. Unknown numbers, incorrect/expired/used codes, and public self-registration are rejected.

The `+888` region is intentionally disabled and reserved for a possible future option. Do not describe these identifiers as real telephone numbers. The API must use `CODE_DELIVERY=direct` and keep `BOT_TOKEN` only in Render environment variables.

## API routes
- Authentication: `POST /v1/auth/request-code`, `POST /v1/auth/verify`, `POST /v1/auth/logout`.
- Profile: `GET/PUT /v1/me`.
- Contacts: `GET/POST /v1/contacts`.
- Messaging: `POST /v1/messages`, `GET /v1/sync?after_id=`, `GET /v1/messages?with_=`, `POST /v1/chats/{number}/read`, `GET /v1/dialogs`.
- Health: `GET /health`.
- Bot-only endpoint requires `X-Bot-Secret`: `POST /internal/bot/register`.

## Free hosting
The repository root contains `render.yaml` for a free Render web service. Use a Neon Free PostgreSQL database for persistent data; do not use SQLite on Render because free service filesystems are ephemeral.

1. Create a Neon project on its Free plan and copy its PostgreSQL connection string.
2. In Render, choose **New → Blueprint** and connect this repository. Select the `rename-blackgram` branch.
3. When prompted, set `DATABASE_URL` to the Neon connection string and `BOT_TOKEN` from BotFather. Render generates `SERVER_SECRET` and `BOT_SECRET` automatically. Copy the generated `BOT_SECRET` into the bot service's environment. Use the same `BOT_TOKEN` in both services.
4. Deploy the API. Confirm `https://YOUR-API.onrender.com/health` returns `{"ok":true}`.
5. In the separate bot Render service, set `API_BASE_URL` to the API URL (without a trailing slash) and set `BOT_SECRET` to exactly the same secret used by the API. Also set `BOT_TOKEN` from BotFather. Never paste secrets into GitHub or chat.

Neon Free has usage limits and its compute scales to zero after inactivity; the first database request can be slower. Render Free web services sleep after 15 minutes without inbound traffic and may take about a minute to wake. This is a free test/hobby setup, not guaranteed 24/7 production hosting.

## Local development
Install `server/requirements.txt`, set `DATABASE_URL`, `SERVER_SECRET`, and `BOT_SECRET`, then run `uvicorn app.main:app --app-dir server --reload`. Tests use in-memory SQLite and mocked Telegram delivery.

## Known limits
- App-side BlackGram login UI has not yet been connected to this API.
- In-memory rate limiter is intended for a single API instance.
- No E2E encryption, group chats, media delivery, or push notifications yet.
