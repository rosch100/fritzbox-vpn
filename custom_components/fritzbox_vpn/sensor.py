"""Sensor platform for FritzBox VPN integration."""

from typing import Any

from fritzboxvpn import API_KEY_UID, connection_endpoint
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import MAX_LENGTH_STATE_STATE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    ATTR_ENDPOINT,
    ATTR_PROVIDER,
    UNIQUE_ID_SUFFIX_ENDPOINT,
    UNIQUE_ID_SUFFIX_PROVIDER,
    UNIQUE_ID_SUFFIX_STATUS,
    UNIQUE_ID_SUFFIX_UID,
    UNIQUE_ID_SUFFIX_VPN_UID,
    VPN_STATUS_OPTIONS,
)
from .coordinator import FritzBoxVPNCoordinator
from .entity import FritzBoxVPNEntity, setup_vpn_platform, vpn_entities_for_connections
from .models import FritzboxVpnConfigEntry

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FritzboxVpnConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up FritzBox VPN sensor entities."""

    def _sensors_for_connection(
        coordinator: FritzBoxVPNCoordinator,
        entry: FritzboxVpnConfigEntry,
        uid: str,
        conn: dict[str, Any],
    ) -> list[SensorEntity]:
        sensors: list[SensorEntity] = [
            FritzBoxVPNStatusSensor(coordinator, entry, uid, conn),
            FritzBoxVPNEndpointSensor(coordinator, entry, uid, conn),
            FritzBoxVPNUIDSensor(coordinator, entry, uid, conn),
            FritzBoxVPNVPNUIDSensor(coordinator, entry, uid, conn),
        ]
        # Opt-in only: the endpoint provider sensor exists only when the
        # user explicitly enabled whois_lookup (strict bool, see coordinator).
        if coordinator.whois_lookup_enabled is True:
            sensors.append(FritzBoxVPNProviderSensor(coordinator, entry, uid, conn))
        return sensors

    def _create_entities(
        coordinator: FritzBoxVPNCoordinator, uids: set[str]
    ) -> list[SensorEntity]:
        return vpn_entities_for_connections(
            coordinator, entry, uids, _sensors_for_connection
        )

    await setup_vpn_platform(
        entry,
        async_add_entities,
        platform="sensor",
        create_entities=_create_entities,
    )


class FritzBoxVPNStatusSensor(FritzBoxVPNEntity, SensorEntity):
    """Sensor entity for VPN connection status (textual)."""

    def __init__(
        self,
        coordinator: FritzBoxVPNCoordinator,
        entry: FritzboxVpnConfigEntry,
        connection_uid: str,
        connection_data: dict[str, Any],
    ) -> None:
        super().__init__(
            coordinator,
            entry,
            connection_uid,
            connection_data,
            unique_id_suffix=UNIQUE_ID_SUFFIX_STATUS,
            translation_key="status",
        )
        self._attr_device_class = SensorDeviceClass.ENUM
        self._attr_options = list(VPN_STATUS_OPTIONS)

    @property
    def native_value(self) -> str:
        """Status as text."""
        return self.coordinator.get_vpn_status(self._connection_uid)


class FritzBoxVPNUIDSensor(FritzBoxVPNEntity, SensorEntity):
    """Sensor entity for VPN connection UID."""

    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: FritzBoxVPNCoordinator,
        entry: FritzboxVpnConfigEntry,
        connection_uid: str,
        connection_data: dict[str, Any],
    ) -> None:
        super().__init__(
            coordinator,
            entry,
            connection_uid,
            connection_data,
            unique_id_suffix=UNIQUE_ID_SUFFIX_UID,
            translation_key="connection_uid",
        )
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str:
        """Connection UID."""
        return self._connection_uid


class FritzBoxVPNVPNUIDSensor(FritzBoxVPNEntity, SensorEntity):
    """Sensor entity for VPN internal UID."""

    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: FritzBoxVPNCoordinator,
        entry: FritzboxVpnConfigEntry,
        connection_uid: str,
        connection_data: dict[str, Any],
    ) -> None:
        super().__init__(
            coordinator,
            entry,
            connection_uid,
            connection_data,
            unique_id_suffix=UNIQUE_ID_SUFFIX_VPN_UID,
            translation_key="vpn_uid",
        )
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str:
        """VPN UID."""
        conn = self._vpn_connection()
        if conn is None:
            return ""
        return str(conn.get(API_KEY_UID, ""))


class FritzBoxVPNEndpointSensor(FritzBoxVPNEntity, SensorEntity):
    """Sensor entity for the configured VPN endpoint (domain or remote IP)."""

    def __init__(
        self,
        coordinator: FritzBoxVPNCoordinator,
        entry: FritzboxVpnConfigEntry,
        connection_uid: str,
        connection_data: dict[str, Any],
    ) -> None:
        super().__init__(
            coordinator,
            entry,
            connection_uid,
            connection_data,
            unique_id_suffix=UNIQUE_ID_SUFFIX_ENDPOINT,
            translation_key="endpoint",
        )

    @property
    def native_value(self) -> str | None:
        """Configured endpoint (wgEndpoint), else remote IP, else unknown.

        Truncated to the HA state length limit; the full value stays
        available in the ``endpoint`` attribute.
        """
        conn = self._vpn_connection()
        if conn is None:
            return None
        endpoint = connection_endpoint(conn)
        if endpoint is None:
            return None
        return endpoint[:MAX_LENGTH_STATE_STATE]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Full endpoint also when the state value had to be truncated."""
        attributes = dict(super().extra_state_attributes or {})
        conn = self._vpn_connection()
        if conn is not None:
            endpoint = connection_endpoint(conn)
            if endpoint:
                attributes[ATTR_ENDPOINT] = endpoint
        return attributes


class FritzBoxVPNProviderSensor(FritzBoxVPNEntity, SensorEntity):
    """Sensor entity for the endpoint provider name (opt-in RDAP lookup)."""

    def __init__(
        self,
        coordinator: FritzBoxVPNCoordinator,
        entry: FritzboxVpnConfigEntry,
        connection_uid: str,
        connection_data: dict[str, Any],
    ) -> None:
        super().__init__(
            coordinator,
            entry,
            connection_uid,
            connection_data,
            unique_id_suffix=UNIQUE_ID_SUFFIX_PROVIDER,
            translation_key="provider",
        )

    @property
    def native_value(self) -> str | None:
        """Endpoint provider name from the coordinator lookup, else unknown.

        Truncated to the HA state length limit; the full value stays
        available in the ``provider`` attribute.
        """
        provider = self.coordinator.get_vpn_provider(self._connection_uid)
        if provider is None:
            return None
        return provider[:MAX_LENGTH_STATE_STATE]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Full provider name also when the state value had to be truncated."""
        attributes = dict(super().extra_state_attributes or {})
        provider = self.coordinator.get_vpn_provider(self._connection_uid)
        if provider:
            attributes[ATTR_PROVIDER] = provider
        return attributes
