"""Diagnostics support for the Vaillant Plus integration."""
from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .client import VaillantClient
from .const import API_CLIENT, CONF_DID, DOMAIN

REDACTED = "**REDACTED**"

TO_REDACT = {
    "access_token",
    "did",
    "mac",
    "password",
    "serial_number",
    "sno",
    "token",
    "uid",
    "username",
    "WiFi_SSID",
    "WiFi_IP",
    "gateway_sn",
    "device_sn",
    "device_serial_number",
    "traceability_number",
    "Gateway_traceability_number",
    "location_group",
}


def _redact(data: Any) -> Any:
    """Return a copy of ``data`` with sensitive values replaced."""
    if isinstance(data, dict):
        return {
            key: REDACTED if key in TO_REDACT else _redact(value)
            for key, value in data.items()
        }
    if isinstance(data, (list, tuple)):
        return [_redact(item) for item in data]
    return data


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    client: VaillantClient | None = (
        hass.data.get(DOMAIN, {}).get(API_CLIENT, {}).get(entry.entry_id)
    )

    diagnostics: dict[str, Any] = {
        "entry": {
            "data": _redact(dict(entry.data)),
            "options": _redact(dict(entry.options)),
        },
        "device_id_set": entry.data.get(CONF_DID) is not None,
    }

    if client is None:
        diagnostics["client"] = None
        return diagnostics

    device = client.device
    diagnostics["client"] = {
        "is_connected": client.is_connected,
        "connection": {
            "ws_connected": client.ws_connected,
            "is_connected": client.is_connected,
            "last_update_at": (
                client.last_update_at.isoformat() if client.last_update_at else None
            ),
            "disconnected_since": (
                client.disconnected_since.isoformat()
                if client.disconnected_since
                else None
            ),
            "reconnect_count": client.reconnect_count,
            "last_error": client.last_error,
        },
        "device": None
        if device is None
        else {
            "product_key": device.product_key,
            "product_id": device.product_id,
            "product_name": device.product_name,
            "product_verbose_name": device.product_verbose_name,
            "platform": getattr(device, "platform", None),
            "sub_product_key": getattr(device, "sub_product_key", None),
            "model": device.model,
            "model_alias": device.model_alias,
            "is_online": device.is_online,
        },
        "device_attrs": _redact(dict(client.device_attrs)),
    }

    return diagnostics
