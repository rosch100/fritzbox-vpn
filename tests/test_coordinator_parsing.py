"""Tests for FritzBox VPN coordinator parsing and login helpers."""

import logging

from custom_components.fritzbox_vpn.coordinator import _resolve_update_interval_seconds
from fritzboxvpn import FritzBoxVPNSession, connection_endpoint
from fritzboxvpn.const import (
    API_KEY_ACCESS_TYPE,
    API_KEY_ACTIVE,
    API_KEY_CONNECTED,
    API_KEY_ENDPOINT,
    API_KEY_NAME,
    API_PAGE_SHAREWIREGUARD,
)
from fritzboxvpn.parsing import (
    extract_box_connections_from_data,
    extract_wireguard_connections_from_rest,
    normalize_box_connections,
    parse_blocktime_from_login_xml,
    parse_challenge_from_login_xml,
    parse_sid_from_login_response,
)

from tests.fixtures import (
    LOGIN_XML_CHALLENGE,
    LOGIN_XML_SID,
    MOCK_DATA_LUA_JSON,
    MOCK_REST_VPN_JSON,
)


def test_parse_login_xml() -> None:
    """Parse challenge, SID, and blocktime from login XML."""
    assert parse_challenge_from_login_xml(LOGIN_XML_CHALLENGE) == "12345"
    assert parse_sid_from_login_response(LOGIN_XML_SID) == "deadbeef"
    assert parse_blocktime_from_login_xml(LOGIN_XML_SID) is None


def test_extract_box_connections() -> None:
    """Extract boxConnections from data.lua JSON."""
    box = extract_box_connections_from_data(MOCK_DATA_LUA_JSON, API_PAGE_SHAREWIREGUARD)
    assert box is not None
    assert "conn-abc" in box


def test_extract_wireguard_connections_from_rest_fritzos_840() -> None:
    """FRITZ!OS 8.40 REST payload yields only WireGuard connections."""
    box = extract_wireguard_connections_from_rest(MOCK_REST_VPN_JSON)
    assert box is not None
    connections = normalize_box_connections(box)
    assert set(connections) == {"conn-abc", "conn-def"}
    assert connections["conn-abc"][API_KEY_NAME] == "Office VPN"
    assert connections["conn-abc"][API_KEY_ACTIVE] is True
    assert connections["conn-abc"][API_KEY_CONNECTED] is True
    assert connections["conn-def"][API_KEY_ACTIVE] is False
    assert connections["conn-def"][API_KEY_CONNECTED] is False
    assert "ipsec-1" not in connections


def test_rest_listing_includes_ipsec_user_only_when_requested() -> None:
    """Recognize FRITZ!OS IPSec user connections without exposing other types."""
    payload = {
        "connection": [
            {
                "UID": "ipsec-user",
                "name": "Phone",
                "activated": "1",
                "access_type": "2",
                "state": "ready",
            },
            {"UID": "other", "name": "Other", "activated": "1", "access_type": "9"},
        ]
    }
    assert extract_wireguard_connections_from_rest(payload) == []
    rows = extract_wireguard_connections_from_rest(payload, include_ipsec=True)
    assert set(normalize_box_connections(rows)) == {"ipsec-user"}
    ipsec_user = normalize_box_connections(rows)["ipsec-user"]
    assert ipsec_user[API_KEY_ACTIVE] is True
    assert ipsec_user[API_KEY_CONNECTED] is True
    assert ipsec_user[API_KEY_ACCESS_TYPE] == "2"


def test_rest_not_active_overrides_stale_connected_since() -> None:
    """Explicit REST state 'not active' is disconnected despite a leftover timestamp."""
    payload = {
        "connection": [
            {
                "UID": "peer-down",
                "name": "Phone",
                "activated": "1",
                "access_type": "4",
                "state": "not active",
                "connected_since": "1710000000",
            }
        ]
    }
    box = extract_wireguard_connections_from_rest(payload)
    assert box is not None
    connections = normalize_box_connections(box)
    assert connections["peer-down"][API_KEY_ACTIVE] is True
    assert connections["peer-down"][API_KEY_CONNECTED] is False


def test_rest_connected_since_fallback_without_state() -> None:
    """Without a known REST state, connected follows connected_since."""

    def connected(since: str | None) -> bool:
        conn = {
            "UID": "peer",
            "name": "Phone",
            "activated": "1",
            "access_type": "4",
        }
        if since is not None:
            conn["connected_since"] = since
        box = extract_wireguard_connections_from_rest({"connection": [conn]})
        assert box is not None
        return bool(normalize_box_connections(box)["peer"][API_KEY_CONNECTED])

    assert connected(None) is False
    assert connected("not-a-timestamp") is False
    assert connected("0") is False
    assert connected("1710000000") is True


def test_extract_wireguard_connections_from_rest_missing_payload() -> None:
    """Missing connection list is an explicit miss, not an empty success."""
    assert extract_wireguard_connections_from_rest({"other": []}) is None
    assert extract_wireguard_connections_from_rest({}) is None


def _rest_payload(extra: dict) -> dict:
    conn = {
        "UID": "peer-ep",
        "name": "Phone",
        "activated": "1",
        "access_type": "4",
        "state": "ready",
        "connected_since": "1710000000",
        **extra,
    }
    return {"connection": [conn]}


def _normalized_rest(extra: dict) -> dict:
    box = extract_wireguard_connections_from_rest(_rest_payload(extra))
    assert box is not None
    return normalize_box_connections(box)["peer-ep"]


def test_rest_endpoint_snake_case_fields() -> None:
    """REST wg_endpoint/remote_ip land in the canonical endpoint (wg wins)."""
    conn = _normalized_rest(
        {"wg_endpoint": "vpn.example.com:51820", "remote_ip": "1.2.3.4"}
    )
    assert conn[API_KEY_ENDPOINT] == "vpn.example.com:51820"
    assert connection_endpoint(conn) == "vpn.example.com:51820"


def test_rest_endpoint_camel_case_and_remote_ip_variant() -> None:
    """REST wgEndpoint/remoteIp and remoteIP-only spellings are retained."""
    conn = _normalized_rest({"wgEndpoint": "vpn.example.com", "remoteIp": "1.2.3.4"})
    assert conn[API_KEY_ENDPOINT] == "vpn.example.com"
    conn_remote_ip = _normalized_rest({"remoteIP": "5.6.7.8"})
    assert conn_remote_ip[API_KEY_ENDPOINT] == "5.6.7.8"


def test_rest_endpoint_empty_camel_falls_to_snake() -> None:
    """Empty wgEndpoint does not shadow a present wg_endpoint."""
    conn = _normalized_rest({"wgEndpoint": "", "wg_endpoint": "vpn.example.com"})
    assert conn[API_KEY_ENDPOINT] == "vpn.example.com"


def test_rest_endpoint_missing_stays_absent() -> None:
    """Without endpoint fields there is no endpoint key (no dummy value)."""
    conn = _normalized_rest({})
    assert API_KEY_ENDPOINT not in conn
    assert connection_endpoint(conn) is None


def test_rest_field_names_logged_at_debug_without_values(caplog) -> None:
    """Debug log lists REST field names (no values) for real-box verification."""
    payload = _rest_payload({"wgEndpoint": "vpn.example.com", "remoteIp": "1.2.3.4"})
    with caplog.at_level(logging.DEBUG, logger="fritzboxvpn.parsing"):
        extract_wireguard_connections_from_rest(payload)
    assert "wgEndpoint" in caplog.text
    assert "remoteIp" in caplog.text
    assert "vpn.example.com" not in caplog.text
    assert "1.2.3.4" not in caplog.text


def test_endpoint_ignores_non_string_values() -> None:
    """Non-string endpoint candidates are skipped, never converted/crashed."""
    assert connection_endpoint({"wgEndpoint": 123, "remoteIp": "1.2.3.4"}) == "1.2.3.4"
    assert connection_endpoint({"wgEndpoint": ["vpn.example.com"]}) is None
    assert connection_endpoint({"wgEndpoint": "  "}) is None
    assert connection_endpoint({}) is None


def test_data_lua_endpoint_remote_ip_fallback() -> None:
    """data.lua: empty wgEndpoint falls back to remoteIp in normalization."""
    box = {
        "conn-ep": {
            "uid": "conn-ep",
            "name": "Office",
            "active": 1,
            "wgEndpoint": "",
            "remoteIp": "9.9.9.9",
        }
    }
    connections = normalize_box_connections(box)
    assert connections["conn-ep"][API_KEY_ENDPOINT] == "9.9.9.9"
    assert connection_endpoint(connections["conn-ep"]) == "9.9.9.9"


def test_normalize_removes_stale_endpoint_key() -> None:
    """A stale endpoint key never survives normalization without its sources."""
    stale = normalize_box_connections(
        {"c": {"uid": "c", "active": 1, "endpoint": "stale.example.com"}}
    )
    assert API_KEY_ENDPOINT not in stale["c"]
    refreshed = normalize_box_connections(
        {
            "c": {
                "uid": "c",
                "active": 1,
                "endpoint": "stale.example.com",
                "wgEndpoint": "vpn.example.com",
            }
        }
    )
    assert refreshed["c"][API_KEY_ENDPOINT] == "vpn.example.com"


def test_resolve_update_interval() -> None:
    """Resolve update interval from options and config."""
    assert _resolve_update_interval_seconds({}, {"update_interval": 120}) == 120
    assert _resolve_update_interval_seconds({"update_interval": 45}, None) == 45


def test_pbkdf2_response_format() -> None:
    """PBKDF2 response uses expected format for valid challenge."""
    challenge = (
        "2$5$0123456789abcdef0123456789abcdef$5$fedcba9876543210fedcba9876543210"
    )
    response = FritzBoxVPNSession._calculate_pbkdf2_response(challenge, "password")
    assert "$" in response
