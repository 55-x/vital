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
    Parses a time string like '1h', '30m', '2d4h', '45s', '3M', '2y' into a timedelta object.
    Supports: y (years), M (months), d (days), h (hours), m (minutes), s (seconds)
    """
    pattern = r"(?:(\d+)y)?(?:(\d+)M)?(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?"
    match = re.fullmatch(pattern, eta.lower().replace(" ", ""))
    if not match:
        raise ValueError("Invalid ETA format. Use formats like '1h', '30m', '2d', '45s', '3M', '2y', etc.")

    years, months, days, hours, minutes, seconds = (int(x) if x else 0 for x in match.groups())
    
    # Convert years and months to days (approximate)
    days += years * 365  # Simplified year calculation
    days += months * 30  # Simplified month calculation (30 days per month)
    
    return timedelta(
        days=days,
        hours=hours,
        minutes=minutes,
        seconds=seconds
    )


def human_timedelta(
    dt: datetime.datetime,
    *,
    source: Optional[datetime.datetime] = None,
    accuracy: Optional[int] = 3,
    brief: bool = False,
    suffix: bool = True,
) -> str:
    if isinstance(dt, datetime.timedelta):
        dt = datetime.datetime.utcfromtimestamp(dt.total_seconds())

    now = source or datetime.datetime.now(datetime.timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)

    if now.tzinfo is None:
        now = now.replace(tzinfo=datetime.timezone.utc)

    now = now.replace(microsecond=0)
    dt = dt.replace(microsecond=0)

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
        elem = getattr(delta, attr + "s")
        if not elem:
            continue

        if attr == "day":
            weeks = delta.weeks
            if weeks:
                elem -= weeks * 7
                if not brief:
                    output.append(format(plural(weeks), "week"))
                else:
                    output.append(f"{weeks}w")

        if elem <= 0:
            continue

        if brief:
            output.append(f"{elem}{brief_attr}")
        else:
            output.append(format(plural(elem), attr))

    if accuracy is not None:
        output = output[:accuracy]

    if len(output) == 0:
        return "now"
    else:
        if not brief:
            return human_join(output, final="and") + output_suffix
        else:
            return "".join(output) + output_suffix