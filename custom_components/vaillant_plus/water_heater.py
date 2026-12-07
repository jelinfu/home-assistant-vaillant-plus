"""The Vaillant Plus water heater platform."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.water_heater import (
    WaterHeaterEntity,
    WaterHeaterEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, PRECISION_HALVES, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .client import VaillantClient
from .const import (
    API_CLIENT,
    CONF_DID,
    DOMAIN,
    WATER_HEATER_OFF,
    WATER_HEATER_ON,
)
from .discovery import MissingAttributeWarning, async_register_discovery
from .entity import VaillantEntity
from .utils import valid_temperature

_LOGGER = logging.getLogger(__name__)

DEFAULT_MIN_TEMPERATURE = 35.0
DEFAULT_MAX_TEMPERATURE = 65.0

DHW_ENABLE_ATTRS = (
    "WarmStar_Tank_Loading_Enable",
    "Enabled_DHW",
    "DHW_switch",
)
DHW_ENABLE_WRITE_PRIORITY = (
    "DHW_switch",
    "WarmStar_Tank_Loading_Enable",
    "Enabled_DHW",
)
DHW_SETPOINT_ATTRS = ("Current_DHW_Setpoint", "DHW_readSetPoint", "DHW_setpoint")

SUPPORTED_FEATURES = (
    WaterHeaterEntityFeature.TARGET_TEMPERATURE
    | WaterHeaterEntityFeature.OPERATION_MODE
    | WaterHeaterEntityFeature.ON_OFF
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_devices: AddEntitiesCallback
) -> bool:
    """Set up Vaillant water heater entity from a config entry."""
    device_id = entry.data.get(CONF_DID)
    client: VaillantClient = hass.data[DOMAIN][API_CLIENT][entry.entry_id]

    added_entities: list[str] = []
    missing_attribute_warning = MissingAttributeWarning(_LOGGER, "Water Heater")

    @callback
    def async_new_water_heater(device_attrs: dict[str, Any]) -> None:
        if "water_heater" in added_entities:
            _LOGGER.debug("Already added water_heater device. skip.")
            return

        if all(device_attrs.get(attr) is None for attr in DHW_SETPOINT_ATTRS):
            missing_attribute_warning.report(DHW_SETPOINT_ATTRS, device_attrs)
            return

        _LOGGER.debug("New water heater found, %s", device_attrs)
        added_entities.append("water_heater")
        async_add_devices([VaillantWaterHeater(client)])

    async_register_discovery(hass, device_id, client, async_new_water_heater)

    return True


class VaillantWaterHeater(VaillantEntity, WaterHeaterEntity):
    """Vaillant domestic hot water entity with dynamic attribute mapping."""

    _attr_has_entity_name = True
    _attr_translation_key = "domestic_hot_water"

    def _dhw_enabled_value(self) -> Any:
        for attr in DHW_ENABLE_ATTRS:
            value = self.get_device_attr(attr)
            if value is not None:
                return value
        return None

    def _resolve_dhw_enable_write_attr(self) -> str:
        """Pick the DHW switch attribute that this hardware family actually reports."""
        for attr in DHW_ENABLE_WRITE_PRIORITY:
            if attr in self.device_attrs and self.device_attrs[attr] is not None:
                return attr
        return "WarmStar_Tank_Loading_Enable"

    @property
    def should_poll(self) -> bool:
        return False

    @property
    def unique_id(self) -> str:
        return f"{self.device.id}_water_heater"

    @property
    def supported_features(self) -> int:
        return SUPPORTED_FEATURES

    @property
    def precision(self) -> float:
        return PRECISION_HALVES

    @property
    def native_temperature_unit(self) -> str:
        return UnitOfTemperature.CELSIUS

    @property
    def current_operation(self) -> str | None:
        value = self._dhw_enabled_value()
        if value is None:
            return None
        if value in (1, True, "1", "true", "True", "on"):
            return WATER_HEATER_ON
        return WATER_HEATER_OFF

    @property
    def operation_list(self) -> list[str] | None:
        return [WATER_HEATER_ON, WATER_HEATER_OFF]

    @property
    def native_current_temperature(self) -> float | None:
        value = valid_temperature(self.get_device_attr("Tank_temperature"))
        if value is not None:
            return value
        return valid_temperature(self.get_device_attr("Flow_temperature"))

    def _dhw_target_temperature_value(self) -> Any:
        for attr in DHW_SETPOINT_ATTRS:
            value = valid_temperature(self.get_device_attr(attr))
            if value is not None:
                return value
        return None

    @property
    def native_target_temperature(self) -> float | None:
        return self._dhw_target_temperature_value()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new DHW target temperature and mirror read-only setpoint attrs optimistically."""
        new_temperature = kwargs.get(ATTR_TEMPERATURE)
        if new_temperature is None:
            return

        _LOGGER.debug("Setting DHW target temperature to: %s", new_temperature)
        await self.send_command("DHW_setpoint", new_temperature)

        # Mirror to higher-priority read-back attributes so the UI never snaps back
        # before the cloud echoes the updated setpoint.
        for attr in ("Current_DHW_Setpoint", "DHW_readSetPoint"):
            if attr in self.device_attrs and self.device_attrs[attr] is not None:
                self.set_optimistic_value(attr, new_temperature)

    async def _async_set_dhw_enabled(self, enabled: bool) -> None:
        """Turn domestic hot water on or off using the device's supported attribute."""
        write_attr = self._resolve_dhw_enable_write_attr()
        current_val = self.get_device_attr(write_attr)
        payload_val: Any = bool(enabled) if isinstance(current_val, bool) else (1 if enabled else 0)

        _LOGGER.debug("Setting DHW %s to %r", write_attr, payload_val)
        await self.send_command(write_attr, payload_val)

        for attr in DHW_ENABLE_ATTRS:
            if attr != write_attr and attr in self.device_attrs and self.device_attrs[attr] is not None:
                existing = self.device_attrs[attr]
                mirrored: Any = bool(enabled) if isinstance(existing, bool) else (1 if enabled else 0)
                self.set_optimistic_value(attr, mirrored)

    async def async_set_operation_mode(self, operation_mode: str) -> None:
        await self._async_set_dhw_enabled(operation_mode != WATER_HEATER_OFF)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set_dhw_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set_dhw_enabled(False)

    @property
    def min_temp(self) -> float:
        value = valid_temperature(self.get_device_attr("Lower_Limitation_of_DHW_Setpoint"))
        if value is None:
            return DEFAULT_MIN_TEMPERATURE
        return value

    @property
    def max_temp(self) -> float:
        value = valid_temperature(self.get_device_attr("Upper_Limitation_of_DHW_Setpoint"))
        if value is None:
            return DEFAULT_MAX_TEMPERATURE
        return value
