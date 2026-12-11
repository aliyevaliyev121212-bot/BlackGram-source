"""Delivers one-time codes through the BlackGram Numbers bot (Telegram Bot API).
Telegram is used ONLY as a delivery channel for codes. The token comes from the environment."""
import logging
import httpx
from . import config

# httpx logs full URLs at INFO and the Bot API URL contains the token: keep it quiet.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
log = logging.getLogger("blackgram.sender")

def send_login_code(chat_id: int, code: str) -> bool:
    token = config.BOT_TOKEN()
    if not token:
        log.error("BOT_TOKEN is not set, code not delivered")
        return False
    text = (f"Код входа BlackGram: {code}\n"
            "Действует 5 минут. Никому не сообщайте код.")
    try:
        r = httpx.post(f"https://api.telegram.org/bot{token}/sendMessage",
                       json={"chat_id": chat_id, "text": text}, timeout=10)
        return r.status_code == 200
    except httpx.HTTPError:
        log.error("Telegram delivery failed")  # never log the code or the token
        return False
