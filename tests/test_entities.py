"""Tests for entity platforms (switch, sensor, binary_sensor)."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from custom_components.fritzbox_vpn.binary_sensor import (
    FritzBoxVPNConnectedBinarySensor,
)
from custom_components.fritzbox_vpn.const import STATUS_ENABLED
from custom_components.fritzbox_vpn.models import FritzboxVpnRuntimeData
from custom_components.fritzbox_vpn.sensor import (
    FritzBoxVPNEndpointSensor,
    FritzBoxVPNProviderSensor,
    FritzBoxVPNStatusSensor,
    FritzBoxVPNUIDSensor,
    FritzBoxVPNVPNUIDSensor,
)
from custom_components.fritzbox_vpn.switch import FritzBoxVPNSwitch
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.fixtures import MOCK_VPN_CONNECTIONS


def _mock_coordinator(entry: MockConfigEntry) -> MagicMock:
    coordinator = MagicMock()
    coordinator.data = MOCK_VPN_CONNECTIONS
    coordinator.last_update_success = True
    coordinator.get_vpn_status = MagicMock(return_value=STATUS_ENABLED)
    coordinator.toggle_vpn = AsyncMock(return_value=True)
    coordinator.async_request_refresh = AsyncMock()
    coordinator.resolve_connection_uid = lambda uid: uid
    coordinator.entities_trusted = MagicMock(return_value=True)
    entry.runtime_data = FritzboxVpnRuntimeData(
        coordinator=coordinator, parent_device_id="parent-device"
    )
    return coordinator


@pytest.mark.asyncio
async def test_switch_turn_on(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Switch turn_on calls coordinator toggle."""
    coordinator = _mock_coordinator(mock_config_entry)
    conn = MOCK_VPN_CONNECTIONS["conn-abc"]
    entity = FritzBoxVPNSwitch(coordinator, mock_config_entry, "conn-abc", conn)
    await entity.async_turn_on()
    coordinator.toggle_vpn.assert_awaited_once_with("conn-abc", True)


@pytest.mark.asyncio
async def test_switch_turn_on_failure(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Switch turn_on raises HomeAssistantError when toggle fails."""
    coordinator = _mock_coordinator(mock_config_entry)
    coordinator.toggle_vpn = AsyncMock(return_value=False)
    entity = FritzBoxVPNSwitch(
        coordinator, mock_config_entry, "conn-abc", MOCK_VPN_CONNECTIONS["conn-abc"]
    )
    with pytest.raises(HomeAssistantError):
        await entity.async_turn_on()


def test_switch_available_and_state(mock_config_entry: MockConfigEntry) -> None:
    """Switch reflects coordinator VPN active state."""
    coordinator = _mock_coordinator(mock_config_entry)
    entity = FritzBoxVPNSwitch(
        coordinator, mock_config_entry, "conn-abc", MOCK_VPN_CONNECTIONS["conn-abc"]
    )
    assert entity.available
    assert entity.is_on
    assert entity.name is None
    assert entity.translation_key is None


def test_binary_sensor_connected(mock_config_entry: MockConfigEntry) -> None:
    """Binary sensor is off when VPN is not connected."""
    coordinator = _mock_coordinator(mock_config_entry)
    entity = FritzBoxVPNConnectedBinarySensor(
        coordinator, mock_config_entry, "conn-abc", MOCK_VPN_CONNECTIONS["conn-abc"]
    )
    assert entity.available
    assert entity.is_on is False
    assert entity.translation_key == "connected"


def test_status_sensor_enum(mock_config_entry: MockConfigEntry) -> None:
    """Status sensor exposes enum options and value."""
    coordinator = _mock_coordinator(mock_config_entry)
    entity = FritzBoxVPNStatusSensor(
        coordinator, mock_config_entry, "conn-abc", MOCK_VPN_CONNECTIONS["conn-abc"]
    )
    assert entity.native_value == STATUS_ENABLED
    assert entity.options is not None
    assert entity.translation_key == "status"


def test_endpoint_sensor_value_priority(
    mock_config_entry: MockConfigEntry,
) -> None:
    """Endpoint sensor: wgEndpoint beats remoteIp; fresh coordinator data wins."""
    coordinator = _mock_coordinator(mock_config_entry)
    stale_conn = {
        "uid": "wg-1",
        "name": "Office VPN",
        "active": True,
        "connected": False,
        "wgEndpoint": "stale.example.com",
    }
    entity = FritzBoxVPNEndpointSensor(
        coordinator, mock_config_entry, "conn-abc", stale_conn
    )
    assert entity.translation_key == "endpoint"
    assert entity.unique_id is not None
    assert entity.unique_id.endswith("_endpoint")
    assert getattr(entity, "_attr_entity_registry_enabled_default", True) is True

    coordinator.data = {
        "conn-abc": {
            **stale_conn,
            "wgEndpoint": "vpn.example.com:51820",
            "remoteIp": "1.2.3.4",
        }
    }
    assert entity.native_value == "vpn.example.com:51820"

    coordinator.data = {
        "conn-abc": {**stale_conn, "wgEndpoint": "", "remoteIp": "1.2.3.4"}
    }
    assert entity.native_value == "1.2.3.4"

    coordinator.data = {"conn-abc": {**stale_conn, "wgEndpoint": "  "}}
    assert entity.native_value is None


def test_provider_sensor_value(mock_config_entry: MockConfigEntry) -> None:
    """Provider sensor shows the coordinator's looked-up provider name."""
    coordinator = _mock_coordinator(mock_config_entry)
    coordinator.get_vpn_provider = MagicMock(return_value="Mullvad VPN AB")
    conn = MOCK_VPN_CONNECTIONS["conn-abc"]
    entity = FritzBoxVPNProviderSensor(coordinator, mock_config_entry, "conn-abc", conn)
    assert entity.translation_key == "provider"
    assert entity.unique_id is not None
    assert entity.unique_id.endswith("_provider")
    assert entity.native_value == "Mullvad VPN AB"
    coordinator.get_vpn_provider.assert_called_once_with("conn-abc")

    coordinator.get_vpn_provider = MagicMock(return_value=None)
    assert entity.native_value is None


def test_endpoint_sensor_truncates_long_value_with_attribute(
    mock_config_entry: MockConfigEntry,
) -> None:
    """Overlong endpoints truncate to the HA limit; full value stays in attrs."""
    coordinator = _mock_coordinator(mock_config_entry)
    long_endpoint = "a" * 253 + ":51820"  # 259 chars > HA state limit 255
    conn = {
        **MOCK_VPN_CONNECTIONS["conn-abc"],
        "wgEndpoint": long_endpoint,
        "remoteIp": "",
    }
    coordinator.data = {"conn-abc": conn}
    entity = FritzBoxVPNEndpointSensor(
        coordinator, mock_config_entry, "conn-abc", conn
    )

    assert entity.native_value == long_endpoint[:255]
    assert entity.native_value is not None
    assert len(entity.native_value) == 255
    assert entity.extra_state_attributes["endpoint"] == long_endpoint


def test_provider_sensor_truncates_long_value_with_attribute(
    mock_config_entry: MockConfigEntry,
) -> None:
    """Overlong provider names truncate to the HA limit; full value in attrs."""
    coordinator = _mock_coordinator(mock_config_entry)
    long_provider = "P" * 300
    coordinator.get_vpn_provider = MagicMock(return_value=long_provider)
    conn = MOCK_VPN_CONNECTIONS["conn-abc"]
    entity = FritzBoxVPNProviderSensor(
        coordinator, mock_config_entry, "conn-abc", conn
    )

    assert entity.native_value == long_provider[:255]
    assert entity.extra_state_attributes["provider"] == long_provider


def test_uid_sensors(mock_config_entry: MockConfigEntry) -> None:
    """UID sensors expose connection identifiers."""
    coordinator = _mock_coordinator(mock_config_entry)
    uid_sensor = FritzBoxVPNUIDSensor(
        coordinator, mock_config_entry, "conn-abc", MOCK_VPN_CONNECTIONS["conn-abc"]
    )
    vpn_uid_sensor = FritzBoxVPNVPNUIDSensor(
        coordinator, mock_config_entry, "conn-abc", MOCK_VPN_CONNECTIONS["conn-abc"]
    )
    assert uid_sensor.native_value == "conn-abc"
    assert vpn_uid_sensor.native_value == "wg-1"
