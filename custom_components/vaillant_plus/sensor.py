"""Vaillant sensors."""
from __future__ import annotations

from datetime import datetime
import logging
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfEnergy,
    UnitOfPressure,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .client import VaillantClient
from .const import API_CLIENT, CONF_DID, DOMAIN
from .discovery import async_register_discovery
from .entity import VaillantDiagnosticEntity, VaillantEntity
from .utils import (
    decode_gas_consumption,
    describe_burn_status,
    parse_burn_status_code,
    valid_temperature,
)

_LOGGER = logging.getLogger(__name__)


SENSOR_DESCRIPTIONS = (
    SensorEntityDescription(
        key="Room_Temperature_Setpoint_Comfort",
        name="Room temperature setpoint of comfort mode",
        translation_key="room_temperature_setpoint_comfort",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="Room_Temperature_Setpoint_ECO",
        name="Room temperature setpoint of ECO mode",
        translation_key="room_temperature_setpoint_eco",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="Outdoor_Temperature",
        name="Outdoor temperature",
        translation_key="outdoor_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="indoor_temperature",
        name="Indoor temperature",
        translation_key="indoor_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="Room_Temperature",
        name="Room temperature",
        translation_key="room_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="DHW_setpoint",
        name="Domestic hot water setpoint",
        translation_key="dhw_setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="DHW_readSetPoint",
        name="Domestic hot water read setpoint",
        translation_key="dhw_read_setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="Lower_Limitation_of_CH_Setpoint",
        name="Lower limitation of central heating setpoint",
        translation_key="lower_limitation_of_ch_setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="Upper_Limitation_of_CH_Setpoint",
        name="Upper limitation of central heating setpoint",
        translation_key="upper_limitation_of_ch_setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="Lower_Limitation_of_DHW_Setpoint",
        name="Lower limitation of domestic hot water",
        translation_key="lower_limitation_of_dhw_setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="Upper_Limitation_of_DHW_Setpoint",
        name="Upper limitation of domestic hot water",
        translation_key="upper_limitation_of_dhw_setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="Current_DHW_Setpoint",
        name="Current domestic hot water setpoint",
        translation_key="current_dhw_setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="Flow_Temperature_Setpoint",
        name="Flow temperature setpoint",
        translation_key="flow_temperature_setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="Flow_temperature",
        name="Flow temperature",
        translation_key="flow_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="return_temperature",
        name="Return flow temperature",
        translation_key="return_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="Tank_temperature",
        name="Water tank temperature",
        translation_key="tank_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="gas_ch_consumption_today",
        name="Central heating gas consumption today",
        translation_key="gas_ch_consumption_today",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="gas_ch_consumption_yesterday",
        name="Central heating gas consumption yesterday",
        translation_key="gas_ch_consumption_yesterday",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="gas_ch_consumption_monthly",
        name="Central heating gas consumption monthly",
        translation_key="gas_ch_consumption_monthly",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="gas_ch_consumption_yearly",
        name="Central heating gas consumption yearly",
        translation_key="gas_ch_consumption_yearly",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="gas_dhw_consumption_today",
        name="Domestic hot water gas consumption today",
        translation_key="gas_dhw_consumption_today",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="gas_dhw_consumption_yesterday",
        name="Domestic hot water gas consumption yesterday",
        translation_key="gas_dhw_consumption_yesterday",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="gas_dhw_consumption_monthly",
        name="Domestic hot water gas consumption monthly",
        translation_key="gas_dhw_consumption_monthly",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="gas_dhw_consumption_yearly",
        name="Domestic hot water gas consumption yearly",
        translation_key="gas_dhw_consumption_yearly",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="gas_consumption",
        name="Gas consumption",
        translation_key="gas_consumption",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="gas_ch_consumption_today_raw",
        name="Central heating gas consumption today raw",
        translation_key="gas_ch_consumption_today_raw",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_visible_default=False,
    ),
    SensorEntityDescription(
        key="gas_ch_consumption_yesterday_raw",
        name="Central heating gas consumption yesterday raw",
        translation_key="gas_ch_consumption_yesterday_raw",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_visible_default=False,
    ),
    SensorEntityDescription(
        key="gas_ch_consumption_monthly_raw",
        name="Central heating gas consumption monthly raw",
        translation_key="gas_ch_consumption_monthly_raw",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_visible_default=False,
    ),
    SensorEntityDescription(
        key="gas_ch_consumption_yearly_raw",
        name="Central heating gas consumption yearly raw",
        translation_key="gas_ch_consumption_yearly_raw",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_visible_default=False,
    ),
    SensorEntityDescription(
        key="gas_dhw_consumption_today_raw",
        name="Domestic hot water gas consumption today raw",
        translation_key="gas_dhw_consumption_today_raw",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_visible_default=False,
    ),
    SensorEntityDescription(
        key="gas_dhw_consumption_yesterday_raw",
        name="Domestic hot water gas consumption yesterday raw",
        translation_key="gas_dhw_consumption_yesterday_raw",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_visible_default=False,
    ),
    SensorEntityDescription(
        key="gas_dhw_consumption_monthly_raw",
        name="Domestic hot water gas consumption monthly raw",
        translation_key="gas_dhw_consumption_monthly_raw",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_visible_default=False,
    ),
    SensorEntityDescription(
        key="gas_dhw_consumption_yearly_raw",
        name="Domestic hot water gas consumption yearly raw",
        translation_key="gas_dhw_consumption_yearly_raw",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_visible_default=False,
    ),
    SensorEntityDescription(
        key="gas_consumption_raw",
        name="Gas consumption raw",
        translation_key="gas_consumption_raw",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_visible_default=False,
    ),
    SensorEntityDescription(
        key="CH_workTime",
        name="Central heating work time",
        translation_key="ch_work_time",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="CH_startTimes",
        name="Central heating start count",
        translation_key="ch_start_times",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="DHW_workTime",
        name="Domestic hot water work time",
        translation_key="dhw_work_time",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="DHW_startTimes",
        name="Domestic hot water start count",
        translation_key="dhw_start_times",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="CH_power",
        name="Central heating power raw",
        translation_key="ch_power",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="DHW_power",
        name="Domestic hot water power raw",
        translation_key="dhw_power",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="Heating_Curve",
        name="Heating curve",
        translation_key="heating_curve",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="Mode_Setting_CH",
        name="Central heating mode setting",
        translation_key="mode_setting_ch",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="Mode_Setting_DHW",
        name="Domestic hot water mode setting",
        translation_key="mode_setting_dhw",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="Heating_System_Setting",
        name="Heating system setting",
        translation_key="heating_system_setting",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="water_pressure",
        name="Water pressure",
        translation_key="water_pressure",
        device_class=SensorDeviceClass.PRESSURE,
        native_unit_of_measurement=UnitOfPressure.BAR,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="burn_status",
        name="Burn status",
        translation_key="burn_status",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="valueModulation_currentValue",
        name="Burner modulation",
        translation_key="burner_modulation",
        icon="mdi:fire",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SensorEntityDescription(
        key="pump_status",
        name="Pump status",
        translation_key="pump_status",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="fan_status",
        name="Fan status",
        translation_key="fan_status",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="fan_speed",
        name="Fan speed",
        translation_key="fan_speed",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="ebus_status",
        name="eBUS status",
        translation_key="ebus_status",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="modbus_status",
        name="Modbus status",
        translation_key="modbus_status",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="WiFi_RSSI",
        name="Wi-Fi RSSI",
        translation_key="wifi_rssi",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="maintainence_remainTime",
        name="Maintenance remain time",
        translation_key="maintenance_remain_time",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="Fault_List_1",
        name="Fault list 1",
        translation_key="fault_list_1",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="Fault_List_2",
        name="Fault list 2",
        translation_key="fault_list_2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="Fault_List_3",
        name="Fault list 3",
        translation_key="fault_list_3",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="Fault_List_4",
        name="Fault list 4",
        translation_key="fault_list_4",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="Fault_List_5",
        name="Fault list 5",
        translation_key="fault_list_5",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="Gateway_Fault_List_1",
        name="Gateway fault list 1",
        translation_key="gateway_fault_list_1",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="Gateway_Fault_List_2",
        name="Gateway fault list 2",
        translation_key="gateway_fault_list_2",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="Gateway_Fault_List_3",
        name="Gateway fault list 3",
        translation_key="gateway_fault_list_3",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="Gateway_Fault_List_4",
        name="Gateway fault list 4",
        translation_key="gateway_fault_list_4",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SensorEntityDescription(
        key="Gateway_Fault_List_5",
        name="Gateway fault list 5",
        translation_key="gateway_fault_list_5",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


RAW_SUFFIX = "_raw"

GAS_CONSUMPTION_KEYS = frozenset(
    description.key
    for description in SENSOR_DESCRIPTIONS
    if description.key.startswith("gas_")
    and not description.key.endswith(RAW_SUFFIX)
)
RAW_GAS_CONSUMPTION_KEYS = frozenset(
    f"{key}{RAW_SUFFIX}" for key in GAS_CONSUMPTION_KEYS
)


def _attribute(description: SensorEntityDescription) -> str:
    """Return the device attribute a sensor description reads."""
    if description.key in RAW_GAS_CONSUMPTION_KEYS:
        return description.key.removesuffix(RAW_SUFFIX)
    return description.key


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> bool:
    """Set up Vaillant sensors."""
    device_id = entry.data.get(CONF_DID)
    client: VaillantClient = hass.data[DOMAIN][API_CLIENT][entry.entry_id]

    added_entities: list[str] = []

    @callback
    def async_new_entities(device_attrs: dict[str, Any]) -> None:
        _LOGGER.debug("add vaillant sensor entities. device attrs: %s", device_attrs)
        new_entities: list[SensorEntity] = []
        for description in SENSOR_DESCRIPTIONS:
            if (
                _attribute(description) in device_attrs
                and description.key not in added_entities
            ):
                new_entities.append(VaillantSensorEntity(client, description))
                added_entities.append(description.key)

        if "burn_status" in device_attrs and "burn_status_text" not in added_entities:
            new_entities.append(VaillantBurnStatusTextSensor(client))
            added_entities.append("burn_status_text")

        if "last_update" not in added_entities:
            new_entities.append(VaillantLastUpdateSensor(client))
            added_entities.append("last_update")

        if "reconnect_count" not in added_entities:
            new_entities.append(VaillantReconnectCountSensor(client))
            added_entities.append("reconnect_count")

        if new_entities:
            async_add_entities(new_entities)

    async_register_discovery(hass, device_id, client, async_new_entities)

    return True


class VaillantSensorEntity(VaillantEntity, SensorEntity):
    """Define a Vaillant sensor entity."""

    _attr_has_entity_name = True

    def __init__(
        self,
        client: VaillantClient,
        description: SensorEntityDescription,
    ) -> None:
        super().__init__(client)
        self.entity_description = description
        self._attribute = _attribute(description)

    @property
    def unique_id(self) -> str | None:
        return f"{self.device.id}_{self.entity_description.key}"

    @callback
    def update_from_latest_data(self, data: dict[str, Any]) -> None:
        if self._attribute not in data:
            return

        value = data.get(self._attribute)
        if self.entity_description.device_class == SensorDeviceClass.TEMPERATURE:
            value = valid_temperature(value)
        elif self.entity_description.native_unit_of_measurement == PERCENTAGE:
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not 0 <= value <= 100
            ):
                value = None
        self._attr_available = value is not None
        if self.entity_description.key in GAS_CONSUMPTION_KEYS:
            value = decode_gas_consumption(value)
        self._attr_native_value = value


class VaillantBurnStatusTextSensor(VaillantEntity, SensorEntity):
    """Human-readable boiler S-code status sensor derived from `burn_status`."""

    _attr_has_entity_name = True
    _attr_translation_key = "burn_status_text"
    _attr_icon = "mdi:fire-circle"

    @property
    def unique_id(self) -> str:
        return f"{self.device.id}_burn_status_text"

    @callback
    def update_from_latest_data(self, data: dict[str, Any]) -> None:
        if "burn_status" not in data:
            return
        raw = data.get("burn_status")
        text = describe_burn_status(raw)
        self._attr_available = text is not None
        self._attr_native_value = text
        code = parse_burn_status_code(raw)
        self._attr_extra_state_attributes = {"code": code} if code is not None else {}


class VaillantLastUpdateSensor(VaillantDiagnosticEntity, SensorEntity):
    """Diagnostic timestamp of the latest cloud push received."""

    _attr_has_entity_name = True
    _attr_translation_key = "last_update"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def unique_id(self) -> str:
        return f"{self.device.id}_last_update"

    @property
    def native_value(self) -> datetime | None:
        return self._client.last_update_at


class VaillantReconnectCountSensor(VaillantDiagnosticEntity, SensorEntity):
    """Diagnostic counter of cloud WebSocket reconnect episodes."""

    _attr_has_entity_name = True
    _attr_translation_key = "reconnect_count"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:connection"

    @property
    def unique_id(self) -> str:
        return f"{self.device.id}_reconnect_count"

    @property
    def native_value(self) -> int:
        return self._client.reconnect_count
