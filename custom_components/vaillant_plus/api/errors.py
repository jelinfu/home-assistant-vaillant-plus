"""Error classes for the vendored Vaillant Plus CN cloud API."""
from __future__ import annotations


class VaillantError(Exception):
    """Define a base error."""


class RequestError(VaillantError):
    """Define an error related to invalid requests or failed cloud responses."""


class TransientRequestError(RequestError):
    """Define a retryable error caused by timeouts, 429, 5xx, or network issues."""


class InvalidTokenError(VaillantError):
    """Define an error related to expired/invalid tokens (internal)."""


class InvalidCredentialsError(VaillantError):
    """Define an error related to wrong username and password combination."""


class InvalidAuthError(VaillantError):
    """Define an error related to expired or rejected auth tokens."""


class WebsocketServerClosedConnectionError(VaillantError):
    """Define an error when websocket server closed or timed out the connection."""


class WebsocketError(VaillantError):
    """Define an error related to generic websocket errors."""
