"""UID renumber without a transport outage must not create another entity set."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from custom_components.fritzbox_vpn.const import (
    DOMAIN,
    MODEL_IPSEC_VPN,
    MODEL_WIREGUARD_VPN,
    UNIQUE_ID_SUFFIX_SWITCH,
    protocol_for_device_model,
    undecorated_device_name,
)
from custom_components.fritzbox_vpn.coordinator import FritzBoxVPNCoordinator
from custom_components.fritzbox_vpn.entity import (
    setup_vpn_platform,
    vpn_device_info,
    vpn_unique_id,
)
from custom_components.fritzbox_vpn.entity_registry import (
    connection_keys_from_devices,
    get_connection_device,
    superseded_connection_uids,
)
from custom_components.fritzbox_vpn.models import FritzboxVpnRuntimeData
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry


def _payload(uid: str, name: str) -> dict:
    return {"uid": uid, "name": name, "active": True, "connected": False}


def _register_connection(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    uid: str,
    name: str,
) -> None:
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "switch",
        DOMAIN,
        vpn_unique_id(uid, UNIQUE_ID_SUFFIX_SWITCH),
        config_entry=entry,
    )
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id, uid)},
        name=name,
    )


@pytest.mark.asyncio
async def test_same_name_uid_change_without_outage_keeps_one_entity(
    hass: HomeAssistant,
) -> None:
    """A new box UID with the same name remaps the existing entity."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "192.168.178.1", "username": "u", "password": "p"},
    )
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    coordinator = FritzBoxVPNCoordinator(hass, entry.data, None, entry.entry_id)
    entry.runtime_data = FritzboxVpnRuntimeData(coordinator=coordinator)

    old_uid = "vpnconnection7117"
    new_uid = "vpnconnection7200"
    name = "Galaxy"
    coordinator.fritz_session.async_get_vpn_connections = AsyncMock(
        return_value={old_uid: _payload(old_uid, name)}
    )
    coordinator.async_set_updated_data(await coordinator._async_update_data())
    _register_connection(hass, entry, old_uid, name)

    add_calls: list[list] = []

    def _async_add_entities(entities, **kwargs):
        add_calls.append(list(entities))

    def _create_entities(coord, uids):
        entities = []
        for uid in uids:
            entity = MagicMock()
            entity.unique_id = vpn_unique_id(uid, UNIQUE_ID_SUFFIX_SWITCH)
            entity._connection_uid = uid
            entities.append(entity)
        return entities

    await setup_vpn_platform(
        entry,
        _async_add_entities,
        platform="switch",
        create_entities=_create_entities,
    )

    coordinator.fritz_session.async_get_vpn_connections = AsyncMock(
        return_value={new_uid: _payload(new_uid, name)}
    )
    coordinator.async_set_updated_data(await coordinator._async_update_data())
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    unique_ids = {
        item.unique_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert unique_ids == {vpn_unique_id(new_uid, UNIQUE_ID_SUFFIX_SWITCH)}
    assert len(add_calls) == 1
    assert coordinator.resolve_connection_uid(old_uid) == new_uid


@pytest.mark.asyncio
async def test_existing_same_name_generations_collapse_on_poll(
    hass: HomeAssistant,
) -> None:
    """Registry generations of one name collapse to the UID in the current poll."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "192.168.178.1", "username": "u", "password": "p"},
    )
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    coordinator = FritzBoxVPNCoordinator(hass, entry.data, None, entry.entry_id)
    entry.runtime_data = FritzboxVpnRuntimeData(coordinator=coordinator)

    name = "Galaxy"
    live_uid = "vpnconnection7300"
    for uid in ("vpnconnection7117", "vpnconnection7200", live_uid):
        _register_connection(hass, entry, uid, name)

    coordinator.fritz_session.async_get_vpn_connections = AsyncMock(
        return_value={live_uid: _payload(live_uid, name)}
    )
    await coordinator._async_update_data()

    registry = er.async_get(hass)
    unique_ids = {
        item.unique_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert unique_ids == {vpn_unique_id(live_uid, UNIQUE_ID_SUFFIX_SWITCH)}


@pytest.mark.asyncio
async def test_first_poll_remaps_one_uid_when_another_connection_stays(
    hass: HomeAssistant,
) -> None:
    """One renumbered UID remaps while an unchanged connection stays put."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "192.168.178.1", "username": "u", "password": "p"},
    )
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    coordinator = FritzBoxVPNCoordinator(hass, entry.data, None, entry.entry_id)
    entry.runtime_data = FritzboxVpnRuntimeData(coordinator=coordinator)

    _register_connection(hass, entry, "vpnconnection7117", "Galaxy")
    _register_connection(hass, entry, "vpnconnection7118", "Tablet")

    coordinator.fritz_session.async_get_vpn_connections = AsyncMock(
        return_value={
            "vpnconnection7200": _payload("vpnconnection7200", "Galaxy"),
            "vpnconnection7118": _payload("vpnconnection7118", "Tablet"),
        }
    )
    await coordinator._async_update_data()

    registry = er.async_get(hass)
    unique_ids = {
        item.unique_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert unique_ids == {
        vpn_unique_id("vpnconnection7200", UNIQUE_ID_SUFFIX_SWITCH),
        vpn_unique_id("vpnconnection7118", UNIQUE_ID_SUFFIX_SWITCH),
    }
    assert (
        coordinator.resolve_connection_uid("vpnconnection7117") == "vpnconnection7200"
    )


@pytest.mark.asyncio
async def test_second_uid_change_still_keeps_one_entity(
    hass: HomeAssistant,
) -> None:
    """A later renumber must not treat the previous UID as a second old name."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "192.168.178.1", "username": "u", "password": "p"},
    )
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    coordinator = FritzBoxVPNCoordinator(hass, entry.data, None, entry.entry_id)
    entry.runtime_data = FritzboxVpnRuntimeData(coordinator=coordinator)

    async def _poll(uid: str) -> None:
        coordinator.fritz_session.async_get_vpn_connections = AsyncMock(
            return_value={uid: _payload(uid, "Galaxy")}
        )
        coordinator.async_set_updated_data(await coordinator._async_update_data())

    await _poll("vpnconnection7117")
    _register_connection(hass, entry, "vpnconnection7117", "Galaxy")
    await _poll("vpnconnection7200")
    await _poll("vpnconnection7300")

    registry = er.async_get(hass)
    unique_ids = {
        item.unique_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert unique_ids == {vpn_unique_id("vpnconnection7300", UNIQUE_ID_SUFFIX_SWITCH)}
    assert (
        coordinator.resolve_connection_uid("vpnconnection7117") == "vpnconnection7300"
    )


@pytest.mark.asyncio
async def test_same_name_on_two_live_uids_is_not_collapsed(
    hass: HomeAssistant,
) -> None:
    """Two live UIDs that share a device name stay; the match is ambiguous."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "192.168.178.1", "username": "u", "password": "p"},
    )
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    coordinator = FritzBoxVPNCoordinator(hass, entry.data, None, entry.entry_id)
    entry.runtime_data = FritzboxVpnRuntimeData(coordinator=coordinator)
    _register_connection(hass, entry, "vpnconnection7117", "Galaxy")
    _register_connection(hass, entry, "vpnconnection7118", "Galaxy")

    coordinator.fritz_session.async_get_vpn_connections = AsyncMock(
        return_value={
            "vpnconnection7117": _payload("vpnconnection7117", "Galaxy"),
            "vpnconnection7118": _payload("vpnconnection7118", "Galaxy"),
        }
    )
    await coordinator._async_update_data()

    registry = er.async_get(hass)
    unique_ids = {
        item.unique_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert unique_ids == {
        vpn_unique_id("vpnconnection7117", UNIQUE_ID_SUFFIX_SWITCH),
        vpn_unique_id("vpnconnection7118", UNIQUE_ID_SUFFIX_SWITCH),
    }


@pytest.mark.asyncio
async def test_uid_remap_refuses_cross_protocol_same_name(
    hass: HomeAssistant,
) -> None:
    """An IPSec device must not remap onto a same-name WireGuard connection."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "192.168.178.1", "username": "u", "password": "p"},
    )
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    coordinator = FritzBoxVPNCoordinator(hass, entry.data, None, entry.entry_id)
    entry.runtime_data = FritzboxVpnRuntimeData(coordinator=coordinator)

    old_uid = "ipsec-old"
    new_uid = "wg-new"
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "switch",
        DOMAIN,
        vpn_unique_id(old_uid, UNIQUE_ID_SUFFIX_SWITCH),
        config_entry=entry,
    )
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id, old_uid)},
        name="Office (IPSec)",
        model=MODEL_IPSEC_VPN,
    )

    def _ipsec_payload(uid: str) -> dict:
        return {
            "uid": uid,
            "name": "Office",
            "access_type": "2",
            "active": True,
            "connected": False,
        }

    def _wg_payload(uid: str) -> dict:
        return {
            "uid": uid,
            "name": "Office",
            "access_type": "4",
            "active": True,
            "connected": False,
        }

    coordinator.fritz_session.async_get_vpn_connections = AsyncMock(
        return_value={old_uid: _ipsec_payload(old_uid)}
    )
    coordinator.async_set_updated_data(await coordinator._async_update_data())

    add_calls: list[list] = []

    def _async_add_entities(entities, **kwargs):
        add_calls.append(list(entities))

    def _create_entities(coord, uids):
        entities = []
        for uid in uids:
            entity = MagicMock()
            entity.unique_id = vpn_unique_id(uid, UNIQUE_ID_SUFFIX_SWITCH)
            entity._connection_uid = uid
            entities.append(entity)
        return entities

    await setup_vpn_platform(
        entry,
        _async_add_entities,
        platform="switch",
        create_entities=_create_entities,
    )

    coordinator.fritz_session.async_get_vpn_connections = AsyncMock(
        return_value={new_uid: _wg_payload(new_uid)}
    )
    coordinator.async_set_updated_data(await coordinator._async_update_data())
    await hass.async_block_till_done()

    unique_ids = {
        item.unique_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    # No silent merge: the IPSec entity set stays on the old UID and no
    # remap alias is created; the WireGuard connection stands alone.
    assert vpn_unique_id(old_uid, UNIQUE_ID_SUFFIX_SWITCH) in unique_ids
    assert coordinator.resolve_connection_uid(old_uid) == old_uid


@pytest.mark.asyncio
async def test_empty_first_poll_does_not_poison_uid_remap(
    hass: HomeAssistant,
) -> None:
    """Seeding waits for a non-empty poll; a later UID change still remaps."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "192.168.178.1", "username": "u", "password": "p"},
    )
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    coordinator = FritzBoxVPNCoordinator(hass, entry.data, None, entry.entry_id)
    entry.runtime_data = FritzboxVpnRuntimeData(coordinator=coordinator)

    old_uid = "vpnconnection7117"
    new_uid = "vpnconnection7200"
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "switch",
        DOMAIN,
        vpn_unique_id(old_uid, UNIQUE_ID_SUFFIX_SWITCH),
        config_entry=entry,
    )
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id, old_uid)},
        name="Office (WireGuard)",
        model=MODEL_WIREGUARD_VPN,
    )

    # First poll after startup answers empty (e.g. box still booting).
    coordinator.fritz_session.async_get_vpn_connections = AsyncMock(return_value={})
    coordinator.async_set_updated_data(await coordinator._async_update_data())

    add_calls: list[list] = []

    def _async_add_entities(entities, **kwargs):
        add_calls.append(list(entities))

    def _create_entities(coord, uids):
        entities = []
        for uid in uids:
            entity = MagicMock()
            entity.unique_id = vpn_unique_id(uid, UNIQUE_ID_SUFFIX_SWITCH)
            entity._connection_uid = uid
            entities.append(entity)
        return entities

    await setup_vpn_platform(
        entry,
        _async_add_entities,
        platform="switch",
        create_entities=_create_entities,
    )

    coordinator.fritz_session.async_get_vpn_connections = AsyncMock(
        return_value={new_uid: _payload(new_uid, "Office")}
    )
    coordinator.async_set_updated_data(await coordinator._async_update_data())
    await hass.async_block_till_done()

    unique_ids = {
        item.unique_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert unique_ids == {vpn_unique_id(new_uid, UNIQUE_ID_SUFFIX_SWITCH)}
    assert coordinator.resolve_connection_uid(old_uid) == new_uid


@pytest.mark.asyncio
async def test_legacy_only_device_merges_on_platform_setup(
    hass: HomeAssistant,
) -> None:
    """Pre-migration 3-tuple device merges with new DeviceInfo identifiers.

    Regression: registering the device from DeviceInfo (which now carries
    both identifier shapes) must reuse the legacy device instead of
    creating a duplicate, and existing entities keep their device link.
    """
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "192.168.178.1", "username": "u", "password": "p"},
    )
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    coordinator = FritzBoxVPNCoordinator(hass, entry.data, None, entry.entry_id)
    entry.runtime_data = FritzboxVpnRuntimeData(coordinator=coordinator)

    uid = "vpnconnection7117"
    name = "Galaxy"
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    parent = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name="Fritz!Box",
    )
    legacy_device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id, uid)},
        name=name,
    )
    entity = entity_registry.async_get_or_create(
        "switch",
        DOMAIN,
        vpn_unique_id(uid, UNIQUE_ID_SUFFIX_SWITCH),
        config_entry=entry,
        device_id=legacy_device.id,
    )

    info = vpn_device_info(entry, uid, _payload(uid, name), parent.id)
    merged = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers=info["identifiers"],
        name=info.get("name"),
        manufacturer=info.get("manufacturer"),
        model=info.get("model"),
        via_device_id=info.get("via_device_id"),
    )

    assert merged.id == legacy_device.id
    assert merged.identifiers == {(DOMAIN, uid), (DOMAIN, entry.entry_id, uid)}
    assert entity_registry.async_get(entity.entity_id).device_id == legacy_device.id
    found = get_connection_device(device_registry, entry.entry_id, uid)
    assert found is not None and found.id == legacy_device.id
    connection_devices = [
        device
        for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id)
        if device.id != parent.id
    ]
    assert len(connection_devices) == 1


def test_get_connection_device_plural_miss_skips_legacy_lookup() -> None:
    """A plural miss returns None without touching the deprecated lookup."""

    class PluralRegistry:
        def async_get_device_by_identifier(self, identifier, config_entry_id):
            return None

        def async_get_devices(self, *, identifiers, config_entry_id):
            return []

        def async_get_device(self, *, identifiers):
            raise AssertionError("deprecated lookup must not be called")

    registry = PluralRegistry()
    assert get_connection_device(registry, "entry-1", "uid-1") is None


def test_undecorated_device_name_requires_our_model() -> None:
    """Genuine suffix names survive; our decorated names strip only by model."""
    assert undecorated_device_name("Office (IPSec)", MODEL_IPSEC_VPN) == (
        "Office",
        True,
    )
    assert undecorated_device_name("Office (WireGuard)", MODEL_WIREGUARD_VPN) == (
        "Office",
        True,
    )
    assert undecorated_device_name("Office (IPSec)", "FRITZ!Box 7590") == (
        "Office (IPSec)",
        True,
    )
    assert undecorated_device_name("Office (IPSec)", None) == ("Office (IPSec)", True)
    assert protocol_for_device_model(MODEL_IPSEC_VPN) == "IPSec"
    assert protocol_for_device_model("FRITZ!Box 7590") is None


def test_undecorated_device_name_uses_live_names() -> None:
    """Live poll names decide resolution; ambiguity stays unresolved."""
    wg = MODEL_WIREGUARD_VPN
    # Full name live, stripped not: could be our decoration of a sibling
    # connection or a genuine name → unresolved, never a proven identity.
    assert undecorated_device_name(
        "Office (WireGuard)", wg, {"Office (WireGuard)"}
    ) == ("Office (WireGuard)", False)
    # Only the stripped name is live → the suffix was our decoration.
    assert undecorated_device_name("Office (WireGuard)", wg, {"Office"}) == (
        "Office",
        True,
    )
    # Ambiguous (both live) → unresolved full name.
    assert undecorated_device_name(
        "Office (WireGuard)", wg, {"Office", "Office (WireGuard)"}
    ) == ("Office (WireGuard)", False)
    # Neither live (incl. empty poll) → unresolved; callers must defer.
    assert undecorated_device_name("Office (WireGuard)", wg, {"Other"}) == (
        "Office (WireGuard)",
        False,
    )
    assert undecorated_device_name("Office (WireGuard)", wg, set()) == (
        "Office (WireGuard)",
        False,
    )
    # No suffix → resolved as-is.
    assert undecorated_device_name("Office", wg, {"Office"}) == ("Office", True)


def test_superseded_uids_keep_other_protocol_same_name() -> None:
    """A poll with both protocols live only retires the older WireGuard UID."""
    keys = {
        "wg-live": ("Office", "WireGuard", True),
        "wg-old": ("Office", "WireGuard", True),
        "ipsec-live": ("Office", "IPSec", True),
    }
    connections = {
        "wg-live": _payload("wg-live", "Office"),
        "ipsec-live": _payload("ipsec-live", "Office"),
    }
    assert superseded_connection_uids(keys, connections) == {"wg-old"}

    # WireGuard-only poll (legacy fallback): the IPSec device must survive.
    wg_only = {"wg-live": _payload("wg-live", "Office")}
    assert superseded_connection_uids(keys, wg_only) == {"wg-old"}


def test_superseded_uids_require_unique_live_candidate() -> None:
    """Two compatible live UIDs make the match ambiguous: retire nothing."""
    keys = {
        "a": ("Office", "WireGuard", True),
        "b": ("Office", "WireGuard", True),
        "c": ("Office", "WireGuard", True),
    }
    # Partial poll with a and b live: c must survive (no unique successor).
    partial = {"a": _payload("a", "Office"), "b": _payload("b", "Office")}
    assert superseded_connection_uids(keys, partial) == set()
    # Single live successor: the other generations collapse onto it.
    single = {"a": _payload("a", "Office")}
    assert superseded_connection_uids(keys, single) == {"b", "c"}


def test_superseded_uids_skip_unresolved_identity() -> None:
    """An unresolved display name must never be retired as a generation."""
    keys = {
        "wg-decorated": ("Office (WireGuard)", "WireGuard", False),
        "wg-live": ("Office (WireGuard)", "WireGuard", True),
    }
    connections = {"wg-live": _payload("wg-live", "Office (WireGuard)")}
    assert superseded_connection_uids(keys, connections) == set()


@pytest.mark.asyncio
async def test_connection_keys_from_devices_decoration_proof(
    hass: HomeAssistant,
) -> None:
    """Our suffix strips only for devices carrying our protocol model."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"host": "192.168.178.1", "username": "u", "password": "p"},
    )
    entry.add_to_hass(hass)
    device_registry = dr.async_get(hass)
    device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id, "uid-decorated")},
        name="Office (IPSec)",
        model=MODEL_IPSEC_VPN,
    )
    device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id, "uid-genuine")},
        name="Office (IPSec)",
        model="FRITZ!Box 7590",
    )
    device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id, "uid-historical")},
        name="Office (WireGuard)",
        model=MODEL_WIREGUARD_VPN,
    )

    assert connection_keys_from_devices(hass, entry.entry_id) == {
        "uid-decorated": ("Office", "IPSec", True),
        "uid-genuine": ("Office (IPSec)", None, True),
        "uid-historical": ("Office", "WireGuard", True),
    }
    # With live poll names, a suffixed display name whose stripped form
    # is not live cannot be proven ours or genuine → unresolved; such
    # keys are excluded from cleanup and remapping by the consumers.
    live_keys = connection_keys_from_devices(
        hass, entry.entry_id, live_names={"Office (WireGuard)"}
    )
    assert live_keys["uid-historical"] == ("Office (WireGuard)", "WireGuard", False)
    assert live_keys["uid-decorated"] == ("Office (IPSec)", "IPSec", False)
