"""The Vaillant Plus climate platform."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import (
    PRESET_COMFORT,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .client import VaillantClient
from .const import API_CLIENT, CONF_DID, DOMAIN
from .device import VaillantDeviceType, resolve_device_type
from .discovery import MissingAttributeWarning, async_register_discovery
from .entity import VaillantEntity
from .utils import parse_burn_status_code, valid_temperature

_LOGGER = logging.getLogger(__name__)

DEFAULT_TEMPERATURE_INCREASE = 0.5
PRESET_SUMMER = "Summer"
PRESET_WINTER = "Winter"

BASE_FEATURES = (
    ClimateEntityFeature.TARGET_TEMPERATURE
    | ClimateEntityFeature.TURN_ON
    | ClimateEntityFeature.TURN_OFF
)
SUPPORTED_HVAC_MODES = [HVACMode.HEAT, HVACMode.OFF]
SUPPORTED_PRESET_MODES = [PRESET_COMFORT]

# Vaillant status code S.4: burner firing for central heating.
BURN_STATUS_HEATING = 4

FLOW_MIN_TEMPERATURE = 30.0
FLOW_MAX_TEMPERATURE = 75.0


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_devices: AddEntitiesCallback
) -> bool:
    """Set up Vaillant climate devices from a config entry."""
    device_id = entry.data.get(CONF_DID)
    client: VaillantClient = hass.data[DOMAIN][API_CLIENT][entry.entry_id]

    added_entities: list[str] = []
    missing_attribute_warning = MissingAttributeWarning(_LOGGER, "Climate")

    @callback
    def async_new_climate(device_attrs: dict[str, Any]) -> None:
        if "climate" in added_entities:
            _LOGGER.debug("Already added climate device. skip.")
            return

        device_type = resolve_device_type(client.device)
        entity_class = _ENTITY_CLASSES[device_type]

        required = entity_class._discovery_attrs  # pylint: disable=protected-access
        if required and all(device_attrs.get(attr) is None for attr in required):
            missing_attribute_warning.report(required, device_attrs)
            return

        _LOGGER.debug("New %s climate found", device_type.value)
        added_entities.append("climate")
        async_add_devices([entity_class(client)])

    async_register_discovery(hass, device_id, client, async_new_climate)

    return True


class VaillantClimate(VaillantEntity, ClimateEntity):
    """Shared behaviour of Vaillant climate entities."""

    _attr_has_entity_name = True
    _attr_translation_key = "central_heating"

    _setpoint_attr: str
    _temperature_attrs: tuple[str, ...] = ()
    _heating_enable_attrs: tuple[str, ...]
    _discovery_attrs: tuple[str, ...]

    def _heating_enabled_value(self) -> Any:
        for attr in self._heating_enable_attrs:
            value = self.get_device_attr(attr)
            if value is not None:
                return value
        return None

    @property
    def should_poll(self) -> bool:
        return False

    @property
    def unique_id(self) -> str:
        return f"{self.device.id}_climate"

    @property
    def supported_features(self) -> int:
        return BASE_FEATURES

    @property
    def native_temperature_unit(self) -> str:
        return UnitOfTemperature.CELSIUS

    @property
    def native_current_temperature(self) -> float | None:
        for attr in self._temperature_attrs:
            value = valid_temperature(self.get_device_attr(attr))
            if value is not None:
                return value
        return None

    @property
    def native_target_temperature(self) -> float | None:
        return valid_temperature(self.get_device_attr(self._setpoint_attr))

    @property
    def hvac_modes(self) -> list[HVACMode]:
        return SUPPORTED_HVAC_MODES

    @property
    def hvac_mode(self) -> HVACMode | None:
        value = self._heating_enabled_value()
        if value is None:
            return None
        if value in (1, True):
            return HVACMode.HEAT
        return HVACMode.OFF

    @property
    def hvac_action(self) -> HVACAction:
        if self._heating_enabled_value() in (0, False):
            return HVACAction.OFF

        current = self.native_current_temperature
        target = self.native_target_temperature
        if current is not None and target is not None and current < target:
            return HVACAction.HEATING

        return HVACAction.IDLE

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Select new HVAC operation mode."""
        _LOGGER.debug("Setting HVAC mode to: %s", hvac_mode)

        if hvac_mode == HVACMode.OFF:
            await self.send_commands({"Heating_Enable": False})
            self._mirror_heating_enable(False)
        elif hvac_mode == HVACMode.HEAT:
            await self.send_commands(
                {
                    "Heating_Enable": True,
                    "Mode_Setting_CH": "Cruising",
                }
            )
            self._mirror_heating_enable(True)

    def _mirror_heating_enable(self, enabled: bool) -> None:
        for attr in self._heating_enable_attrs:
            if attr != "Heating_Enable" and self.get_device_attr(attr) is not None:
                self.set_optimistic_value(attr, int(enabled))

    async def async_turn_on(self) -> None:
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        new_temperature = kwargs.get(ATTR_TEMPERATURE)
        if new_temperature is None:
            return
        _LOGGER.debug("Setting target temperature to: %s", new_temperature)
        await self.send_commands({self._setpoint_attr: new_temperature})


class VaillantVSmartClimate(VaillantClimate):
    """The vSMART thermostat, which controls the temperature of a room."""

    _setpoint_attr = "Room_Temperature_Setpoint_Comfort"
    _temperature_attrs = ("Room_Temperature",)
    _heating_enable_attrs = ("Enabled_Heating", "Heating_Enable")
    _discovery_attrs = _heating_enable_attrs

    @property
    def supported_features(self) -> int:
        return BASE_FEATURES | ClimateEntityFeature.PRESET_MODE

    @property
    def preset_modes(self) -> list[str]:
        return SUPPORTED_PRESET_MODES

    @property
    def preset_mode(self) -> str:
        return PRESET_COMFORT

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        _LOGGER.debug("Setting HVAC preset mode to: %s", preset_mode)


class VaillantGatewayClimate(VaillantClimate):
    """The familyCONNECT gateway, which controls the boiler flow temperature."""

    _setpoint_attr = "Flow_Temperature_Setpoint"
    _heating_enable_attrs = ("Heating_Enable",)
    _discovery_attrs = ()
    _attr_target_temperature_step = 0.5
    _temperature_attrs = ("Flow_temperature",)

    @property
    def hvac_action(self) -> HVACAction:
        if self._heating_enabled_value() in (0, False):
            return HVACAction.OFF

        burn_status = parse_burn_status_code(self.get_device_attr("burn_status"))
        if burn_status is None:
            return super().hvac_action

        if burn_status == BURN_STATUS_HEATING:
            return HVACAction.HEATING
        return HVACAction.IDLE

    @property
    def min_temp(self) -> float:
        value = valid_temperature(self.get_device_attr("Lower_Limitation_of_CH_Setpoint"))
        return FLOW_MIN_TEMPERATURE if value is None else value

    @property
    def max_temp(self) -> float:
        value = valid_temperature(self.get_device_attr("Upper_Limitation_of_CH_Setpoint"))
        return FLOW_MAX_TEMPERATURE if value is None else value


_ENTITY_CLASSES = {
    VaillantDeviceType.VSMART: VaillantVSmartClimate,
    VaillantDeviceType.GATEWAY: VaillantGatewayClimate,
}
