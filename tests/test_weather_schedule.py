"""Unit tests for weather refresh-hour helpers (no Home Assistant)."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.eink_esl.const import (
    DISPLAY_MODE_IMAGE,
    DISPLAY_MODE_WEATHER,
)
from custom_components.eink_esl.weather.errors import WeatherError
from custom_components.eink_esl.weather.schedule import is_weather_refresh_hour


def test_is_weather_refresh_hour_match() -> None:
    when = datetime(2026, 11, 4, 6, 0, 0, tzinfo=timezone.utc)
    assert is_weather_refresh_hour([6, 12], when) is True
    assert is_weather_refresh_hour([12, 18], when) is False
    assert is_weather_refresh_hour([], when) is False


def test_is_weather_refresh_hour_uses_clock_hour_only() -> None:
    # Minute/second must not matter — listeners fire at :00 but callers may pass now.
    when = datetime(2026, 11, 4, 18, 45, 30, tzinfo=timezone.utc)
    assert is_weather_refresh_hour([18], when) is True
    assert is_weather_refresh_hour([17], when) is False


@pytest.mark.asyncio
async def test_scheduled_push_skips_image_mode() -> None:
    from custom_components.eink_esl.weather.push import async_push_weather

    device = MagicMock()
    device.address = "AA:BB"
    device.display_mode = DISPLAY_MODE_IMAGE
    device.weather_hours = [6, 12]
    device.weather_entity_id = "weather.home"
    device.async_upload = AsyncMock()

    await async_push_weather(
        MagicMock(),
        device,
        scheduled=True,
        when=datetime(2026, 11, 4, 6, 0, tzinfo=timezone.utc),
    )
    device.async_upload.assert_not_called()


@pytest.mark.asyncio
async def test_scheduled_push_skips_wrong_hour() -> None:
    from custom_components.eink_esl.weather.push import async_push_weather

    device = MagicMock()
    device.address = "AA:BB"
    device.display_mode = DISPLAY_MODE_WEATHER
    device.weather_hours = [6, 12]
    device.weather_entity_id = "weather.home"
    device.async_upload = AsyncMock()

    await async_push_weather(
        MagicMock(),
        device,
        scheduled=True,
        when=datetime(2026, 11, 4, 7, 0, tzinfo=timezone.utc),
    )
    device.async_upload.assert_not_called()


@pytest.mark.asyncio
async def test_scheduled_push_calls_upload_on_match() -> None:
    from custom_components.eink_esl.weather.push import async_push_weather

    device = MagicMock()
    device.address = "AA:BB"
    device.display_mode = DISPLAY_MODE_WEATHER
    device.weather_hours = [6, 12]
    device.weather_entity_id = "weather.home"
    device.async_upload = AsyncMock()

    with patch(
        "custom_components.eink_esl.weather.push.async_generate_weather_png",
        new=AsyncMock(return_value=(b"png", 384, 184)),
    ):
        await async_push_weather(
            MagicMock(),
            device,
            scheduled=True,
            when=datetime(2026, 11, 4, 12, 0, tzinfo=timezone.utc),
        )

    device.async_upload.assert_awaited_once()
    kwargs = device.async_upload.await_args.kwargs
    assert kwargs["mode"] == "nearest"
    assert kwargs["fit"] == "stretch"
    assert kwargs["weather_entity_id"] == "weather.home"
    assert kwargs["display_mode"] == DISPLAY_MODE_WEATHER
    assert kwargs["weather_hours"] == [6, 12]


@pytest.mark.asyncio
async def test_manual_push_requires_entity() -> None:
    from custom_components.eink_esl.weather.push import async_push_weather

    device = MagicMock()
    device.weather_entity_id = None
    device.async_upload = AsyncMock()

    with pytest.raises(WeatherError, match="weather entity"):
        await async_push_weather(MagicMock(), device, entity_id=None)

    device.async_upload.assert_not_called()


@pytest.mark.asyncio
async def test_scheduled_retry_re_renders_and_backs_off() -> None:
    """Failed BLE then success: second attempt omits hour gate, fresh push."""
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.eink_esl.const import DOMAIN
    from custom_components.eink_esl.weather import schedule as weather_schedule

    device = MagicMock()
    device.address = "AA:BB"
    device.display_mode = DISPLAY_MODE_WEATHER
    device.weather_hours = [6]
    device.weather_entity_id = "weather.home"

    hass = MagicMock()
    hass.data = {DOMAIN: {"entry-1": device}}

    push = AsyncMock(
        side_effect=[HomeAssistantError("tag asleep"), None]
    )
    sleeps: list[float] = []

    async def _fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    with (
        patch(
            "custom_components.eink_esl.weather.push.async_push_weather",
            new=push,
        ),
        patch("asyncio.sleep", new=_fake_sleep),
    ):
        await weather_schedule._async_scheduled_push_with_retries(
            hass,
            "entry-1",
            datetime(2026, 11, 4, 6, 0, tzinfo=timezone.utc),
        )

    assert push.await_count == 2
    assert push.await_args_list[0].kwargs.get("when") is not None
    assert push.await_args_list[1].kwargs.get("when") is None
    assert sleeps == [weather_schedule._RETRY_DELAYS_S[0]]


@pytest.mark.asyncio
async def test_scheduled_retry_stops_on_missing_entity() -> None:
    from custom_components.eink_esl.const import DOMAIN
    from custom_components.eink_esl.weather import schedule as weather_schedule

    device = MagicMock()
    device.display_mode = DISPLAY_MODE_WEATHER
    device.weather_hours = [6]
    device.weather_entity_id = "weather.home"

    hass = MagicMock()
    hass.data = {DOMAIN: {"entry-1": device}}

    push = AsyncMock(side_effect=WeatherError("No weather entity configured"))

    with (
        patch(
            "custom_components.eink_esl.weather.push.async_push_weather",
            new=push,
        ),
        patch("asyncio.sleep", new=AsyncMock()) as sleep,
    ):
        await weather_schedule._async_scheduled_push_with_retries(
            hass,
            "entry-1",
            datetime(2026, 11, 4, 6, 0, tzinfo=timezone.utc),
        )

    push.assert_awaited_once()
    sleep.assert_not_awaited()
