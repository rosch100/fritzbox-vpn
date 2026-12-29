"""Integration-style tests for FritzBoxVPNSession HTTP flows."""

import logging
from unittest.mock import AsyncMock, patch

import pytest
from aiohttp import hdrs
from fritzboxvpn import FritzBoxVPNSession
from fritzboxvpn.const import (
    API_DATA,
    API_VPN_ROOT,
    AUTH_HEADER_PREFIX,
    HEADER_CLIENT_NAME,
    HEADER_VALUE_CLIENT_NAME,
    LISTING_MODE_REST,
)

from tests.aiohttp_mock import MockAiohttpResponse, QueuedAiohttpSession, json_response
from tests.fixtures import (
    LOGIN_XML_CHALLENGE,
    LOGIN_XML_SID,
    MOCK_DATA_LUA_JSON,
    MOCK_HOST,
    MOCK_PASSWORD,
    MOCK_REST_VPN_JSON,
    MOCK_USERNAME,
)

LOGIN_XML_INVALID = (
    '<?xml version="1.0"?><SessionInfo><SID>0000000000000000</SID></SessionInfo>'
)

MOCK_DATA_VPN_OFF = {
    "data": {
        "init": {
            "boxConnections": {
                "conn-abc": {
                    "uid": "conn-abc",
                    "name": "Office VPN",
                    "active": 0,
                    "connected": 0,
                }
            }
        }
    }
}


def _login_sequence() -> list[MockAiohttpResponse]:
    """PBKDF2 probe (non-2$ challenge) + legacy MD5 GET/POST."""
    return [
        MockAiohttpResponse(200, text=LOGIN_XML_CHALLENGE),
        MockAiohttpResponse(200, text=LOGIN_XML_CHALLENGE),
        MockAiohttpResponse(200, text=LOGIN_XML_SID),
    ]


@pytest.mark.asyncio
async def test_session_reuses_cached_sid() -> None:
    """Cached SID skips further HTTP login calls."""
    session = QueuedAiohttpSession([])
    fb = FritzBoxVPNSession(session, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD)
    fb.sid = "cached"
    client, sid = await fb.async_get_session()
    assert client is session
    assert sid == "cached"
    assert not session.requests


@pytest.mark.asyncio
async def test_session_md5_login_and_fetch_vpn() -> None:
    """Legacy MD5 login then data.lua fetch returns normalized VPN map."""
    http = QueuedAiohttpSession([*_login_sequence(), json_response(MOCK_DATA_LUA_JSON)])
    fb = FritzBoxVPNSession(http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD)
    connections = await fb.async_get_vpn_connections()
    assert "conn-abc" in connections
    assert connections["conn-abc"]["active"] is True


@pytest.mark.asyncio
async def test_session_invalid_sid_retry() -> None:
    """403 on data.lua invalidates session and retries once."""
    http = QueuedAiohttpSession(
        [
            *_login_sequence(),
            MockAiohttpResponse(403, text="forbidden"),
            *_login_sequence(),
            json_response(MOCK_DATA_LUA_JSON),
        ]
    )
    fb = FritzBoxVPNSession(http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD)
    connections = await fb.async_get_vpn_connections()
    assert "conn-abc" in connections


@pytest.mark.asyncio
async def test_session_login_invalid_sid_raises() -> None:
    """Login returning invalid SID value raises ValueError."""
    http = QueuedAiohttpSession(
        [
            MockAiohttpResponse(200, text=LOGIN_XML_CHALLENGE),
            MockAiohttpResponse(200, text=LOGIN_XML_CHALLENGE),
            MockAiohttpResponse(200, text=LOGIN_XML_INVALID),
        ]
    )
    fb = FritzBoxVPNSession(http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD)
    with pytest.raises(ValueError, match="Login failed"):
        await fb.async_get_session()


@pytest.mark.asyncio
async def test_session_html_response_raises() -> None:
    """Non-JSON data.lua response raises invalid SID error (after SID retry)."""
    html = MockAiohttpResponse(
        200,
        text="<html>login</html>",
        headers={"Content-Type": "text/html"},
    )
    http = QueuedAiohttpSession(
        [
            *_login_sequence(),
            html,
            *_login_sequence(),
            html,
        ]
    )
    fb = FritzBoxVPNSession(http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD)
    with pytest.raises(ValueError, match="Invalid SID"):
        await fb.async_get_vpn_connections()


@pytest.mark.asyncio
async def test_session_https_fallback_on_status() -> None:
    """HTTPS 502 falls back to HTTP for login GET."""
    http = QueuedAiohttpSession(
        [
            MockAiohttpResponse(502, text="bad gateway"),
            MockAiohttpResponse(200, text=LOGIN_XML_CHALLENGE),
            MockAiohttpResponse(200, text=LOGIN_XML_CHALLENGE),
            MockAiohttpResponse(200, text=LOGIN_XML_SID),
            json_response(MOCK_DATA_LUA_JSON),
        ]
    )
    fb = FritzBoxVPNSession(http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD)
    connections = await fb.async_get_vpn_connections()
    assert connections
    assert fb.protocol == "http"


@pytest.mark.asyncio
async def test_session_toggle_already_active() -> None:
    """Toggle to current state returns True without PUT."""
    http = QueuedAiohttpSession([*_login_sequence(), json_response(MOCK_DATA_LUA_JSON)])
    fb = FritzBoxVPNSession(http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD)
    assert await fb.async_toggle_vpn("conn-abc", True) is True
    assert not any(method == "PUT" for method, _, _ in http.requests)


@pytest.mark.asyncio
async def test_session_toggle_off_success() -> None:
    """Successful VPN deactivation verifies new state."""
    http = QueuedAiohttpSession(
        [
            *_login_sequence(),
            json_response(MOCK_DATA_LUA_JSON),
            MockAiohttpResponse(200, text="ok"),
            json_response(MOCK_DATA_VPN_OFF),
        ]
    )
    fb = FritzBoxVPNSession(http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD)
    with patch("fritzboxvpn.session.asyncio.sleep", new=AsyncMock()):
        assert await fb.async_toggle_vpn("conn-abc", False) is True


@pytest.mark.asyncio
async def test_session_toggle_unknown_connection() -> None:
    """Toggle returns False when connection UID is missing."""
    http = QueuedAiohttpSession(
        [
            *_login_sequence(),
            json_response({"data": {"init": {"boxConnections": {}}}}),
        ]
    )
    fb = FritzBoxVPNSession(http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD)
    assert await fb.async_toggle_vpn("missing", True) is False


@pytest.mark.asyncio
async def test_session_toggle_put_forbidden_retry() -> None:
    """PUT 403 invalidates SID and retries toggle once."""
    http = QueuedAiohttpSession(
        [
            *_login_sequence(),
            json_response(MOCK_DATA_LUA_JSON),
            MockAiohttpResponse(403, text="forbidden"),
            *_login_sequence(),
            json_response(MOCK_DATA_LUA_JSON),
            MockAiohttpResponse(200, text="ok"),
            json_response(MOCK_DATA_VPN_OFF),
        ]
    )
    fb = FritzBoxVPNSession(http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD)
    with patch("fritzboxvpn.session.asyncio.sleep", new=AsyncMock()):
        assert await fb.async_toggle_vpn("conn-abc", False) is True


@pytest.mark.asyncio
async def test_session_invalidate_and_close() -> None:
    """invalidate_session and async_close clear SID."""
    fb = FritzBoxVPNSession(
        QueuedAiohttpSession([]), MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD
    )
    fb.sid = "x"
    fb.invalidate_session()
    assert fb.sid is None
    fb.sid = "y"
    await fb.async_close()
    assert fb.sid is None


@pytest.mark.asyncio
async def test_pbkdf2_login_when_supported() -> None:
    """PBKDF2 challenge format uses version=2 login."""
    challenge = (
        "2$5$0123456789abcdef0123456789abcdef$5$fedcba9876543210fedcba9876543210"
    )
    pbkdf2_challenge_xml = f'<?xml version="1.0"?><SessionInfo><Challenge>{challenge}</Challenge></SessionInfo>'
    http = QueuedAiohttpSession(
        [
            MockAiohttpResponse(200, text=pbkdf2_challenge_xml),
            MockAiohttpResponse(200, text=LOGIN_XML_SID),
            json_response(MOCK_DATA_LUA_JSON),
        ]
    )
    fb = FritzBoxVPNSession(http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD)
    connections = await fb.async_get_vpn_connections()
    assert "conn-abc" in connections
    assert any("version=2" in url for _, url, _ in http.requests)


@pytest.mark.asyncio
async def test_session_fritzos_840_rest_listing_after_data_lua_miss() -> None:
    """FRITZ!OS 8.40: data.lua without boxConnections falls back to REST listing."""
    data_lua_without_box = {"data": {"init": {"pageTitle": "VPN"}}}
    http = QueuedAiohttpSession(
        [
            *_login_sequence(),
            json_response(data_lua_without_box),
            json_response(MOCK_REST_VPN_JSON),
        ]
    )
    fb = FritzBoxVPNSession(http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD)
    connections = await fb.async_get_vpn_connections()
    assert set(connections) == {"conn-abc", "conn-def"}
    assert connections["conn-abc"]["active"] is True
    assert connections["conn-abc"]["connected"] is True

    rest_gets = [
        (method, url, kwargs)
        for method, url, kwargs in http.requests
        if method == "GET" and API_VPN_ROOT in url
    ]
    assert len(rest_gets) == 1
    headers = rest_gets[0][2].get("headers") or {}
    assert headers.get(hdrs.AUTHORIZATION) == f"{AUTH_HEADER_PREFIX}deadbeef"
    assert headers.get(HEADER_CLIENT_NAME) == HEADER_VALUE_CLIENT_NAME


@pytest.mark.asyncio
async def test_session_rest_500_falls_back_to_data_lua() -> None:
    """REST HTTP 500 in IPSec mode falls back to the legacy WireGuard listing."""
    http = QueuedAiohttpSession(
        [
            *_login_sequence(),
            MockAiohttpResponse(500, text="internal error"),
            *_login_sequence(),
            json_response(MOCK_DATA_LUA_JSON),
        ]
    )
    fb = FritzBoxVPNSession(
        http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD, include_ipsec=True
    )
    connections = await fb.async_get_vpn_connections()
    assert "conn-abc" in connections
    assert fb._listing_mode is None


@pytest.mark.asyncio
async def test_session_cached_rest_500_falls_back_to_data_lua() -> None:
    """A cached REST mode failing with HTTP 500 re-probes via legacy listing."""
    http = QueuedAiohttpSession(
        [
            *_login_sequence(),
            MockAiohttpResponse(500, text="internal error"),
            *_login_sequence(),
            json_response(MOCK_DATA_LUA_JSON),
        ]
    )
    fb = FritzBoxVPNSession(
        http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD, include_ipsec=True
    )
    fb._listing_mode = LISTING_MODE_REST
    connections = await fb.async_get_vpn_connections()
    assert "conn-abc" in connections
    assert fb._listing_mode is None


@pytest.mark.asyncio
async def test_session_rest_recovery_after_500_fallback() -> None:
    """After a REST-500 fallback, the next poll probes REST again."""
    ipsec_payload = {
        "connection": [
            {"UID": "phone", "name": "Phone", "access_type": "2", "activated": "1"}
        ]
    }
    http = QueuedAiohttpSession(
        [
            *_login_sequence(),
            MockAiohttpResponse(500, text="internal error"),
            *_login_sequence(),
            json_response(MOCK_DATA_LUA_JSON),
            json_response(ipsec_payload),
        ]
    )
    fb = FritzBoxVPNSession(
        http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD, include_ipsec=True
    )
    first = await fb.async_get_vpn_connections()
    assert "conn-abc" in first
    assert fb._listing_mode is None

    second = await fb.async_get_vpn_connections()
    assert "phone" in second
    assert fb._listing_mode == LISTING_MODE_REST


@pytest.mark.asyncio
async def test_session_rest_403_keeps_invalid_sid_handling() -> None:
    """REST 403 still uses invalid-SID retry instead of the legacy fallback."""
    http = QueuedAiohttpSession(
        [
            *_login_sequence(),
            MockAiohttpResponse(403, text="forbidden"),
            *_login_sequence(),
            MockAiohttpResponse(403, text="forbidden"),
        ]
    )
    fb = FritzBoxVPNSession(
        http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD, include_ipsec=True
    )
    with pytest.raises(ValueError, match="Invalid SID"):
        await fb.async_get_vpn_connections()


@pytest.mark.asyncio
async def test_ipsec_rest_listing_and_toggle() -> None:
    """Read, switch and verify an IPSec user connection through the REST API."""
    enabled = {
        "connection": [
            {"UID": "phone", "name": "Phone", "access_type": "2", "activated": "1"}
        ]
    }
    disabled = {
        "connection": [
            {"UID": "phone", "name": "Phone", "access_type": "2", "activated": "0"}
        ]
    }
    http = QueuedAiohttpSession(
        [
            *_login_sequence(),
            json_response(enabled),
            MockAiohttpResponse(200, text="ok"),
            json_response(disabled),
        ]
    )
    fb = FritzBoxVPNSession(
        http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD, include_ipsec=True
    )
    with patch("fritzboxvpn.session.asyncio.sleep", new=AsyncMock()):
        assert await fb.async_toggle_vpn("phone", False) is True
    puts = [(url, kwargs) for method, url, kwargs in http.requests if method == "PUT"]
    assert len(puts) == 1
    assert puts[0][0].endswith("/connection/phone")
    assert puts[0][1]["json"] == {"activated": "0"}


@pytest.mark.asyncio
async def test_wireguard_toggle_keeps_int_body_in_ipsec_mode() -> None:
    """WireGuard switching keeps the proven integer body even with IPSec on."""
    enabled = {
        "connection": [
            {"UID": "office", "name": "Office", "access_type": "4", "activated": "1"}
        ]
    }
    disabled = {
        "connection": [
            {"UID": "office", "name": "Office", "access_type": "4", "activated": "0"}
        ]
    }
    http = QueuedAiohttpSession(
        [
            *_login_sequence(),
            json_response(enabled),
            MockAiohttpResponse(200, text="ok"),
            json_response(disabled),
        ]
    )
    fb = FritzBoxVPNSession(
        http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD, include_ipsec=True
    )
    with patch("fritzboxvpn.session.asyncio.sleep", new=AsyncMock()):
        assert await fb.async_toggle_vpn("office", False) is True
    puts = [(url, kwargs) for method, url, kwargs in http.requests if method == "PUT"]
    assert len(puts) == 1
    assert puts[0][1]["json"] == {"activated": 0}
    assert type(puts[0][1]["json"]["activated"]) is int


@pytest.mark.asyncio
async def test_ipsec_mode_falls_back_to_wireguard_on_older_firmware(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Legacy firmware without the REST endpoint retains WireGuard support.

    The fallback must be explicit: REST is probed first (404), then the
    legacy listing is used with a warning instead of silently hiding that
    IPSec user connections are unavailable.
    """
    http = QueuedAiohttpSession(
        [
            *_login_sequence(),
            MockAiohttpResponse(404),
            json_response(MOCK_DATA_LUA_JSON),
        ]
    )
    fb = FritzBoxVPNSession(
        http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD, include_ipsec=True
    )
    with caplog.at_level(logging.WARNING, logger="fritzboxvpn.session"):
        assert "conn-abc" in await fb.async_get_vpn_connections()
    assert "using legacy WireGuard listing" in caplog.text
    # REST (GET .../vpn) is probed before the legacy data.lua POST.
    urls = [url for _, url, _ in http.requests]
    assert urls.index(next(u for u in urls if u.endswith("/vpn"))) < urls.index(
        next(u for u in urls if "data.lua" in u)
    )


@pytest.mark.asyncio
async def test_session_fritzos_840_rest_mode_skips_data_lua_on_next_poll() -> None:
    """After REST listing succeeds once, subsequent polls use REST only."""
    data_lua_without_box = {"data": {"init": {"pageTitle": "VPN"}}}
    http = QueuedAiohttpSession(
        [
            *_login_sequence(),
            json_response(data_lua_without_box),
            json_response(MOCK_REST_VPN_JSON),
            json_response(MOCK_REST_VPN_JSON),
        ]
    )
    fb = FritzBoxVPNSession(http, MOCK_HOST, MOCK_USERNAME, MOCK_PASSWORD)
    assert "conn-abc" in await fb.async_get_vpn_connections()
    assert "conn-abc" in await fb.async_get_vpn_connections()
    data_lua_posts = [
        url
        for method, url, _ in http.requests
        if method == "POST" and url.endswith(API_DATA)
    ]
    assert len(data_lua_posts) == 1
