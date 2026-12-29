"""Async library for AVM Fritz!Box WireGuard VPN Web API."""

from .const import (
    API_KEY_ACTIVE,
    API_KEY_CONNECTED,
    API_KEY_ENDPOINT,
    API_KEY_NAME,
    API_KEY_REMOTE_IP,
    API_KEY_UID,
    API_KEY_WG_ENDPOINT,
)
from .parsing import (
    connection_endpoint,
    extract_box_connections_from_data,
    extract_wireguard_connections_from_rest,
    normalize_box_connections,
    parse_blocktime_from_login_xml,
    parse_challenge_from_login_xml,
    parse_sid_from_login_response,
)
from .session import FritzBoxVPNSession

__all__ = [
    "API_KEY_ACTIVE",
    "API_KEY_CONNECTED",
    "API_KEY_ENDPOINT",
    "API_KEY_NAME",
    "API_KEY_REMOTE_IP",
    "API_KEY_UID",
    "API_KEY_WG_ENDPOINT",
    "FritzBoxVPNSession",
    "connection_endpoint",
    "extract_box_connections_from_data",
    "extract_wireguard_connections_from_rest",
    "normalize_box_connections",
    "parse_blocktime_from_login_xml",
    "parse_challenge_from_login_xml",
    "parse_sid_from_login_response",
]
