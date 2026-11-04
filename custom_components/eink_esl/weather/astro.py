"""Moonrise / moonset helpers (uses ``astral`` when Home Assistant provides it)."""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    pass

_LOGGER = logging.getLogger(__name__)


def moonrise_moonset(
    latitude: float | None,
    longitude: float | None,
    on_day: date,
    tz: ZoneInfo,
) -> tuple[datetime | None, datetime | None]:
    """Return local moonrise / moonset for ``on_day``, or ``(None, None)``.

    Relies on ``astral`` (shipped with Home Assistant). Without it, or when the
    moon does not rise/set that day at this latitude, returns ``None`` slots.
    """
    if latitude is None or longitude is None:
        return None, None
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError):
        return None, None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None, None

    try:
        from astral import LocationInfo
        from astral.moon import moonrise as astral_moonrise
        from astral.moon import moonset as astral_moonset
    except ImportError:
        _LOGGER.debug("astral not available — skipping moon times")
        return None, None

    try:
        location = LocationInfo(latitude=lat, longitude=lon)
        observer = location.observer
        rise = astral_moonrise(observer, date=on_day)
        sett = astral_moonset(observer, date=on_day)
    except Exception:  # noqa: BLE001 - polar / library edge cases
        _LOGGER.debug("Moon times unavailable for %s @ %s,%s", on_day, lat, lon)
        return None, None

    def _to_local(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=ZoneInfo("UTC"))
        return value.astimezone(tz)

    return _to_local(rise), _to_local(sett)
