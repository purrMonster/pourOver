"""Turns Vikunja's tasks into what the web pages show: who has what, and when. No I/O, no writes."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional

from .config import User
from .vikunja import _date

# pourOver itself is the siamese, so no person gets that coat.
COATS = ["ginger", "tuxedo", "silver", "calico", "tabby", "white", "black"]


def coats(users: dict[str, User]) -> dict[str, str]:
    """One coat a person, from their key and never from their place in a list; different while there are enough."""
    out = {k: u.coat for k, u in users.items() if u.coat in COATS}
    for key in sorted(users):
        if key in out:
            continue
        start = int(hashlib.sha256(key.encode()).hexdigest(), 16) % len(COATS)
        order = COATS[start:] + COATS[:start]
        out[key] = next((c for c in order if c not in out.values()), order[0])
    return out


@dataclass(frozen=True)
class Card:
    id: int
    title: str
    project: str
    holders: tuple[str, ...]  # user keys; empty = nobody in this household
    maker: Optional[str]
    due: Optional[datetime]
    repeat: str = ""
    done: bool = False


def _repeat(t: dict) -> str:
    if t.get("repeat_mode") == 1:
        return "every month"
    days, rest = divmod(t.get("repeat_after") or 0, 86400)
    if not days or rest:
        return "repeats" if t.get("repeat_after") else ""
    n, unit = (days // 7, "week") if days % 7 == 0 else (days, "day")
    return f"every {unit}" if n == 1 else f"every {n} {unit}s"


def card(t: dict, projects: dict[int, str], owners: dict[int, str], tz) -> Card:
    maker = owners.get((t.get("created_by") or {}).get("id"))
    assigned = tuple(dict.fromkeys(owners[a["id"]] for a in t.get("assignees") or [] if a["id"] in owners))
    if not assigned and not t.get("assignees") and maker:
        assigned = (maker,)  # nobody named: it's the task of whoever wrote it down
    due = _date(t.get("due_date"))
    return Card(t["id"], t["title"], projects.get(t.get("project_id"), ""), assigned, maker,
                due.astimezone(tz) if due else None, _repeat(t), bool(t.get("done")))


# ---- words ---------------------------------------------------------------
def clock(dt: datetime) -> str:
    hour = f"{dt.hour % 12 or 12}"
    return f"{hour}{f':{dt.minute:02d}' if dt.minute else ''} {'am' if dt.hour < 12 else 'pm'}"


def long_date(d: date) -> str:
    return f"{d:%A} {d.day} {d:%B}"


def day_name(d: date, today: date) -> str:
    gap = (d - today).days
    if gap in (-1, 0, 1):
        return ("Yesterday", "Today", "Tomorrow")[gap + 1]
    if 1 < gap < 7:
        return f"{d:%A}"
    return f"{d.day} {d:%b}" + (f" {d.year}" if d.year != today.year and abs(gap) > 180 else "")


def when(due: Optional[datetime], now: datetime) -> str:
    """Said in full: "Tomorrow at 6 pm"."""
    return f"{day_name(due.date(), now.date())} at {clock(due)}" if due else "No date"


@dataclass(frozen=True)
class Row:
    card: Card
    when: str
    late: bool


def row(c: Card, view: str, now: datetime) -> Row:
    if c.due is None:
        return Row(c, "", False)
    late = c.due < now and not c.done
    if c.due.date() < now.date() or view == "later":
        text = f"{day_name(c.due.date(), now.date())}, {clock(c.due)}"
    else:
        text = f"Was due {clock(c.due)}" if late else clock(c.due)
    return Row(c, text, late)


# ---- days ----------------------------------------------------------------
def bucket(c: Card, today: date) -> str:
    """today (overdue included), a date in the next six days, later, or none."""
    if c.due is None:
        return "none"
    gap = (c.due.date() - today).days
    if gap <= 0:
        return "today"
    return c.due.date().isoformat() if gap < 7 else "later"


@dataclass
class Person:
    key: str
    name: str
    coat: str
    rows: list[Row] = field(default_factory=list)
    done: list[Card] = field(default_factory=list)


@dataclass(frozen=True)
class Day:
    key: str
    name: str
    line: str
    coats: tuple[str, ...]
    current: bool


@dataclass
class Board:
    key: str
    title: str
    line: str
    people: list[Person]
    days: list[Day]
    left: int


def _title(key: str, today: date) -> str:
    return {"today": "Today", "later": "Later", "none": "No date"}.get(key) or day_name(date.fromisoformat(key), today)


def valid_view(key: str, today: date) -> str:
    try:
        return key if key in ("later", "none") or 0 < (date.fromisoformat(key) - today).days < 7 else "today"
    except ValueError:
        return "today"


def build(view: str, viewer: str, users: dict[str, User], projects: dict[int, str], open_tasks: list[dict],
          done_tasks: list[dict], now: datetime) -> Board:
    owners = {u.vikunja_user_id: k for k, u in users.items()}
    look = coats(users)
    today = now.date()
    far = datetime.max.replace(tzinfo=now.tzinfo)
    cards = sorted((card(t, projects, owners, now.tzinfo) for t in open_tasks), key=lambda c: (c.due or far, c.id))
    done = [card(t, projects, owners, now.tzinfo) for t in done_tasks] if view == "today" else []

    order = [viewer] + [k for k in users if k != viewer]
    people = [Person(k, "You" if k == viewer else users[k].name, look[k]) for k in order]
    other = Person("", "Someone else", "")
    by_key = {p.key: p for p in people}

    buckets: dict[str, list[Card]] = {"today": []}
    for c in cards:
        buckets.setdefault(bucket(c, today), []).append(c)
    for c in buckets.get(view, []):
        for k in c.holders or ("",):
            by_key.get(k, other).rows.append(row(c, view, now))
    for c in done:
        for k in c.holders or ("",):
            by_key.get(k, other).done.append(c)
    if other.rows or other.done:
        people.append(other)

    days = []
    keys = ["today"] + [(today + timedelta(days=n)).isoformat() for n in range(1, 7)] + ["later", "none"]
    for key in keys:
        cs = buckets.get(key, [])
        if not cs and key not in ("today", view):
            continue
        faces = tuple(look[k] for k in order if any(k in c.holders for c in cs))
        line = "Nothing to do" if not cs else f"{len(cs)} to do" if key == "today" or len(cs) > 1 else cs[0].title
        days.append(Day(key, _title(key, today), line, faces, key == view))

    line = {"today": long_date(today), "later": "After this week", "none": "Whenever there’s time"}.get(view)
    return Board(view, _title(view, today), line or long_date(date.fromisoformat(view)), people, days,
                 len(buckets.get(view, [])))
