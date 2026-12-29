"""Tests for FritzConnectionVPNSession adapter hardening."""

from __future__ import annotations

import logging
import sys
import types
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from custom_components.fritzbox_vpn.const import LOG_MSG_SESSION_MODE_FALLBACK
from custom_components.fritzbox_vpn.fritzconnection_session import (
    FritzConnectionVPNSession,
)
from fritzboxvpn.const import DEFAULT_TIMEOUT
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import Timeout as RequestsTimeout


def test_ipsec_uses_library_session_even_when_fritzconnection_exists() -> None:
    """The WireGuard-only FritzConnection path must not hide IPSec users."""
    hass = MagicMock()
    session = FritzConnectionVPNSession(
        hass, "192.168.20.1", "u", "p", include_ipsec=True
    )
    client = MagicMock()
    with (
        patch(
            "custom_components.fritzbox_vpn.fritzconnection_session.async_get_clientsession",
            return_value=client,
        ),
        patch(
            "custom_components.fritzbox_vpn.fritzconnection_session.FritzBoxVPNSession"
        ) as session_class,
    ):
        session._ensure_client()
    session_class.assert_called_once_with(
        client, "192.168.20.1", "u", "p", protocol="https", include_ipsec=True
    )
    assert session._mode == "fritzboxvpn"


@pytest.mark.asyncio
async def test_box_info_fetched_via_fritzconnection_in_library_mode() -> None:
    """Library mode reads model/OS via a read-only FritzConnection, cached."""
    hass = MagicMock()
    hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *a: fn(*a))
    session = FritzConnectionVPNSession(
        hass, "192.168.20.1", "u", "p", include_ipsec=True
    )
    session._fallback_session = MagicMock()
    session._mode = "fritzboxvpn"

    fake_fc = MagicMock()
    fake_fc.modelname = "FRITZ!Box 7590"
    fake_fc.system_version = "8.26"
    fake_fc_cls = MagicMock(return_value=fake_fc)
    fc_mod = types.ModuleType("fritzconnection")
    fc_mod.FritzConnection = fake_fc_cls

    with patch.dict(sys.modules, {"fritzconnection": fc_mod}):
        info = await session.async_get_box_info()
        info_again = await session.async_get_box_info()

    assert info == {"model": "FRITZ!Box 7590", "os_version": "8.26"}
    assert info_again == info
    fake_fc_cls.assert_called_once()
    fake_fc.session.close.assert_called_once()

    session.invalidate_session()
    with patch.dict(sys.modules, {"fritzconnection": fc_mod}):
        await session.async_get_box_info()
    assert fake_fc_cls.call_count == 2


@pytest.mark.asyncio
async def test_box_info_retries_http_when_https_yields_nothing() -> None:
    """HTTP-only TR-064: HTTPS attempt empty → HTTP retry delivers metadata."""
    hass = MagicMock()
    hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *a: fn(*a))
    session = FritzConnectionVPNSession(
        hass, "192.168.20.1", "u", "p", include_ipsec=True
    )
    session._fallback_session = MagicMock()
    session._mode = "fritzboxvpn"
    session._use_tls = True

    attempts: list[bool] = []

    def _make_fc(*, use_tls: bool, **_kwargs: object) -> MagicMock:
        attempts.append(use_tls)
        fc = MagicMock()
        if use_tls:
            fc.modelname = ""
            fc.system_version = ""
        else:
            fc.modelname = "FRITZ!Box 7590"
            fc.system_version = "8.26"
        return fc

    fc_mod = types.ModuleType("fritzconnection")
    fc_mod.FritzConnection = _make_fc

    with patch.dict(sys.modules, {"fritzconnection": fc_mod}):
        info = await session.async_get_box_info()

    assert info == {"model": "FRITZ!Box 7590", "os_version": "8.26"}
    assert attempts == [True, False]


@pytest.mark.asyncio
async def test_async_close_does_not_bootstrap_client() -> None:
    """Unload must not create a FritzConnection against an unavailable router."""
    hass = MagicMock()
    hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *a: fn(*a))
    session = FritzConnectionVPNSession(hass, "1.2.3.4", "u", "p")

    with patch.object(session, "_ensure_client") as ensure:
        await session.async_close()
    ensure.assert_not_called()
    hass.async_add_executor_job.assert_not_called()


@pytest.mark.asyncio
async def test_async_close_closes_existing_fritzconnection_only() -> None:
    """Initialized FritzConnection sessions are closed via executor."""
    hass = MagicMock()
    hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *a: fn(*a))
    session = FritzConnectionVPNSession(hass, "1.2.3.4", "u", "p")
    session._mode = "fritzconnection"
    fc = MagicMock()
    session._fc = fc
    session._fwg = MagicMock()

    await session.async_close()
    fc.session.close.assert_called_once()
    assert session._fc is None


def test_ensure_client_passes_timeout_to_fritzconnection() -> None:
    """FritzConnection bootstrap must set a constructor timeout."""
    hass = MagicMock()
    session = FritzConnectionVPNSession(hass, "1.2.3.4", "user", "pass", use_tls=True)

    fake_fc_cls = MagicMock(return_value=MagicMock())
    fake_fwg_cls = MagicMock(return_value=MagicMock())

    # CI test deps do not install fritzconnection; inject stub modules.
    fc_mod = types.ModuleType("fritzconnection")
    fc_mod.FritzConnection = fake_fc_cls
    lib_mod = types.ModuleType("fritzconnection.lib")
    fwg_mod = types.ModuleType("fritzconnection.lib.fritzwireguard")
    fwg_mod.FritzWireguard = fake_fwg_cls

    with patch.dict(
        sys.modules,
        {
            "fritzconnection": fc_mod,
            "fritzconnection.lib": lib_mod,
            "fritzconnection.lib.fritzwireguard": fwg_mod,
        },
    ):
        session._ensure_client()

    fake_fc_cls.assert_called_once_with(
        address="1.2.3.4",
        user="user",
        password="pass",
        timeout=float(DEFAULT_TIMEOUT),
        use_tls=True,
    )
    assert session._mode == "fritzconnection"


def test_ensure_client_falls_back_to_fritzboxvpn_without_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Missing FritzWireguard uses web-API fallback and logs at INFO only."""
    hass = MagicMock()
    session = FritzConnectionVPNSession(hass, "192.168.20.1", "u", "p")
    fake_fallback = MagicMock()
    clientsession = MagicMock()

    fc_mod = types.ModuleType("fritzconnection")
    fc_mod.FritzConnection = MagicMock()
    lib_mod = types.ModuleType("fritzconnection.lib")
    lib_mod.__path__ = []  # type: ignore[attr-defined]

    with (
        patch.dict(
            sys.modules,
            {
                "fritzconnection": fc_mod,
                "fritzconnection.lib": lib_mod,
                # None → import raises ModuleNotFoundError (PEP 302).
                "fritzconnection.lib.fritzwireguard": None,
            },
        ),
        patch(
            "custom_components.fritzbox_vpn.fritzconnection_session.FritzBoxVPNSession",
            return_value=fake_fallback,
        ) as fallback_cls,
        patch(
            "custom_components.fritzbox_vpn.fritzconnection_session.async_get_clientsession",
            return_value=clientsession,
        ),
        caplog.at_level(logging.INFO),
    ):
        session._ensure_client()

    assert session._mode == "fritzboxvpn"
    assert session._fallback_session is fake_fallback
    fallback_cls.assert_called_once_with(
        clientsession,
        "192.168.20.1",
        "u",
        "p",
        protocol="https",
    )
    expected = LOG_MSG_SESSION_MODE_FALLBACK % "192.168.20.1"
    assert expected in caplog.text
    assert not any(
        r.levelno >= logging.WARNING and expected in r.getMessage()
        for r in caplog.records
    )


@pytest.mark.asyncio
async def test_get_vpn_connections_maps_bootstrap_timeout() -> None:
    """Discovery timeouts during ensure_client become TimeoutError."""
    hass = MagicMock()
    hass.async_add_executor_job = AsyncMock(side_effect=RequestsTimeout("slow"))
    session = FritzConnectionVPNSession(hass, "1.2.3.4", "u", "p")

    with pytest.raises(TimeoutError, match="slow"):
        await session.async_get_vpn_connections()


@pytest.mark.asyncio
async def test_get_vpn_connections_https_fallback_on_bootstrap_connection_error() -> (
    None
):
    """Connection errors during bootstrap trigger HTTPS→HTTP retry."""
    hass = MagicMock()
    session = FritzConnectionVPNSession(hass, "1.2.3.4", "u", "p", use_tls=True)
    calls = {"ensure": 0}

    def ensure() -> None:
        calls["ensure"] += 1
        if calls["ensure"] == 1:
            raise RequestsConnectionError("https down")
        session._mode = "fritzconnection"
        session._fwg = MagicMock()
        session._fwg.get_vpn_connections.return_value = {"a": {"uid": "a"}}

    session._ensure_client = ensure  # type: ignore[method-assign]
    session._close_sync = MagicMock()  # type: ignore[method-assign]

    async def run_job(fn, *args):
        return fn(*args)

    hass.async_add_executor_job = AsyncMock(side_effect=run_job)

    data = await session.async_get_vpn_connections()
    assert data == {"a": {"uid": "a"}}
    assert session._use_tls is False
    assert calls["ensure"] >= 2


@pytest.mark.asyncio
async def test_get_vpn_connections_https_and_http_fail_raises_connection_error() -> (
    None
):
    """When HTTPS and HTTP both fail, raise ConnectionError (not raw requests)."""
    hass = MagicMock()
    session = FritzConnectionVPNSession(hass, "1.2.3.4", "u", "p", use_tls=True)

    def ensure() -> None:
        raise RequestsConnectionError("down")

    session._ensure_client = ensure  # type: ignore[method-assign]
    session._close_sync = MagicMock()  # type: ignore[method-assign]
    session._get_vpn_connections_sync = MagicMock(  # type: ignore[method-assign]
        side_effect=RequestsConnectionError("http down")
    )

    async def run_job(fn, *args):
        return fn(*args)

    hass.async_add_executor_job = AsyncMock(side_effect=run_job)

    with pytest.raises(ConnectionError, match="failed to get login page"):
        await session.async_get_vpn_connections()
    assert session._use_tls is True


@pytest.mark.asyncio
async def test_toggle_vpn_https_and_http_fail_raises_connection_error() -> None:
    """When HTTPS and HTTP both fail on toggle, raise ConnectionError."""
    hass = MagicMock()
    session = FritzConnectionVPNSession(hass, "1.2.3.4", "u", "p", use_tls=True)
    session._mode = "fritzconnection"
    session._ensure_client = MagicMock()  # type: ignore[method-assign]
    session._close_sync = MagicMock()  # type: ignore[method-assign]
    session._toggle_vpn_sync = MagicMock(  # type: ignore[method-assign]
        side_effect=[
            RequestsConnectionError("https down"),
            RequestsConnectionError("http down"),
        ]
    )

    async def run_job(fn, *args):
        return fn(*args)

    hass.async_add_executor_job = AsyncMock(side_effect=run_job)

    with pytest.raises(ConnectionError, match="failed to toggle VPN"):
        await session.async_toggle_vpn("conn-abc", True)
    assert session._toggle_vpn_sync.call_count == 2
    session._close_sync.assert_called_once()
    assert session._use_tls is True
