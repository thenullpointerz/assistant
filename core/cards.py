"""
cards.py - Things the assistant shows the user besides its text answer.

While the model is answering, a tool can leave a card (for example "this event
was created", with an Undo button). The core collects the cards and returns
them with the reply, and each interface decides how to show them.

The card text is built by code from what the calendar really stored, never
written by the model, so what the user sees is what exists. It is deliberately
language-neutral (icons, 24-hour times, numeric dates), so it reads the same
whatever language the user speaks.
"""

from contextvars import ContextVar
from dataclasses import dataclass, field

from integrations.calendar import CalendarEvent


@dataclass
class CalendarCard:
    event: CalendarEvent  # The event as the calendar stored it.
    conflicts: list[CalendarEvent] = field(default_factory=list)  # Events it overlaps with.


@dataclass
class Outbox:
    """What the tools produced during one user message."""

    cards: list = field(default_factory=list)
    created: dict = field(default_factory=dict)  # signature -> card: stops duplicate creations
    user_texts: list = field(default_factory=list)  # The user's own recent messages, newest first.


_outbox: ContextVar[Outbox | None] = ContextVar("outbox", default=None)


def start_collecting(user_texts: list[str] | None = None) -> Outbox:
    """Begins a fresh outbox for the message being answered.

    `user_texts` are the user's own words (newest first). Tools use them to
    double-check what the model does against what the user actually said.
    """
    outbox = Outbox(user_texts=list(user_texts or []))
    _outbox.set(outbox)
    return outbox


def user_texts() -> list[str]:
    """The user's own recent messages, newest first (empty outside a message)."""
    outbox = _outbox.get()
    return outbox.user_texts if outbox else []


def add_card(card, signature: str | None = None) -> None:
    """Leaves a card for the interface to show. `signature` identifies what was created."""
    outbox = _outbox.get()
    if outbox is None:
        return
    outbox.cards.append(card)
    if signature:
        outbox.created[signature] = card


def already_created(signature: str):
    """The card of something this same message already created, or None.

    If the first Gemini model fails after creating an event, the next model
    repeats the request: this keeps it from creating the event twice.
    """
    outbox = _outbox.get()
    return outbox.created.get(signature) if outbox else None


def format_reminder(minutes: int) -> str:
    """Compact, language-neutral: 4320 -> "3d", 60 -> "1h", 45 -> "45m"."""
    if minutes and minutes % 1440 == 0:
        return f"{minutes // 1440}d"
    if minutes and minutes % 60 == 0:
        return f"{minutes // 60}h"
    return f"{minutes}m"


def _span(event: CalendarEvent) -> str:
    start, end = event.start, event.end
    if event.all_day:
        return f"{start:%a %d %b %Y} (all day)"
    if start.date() == end.date():
        return f"{start:%a %d %b %Y} · {start:%H:%M}–{end:%H:%M}"
    return f"{start:%a %d %b %Y %H:%M} → {end:%a %d %b %Y %H:%M}"


def format_calendar_card(card: CalendarCard) -> str:
    """The confirmation shown after an event was created."""
    event = card.event
    lines = [f"📅 {event.title}", _span(event)]
    if event.location:
        lines.append(f"📍 {event.location}")
    if event.description:
        notes = event.description if len(event.description) <= 300 else event.description[:297] + "..."
        lines.append(f"📝 {notes}")
    if event.reminders_minutes:
        lines.append("🔔 " + ", ".join(format_reminder(m) for m in sorted(event.reminders_minutes, reverse=True)))
    if card.conflicts:
        overlaps = "; ".join(f"{c.title} ({c.start:%H:%M}–{c.end:%H:%M})" for c in card.conflicts[:3])
        lines.append(f"⚠ Overlaps: {overlaps}")
    return "\n".join(lines)
