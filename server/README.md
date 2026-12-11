# BlackGram server

FastAPI + PostgreSQL. Telegram is used only to deliver one-time login codes.

## Flow
1. `POST /v1/auth/register {display_name}` -> internal 9-digit number + `link_url` (t.me/BlackGramNumbersBot?start=...)
2. The user opens the link; the bot calls `POST /internal/bot/link` (X-Bot-Secret) and binds the chat to the account (one-time token).
3. `POST /v1/auth/request-code {number}` -> code sent through the bot, valid 5 min, 5 attempts, rate limited.
4. `POST /v1/auth/verify {challenge_id, code}` -> bearer token (only its SHA-256 is stored).
5. Messages: `POST /v1/messages`, `GET /v1/sync?after_id=` (marks delivered), `GET /v1/messages?with_=`,
   `POST /v1/chats/{number}/read`, `GET /v1/dialogs`; profile `/v1/me`; contacts `/v1/contacts`.

## Run
    cp .env.example .env   # fill in real secrets
    docker compose up -d --build
Local tests: `pip install -r requirements.txt && pytest` (SQLite, Telegram mocked).

## Known limits
- Rate limiter is in memory (one instance); use Redis for several instances.
- No push or websocket yet: clients poll `/v1/sync`. Group chats, media, E2E encryption not implemented.
- Code delivery: by default the bot process pulls codes from `/internal/bot/outbox` (`CODE_DELIVERY=bot`); `CODE_DELIVERY=direct` makes the server call the Bot API itself.
- Docker/Caddy/Postgres files are written but have not been run.
