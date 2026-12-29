"""Tests for FritzBox VPN coordinator parsing and login helpers."""

from custom_components.fritzbox_vpn.coordinator import _resolve_update_interval_seconds
from fritzboxvpn import FritzBoxVPNSession
from fritzboxvpn.const import (
    API_KEY_ACCESS_TYPE,
    API_KEY_ACTIVE,
    API_KEY_CONNECTED,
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
