"""Tests for shared entity helpers."""

from unittest.mock import MagicMock

import pytest
from custom_components.fritzbox_vpn.const import (
    DOMAIN,
    UNIQUE_ID_SUFFIX_SWITCH,
    connection_device_name,
)
from custom_components.fritzbox_vpn.entity import (
    connection_available,
    connection_data,
    device_info_supports_via_device_id,
    vpn_device_info,
    vpn_protocol_label,
    vpn_switch_attributes,
    vpn_unique_id,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.fixtures import MOCK_VPN_CONNECTIONS


def test_vpn_unique_id() -> None:
    """Unique ID combines prefix, connection UID, and suffix."""
    assert vpn_unique_id("abc", UNIQUE_ID_SUFFIX_SWITCH) == "fritzbox_vpn_abc_switch"


def test_connection_available_and_data() -> None:
    """Availability follows coordinator trust and UID membership."""
    coordinator = MagicMock()
    coordinator.entities_trusted = MagicMock(return_value=True)
    coordinator.data = MOCK_VPN_CONNECTIONS
    coordinator.resolve_connection_uid = lambda uid: uid
    assert connection_available(coordinator, "conn-abc") is True
    assert connection_data(coordinator, "missing") is None


def test_connection_available_respects_entities_trusted() -> None:
    """Entities stay available in graceful mode while coordinator data is trusted."""
    coordinator = MagicMock()
    coordinator.entities_trusted = MagicMock(return_value=False)
    coordinator.data = MOCK_VPN_CONNECTIONS
    coordinator.resolve_connection_uid = lambda uid: uid
    assert connection_available(coordinator, "conn-abc") is False


def test_vpn_switch_attributes() -> None:
    """Switch attributes include status from coordinator."""
    coordinator = MagicMock()
    coordinator.data = MOCK_VPN_CONNECTIONS
    coordinator.get_vpn_status = MagicMock(return_value="enabled")
    coordinator.resolve_connection_uid = lambda uid: uid
    attrs = vpn_switch_attributes(coordinator, "conn-abc")
    assert attrs["name"] == "Office VPN"
    assert attrs["status"] == "enabled"
    # Legacy listings carry no access_type and are WireGuard-only.
    assert attrs["vpn_protocol"] == "WireGuard"


def test_vpn_device_info_uses_via_device_id() -> None:
    """HA 2026.8+ DeviceInfo links the parent by registry id, not via_device."""
    if not device_info_supports_via_device_id():
        pytest.skip("Installed Home Assistant has no DeviceInfo.via_device_id")
    entry = MagicMock()
    entry.entry_id = "entry-1"
    info = vpn_device_info(
        entry, "conn-abc", MOCK_VPN_CONNECTIONS["conn-abc"], "parent-device"
    )
    assert info["name"] == "Office VPN (WireGuard)"
    assert info["model"] == "WireGuard VPN"
    assert info["via_device_id"] == "parent-device"
    assert "via_device" not in info


def test_vpn_device_info_legacy_via_device(monkeypatch: pytest.MonkeyPatch) -> None:
    """HA without via_device_id keeps the identifier tuple parent link."""
    monkeypatch.setattr(
        "custom_components.fritzbox_vpn.entity.device_info_supports_via_device_id",
        lambda: False,
    )
    entry = MagicMock()
    entry.entry_id = "entry-1"
    info = vpn_device_info(
        entry, "conn-abc", MOCK_VPN_CONNECTIONS["conn-abc"], "parent-device"
    )
    assert info["via_device"] == (DOMAIN, "entry-1")
    assert "via_device_id" not in info


def test_vpn_device_info_requires_parent_id_for_via_device_id() -> None:
    """via_device_id must not be invented; missing parent is an error."""
    if not device_info_supports_via_device_id():
        pytest.skip("Installed Home Assistant has no DeviceInfo.via_device_id")
    entry = MagicMock()
    entry.entry_id = "entry-1"
    with pytest.raises(HomeAssistantError, match="parent device"):
        vpn_device_info(entry, "conn-abc", MOCK_VPN_CONNECTIONS["conn-abc"], None)


def test_connection_device_name_falls_back_when_name_missing() -> None:
    """Missing/None box names fall back to the unknown placeholder."""
    assert connection_device_name({"access_type": "2"}) == "Unknown (IPSec)"
    assert (
        connection_device_name({"name": None, "access_type": "2"}) == "Unknown (IPSec)"
    )
    assert (
        connection_device_name({"name": "", "access_type": "4"})
        == "Unknown (WireGuard)"
    )
    assert connection_device_name(None) == "Unknown"


def test_vpn_protocol_label_mapping() -> None:
    """access_type maps to a protocol label; unknown types stay unlabeled."""
    assert vpn_protocol_label(None) is None
    assert vpn_protocol_label({}) == "WireGuard"
    assert vpn_protocol_label({"access_type": "4"}) == "WireGuard"
    assert vpn_protocol_label({"access_type": "2"}) == "IPSec"
    assert vpn_protocol_label({"access_type": 2}) == "IPSec"
    assert vpn_protocol_label({"access_type": "1"}) is None
    assert vpn_protocol_label({"access_type": "99"}) is None


def test_vpn_device_info_ipsec_name_and_model() -> None:
    """IPSec connections get a protocol suffix and IPSec model."""
    payload = {
        "uid": "ipsec-1",
        "name": "Remote IPSec",
        "access_type": "2",
        "active": True,
        "connected": False,
    }
    entry = MagicMock()
    entry.entry_id = "entry-1"
    info = vpn_device_info(entry, "conn-ipsec", payload, "parent-device")
    assert info["name"] == "Remote IPSec (IPSec)"
    assert info["model"] == "IPSec VPN"


def test_vpn_switch_attributes_ipsec_protocol() -> None:
    """Switch attributes expose the IPSec protocol label."""
    coordinator = MagicMock()
    coordinator.data = {
        "conn-ipsec": {
            "uid": "ipsec-1",
            "name": "Remote IPSec",
            "access_type": "2",
            "active": True,
            "connected": False,
        }
    }
    coordinator.get_vpn_status = MagicMock(return_value="enabled")
    coordinator.resolve_connection_uid = lambda uid: uid
    attrs = vpn_switch_attributes(coordinator, "conn-ipsec")
    assert attrs["vpn_protocol"] == "IPSec"


@pytest.mark.asyncio
async def test_sync_connection_device_labels_updates_existing_device(
    hass: HomeAssistant, coordinator_with_data, mock_config_entry: MockConfigEntry
) -> None:
    """Existing devices gain the protocol label via coordinator sync.

    HA applies DeviceInfo name/model only as defaults at creation, so a
    pre-existing WireGuard-labeled device must be renamed explicitly.
    """
    device_registry = dr.async_get(hass)
    device = device_registry.async_get_or_create(
        config_entry_id=mock_config_entry.entry_id,
        identifiers={(DOMAIN, "conn-ipsec")},
        name="Remote IPSec",
        model="WireGuard VPN",
    )
    coordinator_with_data._sync_connection_device_labels(
        {
            "conn-ipsec": {
                "uid": "ipsec-1",
                "name": "Remote IPSec",
                "access_type": "2",
                "active": True,
                "connected": False,
            }
        }
    )
    updated = device_registry.async_get(device.id)
    assert updated is not None
    assert updated.name == "Remote IPSec (IPSec)"
    assert updated.model == "IPSec VPN"
