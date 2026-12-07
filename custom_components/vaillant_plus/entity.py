"""Base entity classes for Vaillant Plus."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .api import Device
from .client import VaillantClient
from .const import DOMAIN, EVT_CONNECTION_STATE, EVT_DEVICE_UPDATED

_LOGGER = logging.getLogger(__package__)


class VaillantEntity(Entity):
    """Base class for Vaillant entities."""

    def __init__(self, client: VaillantClient) -> None:
        """Initialize the entity."""
        self._client = client

    @property
    def device_attrs(self) -> dict[str, Any]:
        """Return accumulated device attributes."""
        return self._client.device_attrs

    @property
    def device(self) -> Device:
        """Return bound device metadata."""
        assert self._client.device is not None
        return self._client.device

    def get_device_attr(self, attr: str) -> Any:
        """Return a single attribute from the accumulated device state."""
        return self._client.device_attrs.get(attr)

    async def async_added_to_hass(self) -> None:
        """Register state and connection-health callbacks."""

        @callback
        def update(data: dict[str, Any]) -> None:
            _LOGGER.debug("write ha state: %s", data)
            self.update_from_latest_data(data)
            self.async_schedule_update_ha_state()

        @callback
        def on_connection_state(_: dict[str, Any]) -> None:
            self.async_write_ha_state()

        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, EVT_DEVICE_UPDATED.format(self.device.id), update
            )
        )
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, EVT_CONNECTION_STATE.format(self.device.id), on_connection_state
            )
        )

        if len(self.device_attrs) > 0:
            self.update_from_latest_data(self.device_attrs)

    @property
    def should_poll(self) -> bool:
        return False

    @property
    def available(self) -> bool:
        """Return True if the entity has live (or within-grace) device data."""
        if not self._client.is_connected or len(self.device_attrs) == 0:
            return False
        return self._attr_available

    @property
    def device_info(self) -> DeviceInfo:
        """Return device registry metadata."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.device.id)},
            name=self.device.product_name,
            model=self.device.model,
            manufacturer="Vaillant",
        )

    @callback
    def update_from_latest_data(self, data: dict[str, Any]) -> None:
        """Update entity state from pushed attribute deltas."""

    @callback
    def set_optimistic_value(self, attr: str, value: Any) -> None:
        """Apply a value locally without waiting for the cloud websocket echo."""
        self._client.device_attrs[attr] = value
        self.update_from_latest_data({attr: value})
        if self.hass is not None:
            self.async_write_ha_state()

    async def send_command(self, attr: str, value: Any) -> None:
        """Send one attribute to the cloud and apply it locally."""
        await self.send_commands({attr: value})

    async def send_commands(self, attrs: dict[str, Any]) -> None:
        """Send attributes to the cloud and apply them locally if acknowledged."""
        if not await self._client.control_device(attrs):
            detail = self._client.last_error
            suffix = f" ({detail})" if detail else ""
            raise HomeAssistantError(
                f"Failed to send {list(attrs)} to the Vaillant cloud{suffix}"
            )

        for attr, value in attrs.items():
            self.set_optimistic_value(attr, value)


class VaillantDiagnosticEntity(VaillantEntity):
    """Diagnostic entity that stays available while the device is configured."""

    @property
    def available(self) -> bool:
        """Remain available even during cloud WS outages so diagnostics stay visible."""
        return self._client.device is not None and self._attr_available
