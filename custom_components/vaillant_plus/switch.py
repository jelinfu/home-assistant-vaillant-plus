"""Experimental writable switch entities for Vaillant Plus (disabled by default)."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .client import VaillantClient
from .const import API_CLIENT, CONF_DID, DOMAIN
from .discovery import async_register_discovery
from .entity import VaillantEntity

_LOGGER = logging.getLogger(__name__)

WEATHER_COMPENSATION_ATTR = "Weather_compensation"

SWITCH_DESCRIPTIONS = (
    SwitchEntityDescription(
        key=WEATHER_COMPENSATION_ATTR,
        name="Weather compensation switch (Experimental)",
        translation_key="weather_compensation_switch",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> bool:
    """Set up Vaillant switch entities."""
    device_id = entry.data.get(CONF_DID)
    client: VaillantClient = hass.data[DOMAIN][API_CLIENT][entry.entry_id]

    added_entities: list[str] = []

    @callback
    def async_new_entities(device_attrs: dict[str, Any]) -> None:
        new_entities: list[VaillantSwitchEntity] = []
        for description in SWITCH_DESCRIPTIONS:
            if (
                description.key in device_attrs
                and description.key not in added_entities
            ):
                new_entities.append(VaillantSwitchEntity(client, description))
                added_entities.append(description.key)
        if new_entities:
            async_add_entities(new_entities)

    async_register_discovery(hass, device_id, client, async_new_entities)
    return True


class VaillantSwitchEntity(VaillantEntity, SwitchEntity):
    """Writable experimental Vaillant switch entity."""

    _attr_has_entity_name = True

    def __init__(
        self,
        client: VaillantClient,
        description: SwitchEntityDescription,
    ) -> None:
        super().__init__(client)
        self.entity_description = description
        self._attr_entity_registry_enabled_default = description.entity_registry_enabled_default

    @property
    def unique_id(self) -> str:
        return f"{self.device.id}_weather_compensation_switch"

    @callback
    def update_from_latest_data(self, data: dict[str, Any]) -> None:
        key = self.entity_description.key
        if key not in data:
            return
        value = data.get(key)
        if value is None:
            self._attr_is_on = None
            return
        if isinstance(value, bool):
            self._attr_is_on = value
            return
        try:
            self._attr_is_on = bool(int(value))
        except (TypeError, ValueError):
            self._attr_is_on = str(value).lower() in ("true", "on", "1")

    async def async_turn_on(self, **kwargs: Any) -> None:
        key = self.entity_description.key
        current = self.get_device_attr(key)
        payload: Any = True if isinstance(current, bool) else 1
        await self.send_command(key, payload)

    async def async_turn_off(self, **kwargs: Any) -> None:
        key = self.entity_description.key
        current = self.get_device_attr(key)
        payload: Any = False if isinstance(current, bool) else 0
        await self.send_command(key, payload)
