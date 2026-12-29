"""Opt-in public Whois/RDAP provider lookup for VPN endpoints.

Only ever called when the user explicitly enabled the whois_lookup option
(default off): a public RDAP service then learns the endpoint IP/host.
This module never touches FritzBox polling success — callers isolate
lookup failures per connection (see coordinator).
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import socket
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from aiohttp import ClientSession, ClientTimeout
from homeassistant.core import HomeAssistant

from .const import CONF_WHOIS_LOOKUP, DEFAULT_WHOIS_LOOKUP

_LOGGER = logging.getLogger(__name__)

API_KEY_PROVIDER_NAME = "provider_name"
RDAP_IP_URL = "https://rdap.org/ip/{ip}"
RDAP_TIMEOUT_SECONDS = 5
ENRICHMENT_TIMEOUT_SECONDS = 10
RDAP_HTTP_OK = 200
RDAP_HTTP_NOT_FOUND = 404
_PROVIDER_ROLE_PREFERENCE = ("registrant", "administrative")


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


def parse_provider_name(payload: Any) -> str | None:
    """Provider/network name from an RDAP IP response.

    Preference: registrant fn, then administrative fn, then the top-level
    network name. Malformed payloads yield None (never a guessed name).
    """
    if not isinstance(payload, dict):
        return None
    entities = payload.get("entities")
    if isinstance(entities, list):
        for role in _PROVIDER_ROLE_PREFERENCE:
            for entity in entities:
                if not isinstance(entity, dict):
                    continue
                roles = entity.get("roles")
                if isinstance(roles, list) and role in roles:
                    fn = _vcard_fn(entity)
                    if fn is not None:
                        return fn
    name = payload.get("name")
    if isinstance(name, str) and name.strip():
        return name.strip()
    return None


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


async def async_resolve_global_ips(hass: HomeAssistant, host: str) -> list[str]:
    """Global IPs for host; DNS errors propagate (callers must not cache)."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        return [str(ip)] if ip.is_global else []

    resolved = await asyncio.wait_for(
        hass.async_add_executor_job(_resolve_host_ips, host),
        timeout=RDAP_TIMEOUT_SECONDS,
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


async def async_fetch_provider_name(session: ClientSession, ip: str) -> str | None:
    """Provider name for one IP via public RDAP (https://rdap.org/ip/{ip}).

    Definitive outcomes: HTTP 200 (parsed, may be None) and HTTP 404.
    Transient statuses (429, 5xx, ...) raise RuntimeError, as do transport
    errors, timeouts, and malformed JSON — callers must not cache those.
    """
    timeout = ClientTimeout(total=RDAP_TIMEOUT_SECONDS)
    async with session.get(RDAP_IP_URL.format(ip=ip), timeout=timeout) as response:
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
