"""Unit tests for display_mode helpers (no Home Assistant)."""

from __future__ import annotations

from custom_components.eink_esl.const import (
    CONF_DISPLAY_MODE,
    CONF_PANEL_ID,
    CONF_ROTATE_180,
    CONF_WEATHER_ENTITY_ID,
    CONF_WEATHER_HOURS,
    DISPLAY_MODE_IMAGE,
    DISPLAY_MODE_WEATHER,
)
from custom_components.eink_esl.display_mode import (
    migrate_entry_options,
    normalize_display_mode,
    normalize_rotate_180,
    normalize_weather_entity_id,
    normalize_weather_hours,
    options_need_migration,
)


def test_normalize_display_mode_defaults_to_image() -> None:
    assert normalize_display_mode(None) == DISPLAY_MODE_IMAGE
    assert normalize_display_mode("") == DISPLAY_MODE_IMAGE
    assert normalize_display_mode("nope") == DISPLAY_MODE_IMAGE
    assert normalize_display_mode("WEATHER") == DISPLAY_MODE_WEATHER


def test_normalize_weather_hours_unique_sorted() -> None:
    assert normalize_weather_hours([12, 6, 6, 25, -1, "9"]) == [6, 9, 12]
    assert normalize_weather_hours("6, 12;18") == [6, 12, 18]
    assert normalize_weather_hours("  ") == []
    assert normalize_weather_hours(None) == []
    assert normalize_weather_hours(7) == [7]


def test_normalize_weather_entity_id() -> None:
    assert (
        normalize_weather_entity_id("weather.forecast_home")
        == "weather.forecast_home"
    )
    assert normalize_weather_entity_id("sensor.temp") is None
    assert normalize_weather_entity_id("") is None


def test_normalize_rotate_180() -> None:
    assert normalize_rotate_180(None) is False
    assert normalize_rotate_180(False) is False
    assert normalize_rotate_180(True) is True
    assert normalize_rotate_180("yes") is True
    assert normalize_rotate_180("0") is False


def test_migrate_entry_options_fills_defaults() -> None:
    migrated = migrate_entry_options(
        {CONF_PANEL_ID: "bwry-350"},
        default_panel_id="bwry-350",
    )
    assert migrated[CONF_PANEL_ID] == "bwry-350"
    assert migrated[CONF_DISPLAY_MODE] == DISPLAY_MODE_IMAGE
    assert migrated[CONF_WEATHER_HOURS] == []
    assert migrated[CONF_ROTATE_180] is False
    assert options_need_migration({}) is True
    assert options_need_migration(migrated) is False


def test_migrate_preserves_weather_settings() -> None:
    migrated = migrate_entry_options(
        {
            CONF_PANEL_ID: "bwry-350",
            CONF_DISPLAY_MODE: "weather",
            CONF_WEATHER_ENTITY_ID: "weather.home",
            CONF_WEATHER_HOURS: [12, 6],
            CONF_ROTATE_180: True,
        }
    )
    assert migrated[CONF_DISPLAY_MODE] == DISPLAY_MODE_WEATHER
    assert migrated[CONF_WEATHER_ENTITY_ID] == "weather.home"
    assert migrated[CONF_WEATHER_HOURS] == [6, 12]
    assert migrated[CONF_ROTATE_180] is True


def test_validate_display_options_requires_weather_entity() -> None:
    from custom_components.eink_esl.display_mode import validate_display_options

    assert validate_display_options({CONF_DISPLAY_MODE: "image"}) is None
    assert (
        validate_display_options({CONF_DISPLAY_MODE: "weather"})
        == "weather_entity_required"
    )
    assert (
        validate_display_options(
            {
                CONF_DISPLAY_MODE: "weather",
                CONF_WEATHER_ENTITY_ID: "sensor.temp",
            }
        )
        == "weather_entity_required"
    )
    assert (
        validate_display_options(
            {
                CONF_DISPLAY_MODE: "weather",
                CONF_WEATHER_ENTITY_ID: "weather.home",
            }
        )
        is None
    )


def test_merge_options_user_input_normalizes_hours_and_keeps_omitted() -> None:
    from custom_components.eink_esl.display_mode import merge_options_user_input

    current = {
        CONF_PANEL_ID: "bwry-350",
        CONF_DISPLAY_MODE: DISPLAY_MODE_IMAGE,
        CONF_WEATHER_ENTITY_ID: "weather.home",
        CONF_WEATHER_HOURS: [6],
    }
    merged = merge_options_user_input(
        current,
        {
            CONF_PANEL_ID: "bwry-350",
            CONF_DISPLAY_MODE: DISPLAY_MODE_WEATHER,
            CONF_WEATHER_HOURS: ["12", "6", "6"],
        },
        default_panel_id="bwry-350",
    )
    assert merged[CONF_DISPLAY_MODE] == DISPLAY_MODE_WEATHER
    assert merged[CONF_WEATHER_ENTITY_ID] == "weather.home"
    assert merged[CONF_WEATHER_HOURS] == [6, 12]

    cleared = merge_options_user_input(
        merged,
        {
            CONF_PANEL_ID: "bwry-350",
            CONF_DISPLAY_MODE: DISPLAY_MODE_WEATHER,
            CONF_WEATHER_ENTITY_ID: "",
            CONF_WEATHER_HOURS: [],
        },
        default_panel_id="bwry-350",
    )
    assert cleared[CONF_WEATHER_ENTITY_ID] is None
    assert cleared[CONF_WEATHER_HOURS] == []
