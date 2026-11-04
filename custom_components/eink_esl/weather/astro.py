"""Sunrise / sunset helpers (uses ``astral`` when Home Assistant provides it)."""

from __future__ import annotations

import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo

_LOGGER = logging.getLogger(__name__)


def sunrise_sunset(
    latitude: float | None,
    longitude: float | None,
    on_day: date,
    tz: ZoneInfo,
) -> tuple[datetime | None, datetime | None]:
    """Return local sunrise / sunset for ``on_day``, or ``(None, None)``.

    Relies on ``astral`` (shipped with Home Assistant). Without it, or at polar
    extremes with no rise/set that day, returns ``None`` slots.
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
        from astral.sun import sunrise as astral_sunrise
        from astral.sun import sunset as astral_sunset
    except ImportError:
        _LOGGER.debug("astral not available — skipping sun times")
        return None, None

    try:
        location = LocationInfo(latitude=lat, longitude=lon)
        observer = location.observer
        rise = astral_sunrise(observer, date=on_day, tzinfo=tz)
        sett = astral_sunset(observer, date=on_day, tzinfo=tz)
    except Exception:  # noqa: BLE001 - polar / library edge cases
        _LOGGER.debug("Sun times unavailable for %s @ %s,%s", on_day, lat, lon)
        return None, None

    def _to_local(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=ZoneInfo("UTC"))
        return value.astimezone(tz)

    return _to_local(rise), _to_local(sett)
