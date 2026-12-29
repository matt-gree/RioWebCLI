"""Dates as people type them. Rio's seasons run on Eastern time."""

from __future__ import annotations

import re
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
FORMATS = ("%Y-%m-%d", "%m-%d-%Y", "%m/%d/%Y")
HELP = "YYYY-MM-DD, MM-DD-YYYY, today or +30d"
NEVER = datetime.fromtimestamp(2**31 - 1, UTC)
"""The last moment Rio Web can store, which is how it says a mode doesn't end."""


def parse(text: str, *, end_of_day: bool = False) -> datetime:
    """The start of a day in Eastern time, or its last second with ``end_of_day``."""
    text = text.strip().lower()
    if end_of_day and text == "never":
        return NEVER
    today = datetime.now(EASTERN).date()
    if text == "today":
        day = today
    elif match := re.fullmatch(r"\+(\d{1,4})d", text):
        day = today + timedelta(days=int(match[1]))
    else:
        for fmt in FORMATS:
            try:
                day = datetime.strptime(text, fmt).date()
                break
            except ValueError:
                continue
        else:
            raise ValueError(f"'{text}' isn't a date. Use {HELP}.")
    clock = time(23, 59, 59) if end_of_day else time()
    return datetime.combine(day, clock, tzinfo=EASTERN)


def day(moment: datetime) -> str:
    if moment >= NEVER:
        return "never"
    return moment.astimezone(EASTERN).strftime("%Y-%m-%d")


def full(moment: datetime) -> str:
    if moment >= NEVER:
        return "never"
    local = moment.astimezone(EASTERN)
    clock = local.strftime("%I:%M %p").lstrip("0")
    return f"{local:%a %b} {local.day}, {local.year} at {clock} ET"


def nice(moment: datetime) -> str:
    """The day, with the time only when it isn't the usual start or end of a day."""
    if moment >= NEVER:
        return "never"
    local = moment.astimezone(EASTERN)
    if (local.hour, local.minute) in ((0, 0), (23, 59)):
        return f"{local:%a %b} {local.day}, {local.year}"
    return full(moment)


def short(moment: datetime) -> str:
    """For a list: "Mar 15", with the year when it isn't the next or the last one there was."""
    local = moment.astimezone(EASTERN)
    near = abs(local - datetime.now(EASTERN)) < timedelta(days=300)
    return f"{local:%b} {local.day}" + ("" if near else f", {local.year}")


def apart(new: datetime, old: datetime) -> str:
    """How far ``new`` is from ``old``, as in "17 days later"."""
    if new >= NEVER or old >= NEVER:
        return ""
    days = (new.astimezone(EASTERN).date() - old.astimezone(EASTERN).date()).days
    count = f"{abs(days)} {'day' if abs(days) == 1 else 'days'}"
    return f"{count} {'later' if days > 0 else 'earlier'}" if days else "no change"


def nudge(text: str, days: int) -> str:
    """The date typed so far, moved by ``days``. Starts from today when there isn't one."""
    try:
        moment = parse(text)
    except ValueError:
        return day(parse("today"))
    return day(moment + timedelta(days=days))
