"""Tests for entities, DHW fixes, semantic burn statuses, diagnostics, and experimental controls."""
from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock

from homeassistant.components.climate.const import HVACAction, HVACMode
from homeassistant.core import HomeAssistant
import pytest

from custom_components.vaillant_plus.api import Device, Token
from custom_components.vaillant_plus.binary_sensor import (
    VaillantCloudConnectedBinarySensor,
    async_setup_entry as setup_binary_sensors,
)
from custom_components.vaillant_plus.client import VaillantClient
from custom_components.vaillant_plus.climate import (
    VaillantGatewayClimate,
    async_setup_entry as setup_climate,
)
from custom_components.vaillant_plus.const import API_CLIENT, CONF_DID, DISPATCHERS, DOMAIN, EVT_DEVICE_CONNECTED
from custom_components.vaillant_plus.diagnostics import REDACTED, async_get_config_entry_diagnostics
from custom_components.vaillant_plus.number import async_setup_entry as setup_numbers
from custom_components.vaillant_plus.sensor import (
    VaillantBurnStatusTextSensor,
    VaillantLastUpdateSensor,
    VaillantReconnectCountSensor,
    async_setup_entry as setup_sensors,
)
from custom_components.vaillant_plus.switch import async_setup_entry as setup_switches
from custom_components.vaillant_plus.utils import decode_gas_consumption, describe_burn_status, valid_temperature
from custom_components.vaillant_plus.water_heater import (
    VaillantWaterHeater,
    async_setup_entry as setup_water_heater,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.dispatcher import async_dispatcher_send


def _make_gateway_client(
    hass: HomeAssistant,
    attrs: dict[str, Any],
    *,
    grace_seconds: float = 0.08,
) -> tuple[VaillantClient, ConfigEntry]:
    device = Device(
        id="gw-123",
        mac="AABBCCDDEEFF",
        product_key="pk-gw",
        product_id=81,
        product_name="智能网关",
        product_verbose_name="WiFiGateway",
        is_online=True,
        is_manager=True,
        group_id=1,
        sno="sno-secret",
        create_time="2026-01-01",
        platform=1,
        model="familyCONNECT",
    )
    token = Token("app", "13800138000", "secret-pw", "tok-1", "uid-1")
    entry = ConfigEntry("entry-1", {CONF_DID: "gw-123", "token": token.serialize()})
    client = VaillantClient(hass, token, "gw-123", grace_seconds=grace_seconds)
    client._device = device
    client._device_attrs = dict(attrs)
    client._mark_ws_alive()

    hass.data.setdefault(DOMAIN, {API_CLIENT: {}, DISPATCHERS: {}})
    hass.data[DOMAIN][API_CLIENT][entry.entry_id] = client
    hass.data[DOMAIN][DISPATCHERS].setdefault("gw-123", [])
    return client, entry


async def test_gateway_climate_compat_and_sentinel_filtering() -> None:
    hass = HomeAssistant()
    client, entry = _make_gateway_client(
        hass,
        {
            "Heating_Enable": 1,
            "Flow_Temperature_Setpoint": 50.0,
            "Flow_temperature": 47.5,
            "Lower_Limitation_of_CH_Setpoint": 30.0,
            "Upper_Limitation_of_CH_Setpoint": 60.0,
            "burn_status": 4,
        },
    )
    added: list[Any] = []
    await setup_climate(hass, entry, added.extend)
    async_dispatcher_send(hass, EVT_DEVICE_CONNECTED.format("gw-123"), client.device_attrs)

    try:
        assert len(added) == 1
        climate: VaillantGatewayClimate = added[0]
        climate.hass = hass
        await climate.async_added_to_hass()

        assert climate.unique_id == "gw-123_climate"
        assert climate.native_target_temperature == 50.0
        assert climate.native_current_temperature == 47.5
        assert climate.native_temperature_unit == "°C"
        assert climate.target_temperature == 50.0
        assert climate.current_temperature == 47.5
        assert climate.min_temp == 30.0
        assert climate.max_temp == 60.0
        assert climate.hvac_mode == HVACMode.HEAT
        assert climate.hvac_action == HVACAction.HEATING

        # S.8 anti-cycling or S.14 DHW must show IDLE, not HEATING
        client.device_attrs["burn_status"] = 8
        assert climate.hvac_action == HVACAction.IDLE
        client.device_attrs["burn_status"] = 14
        assert climate.hvac_action == HVACAction.IDLE

        # 127.5 sentinel falls back to None / default limits
        client.device_attrs["Flow_temperature"] = 127.5
        client.device_attrs["Lower_Limitation_of_CH_Setpoint"] = 127.5
        assert climate.current_temperature is None
        assert climate.min_temp == 30.0
    finally:
        await client.close()


async def test_water_heater_dynamic_switch_and_no_setpoint_snapback() -> None:
    hass = HomeAssistant()
    client, entry = _make_gateway_client(
        hass,
        {
            "DHW_switch": 1,
            "Current_DHW_Setpoint": 45.0,
            "DHW_setpoint": 45.0,
            "Tank_temperature": 127.5,
            "Flow_temperature": 42.0,
        },
    )
    sent: list[dict[str, Any]] = []

    async def fake_control(attrs: dict[str, Any]) -> bool:
        sent.append(attrs)
        return True

    client.control_device = fake_control  # type: ignore[method-assign]

    added: list[Any] = []
    await setup_water_heater(hass, entry, added.extend)
    async_dispatcher_send(hass, EVT_DEVICE_CONNECTED.format("gw-123"), client.device_attrs)

    try:
        wh: VaillantWaterHeater = added[0]
        wh.hass = hass
        await wh.async_added_to_hass()

        assert wh.unique_id == "gw-123_water_heater"
        assert wh.native_current_temperature == 42.0
        assert wh.native_temperature_unit == "°C"
        assert wh.current_temperature == 42.0  # Tank 127.5 sentinel falls back to Flow_temperature

        # Turning off writes DHW_switch (matching what gateway actually reported)
        await wh.async_turn_off()
        assert sent[-1] == {"DHW_switch": 0}
        assert wh.current_operation == "off"

        # Setting temperature writes DHW_setpoint AND mirrors Current_DHW_Setpoint to prevent snap-back
        await wh.async_set_temperature(temperature=48.0)
        assert sent[-1] == {"DHW_setpoint": 48.0}
        assert wh.native_target_temperature == 48.0
        assert wh.target_temperature == 48.0
    finally:
        await client.close()


async def test_semantic_burn_status_and_diagnostic_availability_beyond_grace() -> None:
    hass = HomeAssistant()
    client, entry = _make_gateway_client(
        hass,
        {
            "burn_status": 8,
            "Flow_temperature": 44.0,
        },
        grace_seconds=0.06,
    )
    sensors: list[Any] = []
    binaries: list[Any] = []
    await setup_sensors(hass, entry, sensors.extend)
    await setup_binary_sensors(hass, entry, binaries.extend)
    async_dispatcher_send(hass, EVT_DEVICE_CONNECTED.format("gw-123"), client.device_attrs)

    try:
        for ent in sensors + binaries:
            ent.hass = hass
            await ent.async_added_to_hass()

        status_text = next(s for s in sensors if isinstance(s, VaillantBurnStatusTextSensor))
        last_update = next(s for s in sensors if isinstance(s, VaillantLastUpdateSensor))
        reconnect_cnt = next(s for s in sensors if isinstance(s, VaillantReconnectCountSensor))
        cloud_conn = next(b for b in binaries if isinstance(b, VaillantCloudConnectedBinarySensor))
        anti_lock = next(b for b in binaries if b.unique_id == "gw-123_anti_cycling_lock")
        ch_burn = next(b for b in binaries if b.unique_id == "gw-123_ch_burning")
        flow_sensor = next(s for s in sensors if s.unique_id == "gw-123_Flow_temperature")

        assert status_text.native_value == "防频繁启停锁 (S.8)"
        assert status_text.extra_state_attributes == {"code": 8}
        assert anti_lock.is_on is True
        assert anti_lock._attr_name is None
        assert ch_burn._attr_name is None
        assert ch_burn.is_on is False
        assert cloud_conn.is_on is True
        assert flow_sensor.available is True

        # Trigger disconnect and wait past grace period
        client._handle_ws_disconnect("timeout")
        assert cloud_conn.is_on is False
        assert flow_sensor.available is True  # still within grace

        await asyncio.sleep(0.1)
        assert flow_sensor.available is False  # business entity marks unavailable!
        assert status_text.available is False
        # Diagnostic entities remain available so user/automations can inspect outage!
        assert cloud_conn.available is True
        assert last_update.available is True
        assert reconnect_cnt.available is True
        assert reconnect_cnt.native_value == 1
    finally:
        await client.close()


async def test_experimental_controls_disabled_by_default_and_writable() -> None:
    hass = HomeAssistant()
    client, entry = _make_gateway_client(
        hass,
        {
            "ebus_status": 1,
            "indoor_temperature": 21.0,
            "Heating_Curve": 1.2,
            "Weather_compensation": 0,
        },
    )
    client.control_device = AsyncMock(return_value=True)  # type: ignore[method-assign]

    numbers: list[Any] = []
    switches: list[Any] = []
    await setup_numbers(hass, entry, numbers.extend)
    await setup_switches(hass, entry, switches.extend)
    async_dispatcher_send(hass, EVT_DEVICE_CONNECTED.format("gw-123"), client.device_attrs)

    try:
        for ent in numbers + switches:
            ent.hass = hass
            await ent.async_added_to_hass()

        indoor_num = next(n for n in numbers if n.unique_id == "gw-123_indoor_temperature")
        curve_num = next(n for n in numbers if n.unique_id == "gw-123_heating_curve_setting")
        wc_switch = next(s for s in switches if s.unique_id == "gw-123_weather_compensation_switch")

        assert indoor_num.entity_registry_enabled_default is True
        assert curve_num.entity_registry_enabled_default is False
        assert wc_switch.entity_registry_enabled_default is False

        assert curve_num.native_value == pytest.approx(1.2)
        assert wc_switch.is_on is False

        await curve_num.async_set_native_value(1.35)
        client.control_device.assert_awaited_with({"Heating_Curve": 1.35})

        await wc_switch.async_turn_on()
        client.control_device.assert_awaited_with({"Weather_compensation": 1})
    finally:
        await client.close()


async def test_diagnostics_redaction_and_utils() -> None:
    hass = HomeAssistant()
    client, entry = _make_gateway_client(
        hass,
        {"WiFi_SSID": "myhome", "Flow_temperature": 45.0},
    )
    try:
        diag = await async_get_config_entry_diagnostics(hass, entry)
        assert diag["entry"]["data"]["token"] == REDACTED
        assert diag["client"]["device_attrs"]["WiFi_SSID"] == REDACTED
        assert diag["client"]["connection"]["ws_connected"] is True

        # Gas hex decode: 3600.0 kJ -> 1.0 kWh (IEEE754 LE float32 0x45610000 -> "00006145")
        assert decode_gas_consumption("00006145") == pytest.approx(1.0)
        assert decode_gas_consumption("bad") is None
        assert valid_temperature(127.5) is None
        assert valid_temperature(255) is None
        assert valid_temperature(45.5) == 45.5
        assert describe_burn_status(4) == "采暖燃烧"
        assert describe_burn_status(11) == "生活热水风机启动"
        assert describe_burn_status(12) == "生活热水水泵运行"
        assert describe_burn_status(15) == "生活热水风机/水泵后运行"
        assert describe_burn_status(16) == "生活热水风机后吹扫"
        assert describe_burn_status(28) == "水箱防频繁启停锁 (S.28)"
        assert describe_burn_status(98) == "供回水温度传感器自检"
        assert describe_burn_status(99) == "状态码 S.99"
    finally:
        await client.close()


async def test_integration_setup_and_unload_lifecycle() -> None:
    from custom_components.vaillant_plus import async_setup, async_setup_entry, async_unload_entry

    hass = HomeAssistant()
    assert await async_setup(hass, {}) is True

    token = Token("app", "user1", "pw", "tok-1", "u1")
    entry = ConfigEntry("entry-lifecycle", {CONF_DID: "gw-123", "token": token.serialize()})

    assert await async_setup_entry(hass, entry) is True
    assert entry.entry_id in hass.data[DOMAIN][API_CLIENT]
    assert "gw-123" in hass.data[DOMAIN][DISPATCHERS]

    assert await async_unload_entry(hass, entry) is True
    assert entry.entry_id not in hass.data[DOMAIN][API_CLIENT]
    assert "gw-123" not in hass.data[DOMAIN][DISPATCHERS]
