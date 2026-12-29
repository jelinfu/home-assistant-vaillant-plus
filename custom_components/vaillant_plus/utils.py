"""Utility helpers for Vaillant Plus."""
from __future__ import annotations

import inspect
import math
import socket
import struct
from typing import Any

from homeassistant.helpers import aiohttp_client

KILOJOULES_PER_KILOWATT_HOUR = 3600

# Vaillant eBUS "no reading" sentinels (0xFF at 0.5°C and 1.0°C resolution).
TEMPERATURE_SENTINELS = (127.5, 255)

# Vaillant boiler status codes (S.x) reported via `burn_status`.
BURN_STATUS_MAP: dict[int, str] = {
    0: "待机",
    1: "风机启动",
    2: "水泵运行",
    3: "点火中",
    4: "采暖燃烧",
    5: "风机/水泵后运行",
    6: "风机后吹扫",
    7: "水泵后运行",
    8: "防频繁启停锁 (S.8)",
    10: "生活热水需求",
    11: "生活热水风机启动",
    12: "生活热水水泵运行",
    13: "生活热水点火中",
    14: "生活热水燃烧",
    15: "生活热水风机/水泵后运行",
    16: "生活热水风机后吹扫",
    17: "生活热水后运行",
    20: "水箱加热需求",
    21: "水箱加热风机启动",
    22: "水箱加热水泵运行",
    23: "水箱加热点火中",
    24: "水箱加热燃烧",
    25: "水箱加热风机/水泵后运行",
    26: "水箱加热风机后吹扫",
    27: "水箱加热水泵后运行",
    28: "水箱防频繁启停锁 (S.28)",
    30: "温控器无采暖需求",
    31: "夏季模式 / 无采暖需求",
    34: "防冻保护",
    53: "温差过大/缺水等待 (S.53)",
    54: "缺水保护等待 (S.54)",
    98: "供回水温度传感器自检",
}


def get_aiohttp_session(hass: Any) -> Any:
    """Return Home Assistant's managed aiohttp ClientSession."""
    if len(inspect.signature(aiohttp_client.async_get_clientsession).parameters) < 3:
        return aiohttp_client.async_get_clientsession(hass)
    return aiohttp_client.async_get_clientsession(hass, True, socket.AF_INET)


def decode_gas_consumption(value: Any) -> float | None:
    """Decode a gas consumption attribute into kWh from 8-char hex float32 kJ."""
    try:
        (kilojoules,) = struct.unpack("<f", bytes.fromhex(str(value)))
    except (TypeError, ValueError, struct.error):
        return None
    if not math.isfinite(kilojoules) or kilojoules < 0:
        return None
    return kilojoules / KILOJOULES_PER_KILOWATT_HOUR


def valid_temperature(value: Any) -> Any:
    """Return ``value`` unless it is a "no reading" sentinel, else ``None``."""
    if value is None or isinstance(value, bool):
        return value
    if value in TEMPERATURE_SENTINELS:
        return None
    return value


def parse_burn_status_code(value: Any) -> int | None:
    """Parse raw `burn_status` into an integer status code if valid."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def describe_burn_status(value: Any) -> str | None:
    """Map raw `burn_status` S-code to a human-readable Chinese status string."""
    code = parse_burn_status_code(value)
    if code is None:
        return None
    return BURN_STATUS_MAP.get(code, f"状态码 S.{code}")
