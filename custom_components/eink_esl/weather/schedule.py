"""Per-entry full-hour weather refresh listeners.

Scheduling only registers HA time trackers; the actual render+BLE path is
``async_push_weather`` (same as the manual service).

If the tag is asleep at ``HH:00``, a single background retry chain keeps
trying with backoff — each attempt re-renders **current** weather. At most
one chain runs per config entry so HA is not flooded with overlapping work.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import TYPE_CHECKING

from homeassistant.exceptions import HomeAssistantError

from ..const import DISPLAY_MODE_WEATHER, DOMAIN
from .errors import WeatherError

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# After the initial HH:00 attempt (which already waits ~60s for BLE ads),
# space retries so sleepy tags can advertise without hammering the BT stack.
# Total extra wait ≈ 1+2+5+10+15+20 = 53 min — usually enough for one cycle.
_RETRY_DELAYS_S: tuple[int, ...] = (60, 120, 300, 600, 900, 1200)

# One in-flight retry task per config entry (cancel previous on new hour / unload).
_retry_tasks: dict[str, asyncio.Task[None]] = {}


def is_weather_refresh_hour(hours: list[int], when: datetime) -> bool:
    """True when ``when``'s clock hour is in the configured refresh list."""
    return int(when.hour) in hours


def _cancel_retry_task(entry_id: str) -> None:
    task = _retry_tasks.pop(entry_id, None)
    if task is not None and not task.done():
        task.cancel()


async def async_setup_weather_schedule(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Register ``HH:00:00`` listeners for weather-mode labels.

    Unsubscribes via ``entry.async_on_unload`` so options reload clears them.
    No-op when mode is image, hours are empty, or no weather entity is set.
    """
    from homeassistant.helpers.event import async_track_time_change

    from ..device import EinkEslDevice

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

    def _unsub_retries() -> None:
        _cancel_retry_task(entry_id)

    entry.async_on_unload(_unsub_retries)

    async def _on_hour(now: datetime) -> None:
        # Do not await the full retry chain here — that would pin the
        # time-tracker callback for up to ~1h. One background task per entry.
        _cancel_retry_task(entry_id)
        coro = _async_scheduled_push_with_retries(hass, entry_id, now)
        name = f"{DOMAIN}_weather_retry_{entry_id[:8]}"
        # Entry-scoped background task: cancelled on unload, does not block
        # startup / ``async_block_till_done``.
        create_bg = getattr(entry, "async_create_background_task", None)
        if create_bg is not None:
            task = create_bg(hass, coro, name)
        elif getattr(hass, "async_create_background_task", None) is not None:
            task = hass.async_create_background_task(coro, name)
        else:
            task = hass.async_create_task(coro, name=name)
        _retry_tasks[entry_id] = task

        def _clear(done: asyncio.Task[None]) -> None:
            if _retry_tasks.get(entry_id) is done:
                _retry_tasks.pop(entry_id, None)

        task.add_done_callback(_clear)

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


async def _async_scheduled_push_with_retries(
    hass: HomeAssistant,
    entry_id: str,
    scheduled_at: datetime,
) -> None:
    """Push weather; on BLE/reachability failure retry with backoff + fresh render."""
    from .push import async_push_weather

    attempt = 0
    while True:
        # Duck-typed — avoid importing device.py (BLE) for unit tests.
        live = hass.data.get(DOMAIN, {}).get(entry_id)
        if live is None:
            return
        if getattr(live, "display_mode", None) != DISPLAY_MODE_WEATHER:
            return
        if not getattr(live, "weather_entity_id", None) or not getattr(
            live, "weather_hours", None
        ):
            return

        try:
            # First shot: enforce clock hour. Retries omit ``when`` so a
            # late success (e.g. 06:40) is still allowed; each call re-fetches.
            await async_push_weather(
                hass,
                live,
                scheduled=True,
                when=scheduled_at if attempt == 0 else None,
            )
            if attempt > 0:
                _LOGGER.info(
                    "Scheduled weather for %s succeeded on retry %s",
                    entry_id,
                    attempt,
                )
            return
        except asyncio.CancelledError:
            raise
        except WeatherError as err:
            # Config / entity problems will not heal by waiting on BLE.
            msg = str(err).lower()
            if "entity" in msg or "not a weather" in msg:
                _LOGGER.warning(
                    "Scheduled weather push failed for %s (no retry): %s",
                    entry_id,
                    err,
                )
                return
            _LOGGER.warning(
                "Scheduled weather push failed for %s (attempt %s): %s",
                entry_id,
                attempt + 1,
                err,
            )
        except HomeAssistantError as err:
            _LOGGER.warning(
                "Scheduled weather upload failed for %s (attempt %s): %s",
                entry_id,
                attempt + 1,
                err,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception(
                "Scheduled weather push crashed for %s (attempt %s)",
                entry_id,
                attempt + 1,
            )
            return

        if attempt >= len(_RETRY_DELAYS_S):
            _LOGGER.warning(
                "Giving up scheduled weather for %s after %s attempts",
                entry_id,
                attempt + 1,
            )
            return

        delay = _RETRY_DELAYS_S[attempt]
        attempt += 1
        _LOGGER.debug(
            "Retrying scheduled weather for %s in %ss (attempt %s)",
            entry_id,
            delay,
            attempt + 1,
        )
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            raise
