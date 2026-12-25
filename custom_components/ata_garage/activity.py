"""What the hub's own wording of an activity says happened, when and by what."""

from __future__ import annotations

from contextlib import suppress
from datetime import UTC, datetime
import re

from aioatagarage import Activity

OPENING = "opening"
OPENED = "opened"
CLOSING = "closing"
CLOSED = "closed"
STOPPED = "stopped"

CLOCK_SET = 1_577_836_800_000  # 2020: a hub that lost the time starts at 1970

_KINDS = {
    "opening": OPENING,
    "open": OPENED,
    "opened": OPENED,
    "closing": CLOSING,
    "closed": CLOSED,
    "stopped": STOPPED,
}
_WORDING = re.compile(rf"({'|'.join(_KINDS)})(?:\s+by\s+(.+))?", re.IGNORECASE)


def parse(activity: Activity) -> tuple[str | None, str | None]:
    """("closed", "Remote control") for "Closed by Remote control"."""
    if (match := _WORDING.fullmatch(activity.text.strip())) is None:
        return None, None
    return _KINDS[match[1].lower()], match[2]


def when(activity: Activity) -> datetime | None:
    """When it happened, by the hub's clock, if that has been set."""
    if activity.time_ms > CLOCK_SET:
        with suppress(OSError, OverflowError, ValueError):  # no such date
            return datetime.fromtimestamp(activity.time_ms / 1000, UTC)
    return None


def newest(log: tuple[Activity, ...], *kinds: str) -> Activity | None:
    """The latest entry of one of these kinds. The log is newest first."""
    return next((a for a in log if parse(a)[0] in kinds), None)
