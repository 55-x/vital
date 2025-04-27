"""
Vital
© 2025–present 440c
Licensed under the Eclipse Public License v2.0.
Distributed on an "AS IS" basis, without warranties or conditions of any kind.
Full license: https://www.eclipse.org/legal/epl-2.0/
"""

import re
import datetime
from datetime import timedelta
from typing import Optional

import library.tools.time as human
from dateutil.relativedelta import relativedelta

from .text import human_join, plural


def human_size(size: float, format: str = "%.2f", trim: bool = False) -> str:
    result = human.naturalsize(size, format=format)
    return result.replace(" ", "") if trim else result


def ordinal(value: int) -> str:
    return human.ordinal(value)


def percentage(lowest: float, highest: float = 100) -> str:
    return f"{int((lowest / highest) * 100)}%"


def format_duration(value: int, ms: bool = True) -> str:
    """Formats a duration given in milliseconds or seconds."""
    factor = 1000 if ms else 1
    h = (value // (factor * 60 * 60)) % 24
    m = (value // (factor * 60)) % 60
    s = (value // factor) % 60

    parts = []
    if h:
        parts.append(f"{h}")
    parts.append(f"{m:02}")
    parts.append(f"{s:02}")

    return ":".join(parts)


def parse_eta(eta: str) -> timedelta:
    """
    Parses a time string like '1h', '30m', '2d4h' into a timedelta object.
    """
    pattern = r"(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?"
    match = re.fullmatch(pattern, eta.lower().replace(" ", ""))
    if not match:
        raise ValueError("Invalid ETA format. Use formats like '1h', '30m', '2d', etc.")

    days, hours, minutes = (int(x) if x else 0 for x in match.groups())
    return timedelta(days=days, hours=hours, minutes=minutes)


def human_timedelta(
    dt: datetime.datetime,
    *,
    source: Optional[datetime.datetime] = None,
    accuracy: Optional[int] = 3,
    brief: bool = False,
    suffix: bool = True,
) -> str:
    """Returns a human-readable difference between two datetimes."""
    if isinstance(dt, timedelta):
        dt = datetime.datetime.utcfromtimestamp(dt.total_seconds())

    now = source or datetime.datetime.now(datetime.timezone.utc)
    dt = dt.replace(tzinfo=dt.tzinfo or datetime.timezone.utc)
    now = now.replace(tzinfo=now.tzinfo or datetime.timezone.utc)

    dt, now = dt.replace(microsecond=0), now.replace(microsecond=0)

    if dt > now:
        delta = relativedelta(dt, now)
        output_suffix = ""
    else:
        delta = relativedelta(now, dt)
        output_suffix = " ago" if suffix else ""

    attrs = [
        ("year", "y"),
        ("month", "mo"),
        ("day", "d"),
        ("hour", "h"),
        ("minute", "m"),
        ("second", "s"),
    ]

    output = []
    for attr, brief_attr in attrs:
        value = getattr(delta, attr + "s")
        if not value:
            continue

        if attr == "day" and delta.weeks:
            weeks = delta.weeks
            value -= weeks * 7
            if not brief:
                output.append(format(plural(weeks), "week"))
            else:
                output.append(f"{weeks}w")

        if value <= 0:
            continue

        if brief:
            output.append(f"{value}{brief_attr}")
        else:
            output.append(format(plural(value), attr))

    if accuracy is not None:
        output = output[:accuracy]

    if not output:
        return "now"

    return "".join(output) + output_suffix if brief else human_join(output, final="and") + output_suffix