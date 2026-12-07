"""Product family resolution for Vaillant devices."""
from __future__ import annotations

from enum import Enum
import logging
from typing import Any

_LOGGER = logging.getLogger(__name__)

_GATEWAY_VERBOSE_NAME = "WiFiGateway"
_PLATFORM_VSMART = 0
_PLATFORM_GATEWAY = 1


class VaillantDeviceType(Enum):
    """The product family of a bound device."""

    VSMART = "vsmart"
    GATEWAY = "gateway"


def resolve_device_type(device: Any) -> VaillantDeviceType:
    """Return the product family of ``device``."""
    platform = getattr(device, "platform", None)

    if platform == _PLATFORM_GATEWAY:
        return VaillantDeviceType.GATEWAY

    if platform == _PLATFORM_VSMART:
        return VaillantDeviceType.VSMART

    if getattr(device, "product_verbose_name", None) == _GATEWAY_VERBOSE_NAME:
        _LOGGER.debug(
            "Device %s has no platform field; resolved as a gateway by its verbose name",
            getattr(device, "id", None),
        )
        return VaillantDeviceType.GATEWAY

    _LOGGER.warning(
        "Unrecognised Vaillant product family, treating it as a vSMART thermostat."
        " platform=%r product_id=%r product_key=%r verbose_name=%r product_name=%r",
        platform,
        getattr(device, "product_id", None),
        getattr(device, "product_key", None),
        getattr(device, "product_verbose_name", None),
        getattr(device, "product_name", None),
    )
    return VaillantDeviceType.VSMART
