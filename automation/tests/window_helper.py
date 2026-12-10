"""Test helper: publication windows are 19h/21h America/Sao_Paulo (owner, 2026-12-10)."""
import datetime as dt
from zoneinfo import ZoneInfo

from mission14_policy import PUBLICATION_HOURS

BRT = ZoneInfo('America/Sao_Paulo')


def next_window(after):
    """First 19:00/21:00 Sao Paulo slot strictly after `after` (aware datetime)."""
    local = after.astimezone(BRT)
    for day in range(3):
        for hour in PUBLICATION_HOURS:
            slot = (local + dt.timedelta(days=day)).replace(hour=hour, minute=0, second=0, microsecond=0)
            if slot > local:
                return slot
    raise AssertionError('unreachable')
