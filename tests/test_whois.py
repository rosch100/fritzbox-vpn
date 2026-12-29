"""Tests for the opt-in Whois/RDAP provider lookup (issue #87)."""

import asyncio
import ipaddress
import socket
import threading
import time
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from aiohttp import ClientError
from custom_components.fritzbox_vpn import whois
from custom_components.fritzbox_vpn.const import CONF_WHOIS_LOOKUP
from custom_components.fritzbox_vpn.coordinator import FritzBoxVPNCoordinator
from custom_components.fritzbox_vpn.fritzconnection_session import (
    FritzConnectionVPNSession,
)
from custom_components.fritzbox_vpn.models import FritzboxVpnRuntimeData
from custom_components.fritzbox_vpn.whois import (
    async_fetch_provider_name,
    async_resolve_global_ips,
    endpoint_host,
    parse_provider_name,
    resolve_whois_lookup,
)
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.aiohttp_mock import (
    MockAiohttpResponse,
    QueuedAiohttpSession,
    json_response,
)
from tests.fixtures import MOCK_HOST, MOCK_PASSWORD, MOCK_USERNAME

RDAP_REGISTRANT = {
    "name": "MULLVAD-NET",
    "entities": [
        {
            "roles": ["registrant"],
            "vcardArray": [
                "vcard",
                [
                    ["version", {}, "text", "4.0"],
                    ["fn", {}, "text", "Mullvad VPN AB"],
                ],
            ],
        }
    ],
}

RDAP_BOOTSTRAP_V4 = {
    "services": [
        [
            ["1.0.0.0/8", "9.0.0.0/8"],
            ["http://rdap.example.test/http/", "https://rdap.example.test/base/"],
        ],
        [["5.0.0.0/8"], ["https://rdap.example.test/other"]],
    ]
}
RDAP_BOOTSTRAP_V6 = {
    "services": [
        [["2001:db8::/32"], ["https://rdap.example.test/v6/"]],
    ]
}


def _reset_bootstrap_cache() -> None:
    whois._BOOTSTRAP_SERVICES.clear()


def test_rdap_base_url_uses_longest_prefix() -> None:
    """RFC 9224 section 5: the longest matching prefix wins, order-independent."""
    services = [
        ((ipaddress.ip_network("1.0.0.0/8"),), "https://rdap.example.test/a/"),
        ((ipaddress.ip_network("1.2.0.0/16"),), "https://rdap.example.test/b/"),
    ]
    address = ipaddress.ip_address("1.2.3.4")
    assert whois._rdap_base_url(services, address) == "https://rdap.example.test/b/"
    assert (
        whois._rdap_base_url(list(reversed(services)), address)
        == "https://rdap.example.test/b/"
    )
    assert whois._rdap_base_url(services, ipaddress.ip_address("2.2.2.2")) is None


@pytest.mark.parametrize(
    ("endpoint", "expected"),
    [
        ("vpn.example.com", "vpn.example.com"),
        ("VPN.Example.COM:51820", "vpn.example.com"),
        ("1.2.3.4", "1.2.3.4"),
        ("1.2.3.4:51820", "1.2.3.4"),
        ("2001:db8::1", "2001:db8::1"),
        ("[2001:db8::1]", "2001:db8::1"),
        ("[2001:db8::1]:51820", "2001:db8::1"),
        ("  1.2.3.4  ", "1.2.3.4"),
        ("[2001:db8::1", None),
        (":51820", None),
        ("", None),
        ("   ", None),
    ],
)
def test_endpoint_host(endpoint: str, expected: str | None) -> None:
    """Host extraction handles ports, brackets, and bare IPv6 addresses."""
    assert endpoint_host(endpoint) == expected


def test_parse_provider_name_registrant_wins() -> None:
    """Registrant fn beats the RDAP network name."""
    assert parse_provider_name(RDAP_REGISTRANT) == "Mullvad VPN AB"


def test_parse_provider_name_network_beats_administrative() -> None:
    """Network name is second choice; administrative contact is last."""
    administrative = {
        "name": "NET-EXAMPLE",
        "entities": [
            {
                "roles": ["administrative"],
                "vcardArray": ["vcard", [["fn", {}, "text", "Example Networks GmbH"]]],
            }
        ],
    }
    assert parse_provider_name(administrative) == "NET-EXAMPLE"
    assert parse_provider_name({"name": "NET-EXAMPLE"}) == "NET-EXAMPLE"
    assert parse_provider_name({"entities": "broken", "name": "NET-EXAMPLE"}) == (
        "NET-EXAMPLE"
    )
    admin_only = {"entities": administrative["entities"]}
    assert parse_provider_name(admin_only) == "Example Networks GmbH"


def test_parse_provider_name_skips_maintainer_handles() -> None:
    """RIPE maintainer objects (fn equal to handle) are never returned."""
    maintainer = {
        "handle": "IPH-MNT",
        "roles": ["registrant"],
        "vcardArray": ["vcard", [["fn", {}, "text", "IPH-MNT"]]],
    }
    payload = {
        "name": "HEISE-NET",
        "entities": [
            maintainer,
            {
                "handle": "ORG-HGGC1-RIPE",
                "roles": ["registrant"],
                "vcardArray": [
                    "vcard",
                    [["fn", {}, "text", "Heise Gruppe GmbH & Co. KG"]],
                ],
            },
            {
                "handle": "AS20016-RIPE",
                "roles": ["administrative"],
                "vcardArray": ["vcard", [["fn", {}, "text", "Alfons Schraeder"]]],
            },
        ],
    }
    assert parse_provider_name(payload) == "Heise Gruppe GmbH & Co. KG"
    assert (
        parse_provider_name({"name": "HEISE-NET", "entities": [maintainer]})
        == "HEISE-NET"
    )
    assert parse_provider_name({"entities": [maintainer]}) is None


def test_parse_provider_name_malformed_returns_none() -> None:
    """Broken vCard/RDAP structures yield None, never a guessed name."""
    assert parse_provider_name(None) is None
    assert parse_provider_name(["not-a-dict"]) is None
    assert parse_provider_name({}) is None
    assert (
        parse_provider_name(
            {
                "name": "NET-FALLBACK",
                "entities": [
                    "junk-entity",
                    {"roles": ["registrant"], "vcardArray": "broken"},
                ],
            }
        )
        == "NET-FALLBACK"
    )
    assert (
        parse_provider_name(
            {
                "name": "  ",
                "entities": [
                    {
                        "roles": ["registrant"],
                        "vcardArray": ["vcard", [["version", {}, "text", "4.0"]]],
                    }
                ],
            }
        )
        is None
    )


@pytest.mark.asyncio
async def test_fetch_provider_name_success() -> None:
    """Bootstrap selects the regional server; RDAP 200 JSON is parsed."""
    _reset_bootstrap_cache()
    session = QueuedAiohttpSession(
        [json_response(RDAP_BOOTSTRAP_V4), json_response(RDAP_REGISTRANT)]
    )
    assert await async_fetch_provider_name(session, "1.2.3.4") == "Mullvad VPN AB"
    assert len(session.requests) == 2
    assert session.requests[0][1] == "https://data.iana.org/rdap/ipv4.json"
    method, url, kwargs = session.requests[1]
    assert method == "GET"
    assert url == "https://rdap.example.test/base/ip/1.2.3.4"
    assert kwargs["timeout"].total == 5


@pytest.mark.asyncio
async def test_fetch_provider_name_bootstrap_cached() -> None:
    """The bootstrap file is fetched once per IP version, then cached."""
    _reset_bootstrap_cache()
    session = QueuedAiohttpSession(
        [
            json_response(RDAP_BOOTSTRAP_V4),
            json_response(RDAP_REGISTRANT),
            json_response(RDAP_REGISTRANT),
        ]
    )
    assert await async_fetch_provider_name(session, "1.2.3.4") == "Mullvad VPN AB"
    assert await async_fetch_provider_name(session, "9.9.9.9") == "Mullvad VPN AB"
    assert [url for _, url, _ in session.requests] == [
        "https://data.iana.org/rdap/ipv4.json",
        "https://rdap.example.test/base/ip/1.2.3.4",
        "https://rdap.example.test/base/ip/9.9.9.9",
    ]


@pytest.mark.asyncio
async def test_fetch_provider_name_ipv6_uses_ipv6_bootstrap() -> None:
    """IPv6 addresses use the IPv6 bootstrap file and regional query."""
    _reset_bootstrap_cache()
    session = QueuedAiohttpSession(
        [json_response(RDAP_BOOTSTRAP_V6), json_response(RDAP_REGISTRANT)]
    )
    assert await async_fetch_provider_name(session, "2001:db8::1") == "Mullvad VPN AB"
    assert session.requests[0][1] == "https://data.iana.org/rdap/ipv6.json"
    assert session.requests[1][1] == "https://rdap.example.test/v6/ip/2001:db8::1"


@pytest.mark.asyncio
async def test_fetch_provider_name_no_bootstrap_service_is_none() -> None:
    """IPs without a bootstrap service are a definitive no-result."""
    _reset_bootstrap_cache()
    session = QueuedAiohttpSession([json_response(RDAP_BOOTSTRAP_V4)])
    assert await async_fetch_provider_name(session, "2.2.2.2") is None
    assert len(session.requests) == 1


@pytest.mark.asyncio
async def test_fetch_provider_name_empty_bootstrap_not_cached() -> None:
    """A bootstrap payload without services raises and is not cached."""
    _reset_bootstrap_cache()
    empty = QueuedAiohttpSession([json_response({"services": []})])
    with pytest.raises(ValueError, match="no services"):
        await async_fetch_provider_name(empty, "1.2.3.4")
    session = QueuedAiohttpSession(
        [json_response(RDAP_BOOTSTRAP_V4), json_response(RDAP_REGISTRANT)]
    )
    assert await async_fetch_provider_name(session, "1.2.3.4") == "Mullvad VPN AB"


@pytest.mark.asyncio
async def test_fetch_provider_name_bootstrap_failure_not_cached() -> None:
    """Bootstrap HTTP errors raise and are retried on the next fetch."""
    _reset_bootstrap_cache()
    failing = QueuedAiohttpSession([MockAiohttpResponse(503, text="busy")])
    with pytest.raises(RuntimeError, match="503"):
        await async_fetch_provider_name(failing, "1.2.3.4")
    session = QueuedAiohttpSession(
        [json_response(RDAP_BOOTSTRAP_V4), json_response(RDAP_REGISTRANT)]
    )
    assert await async_fetch_provider_name(session, "1.2.3.4") == "Mullvad VPN AB"


@pytest.mark.asyncio
async def test_fetch_provider_name_http_error_is_definitive_none() -> None:
    """HTTP 404 from the regional server returns None instead of raising."""
    _reset_bootstrap_cache()
    session = QueuedAiohttpSession(
        [json_response(RDAP_BOOTSTRAP_V4), MockAiohttpResponse(404, text="not found")]
    )
    assert await async_fetch_provider_name(session, "1.2.3.4") is None
    assert session.requests[1][1] == "https://rdap.example.test/base/ip/1.2.3.4"


@pytest.mark.asyncio
async def test_fetch_provider_name_transient_status_raises() -> None:
    """429/5xx are transient: they raise so callers do not cache them."""
    for status in (429, 503):
        _reset_bootstrap_cache()
        session = QueuedAiohttpSession(
            [json_response(RDAP_BOOTSTRAP_V4), MockAiohttpResponse(status, text="busy")]
        )
        with pytest.raises(RuntimeError, match=str(status)):
            await async_fetch_provider_name(session, "1.2.3.4")


@pytest.mark.asyncio
async def test_fetch_provider_name_transport_errors_propagate() -> None:
    """Malformed JSON and client errors propagate (not cached by caller)."""
    _reset_bootstrap_cache()
    bad_json = QueuedAiohttpSession(
        [
            json_response(RDAP_BOOTSTRAP_V4),
            MockAiohttpResponse(
                200, text="{broken", headers={"Content-Type": "application/json"}
            ),
        ]
    )
    with pytest.raises(ValueError, match="Expecting"):
        await async_fetch_provider_name(bad_json, "1.2.3.4")

    _reset_bootstrap_cache()
    failing = QueuedAiohttpSession([ClientError("connection reset")])
    with pytest.raises(ClientError):
        await async_fetch_provider_name(failing, "1.2.3.4")


def test_resolve_whois_lookup_presence_and_strict_bool() -> None:
    """Options presence wins over config; only a real True enables lookup."""
    assert resolve_whois_lookup({}, None) is False
    assert resolve_whois_lookup({CONF_WHOIS_LOOKUP: True}, {}) is True
    assert resolve_whois_lookup({CONF_WHOIS_LOOKUP: True}, None) is True
    assert (
        resolve_whois_lookup({CONF_WHOIS_LOOKUP: True}, {CONF_WHOIS_LOOKUP: False})
        is False
    )
    assert resolve_whois_lookup({}, {CONF_WHOIS_LOOKUP: "true"}) is False
    assert resolve_whois_lookup({}, {CONF_WHOIS_LOOKUP: True}) is True


@pytest.mark.asyncio
async def test_resolve_global_ips_ip_hosts(hass: HomeAssistant) -> None:
    """Global IPs pass through; private IPs never reach external lookup."""
    assert await async_resolve_global_ips(hass, "1.2.3.4") == ["1.2.3.4"]
    assert await async_resolve_global_ips(hass, "192.168.178.1") == []


@pytest.mark.asyncio
async def test_resolve_global_ips_hostname_filters_and_dedupes(
    hass: HomeAssistant,
) -> None:
    """DNS results are filtered to global IPs and de-duplicated in order."""
    with patch.object(
        whois,
        "_resolve_host_ips",
        return_value=["192.168.1.1", "1.2.3.4", "1.2.3.4", "5.6.7.8"],
    ):
        assert await async_resolve_global_ips(hass, "vpn.example.com") == [
            "1.2.3.4",
            "5.6.7.8",
        ]


def test_resolve_host_ips_dedupes_and_skips_garbage() -> None:
    """_resolve_host_ips normalizes, de-duplicates, and skips bad entries."""
    fake_infos = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.2.3.4", 51820)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.2.3.4", 51820)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("999.1.1.1", 51820)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ()),
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:4860:4860::8888", 51820)),
    ]
    with patch.object(whois.socket, "getaddrinfo", return_value=fake_infos):
        assert whois._resolve_host_ips("vpn.example.com") == [
            "1.2.3.4",
            "2001:4860:4860::8888",
        ]


@pytest.mark.asyncio
async def test_resolve_global_ips_skips_non_ip_results(hass: HomeAssistant) -> None:
    """Non-IP resolver results are skipped instead of crashing the lookup."""
    with patch.object(
        whois, "_resolve_host_ips", return_value=["not-an-ip", "1.2.3.4"]
    ):
        assert await async_resolve_global_ips(hass, "vpn.example.com") == ["1.2.3.4"]


@pytest.mark.asyncio
async def test_resolve_global_ips_reuses_in_flight_job(hass: HomeAssistant) -> None:
    """Concurrent resolves for one host share the single running DNS job."""
    gate = threading.Event()
    calls: list[str] = []

    def _blocked(host: str) -> list[str]:
        calls.append(host)
        gate.wait(timeout=5)
        return ["1.2.3.4"]

    with patch.object(whois, "_resolve_host_ips", side_effect=_blocked):
        first = asyncio.create_task(async_resolve_global_ips(hass, "vpn.example.com"))
        second = asyncio.create_task(async_resolve_global_ips(hass, "vpn.example.com"))
        await asyncio.sleep(0.1)
        assert calls == ["vpn.example.com"]
        assert len(whois._DNS_IN_FLIGHT) == 1
        gate.set()
        assert await first == ["1.2.3.4"]
        assert await second == ["1.2.3.4"]
    assert whois._DNS_IN_FLIGHT == {}


@pytest.mark.asyncio
async def test_resolve_global_ips_in_flight_cap(hass: HomeAssistant) -> None:
    """Beyond the in-flight bound, resolves fail transiently (never cached)."""
    gate = threading.Event()

    def _blocked(host: str) -> list[str]:
        gate.wait(timeout=5)
        return ["1.2.3.4"]

    with patch.object(whois, "_resolve_host_ips", side_effect=_blocked):
        tasks = [
            asyncio.create_task(async_resolve_global_ips(hass, f"h{index}.example.com"))
            for index in range(whois.DNS_MAX_IN_FLIGHT)
        ]
        await asyncio.sleep(0.1)
        with pytest.raises(RuntimeError, match="resolver busy"):
            await async_resolve_global_ips(hass, "extra.example.com")
        gate.set()
        results = await asyncio.gather(*tasks)
    assert results == [["1.2.3.4"]] * whois.DNS_MAX_IN_FLIGHT
    assert whois._DNS_IN_FLIGHT == {}


@pytest.mark.asyncio
async def test_resolve_global_ips_dns_timeout_propagates(hass: HomeAssistant) -> None:
    """A hanging resolver is bounded by the DNS timeout (not cached)."""

    def _slow(host: str) -> list[str]:
        time.sleep(0.3)
        return ["1.2.3.4"]

    with (
        patch.object(whois, "DNS_TIMEOUT_SECONDS", 0.01),
        patch.object(whois, "_resolve_host_ips", side_effect=_slow),
    ):
        with pytest.raises(TimeoutError):
            await async_resolve_global_ips(hass, "slow.example.com")


@pytest.mark.asyncio
async def test_resolve_global_ips_dns_error_propagates(hass: HomeAssistant) -> None:
    """DNS failures propagate so the caller does not cache them."""
    with patch.object(
        whois, "_resolve_host_ips", side_effect=socket.gaierror("no such host")
    ):
        with pytest.raises(OSError):
            await async_resolve_global_ips(hass, "missing.example.com")


def _make_coordinator(
    hass: HomeAssistant, options: dict | None, connections: dict
) -> FritzBoxVPNCoordinator:
    entry = MockConfigEntry(
        domain="fritzbox_vpn",
        data={"host": MOCK_HOST, "username": MOCK_USERNAME, "password": MOCK_PASSWORD},
    )
    coordinator = FritzBoxVPNCoordinator(hass, entry.data, options, entry.entry_id)
    coordinator.fritz_session.async_get_vpn_connections = AsyncMock(
        return_value=deepcopy(connections)
    )
    return coordinator


CONN_WITH_IP_ENDPOINT = {
    "c1": {
        "uid": "wg-1",
        "name": "Office VPN",
        "active": True,
        "connected": True,
        "wgEndpoint": "1.2.3.4",
    }
}


@pytest.mark.asyncio
async def test_enrichment_sets_provider_and_caches(hass: HomeAssistant) -> None:
    """Enabled lookup sets provider_name once and caches per host."""
    coordinator = _make_coordinator(
        hass, {CONF_WHOIS_LOOKUP: True}, CONN_WITH_IP_ENDPOINT
    )
    assert coordinator.whois_lookup_enabled is True
    fetch = AsyncMock(return_value="Mullvad VPN AB")
    with (
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_fetch_provider_name",
            new=fetch,
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_get_clientsession",
            return_value=MagicMock(),
        ),
    ):
        data = await coordinator._async_update_data()
        coordinator.data = data
        assert data["c1"]["provider_name"] == "Mullvad VPN AB"
        assert coordinator.get_vpn_provider("c1") == "Mullvad VPN AB"
        await coordinator._async_update_data()
        assert fetch.await_count == 1


@pytest.mark.asyncio
async def test_enrichment_disabled_never_fetches(hass: HomeAssistant) -> None:
    """Default (opt-in off): no fetch and no provider_name key."""
    coordinator = _make_coordinator(hass, None, CONN_WITH_IP_ENDPOINT)
    assert coordinator.whois_lookup_enabled is False
    fetch = AsyncMock(return_value="Mullvad VPN AB")
    with patch(
        "custom_components.fritzbox_vpn.coordinator.async_fetch_provider_name",
        new=fetch,
    ):
        data = await coordinator._async_update_data()
    assert fetch.await_count == 0
    assert "provider_name" not in data["c1"]


@pytest.mark.asyncio
async def test_enrichment_private_ip_never_fetches(hass: HomeAssistant) -> None:
    """Private endpoint IPs are never sent to a public RDAP service."""
    connections = deepcopy(CONN_WITH_IP_ENDPOINT)
    connections["c1"]["wgEndpoint"] = "192.168.1.5"
    coordinator = _make_coordinator(hass, {CONF_WHOIS_LOOKUP: True}, connections)
    fetch = AsyncMock(return_value="Should Not Be Used")
    with (
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_fetch_provider_name",
            new=fetch,
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_get_clientsession",
            return_value=MagicMock(),
        ),
    ):
        data = await coordinator._async_update_data()
    assert fetch.await_count == 0
    assert "provider_name" not in data["c1"]


@pytest.mark.asyncio
async def test_enrichment_failure_does_not_break_poll(hass: HomeAssistant) -> None:
    """Unexpected lookup errors leave the FritzBox poll successful."""
    coordinator = _make_coordinator(
        hass, {CONF_WHOIS_LOOKUP: True}, CONN_WITH_IP_ENDPOINT
    )
    fetch = AsyncMock(side_effect=RuntimeError("boom"))
    with (
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_fetch_provider_name",
            new=fetch,
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_get_clientsession",
            return_value=MagicMock(),
        ),
    ):
        data = await coordinator._async_update_data()
    assert data["c1"]["name"] == "Office VPN"
    assert "provider_name" not in data["c1"]


@pytest.mark.asyncio
async def test_enrichment_transport_error_not_cached(hass: HomeAssistant) -> None:
    """Failed lookups are retried on the next poll, not cached forever."""
    coordinator = _make_coordinator(
        hass, {CONF_WHOIS_LOOKUP: True}, CONN_WITH_IP_ENDPOINT
    )
    fetch = AsyncMock(side_effect=[TimeoutError(), "Recovered Provider"])
    with (
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_fetch_provider_name",
            new=fetch,
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_get_clientsession",
            return_value=MagicMock(),
        ),
    ):
        first = await coordinator._async_update_data()
        assert "provider_name" not in first["c1"]
        second = await coordinator._async_update_data()
        assert second["c1"]["provider_name"] == "Recovered Provider"
    assert fetch.await_count == 2


@pytest.mark.asyncio
async def test_enrichment_hostname_resolves_then_fetches(
    hass: HomeAssistant,
) -> None:
    """Hostname endpoints are resolved to a global IP before RDAP fetch."""
    connections = deepcopy(CONN_WITH_IP_ENDPOINT)
    connections["c1"]["wgEndpoint"] = "vpn.example.com:51820"
    coordinator = _make_coordinator(hass, {CONF_WHOIS_LOOKUP: True}, connections)
    fetch = AsyncMock(return_value="Mullvad VPN AB")
    resolve = AsyncMock(return_value=["1.2.3.4"])
    with (
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_fetch_provider_name",
            new=fetch,
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_resolve_global_ips",
            new=resolve,
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_get_clientsession",
            return_value=MagicMock(),
        ),
    ):
        data = await coordinator._async_update_data()
    resolve.assert_awaited_once()
    assert fetch.await_args.args[1] == "1.2.3.4"
    assert data["c1"]["provider_name"] == "Mullvad VPN AB"


@pytest.mark.asyncio
async def test_enrichment_session_failure_does_not_break_poll(
    hass: HomeAssistant,
) -> None:
    """Even session creation failure leaves the FritzBox poll successful."""
    coordinator = _make_coordinator(
        hass, {CONF_WHOIS_LOOKUP: True}, CONN_WITH_IP_ENDPOINT
    )
    fetch = AsyncMock(return_value="Mullvad VPN AB")
    with (
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_fetch_provider_name",
            new=fetch,
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_get_clientsession",
            side_effect=RuntimeError("no session"),
        ),
    ):
        data = await coordinator._async_update_data()
    assert data["c1"]["name"] == "Office VPN"
    assert fetch.await_count == 0


@pytest.mark.asyncio
async def test_enrichment_failed_host_once_per_poll(hass: HomeAssistant) -> None:
    """Two connections sharing a failed host trigger one try per poll."""
    connections = {
        "c1": deepcopy(CONN_WITH_IP_ENDPOINT["c1"]),
        "c2": {
            **deepcopy(CONN_WITH_IP_ENDPOINT["c1"]),
            "uid": "wg-2",
            "name": "Second",
        },
    }
    coordinator = _make_coordinator(hass, {CONF_WHOIS_LOOKUP: True}, connections)
    fetch = AsyncMock(side_effect=RuntimeError("boom"))
    with (
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_fetch_provider_name",
            new=fetch,
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_get_clientsession",
            return_value=MagicMock(),
        ),
    ):
        data = await coordinator._async_update_data()
    assert fetch.await_count == 1
    assert "provider_name" not in data["c1"]
    assert "provider_name" not in data["c2"]


@pytest.mark.asyncio
async def test_enrichment_definitive_none_is_cached(hass: HomeAssistant) -> None:
    """A definitive no-result (fetch returns None) is cached across polls."""
    coordinator = _make_coordinator(
        hass, {CONF_WHOIS_LOOKUP: True}, CONN_WITH_IP_ENDPOINT
    )
    fetch = AsyncMock(return_value=None)
    with (
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_fetch_provider_name",
            new=fetch,
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_get_clientsession",
            return_value=MagicMock(),
        ),
    ):
        data = await coordinator._async_update_data()
        await coordinator._async_update_data()
    assert fetch.await_count == 1
    assert "provider_name" not in data["c1"]


@pytest.mark.asyncio
async def test_enrichment_no_global_ip_is_cached_definitively(
    hass: HomeAssistant,
) -> None:
    """Hostnames without a global IP are definitive: no retry per poll."""
    connections = deepcopy(CONN_WITH_IP_ENDPOINT)
    connections["c1"]["wgEndpoint"] = "vpn.example.com"
    coordinator = _make_coordinator(hass, {CONF_WHOIS_LOOKUP: True}, connections)
    fetch = AsyncMock(return_value="Should Not Be Used")
    resolve = AsyncMock(return_value=[])
    with (
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_fetch_provider_name",
            new=fetch,
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_resolve_global_ips",
            new=resolve,
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_get_clientsession",
            return_value=MagicMock(),
        ),
    ):
        await coordinator._async_update_data()
        data = await coordinator._async_update_data()
    assert resolve.await_count == 1
    assert fetch.await_count == 0
    assert "provider_name" not in data["c1"]


@pytest.mark.asyncio
async def test_enrichment_multi_ip_chain(hass: HomeAssistant) -> None:
    """First IP without a name falls through; first name wins the chain."""
    connections = deepcopy(CONN_WITH_IP_ENDPOINT)
    connections["c1"]["wgEndpoint"] = "vpn.example.com"
    coordinator = _make_coordinator(hass, {CONF_WHOIS_LOOKUP: True}, connections)
    fetch = AsyncMock(side_effect=[None, "Second Provider"])
    resolve = AsyncMock(return_value=["1.2.3.4", "5.6.7.8"])
    with (
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_fetch_provider_name",
            new=fetch,
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_resolve_global_ips",
            new=resolve,
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_get_clientsession",
            return_value=MagicMock(),
        ),
    ):
        data = await coordinator._async_update_data()
    assert data["c1"]["provider_name"] == "Second Provider"
    assert [call.args[1] for call in fetch.await_args_list] == ["1.2.3.4", "5.6.7.8"]

    coordinator_first = _make_coordinator(hass, {CONF_WHOIS_LOOKUP: True}, connections)
    fetch_first = AsyncMock(side_effect=["First Provider", "Second Provider"])
    with (
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_fetch_provider_name",
            new=fetch_first,
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_resolve_global_ips",
            new=AsyncMock(return_value=["1.2.3.4", "5.6.7.8"]),
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_get_clientsession",
            return_value=MagicMock(),
        ),
    ):
        data_first = await coordinator_first._async_update_data()
    assert data_first["c1"]["provider_name"] == "First Provider"
    assert fetch_first.await_count == 1


@pytest.mark.asyncio
async def test_enrichment_total_budget_keeps_completed_results(
    hass: HomeAssistant,
) -> None:
    """Enrichment has a total per-poll budget; finished hosts keep results."""
    connections = {
        "fast": {
            "uid": "wg-1",
            "name": "Fast",
            "active": True,
            "connected": True,
            "wgEndpoint": "1.2.3.4",
        },
        "slow": {
            "uid": "wg-2",
            "name": "Slow",
            "active": True,
            "connected": True,
            "wgEndpoint": "5.6.7.8",
        },
    }
    coordinator = _make_coordinator(hass, {CONF_WHOIS_LOOKUP: True}, connections)

    state = {"slow_sleeps": True}

    async def fake_fetch(_session: object, ip: str) -> str:
        if ip == "5.6.7.8":
            if state["slow_sleeps"]:
                await asyncio.sleep(2)
            return "Slow Provider"
        return "Fast Provider"

    fetch = AsyncMock(side_effect=fake_fetch)
    with (
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_fetch_provider_name",
            new=fetch,
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.async_get_clientsession",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.fritzbox_vpn.coordinator.ENRICHMENT_TIMEOUT_SECONDS",
            0.15,
        ),
    ):
        started = time.monotonic()
        data = await coordinator._async_update_data()
        elapsed = time.monotonic() - started
        assert elapsed < 1.0
        assert data["fast"]["provider_name"] == "Fast Provider"
        assert "provider_name" not in data["slow"]
        # The budget-cancelled host is not cached: the next poll retries it.
        state["slow_sleeps"] = False
        data_retry = await coordinator._async_update_data()

    assert data_retry["slow"]["provider_name"] == "Slow Provider"


def test_get_vpn_provider_unknown_connection(hass: HomeAssistant) -> None:
    """Provider lookup for unknown/absent connections is None."""
    coordinator = _make_coordinator(hass, None, CONN_WITH_IP_ENDPOINT)
    assert coordinator.get_vpn_provider("missing") is None


def test_box_info_sync_reads_client_attributes() -> None:
    """Wrapper reads model/OS version from the initialized client only."""
    session = FritzConnectionVPNSession(MagicMock(), "fritz.box", "user", "secret")
    assert session._get_box_info_sync() == {}
    session._fc = SimpleNamespace(modelname=" FRITZ!Box 7590 ", system_version="7.57")
    assert session._get_box_info_sync() == {
        "model": "FRITZ!Box 7590",
        "os_version": "7.57",
    }
    session._fc = SimpleNamespace(modelname="", system_version="  ")
    assert session._get_box_info_sync() == {}


@pytest.mark.asyncio
async def test_box_info_cached_and_failure_isolated(hass: HomeAssistant) -> None:
    """Box info is cached from polls; failures keep the last known values."""
    coordinator = _make_coordinator(hass, None, CONN_WITH_IP_ENDPOINT)
    coordinator.fritz_session.async_get_box_info = AsyncMock(
        return_value={"model": "FRITZ!Box 7590", "os_version": "7.57"}
    )
    data = await coordinator._async_update_data()
    assert data["c1"]["name"] == "Office VPN"
    assert coordinator.box_info == {"model": "FRITZ!Box 7590", "os_version": "7.57"}

    coordinator.fritz_session.async_get_box_info = AsyncMock(
        side_effect=RuntimeError("boom")
    )
    data = await coordinator._async_update_data()
    assert data["c1"]["name"] == "Office VPN"
    assert coordinator.box_info == {"model": "FRITZ!Box 7590", "os_version": "7.57"}


@pytest.mark.asyncio
async def test_box_info_updates_parent_device_on_change(
    hass: HomeAssistant,
) -> None:
    """Changed model/OS version updates the parent device exactly once."""
    entry = MockConfigEntry(
        domain="fritzbox_vpn",
        data={"host": MOCK_HOST, "username": MOCK_USERNAME, "password": MOCK_PASSWORD},
    )
    coordinator = FritzBoxVPNCoordinator(
        hass, entry.data, None, entry.entry_id, config_entry=entry
    )
    entry.runtime_data = FritzboxVpnRuntimeData(
        coordinator=coordinator, parent_device_id="parent1"
    )
    coordinator.fritz_session.async_get_vpn_connections = AsyncMock(
        return_value=deepcopy(CONN_WITH_IP_ENDPOINT)
    )
    coordinator.fritz_session.async_get_box_info = AsyncMock(
        return_value={"model": "FRITZ!Box 7590", "os_version": "7.57"}
    )
    registry = MagicMock()
    with patch(
        "custom_components.fritzbox_vpn.coordinator.dr.async_get",
        return_value=registry,
    ):
        await coordinator._async_update_data()
        await coordinator._async_update_data()
    parent_calls = [
        c
        for c in registry.async_update_device.call_args_list
        if c.args and c.args[0] == "parent1"
    ]
    assert parent_calls == [call("parent1", model="FRITZ!Box 7590", sw_version="7.57")]


@pytest.mark.asyncio
async def test_box_info_registry_failure_isolated_and_retried(
    hass: HomeAssistant,
) -> None:
    """A failing device-registry update never breaks the poll and retries."""
    entry = MockConfigEntry(
        domain="fritzbox_vpn",
        data={"host": MOCK_HOST, "username": MOCK_USERNAME, "password": MOCK_PASSWORD},
    )
    coordinator = FritzBoxVPNCoordinator(
        hass, entry.data, None, entry.entry_id, config_entry=entry
    )
    entry.runtime_data = FritzboxVpnRuntimeData(
        coordinator=coordinator, parent_device_id="parent1"
    )
    coordinator.fritz_session.async_get_vpn_connections = AsyncMock(
        return_value=deepcopy(CONN_WITH_IP_ENDPOINT)
    )
    coordinator.fritz_session.async_get_box_info = AsyncMock(
        return_value={"model": "FRITZ!Box 7590", "os_version": "7.57"}
    )
    registry = MagicMock()
    registry.async_update_device.side_effect = KeyError("parent1")
    with patch(
        "custom_components.fritzbox_vpn.coordinator.dr.async_get",
        return_value=registry,
    ):
        data = await coordinator._async_update_data()
        assert data["c1"]["name"] == "Office VPN"
        assert coordinator.box_info == {}
        registry.async_update_device.side_effect = None
        await coordinator._async_update_data()
    assert coordinator.box_info == {"model": "FRITZ!Box 7590", "os_version": "7.57"}
    parent_calls = [
        c
        for c in registry.async_update_device.call_args_list
        if c.args and c.args[0] == "parent1"
    ]
    assert len(parent_calls) == 2
