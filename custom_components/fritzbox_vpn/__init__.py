"""The FritzBox VPN integration."""

import logging

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_CONFIG_ENTRY_ID,
    DOMAIN,
    ERROR_INDICATOR_AUTH,
    MANUFACTURER_AVM,
    MODEL_FRITZBOX,
    NAME_FRITZBOX,
    SERVICE_REMOVE_UNAVAILABLE_ENTITIES,
    SERVICE_REPAIR_ENTITY_ID_SUFFIXES,
    host_from_config,
)
from .coordinator import FritzBoxVPNCoordinator
from .entity_registry import (
    get_orphaned_entity_entries,
    is_connection_device,
    remove_orphaned_entities,
    remove_unexpected_entity_entries,
    repair_entity_id_suffixes,
    repair_entity_ids,
    repair_legacy_entity_object_ids,
    repair_orphan_base_suffix_merges,
)
from .models import FritzboxVpnConfigEntry, FritzboxVpnRuntimeData

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.SENSOR,
    Platform.SWITCH,
]
SERVICE_REGISTRATION_FLAG = "_service_remove_unavailable_registered"

SERVICE_SCHEMA_OPTIONAL_ENTRY_ID = vol.Schema({vol.Optional(CONF_CONFIG_ENTRY_ID): str})

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


def _domain_store(hass: HomeAssistant) -> dict:
    """Integration domain store in hass.data (service registration only)."""
    return hass.data.setdefault(DOMAIN, {})


def _drop_confirmed_orphan_entities(
    hass: HomeAssistant, entry_id: str, current_uids: set[str]
) -> None:
    """Remove entities whose connection stayed missing for the confirm window."""
    to_remove, error = get_orphaned_entity_entries(hass, entry_id, current_uids)
    if error or not to_remove:
        return
    remove_orphaned_entities(hass, entry_id, to_remove)


def _entry_host(entry: ConfigEntry) -> str:
    """Host from config entry."""
    return host_from_config(entry.data)


def _entry_ids_for_cleanup_service(hass: HomeAssistant, call: ServiceCall) -> list[str]:
    """Entry IDs to process: one from call data or all loaded config entries for this domain."""
    if call.data.get(CONF_CONFIG_ENTRY_ID):
        return [call.data[CONF_CONFIG_ENTRY_ID]]
    return [e.entry_id for e in hass.config_entries.async_loaded_entries(DOMAIN)]


async def _async_remove_unavailable_entities(
    hass: HomeAssistant, call: ServiceCall
) -> None:
    """Remove entity and device registry entries for VPN connections no longer on the Fritz!Box."""
    for entry_id in _entry_ids_for_cleanup_service(hass, call):
        to_remove, err = get_orphaned_entity_entries(hass, entry_id)
        if err:
            _LOGGER.warning(
                "Remove unavailable entities: skip entry %s (%s)", entry_id, err
            )
            continue
        if not to_remove:
            continue
        remove_orphaned_entities(hass, entry_id, to_remove)
        await hass.config_entries.async_reload(entry_id)
        _LOGGER.info(
            "Remove unavailable entities: removed %d entities and reloaded entry %s",
            len(to_remove),
            entry_id,
        )


async def _async_repair_entity_id_suffixes(
    hass: HomeAssistant, call: ServiceCall
) -> None:
    """Repair legacy and suffixed entity IDs, then reload when anything changed."""
    for entry_id in _entry_ids_for_cleanup_service(hass, call):
        count, _ = repair_entity_ids(hass, entry_id)
        if count:
            await hass.config_entries.async_reload(entry_id)
            _LOGGER.info(
                "Repair entity IDs: repaired %d entities for entry %s",
                count,
                entry_id,
            )


def _register_services_if_needed(hass: HomeAssistant) -> None:
    """Register integration services once per HA instance."""
    store = _domain_store(hass)
    if SERVICE_REGISTRATION_FLAG in store:
        return
    store[SERVICE_REGISTRATION_FLAG] = True

    async def _handle_remove_unavailable(call: ServiceCall) -> None:
        await _async_remove_unavailable_entities(hass, call)

    async def _handle_repair_suffixes(call: ServiceCall) -> None:
        await _async_repair_entity_id_suffixes(hass, call)

    hass.services.async_register(
        DOMAIN,
        SERVICE_REMOVE_UNAVAILABLE_ENTITIES,
        _handle_remove_unavailable,
        schema=SERVICE_SCHEMA_OPTIONAL_ENTRY_ID,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REPAIR_ENTITY_ID_SUFFIXES,
        _handle_repair_suffixes,
        schema=SERVICE_SCHEMA_OPTIONAL_ENTRY_ID,
    )


def _cleanup_empty_connection_devices(hass: HomeAssistant, entry_id: str) -> int:
    """Remove empty child devices of this config entry (parent device is kept)."""
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    removed = 0

    for device in dr.async_entries_for_config_entry(device_registry, entry_id):
        if not is_connection_device(device, entry_id):
            continue
        if er.async_entries_for_device(entity_registry, device.id):
            continue
        device_registry.async_remove_device(device.id)
        removed += 1
        _LOGGER.info(
            "Removed empty connection device at startup: %s (device_id: %s)",
            device.name_by_user or device.name,
            device.id,
        )
    return removed


def _repair_entity_ids_before_platform_setup(hass: HomeAssistant, entry_id: str) -> int:
    """Heal orphan-base+_2 pairs, then non-destructive numeric suffix repairs."""
    merge_count, _ = repair_orphan_base_suffix_merges(hass, entry_id)
    if merge_count:
        _LOGGER.warning(
            "Merged %d orphan base/_2 entity pair(s) before platform setup",
            merge_count,
        )
    repaired_count, _ = repair_entity_id_suffixes(hass, entry_id)
    if repaired_count:
        _LOGGER.info(
            "Repaired %d numeric entity ID suffix(es) before platform setup",
            repaired_count,
        )
    return merge_count + repaired_count


async def async_migrate_entry(
    hass: HomeAssistant, entry: FritzboxVpnConfigEntry
) -> bool:
    """Run one-time migrations for config entries."""
    if entry.version < 2:
        count, _ = repair_legacy_entity_object_ids(hass, entry.entry_id)
        if count:
            _LOGGER.info(
                "Migrated %d legacy entity ID(s) for config entry %s",
                count,
                entry.entry_id,
            )
        hass.config_entries.async_update_entry(entry, version=2)
    return True


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up Fritz!Box VPN integration."""
    _register_services_if_needed(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: FritzboxVpnConfigEntry) -> bool:
    """Set up FritzBox VPN from a config entry."""
    host = _entry_host(entry)
    _LOGGER.info("Setting up FritzBox VPN integration for host: %s", host)

    def _on_orphaned_removed(entry_id: str, current_uids: set[str]) -> None:
        _drop_confirmed_orphan_entities(hass, entry_id, current_uids)

    coordinator = FritzBoxVPNCoordinator(
        hass,
        entry.data,
        entry.options,
        entry.entry_id,
        on_orphaned_removed=_on_orphaned_removed,
        config_entry=entry,
    )

    try:
        await coordinator.async_config_entry_first_refresh()
        _LOGGER.info(
            "Initial data refresh successful. Found %d VPN connections",
            len(coordinator.data) if coordinator.data else 0,
        )
    except ConfigEntryAuthFailed:
        # Canonical reauth path: the coordinator already raised this.
        raise
    except Exception as err:
        err_lower = str(err).lower()
        if any(ind in err_lower for ind in ERROR_INDICATOR_AUTH):
            _LOGGER.error(
                "Failed to fetch initial VPN data due to authentication error: %s", err
            )
            raise ConfigEntryAuthFailed(
                f"Authentication failed for {NAME_FRITZBOX}: {err}"
            ) from err

        _LOGGER.warning("Failed to fetch initial VPN data, retrying later: %s", err)
        raise ConfigEntryNotReady(
            f"Timeout/Error connecting to {NAME_FRITZBOX}: {err}"
        ) from err

    runtime = FritzboxVpnRuntimeData(coordinator=coordinator)
    entry.runtime_data = runtime

    if coordinator.data:
        try:
            removed_shadow_entities = remove_unexpected_entity_entries(
                hass,
                entry.entry_id,
            )
            if removed_shadow_entities:
                _LOGGER.info(
                    "Removed %d shadow entity registry entries during setup",
                    removed_shadow_entities,
                )
        except Exception as err:
            # Best-effort cleanup: do not let registry cleanup bugs fail setup.
            _LOGGER.warning(
                "Shadow entity cleanup failed during setup for entry %s: %s",
                entry.entry_id,
                err,
            )

    device_registry = dr.async_get(hass)
    box_info = coordinator.box_info
    parent_extra: dict[str, str] = {}
    if box_info.get("os_version"):
        parent_extra["sw_version"] = box_info["os_version"]
    parent_device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=NAME_FRITZBOX,
        manufacturer=MANUFACTURER_AVM,
        model=box_info.get("model") or MODEL_FRITZBOX,
        configuration_url=f"https://{host}",
        **parent_extra,
    )
    runtime.parent_device_id = parent_device.id
    _LOGGER.info(
        "Created parent device: %s (ID: %s)", parent_device.name, parent_device.id
    )

    _repair_entity_ids_before_platform_setup(hass, entry.entry_id)

    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        _LOGGER.info("Successfully set up all platforms")
    except Exception as err:
        _LOGGER.error("Failed to set up platforms: %s", err, exc_info=True)
        return False

    removed_empty_devices = _cleanup_empty_connection_devices(hass, entry.entry_id)
    if removed_empty_devices:
        _LOGGER.info(
            "Cleaned up %d empty connection device(s) after setup",
            removed_empty_devices,
        )

    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: FritzboxVpnConfigEntry
) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok:
        if entry.runtime_data is not None:
            await entry.runtime_data.coordinator.fritz_session.async_close()
        entry.runtime_data = None

        other_loaded = [
            e
            for e in hass.config_entries.async_loaded_entries(DOMAIN)
            if e.entry_id != entry.entry_id
        ]
        if not other_loaded and _domain_store(hass).pop(
            SERVICE_REGISTRATION_FLAG, None
        ):
            hass.services.async_remove(DOMAIN, SERVICE_REMOVE_UNAVAILABLE_ENTITIES)
            hass.services.async_remove(DOMAIN, SERVICE_REPAIR_ENTITY_ID_SUFFIXES)

    return unload_ok


async def async_reload_entry(
    hass: HomeAssistant, entry: FritzboxVpnConfigEntry
) -> None:
    """Reload config entry."""
    _LOGGER.info("Reloading FritzBox VPN integration for host: %s", _entry_host(entry))
    unload_ok = await async_unload_entry(hass, entry)
    if unload_ok:
        await async_setup_entry(hass, entry)
    else:
        _LOGGER.error("Failed to unload FritzBox VPN integration, cannot reload")
