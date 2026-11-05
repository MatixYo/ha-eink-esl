"""Display mode model: image vs weather (+ refresh hours).

Pure helpers — no Home Assistant imports — so unit tests stay lightweight.
"""

from __future__ import annotations

from typing import Any, Literal

from .const import (
    CONF_DISPLAY_MODE,
    CONF_PANEL_ID,
    CONF_ROTATE_180,
    CONF_WEATHER_ENTITY_ID,
    CONF_WEATHER_HOURS,
    DISPLAY_MODE_IMAGE,
    DISPLAY_MODE_WEATHER,
)

DisplayMode = Literal["image", "weather"]

_VALID_MODES = frozenset({DISPLAY_MODE_IMAGE, DISPLAY_MODE_WEATHER})


def normalize_display_mode(value: Any) -> DisplayMode:
    """Return ``image`` or ``weather`` (default ``image``)."""
    text = str(value or "").strip().lower()
    if text in _VALID_MODES:
        return text  # type: ignore[return-value]
    return DISPLAY_MODE_IMAGE


def normalize_weather_hours(value: Any) -> list[int]:
    """Parse a list of whole clock hours (0–23), unique and sorted.

    Accepts ``list`` / ``tuple`` of ints, or a comma/space-separated string
    like ``\"6, 12\"`` / ``\"6 12\"``. Invalid tokens are skipped.
    """
    if value is None:
        return []
    if isinstance(value, str):
        parts = value.replace(";", ",").replace(" ", ",").split(",")
        raw_items: list[Any] = [part.strip() for part in parts if part.strip()]
    elif isinstance(value, (list, tuple, set)):
        raw_items = list(value)
    elif isinstance(value, int):
        raw_items = [value]
    else:
        return []

    hours: set[int] = set()
    for item in raw_items:
        try:
            hour = int(item)
        except (TypeError, ValueError):
            continue
        if 0 <= hour <= 23:
            hours.add(hour)
    return sorted(hours)


def normalize_weather_entity_id(value: Any) -> str | None:
    """Return a ``weather.*`` entity id, or ``None`` if missing/invalid."""
    if value is None:
        return None
    text = str(value).strip()
    if not text.startswith("weather."):
        return None
    return text


def normalize_rotate_180(value: Any) -> bool:
    """Return whether the panel framebuffer should be rotated 180°."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value or "").strip().lower()
    return text in {"1", "true", "yes", "on"}


def migrate_entry_options(
    options: dict[str, Any] | None,
    data: dict[str, Any] | None = None,
    *,
    default_panel_id: str | None = None,
) -> dict[str, Any]:
    """Fill display-mode keys; preserve existing panel / weather settings.

    Missing ``display_mode`` defaults to ``image`` so current installs keep
    manual-image behaviour until the user opts into weather.
    """
    options = dict(options or {})
    data = dict(data or {})

    panel = options.get(CONF_PANEL_ID, data.get(CONF_PANEL_ID, default_panel_id))
    if panel is not None:
        options[CONF_PANEL_ID] = str(panel)

    options[CONF_DISPLAY_MODE] = normalize_display_mode(
        options.get(CONF_DISPLAY_MODE)
    )
    options[CONF_WEATHER_HOURS] = normalize_weather_hours(
        options.get(CONF_WEATHER_HOURS)
    )

    options[CONF_WEATHER_ENTITY_ID] = normalize_weather_entity_id(
        options.get(CONF_WEATHER_ENTITY_ID)
    )
    options[CONF_ROTATE_180] = normalize_rotate_180(
        options.get(CONF_ROTATE_180)
    )

    return options


def options_need_migration(options: dict[str, Any] | None) -> bool:
    """True when setup should persist normalized display-mode defaults."""
    options = dict(options or {})
    if CONF_DISPLAY_MODE not in options:
        return True
    if CONF_WEATHER_HOURS not in options:
        return True
    if CONF_ROTATE_180 not in options:
        return True
    if options.get(CONF_DISPLAY_MODE) != normalize_display_mode(
        options.get(CONF_DISPLAY_MODE)
    ):
        return True
    if options.get(CONF_WEATHER_HOURS) != normalize_weather_hours(
        options.get(CONF_WEATHER_HOURS)
    ):
        return True
    if options.get(CONF_ROTATE_180) != normalize_rotate_180(
        options.get(CONF_ROTATE_180)
    ):
        return True
    return False


def validate_display_options(options: dict[str, Any] | None) -> str | None:
    """Return a translation error key, or ``None`` when options are valid.

    Weather mode requires a ``weather.*`` entity. Hours are always normalized
    elsewhere; this only checks the mode/entity pairing.
    """
    options = dict(options or {})
    mode = normalize_display_mode(options.get(CONF_DISPLAY_MODE))
    if mode != DISPLAY_MODE_WEATHER:
        return None
    if normalize_weather_entity_id(options.get(CONF_WEATHER_ENTITY_ID)) is None:
        return "weather_entity_required"
    return None


def merge_options_user_input(
    current: dict[str, Any] | None,
    user_input: dict[str, Any],
    data: dict[str, Any] | None = None,
    *,
    default_panel_id: str | None = None,
) -> dict[str, Any]:
    """Merge Configure form values into normalized entry options.

    Keys omitted from ``user_input`` keep their previous values (HA may omit
    untouched optional fields). An explicit empty hours list or blank entity
    clears that setting.
    """
    merged = {**(current or {}), **user_input}
    return migrate_entry_options(
        merged, data, default_panel_id=default_panel_id
    )
