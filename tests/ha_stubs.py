"""Lightweight Home Assistant runtime stubs for local Python 3.9+ unit testing."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import sys
import types
from typing import Any, Callable


def install_ha_stubs() -> None:
    """Install minimal `homeassistant` package stubs if real HA is not installed."""
    if "homeassistant" in sys.modules:
        return

    def _make_module(name: str, is_pkg: bool = False) -> types.ModuleType:
        mod = types.ModuleType(name)
        if is_pkg:
            mod.__path__ = []  # type: ignore[attr-defined]
        sys.modules[name] = mod
        if "." in name:
            parent_name, child_name = name.rsplit(".", 1)
            parent = sys.modules[parent_name]
            setattr(parent, child_name, mod)
        return mod

    ha = _make_module("homeassistant", is_pkg=True)
    ha_const = _make_module("homeassistant.const")
    ha_core = _make_module("homeassistant.core")
    ha_exc = _make_module("homeassistant.exceptions")
    ha_cfg = _make_module("homeassistant.config_entries")
    ha_flow = _make_module("homeassistant.data_entry_flow")
    ha_helpers = _make_module("homeassistant.helpers", is_pkg=True)
    ha_aiohttp = _make_module("homeassistant.helpers.aiohttp_client")
    ha_cv = _make_module("homeassistant.helpers.config_validation")
    ha_disp = _make_module("homeassistant.helpers.dispatcher")
    ha_dev = _make_module("homeassistant.helpers.device_registry")
    ha_entity = _make_module("homeassistant.helpers.entity")
    ha_ep = _make_module("homeassistant.helpers.entity_platform")
    ha_typing = _make_module("homeassistant.helpers.typing")
    ha_comp = _make_module("homeassistant.components", is_pkg=True)
    ha_climate = _make_module("homeassistant.components.climate", is_pkg=True)
    ha_climate_const = _make_module("homeassistant.components.climate.const")
    ha_sensor = _make_module("homeassistant.components.sensor")
    ha_bsensor = _make_module("homeassistant.components.binary_sensor")
    ha_wh = _make_module("homeassistant.components.water_heater")
    ha_number = _make_module("homeassistant.components.number")
    ha_switch = _make_module("homeassistant.components.switch")

    # homeassistant.const
    class Platform(str, Enum):
        CLIMATE = "climate"
        BINARY_SENSOR = "binary_sensor"
        SENSOR = "sensor"
        WATER_HEATER = "water_heater"
        NUMBER = "number"
        SWITCH = "switch"

    class EntityCategory(str, Enum):
        CONFIG = "config"
        DIAGNOSTIC = "diagnostic"

    class UnitOfTemperature(str, Enum):
        CELSIUS = "°C"

    class UnitOfEnergy(str, Enum):
        KILO_WATT_HOUR = "kWh"

    class UnitOfPressure(str, Enum):
        BAR = "bar"

    ha_const.Platform = Platform
    ha_const.EntityCategory = EntityCategory
    ha_const.UnitOfTemperature = UnitOfTemperature
    ha_const.UnitOfEnergy = UnitOfEnergy
    ha_const.UnitOfPressure = UnitOfPressure
    ha_const.EVENT_HOMEASSISTANT_STOP = "homeassistant_stop"
    ha_const.ATTR_TEMPERATURE = "temperature"
    ha_const.PERCENTAGE = "%"
    ha_const.SIGNAL_STRENGTH_DECIBELS_MILLIWATT = "dBm"
    ha_const.PRECISION_HALVES = 0.5

    # homeassistant.exceptions
    class HomeAssistantError(Exception):
        pass

    ha_exc.HomeAssistantError = HomeAssistantError

    # homeassistant.core
    def callback(func: Callable[..., Any]) -> Callable[..., Any]:
        return func

    class _Bus:
        def __init__(self) -> None:
            self.listeners: dict[str, list[Callable[..., Any]]] = {}

        def async_listen_once(self, event_type: str, listener: Callable[..., Any]) -> Callable[[], None]:
            self.listeners.setdefault(event_type, []).append(listener)

            def _unsub() -> None:
                if listener in self.listeners.get(event_type, []):
                    self.listeners[event_type].remove(listener)

            return _unsub

    class HomeAssistant:
        def __init__(self) -> None:
            self.data: dict[str, Any] = {}
            self.bus = _Bus()
            self._dispatchers: dict[str, list[Callable[..., Any]]] = {}
            self.config_entries = _ConfigEntriesManager(self)

        @property
        def loop(self) -> Any:
            import asyncio
            return asyncio.get_running_loop()

    ha_core.callback = callback
    ha_core.HomeAssistant = HomeAssistant

    # homeassistant.helpers.dispatcher
    def async_dispatcher_connect(
        hass: HomeAssistant, signal: str, target: Callable[..., Any]
    ) -> Callable[[], None]:
        hass._dispatchers.setdefault(signal, []).append(target)

        def _unsub() -> None:
            if target in hass._dispatchers.get(signal, []):
                hass._dispatchers[signal].remove(target)

        return _unsub

    def async_dispatcher_send(hass: HomeAssistant, signal: str, *args: Any) -> None:
        for listener in list(hass._dispatchers.get(signal, [])):
            listener(*args)

    ha_disp.async_dispatcher_connect = async_dispatcher_connect
    ha_disp.async_dispatcher_send = async_dispatcher_send

    # homeassistant.helpers.aiohttp_client
    def async_get_clientsession(hass: HomeAssistant, *_: Any) -> Any:
        return hass.data.get("_test_session")

    ha_aiohttp.async_get_clientsession = async_get_clientsession

    # homeassistant.helpers.config_validation
    ha_cv.config_entry_only_config_schema = lambda domain: (lambda cfg: cfg)

    # homeassistant.helpers.typing
    ha_typing.ConfigType = dict

    # homeassistant.helpers.device_registry
    class DeviceInfo(dict):
        pass

    ha_dev.DeviceInfo = DeviceInfo

    # homeassistant.helpers.entity & entity_platform
    @dataclass
    class EntityDescription:
        key: str
        name: str | None = None
        translation_key: str | None = None
        device_class: Any = None
        entity_category: EntityCategory | None = None
        entity_registry_enabled_default: bool = True
        entity_registry_visible_default: bool = True
        icon: str | None = None

    class Entity:
        _attr_available: bool = True
        _attr_has_entity_name: bool = False
        _attr_translation_key: str | None = None
        _attr_entity_category: EntityCategory | None = None
        _attr_entity_registry_enabled_default: bool = True
        _attr_icon: str | None = None
        _attr_name: str | None = None
        _attr_device_class: Any = None
        _attr_extra_state_attributes: dict[str, Any] | None = None
        entity_description: Any = None
        hass: Any = None

        def __init__(self) -> None:
            self._on_remove: list[Callable[[], None]] = []
            self.write_count = 0

        @property
        def available(self) -> bool:
            return self._attr_available

        @property
        def extra_state_attributes(self) -> dict[str, Any] | None:
            return self._attr_extra_state_attributes

        @property
        def entity_registry_enabled_default(self) -> bool:
            if self.entity_description is not None:
                return getattr(self.entity_description, "entity_registry_enabled_default", True)
            return self._attr_entity_registry_enabled_default

        def async_on_remove(self, func: Callable[[], None]) -> None:
            if not hasattr(self, "_on_remove"):
                self._on_remove = []
            self._on_remove.append(func)

        def async_write_ha_state(self) -> None:
            self.write_count = getattr(self, "write_count", 0) + 1

        def async_schedule_update_ha_state(self, force_refresh: bool = False) -> None:
            self.async_write_ha_state()

    ha_entity.Entity = Entity
    ha_entity.EntityDescription = EntityDescription
    ha_ep.AddEntitiesCallback = Any

    # homeassistant.config_entries & data_entry_flow
    class ConfigEntry:
        def __init__(self, entry_id: str, data: dict[str, Any], options: dict[str, Any] | None = None) -> None:
            self.entry_id = entry_id
            self.data = dict(data)
            self.options = dict(options or {})

        def async_create_background_task(self, hass: HomeAssistant, target: Any, name: str = "") -> Any:
            import asyncio
            return asyncio.create_task(target)

    class _ConfigEntriesManager:
        def __init__(self, hass: HomeAssistant) -> None:
            self.hass = hass
            self.entries: dict[str, ConfigEntry] = {}

        def async_update_entry(self, entry: ConfigEntry, *, data: dict[str, Any]) -> bool:
            entry.data = dict(data)
            return True

        async def async_forward_entry_setups(self, entry: ConfigEntry, platforms: Any) -> None:
            return None

        async def async_unload_platforms(self, entry: ConfigEntry, platforms: Any) -> bool:
            return True

        async def async_reload(self, entry_id: str) -> None:
            return None

    class ConfigFlow:
        def __init_subclass__(cls, **kwargs: Any) -> None:
            super().__init_subclass__()

    ha_cfg.ConfigEntry = ConfigEntry
    ha_cfg.ConfigFlow = ConfigFlow
    ha_flow.FlowResult = dict

    # homeassistant.components.climate
    class ClimateEntityFeature:
        TARGET_TEMPERATURE = 1
        PRESET_MODE = 16
        TURN_ON = 128
        TURN_OFF = 256

    class HVACMode(str, Enum):
        HEAT = "heat"
        OFF = "off"

    class HVACAction(str, Enum):
        HEATING = "heating"
        IDLE = "idle"
        OFF = "off"

    class ClimateEntity(Entity):
        @property
        def temperature_unit(self) -> Any:
            return getattr(self, "native_temperature_unit", None)

        @property
        def current_temperature(self) -> Any:
            return getattr(self, "native_current_temperature", None)

        @property
        def target_temperature(self) -> Any:
            return getattr(self, "native_target_temperature", None)

    ha_climate.ClimateEntity = ClimateEntity
    ha_climate_const.PRESET_COMFORT = "comfort"
    ha_climate_const.ClimateEntityFeature = ClimateEntityFeature
    ha_climate_const.HVACAction = HVACAction
    ha_climate_const.HVACMode = HVACMode

    # homeassistant.components.sensor
    class SensorDeviceClass(str, Enum):
        TEMPERATURE = "temperature"
        ENERGY = "energy"
        PRESSURE = "pressure"
        SIGNAL_STRENGTH = "signal_strength"
        TIMESTAMP = "timestamp"

    class SensorStateClass(str, Enum):
        MEASUREMENT = "measurement"
        TOTAL_INCREASING = "total_increasing"

    @dataclass
    class SensorEntityDescription(EntityDescription):
        native_unit_of_measurement: Any = None
        state_class: SensorStateClass | None = None
        suggested_display_precision: int | None = None

    class SensorEntity(Entity):
        _attr_native_value: Any = None

        @property
        def native_value(self) -> Any:
            return self._attr_native_value

    ha_sensor.SensorDeviceClass = SensorDeviceClass
    ha_sensor.SensorEntity = SensorEntity
    ha_sensor.SensorEntityDescription = SensorEntityDescription
    ha_sensor.SensorStateClass = SensorStateClass

    # homeassistant.components.binary_sensor
    class BinarySensorDeviceClass(str, Enum):
        RUNNING = "running"
        CONNECTIVITY = "connectivity"
        PROBLEM = "problem"

    @dataclass
    class BinarySensorEntityDescription(EntityDescription):
        pass

    class BinarySensorEntity(Entity):
        _attr_is_on: bool | None = None

        @property
        def is_on(self) -> bool | None:
            return self._attr_is_on

    ha_bsensor.BinarySensorDeviceClass = BinarySensorDeviceClass
    ha_bsensor.BinarySensorEntity = BinarySensorEntity
    ha_bsensor.BinarySensorEntityDescription = BinarySensorEntityDescription

    # homeassistant.components.water_heater
    class WaterHeaterEntityFeature:
        TARGET_TEMPERATURE = 1
        OPERATION_MODE = 2
        ON_OFF = 4

    class WaterHeaterEntity(Entity):
        @property
        def temperature_unit(self) -> Any:
            return getattr(self, "native_temperature_unit", None)

        @property
        def current_temperature(self) -> Any:
            return getattr(self, "native_current_temperature", None)

        @property
        def target_temperature(self) -> Any:
            return getattr(self, "native_target_temperature", None)

    ha_wh.WaterHeaterEntity = WaterHeaterEntity
    ha_wh.WaterHeaterEntityFeature = WaterHeaterEntityFeature

    # homeassistant.components.number
    class NumberDeviceClass(str, Enum):
        TEMPERATURE = "temperature"

    @dataclass
    class NumberEntityDescription(EntityDescription):
        native_unit_of_measurement: Any = None
        native_min_value: float | None = None
        native_max_value: float | None = None
        native_step: float | None = None

    class NumberEntity(Entity):
        _attr_native_value: float | None = None

        @property
        def native_value(self) -> float | None:
            return self._attr_native_value

    ha_number.NumberDeviceClass = NumberDeviceClass
    ha_number.NumberEntity = NumberEntity
    ha_number.NumberEntityDescription = NumberEntityDescription

    # homeassistant.components.switch
    @dataclass
    class SwitchEntityDescription(EntityDescription):
        pass

    class SwitchEntity(Entity):
        _attr_is_on: bool | None = None

        @property
        def is_on(self) -> bool | None:
            return self._attr_is_on

    ha_switch.SwitchEntity = SwitchEntity
    ha_switch.SwitchEntityDescription = SwitchEntityDescription
