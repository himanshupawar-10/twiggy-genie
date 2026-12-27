"""What Genie remembers about a chat. Orders and carts are not here: those belong to commerce."""

from datetime import datetime, timedelta

from sqlalchemy import JSON, DateTime, ForeignKey, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from twiggy.commerce.models import new_id, now
from twiggy.db import Base

DAILY_MESSAGES = 100  # per user
DAILY_MESSAGES_ALL = 2000  # for the whole site, so many new accounts cannot run up the AI bill
LEASE = timedelta(seconds=60)


class Chat(Base):
    __tablename__ = "chats"

    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Older messages are folded into the summary, up to and including this entry.
    summary: Mapped[str] = mapped_column(default="")
    summary_upto: Mapped[int] = mapped_column(default=0)
    # The preview waiting for a yes: {"confirmation_id", "shown_at_entry"}.
    awaiting: Mapped[dict | None] = mapped_column(JSON)
    # While Genie is working this is in the future. It runs out by itself if a server dies mid-turn.
    working_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Entry(Base):
    """One thing that happened in a chat: a user message, a Genie message, a tool call or its result."""

    __tablename__ = "chat_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[str] = mapped_column(ForeignKey("chats.id"), index=True)
    kind: Mapped[str]  # user, genie, call or result; "heard" only counts a recording that was turned into text
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


def new_chat(db: Session, user_id: str) -> Chat:
    chat = Chat(user_id=user_id, created_at=now(), summary="", summary_upto=0)
    db.add(chat)
    db.flush()
    return chat


def latest_chat(db: Session, user_id: str) -> Chat:
    return db.scalar(select(Chat).where(Chat.user_id == user_id).order_by(Chat.created_at.desc()).limit(1)) \
        or new_chat(db, user_id)


def own_chat(db: Session, user_id: str, chat_id: str) -> Chat | None:
    return db.scalar(select(Chat).where(Chat.id == chat_id, Chat.user_id == user_id).with_for_update())


def add_entry(db: Session, chat_id: str, kind: str, data: dict) -> int:
    entry = Entry(chat_id=chat_id, kind=kind, data=data)
    db.add(entry)
    db.flush()
    return entry.id


def entries(db: Session, chat_id: str, after: int = 0) -> list[Entry]:
    return list(db.scalars(select(Entry).where(Entry.chat_id == chat_id, Entry.id > after).order_by(Entry.id)))


def limit_reached(db: Session, user_id: str, kind: str = "user") -> bool:
    today = select(func.count()).select_from(Entry).join(Chat).where(
        Entry.kind == kind, Entry.created_at > now() - timedelta(days=1))
    return (db.scalar(today.where(Chat.user_id == user_id)) >= DAILY_MESSAGES
            or db.scalar(today) >= DAILY_MESSAGES_ALL)


def is_working(chat: Chat) -> bool:
    return bool(chat.working_until and chat.working_until > now())


def start_work(chat: Chat) -> bool:
    """Claim the chat. False means Genie is already working on it and will pick up the new message itself."""
    if is_working(chat):
        return False
    chat.working_until = now() + LEASE
    return True


def finish_work(db: Session, chat: Chat, last_seen: int) -> bool:
    """Release the chat, unless the user wrote something in the meantime. Call with the chat row locked."""
    if any(e.kind == "user" for e in entries(db, chat.id, last_seen)):
        return False
    chat.working_until = None
    return True
