"""Per-entry full-hour weather refresh listeners.

Scheduling only registers HA time trackers; the actual render+BLE path is
``async_push_weather`` (same as the manual service).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING

from ..const import DISPLAY_MODE_WEATHER, DOMAIN
from .errors import WeatherError

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


def is_weather_refresh_hour(hours: list[int], when: datetime) -> bool:
    """True when ``when``'s clock hour is in the configured refresh list."""
    return int(when.hour) in hours


async def async_setup_weather_schedule(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Register ``HH:00:00`` listeners for weather-mode labels.

    Unsubscribes via ``entry.async_on_unload`` so options reload clears them.
    No-op when mode is image, hours are empty, or no weather entity is set.
    """
    from homeassistant.helpers.event import async_track_time_change

    from ..device import EinkEslDevice
    from .push import async_push_weather

    device = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if not isinstance(device, EinkEslDevice):
        return
    if device.display_mode != DISPLAY_MODE_WEATHER:
        return
    if not device.weather_entity_id or not device.weather_hours:
        _LOGGER.debug(
            "No weather schedule for %s (entity=%s hours=%s)",
            entry.entry_id,
            device.weather_entity_id,
            device.weather_hours,
        )
        return

    entry_id = entry.entry_id
    hours = list(device.weather_hours)

    async def _on_hour(now: datetime) -> None:
        live = hass.data.get(DOMAIN, {}).get(entry_id)
        if not isinstance(live, EinkEslDevice):
            return
        if live.display_mode != DISPLAY_MODE_WEATHER:
            return
        if not is_weather_refresh_hour(live.weather_hours, now):
            return
        try:
            await async_push_weather(hass, live, scheduled=True, when=now)
        except WeatherError as err:
            _LOGGER.warning(
                "Scheduled weather push failed for %s: %s", entry_id, err
            )
        except Exception:  # noqa: BLE001 - never crash the time tracker
            _LOGGER.exception(
                "Scheduled weather push crashed for %s", entry_id
            )

    for hour in hours:
        entry.async_on_unload(
            async_track_time_change(
                hass, _on_hour, hour=hour, minute=0, second=0
            )
        )

    _LOGGER.debug(
        "Weather schedule for %s at hours %s (entity=%s)",
        entry_id,
        hours,
        device.weather_entity_id,
    )
