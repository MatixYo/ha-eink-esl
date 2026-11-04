"""Push a rendered weather card to a label (manual or scheduled)."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING

from homeassistant.exceptions import HomeAssistantError

from ..const import DISPLAY_MODE_WEATHER
from .errors import WeatherError
from .generate import async_generate_weather_png
from .schedule import is_weather_refresh_hour

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from ..device import EinkEslDevice

_LOGGER = logging.getLogger(__name__)


async def async_push_weather(
    hass: HomeAssistant,
    device: EinkEslDevice,
    entity_id: str | None = None,
    *,
    scheduled: bool = False,
    when: datetime | None = None,
) -> None:
    """Render weather for ``entity_id`` and upload it over BLE.

    Uses ``device.weather_entity_id`` when ``entity_id`` is omitted. Scheduled
    runs no-op unless the label is in weather mode with that hour configured.
    """
    if scheduled:
        if device.display_mode != DISPLAY_MODE_WEATHER:
            _LOGGER.debug(
                "Skip scheduled weather for %s (mode=%s)",
                device.address,
                device.display_mode,
            )
            return
        if not device.weather_hours:
            return
        if when is not None and not is_weather_refresh_hour(
            device.weather_hours, when
        ):
            _LOGGER.debug(
                "Skip scheduled weather for %s (hour %s not in %s)",
                device.address,
                when.hour,
                device.weather_hours,
            )
            return

    target = (entity_id or device.weather_entity_id or "").strip()
    if not target.startswith("weather."):
        raise WeatherError(
            "No weather entity configured for this label"
            if scheduled
            else "entity_id must be a weather entity"
        )

    try:
        png, _, _ = await async_generate_weather_png(hass, device, target)
    except WeatherError:
        raise
    except Exception as err:  # noqa: BLE001
        raise WeatherError(f"Weather render failed: {err}") from err

    try:
        await device.async_upload(
            png,
            mode="nearest",
            fit="stretch",
            background=(255, 255, 255),
            slot_label=target,
            weather_entity_id=target,
            display_mode=DISPLAY_MODE_WEATHER,
            weather_hours=device.weather_hours,
        )
    except HomeAssistantError:
        raise
    except Exception as err:  # noqa: BLE001
        raise WeatherError(f"Weather upload failed: {err}") from err

    _LOGGER.info(
        "Pushed weather %s to %s (%s)",
        target,
        device.address,
        "scheduled" if scheduled else "manual",
    )
