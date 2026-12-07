"""Constants for the Vaillant Plus integration."""
from __future__ import annotations

DOMAIN = "vaillant_plus"
API_CLIENT = "client"
DISPATCHERS = "dispatchers"

CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_TOKEN = "token"
CONF_DID = "did"
CONF_UID = "uid"
CONF_HOST = "host"
CONF_PORT = "port"
CONF_MAC = "mac"
CONF_PRODUCT_NAME = "product_name"

EVT_DEVICE_CONNECTED = "vaillant_plus_device.{}.connected"
EVT_DEVICE_UPDATED = "vaillant_plus_device.{}.updated"
EVT_CONNECTION_STATE = "vaillant_plus_device.{}.connection_state"
EVT_TOKEN_UPDATED = "vaillant_plus_token.{}.updated"

WATER_HEATER_ON = "on"
WATER_HEATER_OFF = "off"

DISCONNECT_GRACE_SECONDS = 60.0
CONTROL_MAX_RETRIES = 3
CONTROL_RETRY_BASE_DELAY = 1.0
