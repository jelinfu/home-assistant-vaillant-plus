"""Vaillant binary sensors."""
from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any, Callable

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .client import VaillantClient
from .const import API_CLIENT, CONF_DID, DOMAIN
from .discovery import async_register_discovery
from .entity import VaillantDiagnosticEntity, VaillantEntity
from .utils import parse_burn_status_code

_LOGGER = logging.getLogger(__name__)


@dataclass
class VaillantBinarySensorDescriptionMixin:
    """Define an entity description mixin for binary sensors."""

    on_state: Any


@dataclass
class VaillantBinarySensorDescription(
    BinarySensorEntityDescription, VaillantBinarySensorDescriptionMixin
):
    """Describe a Vaillant binary sensor."""


BINARY_SENSOR_DESCRIPTIONS = (
    VaillantBinarySensorDescription(
        key="Circulation_Enable",
        name="Circulation",
        translation_key="circulation_enable",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_category=EntityCategory.DIAGNOSTIC,
        on_state=1,
    ),
    VaillantBinarySensorDescription(
        key="Heating_Enable",
        name="Heating",
        translation_key="heating_enable",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_category=EntityCategory.DIAGNOSTIC,
        on_state=1,
    ),
    VaillantBinarySensorDescription(
        key="WarmStar_Tank_Loading_Enable",
        name="WarmStar tank loading",
        translation_key="warmstar_tank_loading_enable",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_category=EntityCategory.DIAGNOSTIC,
        on_state=1,
    ),
    VaillantBinarySensorDescription(
        key="Enabled_Heating",
        name="Heating boiler",
        translation_key="enabled_heating",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_category=EntityCategory.DIAGNOSTIC,
        on_state=1,
    ),
    VaillantBinarySensorDescription(
        key="Enabled_DHW",
        name="Domestic hot water",
        translation_key="enabled_dhw",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_category=EntityCategory.DIAGNOSTIC,
        on_state=1,
    ),
    VaillantBinarySensorDescription(
        key="BMU_Platform",
        name="BMU platform",
        translation_key="bmu_platform",
        entity_category=EntityCategory.DIAGNOSTIC,
        on_state=1,
    ),
    VaillantBinarySensorDescription(
        key="Weather_compensation",
        name="Weather compensation",
        translation_key="weather_compensation",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_category=EntityCategory.DIAGNOSTIC,
        on_state=1,
    ),
    VaillantBinarySensorDescription(
        key="RF_Status",
        name="EBus status",
        translation_key="rf_status",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        on_state=3,
    ),
    VaillantBinarySensorDescription(
        key="Boiler_info3_bit0",
        name="Boiler heating demand",
        translation_key="boiler_info3_bit0",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_category=EntityCategory.DIAGNOSTIC,
        on_state=True,
    ),
    VaillantBinarySensorDescription(
        key="Boiler_info5_bit4",
        name="Boiler need refill water",
        translation_key="boiler_info5_bit4",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        on_state=True,
    ),
)

_BURN_DERIVED_SPECS: tuple[tuple[str, str, BinarySensorDeviceClass, EntityCategory | None, Callable[[int], bool]], ...] = (
    (
        "ch_burning",
        "Central heating burning",
        BinarySensorDeviceClass.RUNNING,
        None,
        lambda code: code == 4,
    ),
    (
        "dhw_burning",
        "Domestic hot water burning",
        BinarySensorDeviceClass.RUNNING,
        None,
        lambda code: code in (14, 24),
    ),
    (
        "anti_cycling_lock",
        "Anti-cycling lock (S.8)",
        BinarySensorDeviceClass.PROBLEM,
        EntityCategory.DIAGNOSTIC,
        lambda code: code == 8,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> bool:
    """Set up Vaillant binary sensors."""
    device_id = entry.data.get(CONF_DID)
    client: VaillantClient = hass.data[DOMAIN][API_CLIENT][entry.entry_id]

    added_entities: list[str] = []

    @callback
    def async_new_entities(device_attrs: dict[str, Any]) -> None:
        _LOGGER.debug("add vaillant binary sensor entities. device attrs: %s", device_attrs)
        new_entities: list[BinarySensorEntity] = []
        for description in BINARY_SENSOR_DESCRIPTIONS:
            if (
                description.key in device_attrs
                and description.key not in added_entities
            ):
                new_entities.append(VaillantBinarySensorEntity(client, description))
                added_entities.append(description.key)

        if "burn_status" in device_attrs:
            for key, name, device_class, category, predicate in _BURN_DERIVED_SPECS:
                if key not in added_entities:
                    new_entities.append(
                        VaillantBurnDerivedBinarySensor(
                            client,
                            key=key,
                            name=name,
                            device_class=device_class,
                            entity_category=category,
                            predicate=predicate,
                        )
                    )
                    added_entities.append(key)

        if "cloud_connected" not in added_entities:
            new_entities.append(VaillantCloudConnectedBinarySensor(client))
            added_entities.append("cloud_connected")

        if new_entities:
            async_add_entities(new_entities)

    async_register_discovery(hass, device_id, client, async_new_entities)

    return True


class VaillantBinarySensorEntity(VaillantEntity, BinarySensorEntity):
    """Define a Vaillant binary sensor entity."""

    _attr_has_entity_name = True
    entity_description: VaillantBinarySensorDescription

    def __init__(
        self,
        client: VaillantClient,
        description: VaillantBinarySensorDescription,
    ) -> None:
        super().__init__(client)
        self.entity_description = description

    @property
    def unique_id(self) -> str | None:
        return f"{self.device.id}_{self.entity_description.key}"

    @callback
    def update_from_latest_data(self, data: dict[str, Any]) -> None:
        if self.entity_description.key not in data:
            return
        value: Any = data.get(self.entity_description.key)
        self._attr_available = value is not None
        if value is None:
            return

        if self.entity_description.key == "RF_Status":
            self._attr_is_on = value == 3
        elif self.entity_description.key in ("Boiler_info3_bit0", "Boiler_info5_bit4"):
            self._attr_is_on = str(value).startswith("1")
        elif self.entity_description.on_state is not None:
            self._attr_is_on = value == self.entity_description.on_state
        else:
            self._attr_is_on = value is True


class VaillantBurnDerivedBinarySensor(VaillantEntity, BinarySensorEntity):
    """Semantic binary sensor derived from boiler `burn_status` S-code."""

    _attr_has_entity_name = True

    def __init__(
        self,
        client: VaillantClient,
        *,
        key: str,
        name: str,
        device_class: BinarySensorDeviceClass,
        entity_category: EntityCategory | None,
        predicate: Callable[[int], bool],
    ) -> None:
        super().__init__(client)
        self._key = key
        self._attr_name = name
        self._attr_translation_key = key
        self._attr_device_class = device_class
        if entity_category is not None:
            self._attr_entity_category = entity_category
        self._predicate = predicate

    @property
    def unique_id(self) -> str:
        return f"{self.device.id}_{self._key}"

    @callback
    def update_from_latest_data(self, data: dict[str, Any]) -> None:
        if "burn_status" not in data:
            return
        code = parse_burn_status_code(data.get("burn_status"))
        self._attr_available = code is not None
        if code is not None:
            self._attr_is_on = self._predicate(code)


class VaillantCloudConnectedBinarySensor(VaillantDiagnosticEntity, BinarySensorEntity):
    """Diagnostic binary sensor showing real WebSocket stream connectivity."""

    _attr_has_entity_name = True
    _attr_translation_key = "cloud_connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def unique_id(self) -> str:
        return f"{self.device.id}_cloud_connected"

    @property
    def is_on(self) -> bool:
        return self._client.ws_connected

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "within_grace_period": self._client.is_connected and not self._client.ws_connected,
            "disconnected_since": (
                self._client.disconnected_since.isoformat()
                if self._client.disconnected_since is not None
                else None
            ),
            "reconnect_count": self._client.reconnect_count,
            "last_error": self._client.last_error,
        }
