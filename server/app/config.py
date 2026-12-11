import os

def env(name: str, default: str | None = None) -> str:
    v = os.getenv(name, default)
    if v is None:
        raise RuntimeError(f"Environment variable {name} is required")
    return v

DATABASE_URL = lambda: env("DATABASE_URL", "sqlite:///./blackgram.db")
SERVER_SECRET = lambda: env("SERVER_SECRET")          # HMAC key for codes; never commit
BOT_TOKEN = lambda: os.getenv("BOT_TOKEN", "")        # only used to deliver codes
BOT_USERNAME = lambda: os.getenv("BOT_USERNAME", "BlackGramNumbersBot")
BOT_SECRET = lambda: env("BOT_SECRET")                # shared with the bot process

CODE_TTL_SECONDS = 300      # 5 minutes
CODE_MAX_ATTEMPTS = 5
CODE_DELIVERY = lambda: env("CODE_DELIVERY", "bot")   # "bot": the bot process pulls codes; "direct": server calls Bot API
CLAIM_LEASE_SECONDS = 30
