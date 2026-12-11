from datetime import datetime, timezone
from sqlalchemy import (create_engine, String, Integer, BigInteger, DateTime, Boolean,
                        ForeignKey, UniqueConstraint, Index, Text)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy import inspect, text

def now() -> datetime:
    return datetime.now(timezone.utc)

class Base(DeclarativeBase):
    pass

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(16), unique=True, index=True)  # internal BlackGram number, never reused
    display_name: Mapped[str] = mapped_column(String(64))
    bio: Mapped[str] = mapped_column(String(200), default="")
    link_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tg_chat_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True)
    tg_user_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True)
    region: Mapped[str] = mapped_column(String(8), default="+1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class Challenge(Base):
    __tablename__ = "login_challenges"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    used: Mapped[bool] = mapped_column(Boolean, default=False)

class Outbox(Base):
    """Login codes waiting for the bot to deliver them. A row is deleted on delivery or expiry."""
    __tablename__ = "bot_outbox"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    code: Mapped[str] = mapped_column(String(6))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class Session(Base):
    __tablename__ = "sessions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)

class Contact(Base):
    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("owner_id", "contact_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("users.id"))

class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (UniqueConstraint("sender_id", "client_id"),
                      Index("ix_pair", "sender_id", "recipient_id", "id"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    recipient_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    client_id: Mapped[str] = mapped_column(String(64))   # idempotency key from the app
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

_engine = None
_Session = None

def init(url: str):
    global _engine, _Session
    kw = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    if url.startswith("sqlite:///:memory:"):
        from sqlalchemy.pool import StaticPool
        kw["poolclass"] = StaticPool
    _engine = create_engine(url, **kw)
    Base.metadata.create_all(_engine)
    # Safe additive migration for existing free-tier SQLite/PostgreSQL databases.
    cols = {c["name"] for c in inspect(_engine).get_columns("users")}
    with _engine.begin() as conn:
        if "tg_user_id" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN tg_user_id BIGINT"))
        if "region" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN region VARCHAR(8) DEFAULT '+1'"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_users_tg_user_id ON users (tg_user_id)"))
        if _engine.dialect.name == "postgresql":
            conn.execute(text("ALTER TABLE users ALTER COLUMN number TYPE VARCHAR(16)"))
    _Session = sessionmaker(_engine, expire_on_commit=False)

def get_db():
    with _Session() as s:
        yield s
