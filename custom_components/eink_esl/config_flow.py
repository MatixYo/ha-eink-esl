"""Config flow for E-Ink ESL (discovery + manual address, one entry per label)."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import (
    CONF_DISPLAY_MODE,
    CONF_PANEL_ID,
    CONF_ROTATE_180,
    CONF_WEATHER_ENTITY_ID,
    CONF_WEATHER_HOURS,
    DISPLAY_MODE_IMAGE,
    DISPLAY_MODE_WEATHER,
    DOMAIN,
)
from .discovery import discovery_title, is_esl_candidate
from .display_mode import (
    merge_options_user_input,
    migrate_entry_options,
    normalize_display_mode,
    normalize_rotate_180,
    normalize_weather_entity_id,
    normalize_weather_hours,
    validate_display_options,
)
from .protocol import DEFAULT_PANEL_ID, PANELS

MANUAL_ENTRY = "__manual__"

PANEL_CHOICES = {panel.id: panel.label for panel in PANELS}

DISPLAY_MODE_OPTIONS = [
    {"value": DISPLAY_MODE_IMAGE, "label": "Image"},
    {"value": DISPLAY_MODE_WEATHER, "label": "Weather"},
]

HOUR_OPTIONS = [
    {"value": str(hour), "label": f"{hour:02d}:00"} for hour in range(24)
]


def _panel_schema(default: str = DEFAULT_PANEL_ID) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_PANEL_ID, default=default): vol.In(PANEL_CHOICES),
        }
    )


def _options_schema(
    *,
    panel_id: str,
    display_mode: str,
    weather_entity_id: str | None,
    weather_hours: list[int],
    rotate_180: bool,
) -> vol.Schema:
    """Build the Configure form (panel + display zone + weather schedule)."""
    entity_key: Any
    if weather_entity_id:
        entity_key = vol.Optional(
            CONF_WEATHER_ENTITY_ID, default=weather_entity_id
        )
    else:
        entity_key = vol.Optional(CONF_WEATHER_ENTITY_ID)

    fields: dict[Any, Any] = {
        vol.Required(CONF_PANEL_ID, default=panel_id): vol.In(PANEL_CHOICES),
        vol.Required(
            CONF_DISPLAY_MODE, default=display_mode
        ): SelectSelector(
            SelectSelectorConfig(
                options=DISPLAY_MODE_OPTIONS,
                mode=SelectSelectorMode.LIST,
            )
        ),
        entity_key: EntitySelector(EntitySelectorConfig(domain="weather")),
        vol.Optional(
            CONF_WEATHER_HOURS,
            default=[str(hour) for hour in weather_hours],
        ): SelectSelector(
            SelectSelectorConfig(
                options=HOUR_OPTIONS,
                multiple=True,
                mode=SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Optional(CONF_ROTATE_180, default=rotate_180): BooleanSelector(),
    }
    return vol.Schema(fields)


class EinkEslConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for E-Ink ESL."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._discovered_devices: dict[str, str] = {}
        self._address: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> EinkEslOptionsFlow:
        """Return the options flow for panel / display mode."""
        return EinkEslOptionsFlow()

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a Bluetooth advertisement match from the manifest."""
        if not is_esl_candidate(discovery_info):
            return self.async_abort(reason="not_supported")

        await self.async_set_unique_id(discovery_info.address.upper())
        self._abort_if_unique_id_configured()

        self._discovery_info = discovery_info
        self._address = discovery_info.address.upper()
        title = discovery_title(discovery_info)
        self.context["title_placeholders"] = {"name": title}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm a discovered label, then pick the panel model."""
        assert self._address is not None
        if user_input is not None:
            return await self.async_step_panel()

        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders=self.context.get("title_placeholders", {}),
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick a discovered device or switch to manual address entry."""
        errors: dict[str, str] = {}
        # Prefer unique_id, but also data[address] — older entries may lack unique_id
        # and would otherwise reappear under Add device forever.
        current_ids = {
            unique_id.upper()
            for unique_id in self._async_current_ids(include_ignore=False)
            if unique_id
        }
        current_ids.update(
            str(entry.data.get(CONF_ADDRESS, "")).strip().upper()
            for entry in self._async_current_entries(include_ignore=False)
            if entry.data.get(CONF_ADDRESS)
        )
        self._discovered_devices = {}
        for discovery_info in async_discovered_service_info(self.hass, True):
            address = discovery_info.address.upper()
            if address in current_ids or address in self._discovered_devices:
                continue
            if not is_esl_candidate(discovery_info):
                continue
            self._discovered_devices[address] = discovery_title(discovery_info)

        if user_input is not None:
            selection = user_input[CONF_ADDRESS]
            if selection == MANUAL_ENTRY:
                return await self.async_step_manual()
            address = selection.strip().upper()
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            self._address = address
            return await self.async_step_panel()

        choices = dict(self._discovered_devices)
        choices[MANUAL_ENTRY] = "Enter Bluetooth address manually…"
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_ADDRESS): vol.In(choices)}
            ),
            errors=errors,
        )

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manual Bluetooth address entry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            address = user_input[CONF_ADDRESS].strip().upper()
            if len(address) < 11:
                errors["base"] = "invalid_address"
            else:
                await self.async_set_unique_id(address, raise_on_progress=False)
                self._abort_if_unique_id_configured()
                self._address = address
                return await self.async_step_panel()

        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema({vol.Required(CONF_ADDRESS): cv.string}),
            errors=errors,
        )

    async def async_step_panel(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the panel model / type code for this label."""
        assert self._address is not None
        if user_input is not None:
            panel_id = user_input[CONF_PANEL_ID]
            title = (
                discovery_title(self._discovery_info)
                if self._discovery_info is not None
                else f"ESL {self._address}"
            )
            return self.async_create_entry(
                title=title,
                data={CONF_ADDRESS: self._address},
                options=migrate_entry_options(
                    {CONF_PANEL_ID: panel_id},
                    default_panel_id=DEFAULT_PANEL_ID,
                ),
            )

        return self.async_show_form(
            step_id="panel",
            data_schema=_panel_schema(),
            description_placeholders={"address": self._address},
        )


class EinkEslOptionsFlow(OptionsFlow):
    """Options flow: panel model, display mode, weather entity and hours."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage panel + display zone settings."""
        entry = self.config_entry
        current = migrate_entry_options(
            dict(entry.options),
            dict(entry.data),
            default_panel_id=DEFAULT_PANEL_ID,
        )
        errors: dict[str, str] = {}

        if user_input is not None:
            merged = merge_options_user_input(
                dict(entry.options),
                user_input,
                dict(entry.data),
                default_panel_id=DEFAULT_PANEL_ID,
            )
            error_key = validate_display_options(merged)
            if error_key is None:
                return self.async_create_entry(title="", data=merged)
            errors["base"] = error_key
            # Re-show with the user's attempted values.
            current = merged

        panel_id = str(
            current.get(
                CONF_PANEL_ID,
                entry.data.get(CONF_PANEL_ID, DEFAULT_PANEL_ID),
            )
        )
        if panel_id not in PANEL_CHOICES:
            panel_id = DEFAULT_PANEL_ID

        return self.async_show_form(
            step_id="init",
            data_schema=_options_schema(
                panel_id=panel_id,
                display_mode=normalize_display_mode(
                    current.get(CONF_DISPLAY_MODE)
                ),
                weather_entity_id=normalize_weather_entity_id(
                    current.get(CONF_WEATHER_ENTITY_ID)
                ),
                weather_hours=normalize_weather_hours(
                    current.get(CONF_WEATHER_HOURS)
                ),
                rotate_180=normalize_rotate_180(
                    current.get(CONF_ROTATE_180)
                ),
            ),
            errors=errors,
            description_placeholders={
                "address": entry.data.get(CONF_ADDRESS, ""),
            },
        )
