"""Vaillant number entities."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .client import VaillantClient
from .const import API_CLIENT, CONF_DID, DOMAIN
from .device import VaillantDeviceType, resolve_device_type
from .discovery import async_register_discovery
from .entity import VaillantEntity
from .utils import valid_temperature

_LOGGER = logging.getLogger(__name__)

INDOOR_TEMPERATURE = "indoor_temperature"
HEATING_CURVE = "Heating_Curve"

NUMBER_DESCRIPTIONS = (
    NumberEntityDescription(
        key=INDOOR_TEMPERATURE,
        name="Indoor temperature setting",
        translation_key="indoor_temperature_setting",
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=5.0,
        native_max_value=30.0,
        native_step=0.5,
    ),
    NumberEntityDescription(
        key=HEATING_CURVE,
        name="Heating curve setting (Experimental)",
        translation_key="heating_curve_setting",
        native_min_value=0.1,
        native_max_value=4.0,
        native_step=0.05,
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> bool:
    """Set up Vaillant number entities."""
    device_id = entry.data.get(CONF_DID)
    client: VaillantClient = hass.data[DOMAIN][API_CLIENT][entry.entry_id]

    added_entities: list[str] = []

    @callback
    def async_new_entities(device_attrs: dict[str, Any]) -> None:
        if resolve_device_type(client.device) is not VaillantDeviceType.GATEWAY:
            return

        # Without a boiler on the bus there is nothing for these settings to act on.
        if device_attrs.get("ebus_status") == 0:
            return

        new_entities: list[VaillantNumberEntity] = []
        for description in NUMBER_DESCRIPTIONS:
            if (
                description.key in device_attrs
                and description.key not in added_entities
            ):
                new_entities.append(VaillantNumberEntity(client, description))
                added_entities.append(description.key)

        if new_entities:
            async_add_entities(new_entities)

    async_register_discovery(hass, device_id, client, async_new_entities)

    return True


class VaillantNumberEntity(VaillantEntity, NumberEntity):
    """A writable Vaillant setting."""

    _attr_has_entity_name = True

    def __init__(
        self,
        client: VaillantClient,
        description: NumberEntityDescription,
    ) -> None:
        super().__init__(client)
        self.entity_description = description
        self._attr_entity_registry_enabled_default = description.entity_registry_enabled_default

    @property
    def unique_id(self) -> str | None:
        if self.entity_description.key == HEATING_CURVE:
            return f"{self.device.id}_heating_curve_setting"
        return f"{self.device.id}_{self.entity_description.key}"

    @callback
    def update_from_latest_data(self, data: dict[str, Any]) -> None:
        key = self.entity_description.key
        if key not in data:
            return
        raw = data.get(key)
        if self.entity_description.device_class == NumberDeviceClass.TEMPERATURE:
            self._attr_native_value = valid_temperature(raw)
        else:
            try:
                self._attr_native_value = float(raw) if raw is not None else None
            except (TypeError, ValueError):
                self._attr_native_value = None

    async def async_set_native_value(self, value: float) -> None:
        await self.send_command(self.entity_description.key, value)
