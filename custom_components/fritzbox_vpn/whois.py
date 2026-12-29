"""Opt-in public Whois/RDAP endpoint-provider lookup for VPN endpoints.

Only ever called when the user explicitly enabled the whois_lookup option
(default off): the responsible regional RDAP server (selected via the IANA
RDAP bootstrap; rdap.org itself rejects automated clients with HTTP 403)
then learns the endpoint IP/host. This module never touches FritzBox
polling success — callers isolate lookup failures per connection (see
coordinator).
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import socket
import threading
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import urlsplit

from aiohttp import ClientSession, ClientTimeout
from homeassistant.core import HomeAssistant

from .const import CONF_WHOIS_LOOKUP, DEFAULT_WHOIS_LOOKUP

_LOGGER = logging.getLogger(__name__)

API_KEY_PROVIDER_NAME = "provider_name"
RDAP_BOOTSTRAP_URLS = {
    4: "https://data.iana.org/rdap/ipv4.json",
    6: "https://data.iana.org/rdap/ipv6.json",
}
RDAP_TIMEOUT_SECONDS = 5
DNS_TIMEOUT_SECONDS = 3
ENRICHMENT_TIMEOUT_SECONDS = 10
DNS_MAX_IN_FLIGHT = 4
_DNS_EXECUTOR_WORKERS = 2
RDAP_HTTP_OK = 200
RDAP_HTTP_NOT_FOUND = 404
_BootstrapServices = list[
    tuple[tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...], str]
]
_BOOTSTRAP_SERVICES: dict[int, _BootstrapServices] = {}
_DNS_IN_FLIGHT: dict[str, asyncio.Future[list[str]]] = {}


def resolve_whois_lookup(
    config: Mapping[str, Any],
    options: Mapping[str, Any] | None,
) -> bool:
    """Whether whois lookup is enabled: options presence wins over config.

    Presence (not truthiness) decides so an explicit False in options is not
    overridden by True in config. Only a real bool True enables the lookup.
    """
    options_dict = options or {}
    if CONF_WHOIS_LOOKUP in options_dict:
        value = options_dict[CONF_WHOIS_LOOKUP]
    elif CONF_WHOIS_LOOKUP in config:
        value = config[CONF_WHOIS_LOOKUP]
    else:
        return DEFAULT_WHOIS_LOOKUP
    return value is True


def endpoint_host(endpoint: str) -> str | None:
    """Pure host part of an endpoint string (domain/IP, port stripped).

    Bare IPs (including unbracketed IPv6 without port) are recognized via
    ipaddress first; everything else goes through urlsplit hostname.
    """
    text = endpoint.strip()
    if not text:
        return None
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        pass
    try:
        hostname = urlsplit(f"//{text}").hostname
    except ValueError:
        return None
    if not hostname:
        return None
    return hostname.lower()


def _vcard_fn(entity: dict[str, Any]) -> str | None:
    """Formatted-name (fn) entry from an RDAP entity vCard, if present."""
    vcard = entity.get("vcardArray")
    if not isinstance(vcard, list) or len(vcard) < 2 or not isinstance(vcard[1], list):
        return None
    for entry in vcard[1]:
        if (
            isinstance(entry, list)
            and len(entry) >= 4
            and entry[0] == "fn"
            and isinstance(entry[3], str)
            and entry[3].strip()
        ):
            return entry[3].strip()
    return None


def _entity_fn_for_role(entities: list[Any], role: str) -> str | None:
    """First non-maintainer fn for an RDAP entity role, if present.

    RIPE registrant lists often start with a maintainer object whose fn
    equals its own handle (e.g. "IPH-MNT"); that identifier is not a
    provider name, so fn values equal to the entity handle are skipped.
    """
    for entity in entities:
        if not isinstance(entity, dict):
            continue
        roles = entity.get("roles")
        if not isinstance(roles, list) or role not in roles:
            continue
        fn = _vcard_fn(entity)
        if fn is None:
            continue
        handle = entity.get("handle")
        if isinstance(handle, str) and fn.casefold() == handle.strip().casefold():
            continue
        return fn
    return None


def parse_provider_name(payload: Any) -> str | None:
    """Endpoint provider name from an RDAP IP response.

    Preference: registrant organization name, then the top-level network
    name, then the administrative contact name. Maintainer identifiers
    (fn equal to the entity handle) are never returned. Malformed
    payloads yield None (never a guessed name).
    """
    if not isinstance(payload, dict):
        return None
    entities = payload.get("entities")
    entity_list = entities if isinstance(entities, list) else []
    fn = _entity_fn_for_role(entity_list, "registrant")
    if fn is not None:
        return fn
    name = payload.get("name")
    if isinstance(name, str) and name.strip():
        return name.strip()
    return _entity_fn_for_role(entity_list, "administrative")


def _resolve_host_ips(host: str) -> list[str]:
    """All IPs for host via getaddrinfo (blocking; executor only)."""
    infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        try:
            normalized = str(ipaddress.ip_address(str(sockaddr[0])))
        except ValueError:
            continue
        if normalized not in ips:
            ips.append(normalized)
    return ips


def _create_dns_executor() -> ThreadPoolExecutor:
    """Bounded DNS pool, started once at import; never the HA executor.

    A wait timeout cannot stop a running getaddrinfo thread, so a
    small dedicated pool bounds how many blocked resolver jobs can
    pile up across polls. Both workers are started eagerly so the
    pool never spawns threads in the middle of a poll.
    """
    executor = ThreadPoolExecutor(
        max_workers=_DNS_EXECUTOR_WORKERS,
        thread_name_prefix="fritzbox-whois-dns",
    )
    release = threading.Event()
    warmups = [executor.submit(release.wait) for _ in range(_DNS_EXECUTOR_WORKERS)]
    release.set()
    for warmup in warmups:
        warmup.result()
    return executor


_DNS_EXECUTOR = _create_dns_executor()


def _finish_dns_job(future: asyncio.Future[list[str]], host: str) -> None:
    """Release the in-flight slot once the resolver job actually ends.

    Also retrieves the result so a job whose waiters all timed out
    does not surface as an unretrieved future exception.
    """
    if _DNS_IN_FLIGHT.get(host) is future:
        del _DNS_IN_FLIGHT[host]
    if not future.cancelled():
        future.exception()


async def async_resolve_global_ips(hass: HomeAssistant, host: str) -> list[str]:
    """Global IPs for host; DNS errors propagate (callers must not cache)."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        return [str(ip)] if ip.is_global else []

    loop = asyncio.get_running_loop()
    future = _DNS_IN_FLIGHT.get(host)
    if future is None:
        if len(_DNS_IN_FLIGHT) >= DNS_MAX_IN_FLIGHT:
            raise RuntimeError("DNS resolver busy; retry next poll")
        future = loop.run_in_executor(_DNS_EXECUTOR, _resolve_host_ips, host)
        _DNS_IN_FLIGHT[host] = future
        future.add_done_callback(lambda done, h=host: _finish_dns_job(done, h))
    # Shielded: the wait timeout must not free the in-flight slot early;
    # the slot is released only when the resolver job actually ends.
    resolved = await asyncio.wait_for(
        asyncio.shield(future), timeout=DNS_TIMEOUT_SECONDS
    )
    result: list[str] = []
    for text in resolved:
        try:
            address = ipaddress.ip_address(text)
        except ValueError:
            continue
        if address.is_global and str(address) not in result:
            result.append(str(address))
    return result


def _parse_bootstrap_services(payload: Any) -> _BootstrapServices:
    """Parse an IANA RDAP bootstrap file (services: prefixes + base URLs)."""
    if not isinstance(payload, dict) or not isinstance(payload.get("services"), list):
        raise ValueError("Malformed RDAP bootstrap payload")
    services: _BootstrapServices = []
    for entry in payload["services"]:
        if not (isinstance(entry, list) and len(entry) == 2):
            continue
        prefixes, urls = entry
        if not isinstance(prefixes, list) or not isinstance(urls, list):
            continue
        networks = []
        for prefix in prefixes:
            if isinstance(prefix, str):
                try:
                    networks.append(ipaddress.ip_network(prefix, strict=False))
                except ValueError:
                    continue
        base = next(
            (u for u in urls if isinstance(u, str) and u.startswith("https://")),
            None,
        )
        if base is None:
            base = next((u for u in urls if isinstance(u, str) and u), None)
        if networks and base:
            services.append(
                (tuple(networks), base if base.endswith("/") else base + "/")
            )
    return services


async def _async_get_bootstrap_services(
    session: ClientSession, version: int
) -> _BootstrapServices:
    """IANA bootstrap services for one IP version; cached after first success."""
    cached = _BOOTSTRAP_SERVICES.get(version)
    if cached is not None:
        return cached
    timeout = ClientTimeout(total=RDAP_TIMEOUT_SECONDS)
    async with session.get(RDAP_BOOTSTRAP_URLS[version], timeout=timeout) as response:
        if response.status != RDAP_HTTP_OK:
            raise RuntimeError(
                f"RDAP bootstrap lookup failed with HTTP {response.status}"
            )
        text = await response.text()
    services = _parse_bootstrap_services(json.loads(text))
    if not services:
        raise ValueError("RDAP bootstrap returned no services")
    _BOOTSTRAP_SERVICES[version] = services
    return services


def _rdap_base_url(
    services: _BootstrapServices,
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> str | None:
    """RDAP base URL responsible for address, per the IANA bootstrap.

    The service with the longest matching prefix wins (RFC 9224,
    section 5), independent of the bootstrap entry order.
    """
    best_base: str | None = None
    best_prefixlen = -1
    for networks, base in services:
        for network in networks:
            if (
                address.version == network.version
                and address in network
                and network.prefixlen > best_prefixlen
            ):
                best_prefixlen = network.prefixlen
                best_base = base
    return best_base


async def async_fetch_provider_name(session: ClientSession, ip: str) -> str | None:
    """Endpoint provider name for one IP via its regional RDAP server.

    The server is selected from the IANA RDAP bootstrap (cached after the
    first successful fetch). Definitive outcomes: HTTP 200 (parsed, may be
    None), HTTP 404, and IPs without a bootstrap service. Transient
    statuses (429, 5xx, ...), bootstrap failures, transport errors,
    timeouts, and malformed JSON raise — callers must not cache those.
    """
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return None
    services = await _async_get_bootstrap_services(session, address.version)
    base = _rdap_base_url(services, address)
    if base is None:
        _LOGGER.debug("No RDAP server for %s in the IANA bootstrap", ip)
        return None
    timeout = ClientTimeout(total=RDAP_TIMEOUT_SECONDS)
    async with session.get(f"{base}ip/{ip}", timeout=timeout) as response:
        if response.status == RDAP_HTTP_NOT_FOUND:
            _LOGGER.debug("RDAP lookup for %s returned HTTP 404 (no entry)", ip)
            return None
        if response.status != RDAP_HTTP_OK:
            raise RuntimeError(
                f"RDAP lookup failed with HTTP {response.status} for {ip}"
            )
        text = await response.text()
    payload = json.loads(text)
    return parse_provider_name(payload)
