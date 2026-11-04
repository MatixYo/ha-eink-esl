"""Load a weather snapshot from Home Assistant (state + get_forecasts)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from .astro import moonrise_moonset
from .errors import WeatherError
from .models import WeatherSnapshot, snapshot_from_state_and_forecast

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# Today + next two days under the 48h chart.
DEFAULT_WEATHER_DAYS = 3
# Buffer past the 48h chart so the rolling window is fully covered after "now".
DEFAULT_WEATHER_HOURS = 72


async def _async_forecast(
    hass: HomeAssistant, entity_id: str, forecast_type: str
) -> list[dict[str, Any]]:
    try:
        response = await hass.services.async_call(
            "weather",
            "get_forecasts",
            service_data={"type": forecast_type},
            target={"entity_id": entity_id},
            blocking=True,
            return_response=True,
        )
    except Exception as err:  # noqa: BLE001
        if forecast_type == "daily":
            raise WeatherError(
                f"Could not load daily forecast: {err}"
            ) from err
        return []

    if not isinstance(response, dict):
        return []
    payload = response.get(entity_id) or {}
    raw = payload.get("forecast") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        return []
    return [row for row in raw if isinstance(row, dict)]


async def async_fetch_weather_snapshot(
    hass: HomeAssistant,
    entity_id: str,
    *,
    max_days: int = DEFAULT_WEATHER_DAYS,
    max_hours: int = DEFAULT_WEATHER_HOURS,
) -> WeatherSnapshot:
    """Read current weather attrs plus daily and hourly forecasts.

    An ``unavailable`` / ``unknown`` entity state is tolerated when forecasts
    still return data (common brief Met.no / network blips).
    """
    from homeassistant.util import dt as dt_util

    entity_id = entity_id.strip()
    if not entity_id.startswith("weather."):
        raise WeatherError(f"Not a weather entity: {entity_id}")

    state = hass.states.get(entity_id)
    if state is None:
        raise WeatherError(f"Weather entity not found: {entity_id}")

    degraded = state.state in ("unavailable", "unknown")
    if degraded:
        _LOGGER.warning(
            "Weather entity %s is %s — trying forecasts anyway",
            entity_id,
            state.state,
        )

    forecast_days = await _async_forecast(hass, entity_id, "daily")
    forecast_hours = await _async_forecast(hass, entity_id, "hourly")

    if degraded and not forecast_days and not forecast_hours:
        raise WeatherError(
            f"Weather entity is {state.state} and no forecast is available: "
            f"{entity_id}"
        )

    observed = state.last_updated
    if observed is not None and getattr(observed, "tzinfo", None) is None:
        observed = dt_util.as_utc(observed)

    home_location = getattr(hass.config, "location_name", None)
    tz_name = getattr(hass.config, "time_zone", None) or "UTC"
    try:
        tz = ZoneInfo(tz_name)
    except Exception:  # noqa: BLE001
        tz = ZoneInfo("UTC")
    local_day = (observed or dt_util.utcnow()).astimezone(tz).date()
    moonrise_at, moonset_at = moonrise_moonset(
        getattr(hass.config, "latitude", None),
        getattr(hass.config, "longitude", None),
        local_day,
        tz,
    )

    return snapshot_from_state_and_forecast(
        entity_id=entity_id,
        state=state.state,
        attributes=dict(state.attributes),
        forecast_days=forecast_days,
        forecast_hours=forecast_hours,
        observed_at=observed,
        max_days=max_days,
        max_hours=max_hours,
        home_location=str(home_location) if home_location else None,
        moonrise_at=moonrise_at,
        moonset_at=moonset_at,
    )


def list_weather_entity_ids(hass: HomeAssistant) -> list[str]:
    """Return weather entity ids sorted by friendly name then entity id."""
    labeled: list[tuple[str, str]] = []
    for entity_id in hass.states.async_entity_ids("weather"):
        state = hass.states.get(entity_id)
        if state is None:
            continue
        name = str(state.attributes.get("friendly_name") or entity_id)
        labeled.append((name.lower(), entity_id))
    labeled.sort()
    return [entity_id for _, entity_id in labeled]
