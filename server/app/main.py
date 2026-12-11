import hashlib, hmac, secrets, json
from urllib.parse import parse_qsl
from datetime import timedelta
from fastapi import FastAPI, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pathlib import Path
from pydantic import BaseModel, Field
from sqlalchemy import select, or_, and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DB
from . import config, db
from .db import User, Challenge, Session, Contact, Message, Outbox, now
from .ratelimit import limiter
from . import telegram_sender

app = FastAPI(title="BlackGram API", version="0.1.0")
sender = telegram_sender.send_login_code   # replaced in tests

@app.get("/miniapp")
def miniapp_page():
    page = Path(__file__).parent / "static" / "index.html"
    return FileResponse(page, media_type="text/html")

@app.on_event("startup")
def _startup():
    config.SERVER_SECRET(); config.BOT_SECRET()   # fail fast if secrets are missing
    db.init(config.DATABASE_URL())

def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()

def code_hash(challenge_id: str, code: str) -> str:
    return hmac.new(config.SERVER_SECRET().encode(), f"{challenge_id}:{code}".encode(), "sha256").hexdigest()

def ip(request: Request) -> str:
    return request.client.host if request.client else "?"

# ---------- auth ----------
class RegisterIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=64)

def allocate_number(s: DB, region: str) -> str:
    for _ in range(50):
        digits = 10 if region == "+1" else 9
        n = region + str(secrets.randbelow(9 * (10 ** (digits - 1))) + (10 ** (digits - 1)))
        if not s.scalar(select(User.id).where(User.number == n)):
            return n
    raise HTTPException(503, "No free number, try again")

class MiniAppIn(BaseModel):
    init_data: str = Field(min_length=1, max_length=8192)

def telegram_webapp_user(init_data: str) -> dict:
    token = config.BOT_TOKEN()
    if not token:
        raise HTTPException(503, "Mini App authentication is unavailable")
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
        supplied_hash = pairs.pop("hash")
        auth_date = int(pairs["auth_date"])
        user = json.loads(pairs["user"])
    except (ValueError, KeyError, TypeError):
        raise HTTPException(401, "Invalid Telegram Mini App data")
    data_check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret_key, data_check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, supplied_hash) or now().timestamp() - auth_date > 86400 or auth_date > now().timestamp() + 60:
        raise HTTPException(401, "Telegram session expired. Reopen the Mini App.")
    if not isinstance(user, dict) or not user.get("id"):
        raise HTTPException(401, "Telegram user is missing")
    return user

@app.post("/v1/miniapp/bootstrap")
def miniapp_bootstrap(body: MiniAppIn, s: DB = Depends(db.get_db)):
    tg = telegram_webapp_user(body.init_data)
    tg_id = int(tg["id"])
    existing = s.scalar(select(User).where(User.tg_user_id == tg_id))
    if existing:
        if existing.region == "+1" and len(existing.number) != 12:
            existing.number = allocate_number(s, "+1")
            s.commit()
        return {"number": existing.number, "region": existing.region, "display_name": existing.display_name, "existing": True}
    raise HTTPException(404, "Choose a region to create your BlackGram number")

class MiniAppRegionIn(MiniAppIn):
    region: str

@app.post("/v1/miniapp/register")
def miniapp_register(body: MiniAppRegionIn, s: DB = Depends(db.get_db)):
    tg = telegram_webapp_user(body.init_data)
    if body.region not in REGIONS:
        raise HTTPException(400, "Unsupported region")
    tg_id = int(tg["id"])
    existing = s.scalar(select(User).where(User.tg_user_id == tg_id))
    if existing:
        return {"number": existing.number, "region": existing.region, "display_name": existing.display_name, "existing": True}
    limiter.check(f"bot-reg:{tg_id}", 3, 3600)
    chat_id = tg_id
    if s.scalar(select(User.id).where(User.tg_chat_id == chat_id)):
        raise HTTPException(409, "Telegram account is already linked")
    name = (tg.get("first_name", "") + " " + tg.get("last_name", "")).strip() or "BlackGram user"
    for _ in range(5):
        user = User(number=allocate_number(s, body.region), region=body.region,
                    display_name=name[:64], tg_user_id=tg_id, tg_chat_id=chat_id)
        s.add(user)
        try:
            s.commit()
            return {"number": user.number, "region": user.region, "display_name": user.display_name, "existing": False}
        except IntegrityError:
            s.rollback()
            existing = s.scalar(select(User).where(User.tg_user_id == tg_id))
            if existing:
                return {"number": existing.number, "region": existing.region, "display_name": existing.display_name, "existing": True}
    raise HTTPException(503, "Try again")

@app.post("/v1/auth/register")
def register(body: RegisterIn):
    raise HTTPException(403, "Register through the official BlackGram bot")

class RequestCodeIn(BaseModel):
    number: str = Field(pattern=r"^(?:\+1\d{10}|\+(?:222|52)\d{9})$")

@app.post("/v1/auth/request-code")
def request_code(body: RequestCodeIn, request: Request, s: DB = Depends(db.get_db)):
    limiter.check(f"rc-ip:{ip(request)}", 20, 600)
    limiter.check(f"rc-num:{body.number}", 3, 600)
    user = s.scalar(select(User).where(User.number == body.number))
    code = f"{secrets.randbelow(1_000_000):06d}"
    cid = secrets.token_hex(16)
    ch = Challenge(id=cid, user_id=user.id if user else None, code_hash=code_hash(cid, code),
                   expires_at=now() + timedelta(seconds=config.CODE_TTL_SECONDS))
    s.add(ch); s.commit()
    if user and user.tg_chat_id:
        if config.CODE_DELIVERY() == "direct":
            sender(user.tg_chat_id, code)
        else:   # the bot process picks it up through /internal/bot/outbox
            s.add(Outbox(chat_id=user.tg_chat_id, code=code,
                         expires_at=now() + timedelta(seconds=config.CODE_TTL_SECONDS)))
            s.commit()
    # same answer for unknown / unlinked numbers: no account enumeration
    return {"challenge_id": cid, "expires_in": config.CODE_TTL_SECONDS}

class VerifyIn(BaseModel):
    challenge_id: str = Field(min_length=32, max_length=32)
    code: str = Field(pattern=r"^\d{6}$")

@app.post("/v1/auth/verify")
def verify(body: VerifyIn, request: Request, s: DB = Depends(db.get_db)):
    limiter.check(f"vf-ip:{ip(request)}", 30, 600)
    bad = HTTPException(401, "Invalid or expired code")
    ch = s.get(Challenge, body.challenge_id)
    if not ch or ch.used or not ch.user_id or ch.expires_at.replace(tzinfo=ch.expires_at.tzinfo or now().tzinfo) < now():
        raise bad
    if ch.attempts >= config.CODE_MAX_ATTEMPTS:
        raise bad
    ch.attempts += 1
    ok = hmac.compare_digest(ch.code_hash, code_hash(ch.id, body.code))
    if ok:
        ch.used = True
    s.commit()
    if not ok:
        raise bad
    token = secrets.token_urlsafe(32)
    s.add(Session(user_id=ch.user_id, token_hash=sha(token))); s.commit()
    return {"token": token}

@app.post("/v1/auth/logout")
def logout(authorization: str = Header(""), s: DB = Depends(db.get_db)):
    me = current_user(authorization, s)
    sess = s.scalar(select(Session).where(Session.token_hash == sha(authorization[7:])))
    sess.revoked = True; s.commit()
    return {"ok": True}

def current_user(authorization: str = Header(""), s: DB = Depends(db.get_db)) -> User:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Not authenticated")
    sess = s.scalar(select(Session).where(Session.token_hash == sha(authorization[7:]), Session.revoked == False))  # noqa: E712
    if not sess:
        raise HTTPException(401, "Not authenticated")
    return s.get(User, sess.user_id)

# ---------- bot link (called only by the bot process) ----------
class BotLinkIn(BaseModel):
    link_token: str
    chat_id: int

@app.post("/internal/bot/link")
def bot_link(body: BotLinkIn, x_bot_secret: str = Header(""), s: DB = Depends(db.get_db)):
    if not hmac.compare_digest(x_bot_secret, config.BOT_SECRET()):
        raise HTTPException(403, "Forbidden")
    user = s.scalar(select(User).where(User.link_token_hash == sha(body.link_token)))
    if not user:
        raise HTTPException(404, "Unknown or used link")
    if s.scalar(select(User.id).where(User.tg_chat_id == body.chat_id, User.id != user.id)):
        raise HTTPException(409, "This Telegram chat is already linked to another account")
    user.tg_chat_id = body.chat_id
    user.link_token_hash = None   # one-time
    s.commit()
    return {"number": user.number}

def bot_auth(x_bot_secret: str):
    if not hmac.compare_digest(x_bot_secret, config.BOT_SECRET()):
        raise HTTPException(403, "Forbidden")

# Supported free BlackGram regions; +888 is deliberately not issued.
REGIONS = {"+1", "+222", "+52"}

class BotRegisterIn(BaseModel):
    tg_user_id: int = Field(gt=0)
    chat_id: int = Field(gt=0)
    region: str
    display_name: str = Field(default="BlackGram user", min_length=1, max_length=64)

@app.post("/internal/bot/register")
def bot_register(body: BotRegisterIn, x_bot_secret: str = Header(""),
                 s: DB = Depends(db.get_db)):
    bot_auth(x_bot_secret)
    if body.region not in REGIONS:
        raise HTTPException(400, "Unsupported region")
    limiter.check(f"bot-reg:{body.tg_user_id}", 3, 3600)
    existing = s.scalar(select(User).where(User.tg_user_id == body.tg_user_id))
    if existing:
        if existing.tg_chat_id != body.chat_id:
            raise HTTPException(409, "Telegram identity already belongs to another chat")
        return {"number": existing.number, "region": existing.region, "existing": True}
    if s.scalar(select(User.id).where(User.tg_chat_id == body.chat_id)):
        raise HTTPException(409, "This Telegram chat already owns an account")
    for _ in range(5):
        user = User(number=allocate_number(s, body.region), region=body.region,
                    display_name=body.display_name.strip(), tg_user_id=body.tg_user_id,
                    tg_chat_id=body.chat_id)
        s.add(user)
        try:
            s.commit()
            return {"number": user.number, "region": user.region, "existing": False}
        except IntegrityError:
            s.rollback()
            existing = s.scalar(select(User).where(User.tg_user_id == body.tg_user_id))
            if existing:
                if existing.tg_chat_id != body.chat_id:
                    raise HTTPException(409, "Telegram identity already belongs to another chat")
                return {"number": existing.number, "region": existing.region, "existing": True}
    raise HTTPException(503, "Try again")

@app.get("/internal/bot/outbox")
def bot_outbox(x_bot_secret: str = Header(""), s: DB = Depends(db.get_db)):
    """Codes to deliver. Each returned row is leased for 30 s; it comes back if not acknowledged."""
    bot_auth(x_bot_secret)
    t = now()
    for o in s.scalars(select(Outbox)).all():
        if o.expires_at.replace(tzinfo=o.expires_at.tzinfo or t.tzinfo) <= t:
            s.delete(o)   # expired codes are erased
    s.commit()
    lease = t - timedelta(seconds=config.CLAIM_LEASE_SECONDS)
    rows = [o for o in s.scalars(select(Outbox).order_by(Outbox.id).limit(20)).all()
            if o.claimed_at is None or o.claimed_at.replace(tzinfo=o.claimed_at.tzinfo or t.tzinfo) < lease]
    for o in rows:
        o.claimed_at = t
    s.commit()
    return [{"id": o.id, "chat_id": o.chat_id, "code": o.code} for o in rows]

@app.post("/internal/bot/outbox/{item_id}/ack")
def bot_outbox_ack(item_id: int, x_bot_secret: str = Header(""), s: DB = Depends(db.get_db)):
    bot_auth(x_bot_secret)
    o = s.get(Outbox, item_id)
    if o:
        s.delete(o); s.commit()   # the code leaves the database once delivered
    return {"ok": True}

# ---------- profile & contacts ----------
def pub(u: User):
    return {"number": u.number, "display_name": u.display_name, "bio": u.bio}

@app.get("/v1/me")
def me(user: User = Depends(current_user)):
    return pub(user)

class ProfileIn(BaseModel):
    display_name: str | None = Field(None, min_length=1, max_length=64)
    bio: str | None = Field(None, max_length=200)

@app.put("/v1/me")
def update_me(body: ProfileIn, user: User = Depends(current_user), s: DB = Depends(db.get_db)):
    if body.display_name is not None: user.display_name = body.display_name.strip()
    if body.bio is not None: user.bio = body.bio
    s.add(user); s.commit()
    return pub(user)

def by_number(s: DB, number: str) -> User:
    u = s.scalar(select(User).where(User.number == number))
    if not u:
        raise HTTPException(404, "User not found")
    return u

@app.get("/v1/users/{number}")
def get_user(number: str, user: User = Depends(current_user), s: DB = Depends(db.get_db)):
    return pub(by_number(s, number))

class ContactIn(BaseModel):
    number: str = Field(pattern=r"^(?:\+1\d{10}|\+(?:222|52)\d{9})$")

@app.post("/v1/contacts")
def add_contact(body: ContactIn, user: User = Depends(current_user), s: DB = Depends(db.get_db)):
    other = by_number(s, body.number)
    if other.id == user.id:
        raise HTTPException(400, "Cannot add yourself")
    if not s.scalar(select(Contact.id).where(Contact.owner_id == user.id, Contact.contact_id == other.id)):
        s.add(Contact(owner_id=user.id, contact_id=other.id)); s.commit()
    return pub(other)

@app.get("/v1/contacts")
def list_contacts(user: User = Depends(current_user), s: DB = Depends(db.get_db)):
    rows = s.scalars(select(User).join(Contact, Contact.contact_id == User.id).where(Contact.owner_id == user.id)).all()
    return [pub(u) for u in rows]

# ---------- messages ----------
class SendIn(BaseModel):
    to: str = Field(pattern=r"^(?:\+1\d{10}|\+(?:222|52)\d{9})$")
    text: str = Field(min_length=1, max_length=4096)
    client_id: str = Field(min_length=1, max_length=64)

def status(m: Message) -> str:
    return "read" if m.read_at else "delivered" if m.delivered_at else "sent"

def msg(m: Message, me_id: int, number_of: dict):
    return {"id": m.id, "from": number_of[m.sender_id], "to": number_of[m.recipient_id],
            "text": m.text, "created_at": m.created_at.isoformat(), "status": status(m),
            "mine": m.sender_id == me_id}

def numbers(s: DB, msgs):
    ids = {m.sender_id for m in msgs} | {m.recipient_id for m in msgs}
    return {u.id: u.number for u in s.scalars(select(User).where(User.id.in_(ids or {0})))}

@app.post("/v1/messages")
def send(body: SendIn, user: User = Depends(current_user), s: DB = Depends(db.get_db)):
    limiter.check(f"send:{user.id}", 60, 60)
    other = by_number(s, body.to)
    existing = s.scalar(select(Message).where(Message.sender_id == user.id, Message.client_id == body.client_id))
    if existing:   # retry of the same send: idempotent
        return msg(existing, user.id, numbers(s, [existing]))
    m = Message(sender_id=user.id, recipient_id=other.id, client_id=body.client_id, text=body.text)
    s.add(m); s.commit()
    return msg(m, user.id, numbers(s, [m]))

@app.get("/v1/sync")
def sync(after_id: int = 0, limit: int = 100, user: User = Depends(current_user), s: DB = Depends(db.get_db)):
    """Incoming messages after after_id. Fetching them marks them as delivered."""
    rows = s.scalars(select(Message).where(Message.recipient_id == user.id, Message.id > after_id)
                     .order_by(Message.id).limit(min(limit, 200))).all()
    for m in rows:
        if not m.delivered_at:
            m.delivered_at = now()
    s.commit()
    nm = numbers(s, rows)
    return [msg(m, user.id, nm) for m in rows]

@app.get("/v1/messages")
def history(with_: str, before_id: int | None = None, limit: int = 50,
            user: User = Depends(current_user), s: DB = Depends(db.get_db)):
    other = by_number(s, with_)
    q = select(Message).where(or_(and_(Message.sender_id == user.id, Message.recipient_id == other.id),
                                   and_(Message.sender_id == other.id, Message.recipient_id == user.id)))
    if before_id:
        q = q.where(Message.id < before_id)
    rows = list(reversed(s.scalars(q.order_by(Message.id.desc()).limit(min(limit, 200))).all()))
    nm = numbers(s, rows)
    return [msg(m, user.id, nm) for m in rows]

class ReadIn(BaseModel):
    up_to_id: int

@app.post("/v1/chats/{number}/read")
def mark_read(number: str, body: ReadIn, user: User = Depends(current_user), s: DB = Depends(db.get_db)):
    other = by_number(s, number)
    rows = s.scalars(select(Message).where(Message.sender_id == other.id, Message.recipient_id == user.id,
                                           Message.id <= body.up_to_id, Message.read_at.is_(None))).all()
    t = now()
    for m in rows:
        m.read_at = t
        m.delivered_at = m.delivered_at or t
    s.commit()
    return {"marked": len(rows)}

@app.get("/v1/dialogs")
def dialogs(user: User = Depends(current_user), s: DB = Depends(db.get_db)):
    rows = s.scalars(select(Message).where(or_(Message.sender_id == user.id, Message.recipient_id == user.id))
                     .order_by(Message.id.desc())).all()
    seen, out = set(), []
    unread = {}
    for m in rows:
        p = m.recipient_id if m.sender_id == user.id else m.sender_id
        if m.recipient_id == user.id and not m.read_at:
            unread[p] = unread.get(p, 0) + 1
        if p not in seen:
            seen.add(p); out.append((p, m))
    nm = numbers(s, [m for _, m in out])
    users = {u.id: u for u in s.scalars(select(User).where(User.id.in_([p for p, _ in out] or [0])))}
    return [{"peer": pub(users[p]), "last_message": msg(m, user.id, nm), "unread": unread.get(p, 0)} for p, m in out]

@app.get("/health")
def health():
    return {"ok": True}
