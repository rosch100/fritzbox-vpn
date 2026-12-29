"""DataUpdateCoordinator for FritzBox VPN integration."""

from __future__ import annotations

import asyncio
import inspect
import logging
import re
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from aiohttp import ClientSession
from fritzboxvpn import (
    API_KEY_ACTIVE,
    API_KEY_CONNECTED,
    API_KEY_NAME,
    connection_endpoint,
)
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .availability import entities_trusted as compute_entities_trusted
from .availability import resolve_availability_mode
from .const import (
    AUTH_INDICATORS,
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    LOG_MSG_AVAILABILITY_STALE,
    LOG_MSG_EMPTY_DURING_RECOVERY,
    LOG_MSG_RECOVERY_ARMED,
    LOG_MSG_RECOVERY_CLEARED,
    LOG_MSG_RECOVERY_EMPTY_ACCEPTED,
    LOG_MSG_UID_DELTA,
    LOG_MSG_UID_REMAP,
    LOG_MSG_UID_REMAP_REFUSED,
    LOG_MSG_VPN_CONNECTIONS_REMOVED,
    LOG_MSG_VPN_CONNECTIONS_REMOVED_HINT,
    NAME_FRITZBOX,
    ORPHAN_CONFIRM_POLLS,
    RECOVERY_MAX_WINDOW_FACTOR,
    RECOVERY_MIN_INTERVAL_FACTOR,
    RECOVERY_STABLE_POLLS,
    RETRY_AFTER_SECONDS,
    STATUS_CONNECTED,
    STATUS_DISABLED,
    STATUS_ENABLED,
    STATUS_UNKNOWN,
    UPDATE_INTERVAL_MAX,
    UPDATE_INTERVAL_MIN,
    connection_device_model,
    connection_device_name,
    host_from_config,
    vpn_protocol_label,
)
from .entity_registry import (
    connection_keys_from_devices,
    connection_live_names,
    get_connection_device,
    remap_connection_uids,
    remove_superseded_connection_generations,
)
from .fritzconnection_session import FritzConnectionVPNSession
from .models import runtime_from_entry
from .uid_identity import name_bijection_uid_remap
from .whois import (
    API_KEY_PROVIDER_NAME,
    ENRICHMENT_TIMEOUT_SECONDS,
    async_fetch_provider_name,
    async_resolve_global_ips,
    endpoint_host,
    resolve_whois_lookup,
)

_LOGGER = logging.getLogger(__name__)


def normalize_update_interval(value: Any) -> int:
    """Update interval as int in valid range. SSOT for parsing."""

    def clamp(n: int) -> int:
        if UPDATE_INTERVAL_MIN <= n <= UPDATE_INTERVAL_MAX:
            return n
        _LOGGER.warning(
            "Update interval %d out of range (%d–%d), using default %s",
            n,
            UPDATE_INTERVAL_MIN,
            UPDATE_INTERVAL_MAX,
            DEFAULT_UPDATE_INTERVAL,
        )
        return DEFAULT_UPDATE_INTERVAL

    if value is None:
        return DEFAULT_UPDATE_INTERVAL
    if isinstance(value, int):
        return clamp(value)
    try:
        return clamp(int(value))
    except (ValueError, TypeError):
        _LOGGER.warning(
            "Invalid update_interval value %r, using default %s",
            value,
            DEFAULT_UPDATE_INTERVAL,
        )
        return DEFAULT_UPDATE_INTERVAL


def _resolve_update_interval_seconds(
    config: dict[str, Any],
    options: dict[str, Any] | None,
) -> int:
    """Resolve update interval from options, then config, then default."""
    options_dict = options or {}
    value = (
        options_dict.get(CONF_UPDATE_INTERVAL)
        or config.get(CONF_UPDATE_INTERVAL)
        or DEFAULT_UPDATE_INTERVAL
    )
    return normalize_update_interval(value)


def recovery_window_seconds(update_interval_seconds: int) -> int:
    """Minimum recovery window after connectivity outage."""
    return max(
        RECOVERY_MIN_INTERVAL_FACTOR * update_interval_seconds,
        RECOVERY_MIN_INTERVAL_FACTOR * RETRY_AFTER_SECONDS,
    )


def recovery_max_seconds(update_interval_seconds: int) -> int:
    """Hard cap so recovery cannot stick forever on a permanently empty list."""
    return RECOVERY_MAX_WINDOW_FACTOR * recovery_window_seconds(update_interval_seconds)


class FritzBoxVPNCoordinator(DataUpdateCoordinator):
    """Coordinator for FritzBox VPN data."""

    def __init__(
        self,
        hass: HomeAssistant,
        config: dict[str, Any],
        options: dict[str, Any] | None = None,
        entry_id: str | None = None,
        on_orphaned_removed: Callable[[str, set[str]], None] | None = None,
        config_entry: ConfigEntry | None = None,
    ):
        update_interval_seconds = _resolve_update_interval_seconds(config, options)
        self._update_interval_seconds = update_interval_seconds
        self._availability_mode = resolve_availability_mode(config, options)
        # Opt-in only (default False): no public RDAP traffic unless the
        # user explicitly enabled whois_lookup in the options.
        self._whois_lookup_enabled = resolve_whois_lookup(config, options)
        self._provider_cache: dict[str, str | None] = {}
        self._box_info: dict[str, str] = {}
        self._consecutive_poll_failures = 0
        self._last_successful_poll: datetime | None = None
        self._availability_stale_logged = False

        super_kwargs: dict[str, Any] = {}
        if config_entry is not None:
            # Explicit entry: ConfigEntryAuthFailed handling in the base
            # class relies on it (instead of the setup context variable).
            super_kwargs["config_entry"] = config_entry
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=update_interval_seconds),
            **super_kwargs,
        )
        self.fritz_session = FritzConnectionVPNSession(
            hass,
            host_from_config(config),
            config[CONF_USERNAME],
            config[CONF_PASSWORD],
            include_ipsec=True,
            use_tls=True,
        )
        self.config = config
        self.entry_id = entry_id
        self._reauth_scheduled = False
        self._on_orphaned_removed = on_orphaned_removed
        self._seen_uids: set[str] = set()
        self._missing_uid_counts: dict[str, int] = {}
        self._confirmed_orphan_uids: set[str] = set()
        self._uid_names: dict[str, str] = {}
        self._uid_keys: dict[str, tuple[str, str | None, bool]] = {}
        self._uid_remap: dict[str, str] = {}
        self._registry_identity_seeded = False
        self._recovering_until: float | None = None
        self._recovery_started_at: float | None = None
        self._recovery_stable_polls: int = 0

    @property
    def availability_mode(self) -> str:
        """Configured entity availability mode for this entry."""
        return self._availability_mode

    @property
    def whois_lookup_enabled(self) -> bool:
        """True only when the user explicitly enabled the RDAP lookup."""
        return self._whois_lookup_enabled

    @property
    def box_info(self) -> dict[str, str]:
        """Fritz!Box model/OS version from the last poll (may be empty)."""
        return dict(self._box_info)

    @property
    def consecutive_poll_failures(self) -> int:
        """Consecutive transient poll failures since the last success."""
        return self._consecutive_poll_failures

    def resolve_connection_uid(self, connection_uid: str) -> str:
        """Map a pre-remap entity UID to the current coordinator data key."""
        uid = connection_uid
        seen: set[str] = set()
        while uid in self._uid_remap and uid not in seen:
            seen.add(uid)
            uid = self._uid_remap[uid]
        return uid

    def entities_trusted(self) -> bool:
        """True when entities may stay available despite a failed poll."""
        return compute_entities_trusted(
            mode=self._availability_mode,
            last_update_success=self.last_update_success,
            has_data=bool(self.data),
            consecutive_failures=self._consecutive_poll_failures,
            last_successful_poll=self._last_successful_poll,
            update_interval_seconds=self._update_interval_seconds,
            reauth_scheduled=self._reauth_scheduled,
        )

    def _note_poll_success(self) -> None:
        """Record a successful poll for availability grace."""
        self._consecutive_poll_failures = 0
        self._last_successful_poll = dt_util.utcnow()
        self._availability_stale_logged = False

    def _note_poll_failure(self) -> None:
        """Record a transient poll failure and log when grace is exceeded."""
        self._consecutive_poll_failures += 1
        if self.entities_trusted() or self._availability_stale_logged:
            return
        self._availability_stale_logged = True
        _LOGGER.warning(
            LOG_MSG_AVAILABILITY_STALE,
            host_from_config(self.config),
            self._consecutive_poll_failures,
        )

    def get_vpn_status(self, connection_uid: str) -> str:
        """Get the textual status of a VPN connection."""
        resolved = self.resolve_connection_uid(connection_uid)
        if not self.data or resolved not in self.data:
            return STATUS_UNKNOWN
        conn = self.data[resolved]
        active = conn.get(API_KEY_ACTIVE, False)
        connected = conn.get(API_KEY_CONNECTED, False)
        if not active:
            return STATUS_DISABLED
        return STATUS_CONNECTED if connected else STATUS_ENABLED

    def get_vpn_provider(self, connection_uid: str) -> str | None:
        """Provider name from the opt-in RDAP lookup, or None if not looked up."""
        resolved = self.resolve_connection_uid(connection_uid)
        if not self.data or resolved not in self.data:
            return None
        provider = self.data[resolved].get(API_KEY_PROVIDER_NAME)
        if isinstance(provider, str) and provider:
            return provider
        return None

    async def _async_lookup_provider(
        self, session: ClientSession, host: str
    ) -> str | None:
        """First provider name across the host's global IPs (may raise)."""
        ips = await async_resolve_global_ips(host)
        if not ips:
            _LOGGER.debug(
                "Endpoint provider lookup for host %s: no global IP to query",
                host,
            )
        for ip in ips:
            name = await async_fetch_provider_name(session, ip)
            if name:
                return name
        return None

    async def _async_enrich_provider_names(self, connections: dict[str, Any]) -> None:
        """Enrich connections with provider names when whois_lookup is on.

        Isolation contract: a lookup failure (expected or not) must never
        turn a successful FritzBox poll into UpdateFailed/recovery. Hosts
        are looked up in parallel (one attempt per host and poll) under a
        total time budget; hosts finished within the budget keep their
        result, still-running lookups are cancelled and retried next poll.
        Only definitive results are cached.
        """
        if not self._whois_lookup_enabled:
            return
        try:
            session = async_get_clientsession(self.hass)
        except Exception as err:  # isolation is the contract here
            _LOGGER.warning(
                "Provider lookup unavailable (%s: %s)", type(err).__name__, err
            )
            return

        entries: list[tuple[dict[str, Any], str | None]] = []
        for conn in connections.values():
            if not isinstance(conn, dict):
                continue
            endpoint = connection_endpoint(conn)
            host = endpoint_host(endpoint) if endpoint is not None else None
            entries.append((conn, host))

        providers: dict[str, str | None] = {
            host: self._provider_cache[host]
            for _, host in entries
            if host is not None and host in self._provider_cache
        }

        async def _lookup_host(host: str) -> tuple[str, str | None]:
            try:
                provider = await self._async_lookup_provider(session, host)
            except Exception as err:  # isolation is the contract here
                _LOGGER.warning(
                    "Provider lookup failed for host %s (%s: %s)",
                    host,
                    type(err).__name__,
                    err,
                )
                return host, None
            self._provider_cache[host] = provider
            return host, provider

        hosts_to_fetch = [
            host
            for host in dict.fromkeys(host for _, host in entries if host is not None)
            if host not in providers
        ]
        if hosts_to_fetch:
            tasks = [asyncio.create_task(_lookup_host(host)) for host in hosts_to_fetch]
            try:
                done, pending = await asyncio.wait(
                    tasks, timeout=ENRICHMENT_TIMEOUT_SECONDS
                )
            except BaseException:
                # Outer cancellation (unload/shutdown): cancel the child
                # lookups too so none of them writes to the cache afterwards.
                for task in tasks:
                    task.cancel()
                raise
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            for task in done:
                host, provider = task.result()
                providers[host] = provider

        for conn, host in entries:
            provider = providers.get(host) if host else None
            if provider:
                conn[API_KEY_PROVIDER_NAME] = provider
            else:
                conn.pop(API_KEY_PROVIDER_NAME, None)

    async def _async_refresh_box_info(self) -> None:
        """Refresh cached Fritz!Box model/OS version; never fails the poll.

        Device-info fields are omitted entirely when the box does not
        report them (no placeholder values). The parent device is updated
        in the registry whenever the values change after setup.
        """
        try:
            raw = await self.fritz_session.async_get_box_info()
        except Exception as err:  # isolation is the contract here
            _LOGGER.debug("Box info unavailable (%s: %s)", type(err).__name__, err)
            return
        info: dict[str, str] = {}
        if isinstance(raw, dict):
            for key in ("model", "os_version"):
                value = raw.get(key)
                if isinstance(value, str) and value.strip():
                    info[key] = value.strip()
        if not info or info == self._box_info:
            return
        updates: dict[str, str] = {}
        if "model" in info:
            updates["model"] = info["model"]
        if "os_version" in info:
            updates["sw_version"] = info["os_version"]
        entry = self.config_entry
        runtime = runtime_from_entry(entry) if entry is not None else None
        parent_device_id = runtime.parent_device_id if runtime else None
        if parent_device_id and updates:
            try:
                dr.async_get(self.hass).async_update_device(parent_device_id, **updates)
            except Exception as err:  # isolation is the contract here
                _LOGGER.debug(
                    "Parent device info update failed (%s: %s)",
                    type(err).__name__,
                    err,
                )
                return  # keep prior cache so the next poll retries
        self._box_info = info

    def _sync_connection_device_labels(self, connections: dict[str, Any]) -> None:
        """Keep connection device name/model protocol labels in sync.

        Home Assistant treats DeviceInfo name/model as defaults applied
        only when a device is first created, so existing devices would
        never gain the (IPSec)/(WireGuard) label from entity registration
        alone. Updates are skipped when a user-defined name exists in
        effect (name_by_user still wins in the UI) or nothing changed.
        """
        if not self.entry_id:
            return
        device_registry = dr.async_get(self.hass)
        for uid, conn in connections.items():
            if not isinstance(conn, dict):
                continue
            device = get_connection_device(device_registry, self.entry_id, uid)
            if device is None:
                continue
            updates: dict[str, str] = {}
            name = connection_device_name(conn)
            if device.name != name:
                updates["name"] = name
            model = connection_device_model(conn)
            if device.model != model:
                updates["model"] = model
            if not updates:
                continue
            try:
                device_registry.async_update_device(device.id, **updates)
            except Exception as err:  # isolation is the contract here
                _LOGGER.debug(
                    "Connection device label update failed for %s (%s: %s)",
                    uid,
                    type(err).__name__,
                    err,
                )

    def _is_auth_error(self, error: Exception) -> bool:
        """True if error message indicates credential/authentication failure.

        Transient HTTP 5xx login failures ("Login failed: 502") are not
        auth errors: they must stay on the retry path (UpdateFailed)
        instead of ending automatic polls via reauth.
        """
        message = str(error).lower()
        if re.search(r"(?:login failed|failed to get login page):\s*5\d\d\b", message):
            return False
        return any(ind in message for ind in AUTH_INDICATORS)

    def _prepare_session_for_retry(self, error: Exception) -> None:
        """Drop cached SID/protocol after transient failures so the next poll recovers."""
        if self._is_auth_error(error):
            return
        self.fritz_session.invalidate_session()

    def _schedule_reauth(self) -> None:
        """Start re-authentication flow once per auth failure cycle."""
        if self._reauth_scheduled or not self.entry_id:
            return
        entry = self.hass.config_entries.async_get_entry(self.entry_id)
        if entry is None or entry.state != ConfigEntryState.LOADED:
            return
        self._reauth_scheduled = True
        _LOGGER.warning(
            "Authentication failed; starting reauth flow for entry %s", self.entry_id
        )
        self.hass.async_create_task(self._async_start_reauth(entry))

    async def _async_start_reauth(self, entry: Any) -> None:
        """Start re-authentication flow for an entry."""
        result = entry.async_start_reauth(self.hass)
        if inspect.isawaitable(result):
            await result

    def _remember_connection_names(self, connections: dict[str, Any]) -> None:
        """Cache display names so orphan warnings stay useful after partial polls."""
        for uid, payload in connections.items():
            if not isinstance(payload, dict):
                continue
            name = payload.get(API_KEY_NAME)
            if name:
                self._uid_names[uid] = str(name)
                self._uid_keys[uid] = (str(name), vpn_protocol_label(payload), True)

    def _reset_orphan_miss_streaks(self) -> None:
        """Clear in-progress miss counts so confirmations require consecutive successes."""
        self._missing_uid_counts.clear()

    def _in_recovery(self) -> bool:
        """True while post-outage recovery window is active."""
        return self._recovering_until is not None

    def _arm_recovery(self) -> None:
        """Start or extend the post-outage recovery window."""
        if self.data:
            self._seen_uids |= set(self.data.keys())
            self._remember_connection_names(self.data)
        duration = recovery_window_seconds(self._update_interval_seconds)
        until = time.monotonic() + duration
        was_recovering = self._recovering_until is not None
        if self._recovery_started_at is None:
            self._recovery_started_at = time.monotonic()
        if self._recovering_until is None or until > self._recovering_until:
            self._recovering_until = until
        self._recovery_stable_polls = 0
        self._reset_orphan_miss_streaks()
        if not was_recovering:
            _LOGGER.warning(
                LOG_MSG_RECOVERY_ARMED,
                host_from_config(self.config),
                duration,
                len(self._seen_uids),
            )

    def _clear_recovery(self) -> None:
        """Exit recovery window and reset related counters."""
        self._recovering_until = None
        self._recovery_started_at = None
        self._recovery_stable_polls = 0

    def _recovery_max_elapsed(self) -> bool:
        """True when recovery has exceeded the hard empty-list cap."""
        if self._recovery_started_at is None:
            return False
        return time.monotonic() >= (
            self._recovery_started_at
            + recovery_max_seconds(self._update_interval_seconds)
        )

    def _note_successful_poll(self, connections: dict[str, Any]) -> None:
        """Advance or clear recovery based on non-empty successful polls."""
        if self._recovering_until is None:
            return
        if not connections:
            self._recovery_stable_polls = 0
            return
        # Only count stable polls after the minimum recovery window elapses.
        if time.monotonic() < self._recovering_until:
            self._recovery_stable_polls = 0
            return
        self._recovery_stable_polls += 1
        if self._recovery_stable_polls >= RECOVERY_STABLE_POLLS:
            self._clear_recovery()
            _LOGGER.info(
                LOG_MSG_RECOVERY_CLEARED,
                host_from_config(self.config),
                RECOVERY_STABLE_POLLS,
            )

    def _log_uid_delta(self, current_uids: set[str]) -> None:
        """Log added/removed UIDs with cached names when the set changes."""
        if not self._seen_uids:
            return
        added = sorted(current_uids - self._seen_uids)
        removed = sorted(self._seen_uids - current_uids)
        if not added and not removed:
            return

        def _labeled(uids: list[str]) -> list[str]:
            return [f"{self._uid_names.get(uid, uid)} ({uid})" for uid in uids]

        _LOGGER.info(
            LOG_MSG_UID_DELTA,
            host_from_config(self.config),
            _labeled(added),
            _labeled(removed),
        )

    def _seed_registry_identity(self, connections: dict[str, Any]) -> None:
        """Remember registry UIDs so the first poll can tell stable IDs from new ones.

        A UID on this poll counts as already seen when its device name matches
        the payload. A UID absent from the poll stays seen so remap can move it.
        """
        if self._registry_identity_seeded or not self.entry_id:
            return
        if not connections:
            # An empty poll carries no live context to resolve decorated
            # display names; seeding now would cache them as identities.
            # Retry on the first non-empty poll instead.
            return
        self._registry_identity_seeded = True
        keys = connection_keys_from_devices(
            self.hass,
            self.entry_id,
            live_names=connection_live_names(connections),
        )
        for uid, (name, protocol, resolved) in keys.items():
            if not self._registry_uid_counts_as_seen(uid, name, protocol, connections):
                continue
            self._seen_uids.add(uid)
            self._uid_names.setdefault(uid, name)
            self._uid_keys.setdefault(uid, (name, protocol, resolved))

    def _registry_uid_counts_as_seen(
        self, uid: str, name: str, protocol: str | None, connections: dict[str, Any]
    ) -> bool:
        """True when this registry UID is stable or an older generation."""
        if uid not in connections:
            return True
        payload = connections.get(uid)
        if not isinstance(payload, dict):
            return False
        payload_name = payload.get(API_KEY_NAME)
        if payload_name is None:
            return False
        if str(payload_name).strip() != name:
            return False
        payload_protocol = vpn_protocol_label(payload)
        return not (
            protocol is not None
            and payload_protocol is not None
            and protocol != payload_protocol
        )

    def _drop_superseded_generations(self, connections: dict[str, Any]) -> None:
        """Remove older same-name generations and forget their UIDs."""
        if not self.entry_id:
            return
        self._forget_uids(
            remove_superseded_connection_generations(
                self.hass, self.entry_id, connections
            )
        )

    def _forget_uids(self, uids: set[str]) -> None:
        """Drop UIDs that were remapped or removed as an older generation."""
        for uid in uids:
            self._seen_uids.discard(uid)
            self._uid_names.pop(uid, None)
            self._uid_keys.pop(uid, None)
            self._missing_uid_counts.pop(uid, None)
            self._confirmed_orphan_uids.discard(uid)

    def _apply_uid_remap_if_needed(self, connections: dict[str, Any]) -> None:
        """Remap registry UIDs when names form a 1:1 bijection."""
        if not self.entry_id or not connections:
            return
        current_uids = set(connections.keys())
        removed = self._seen_uids - current_uids
        added = current_uids - self._seen_uids
        if not removed or not added:
            return

        old_keys = {
            uid: self._uid_keys.get(uid, (self._uid_names.get(uid, ""), None, False))
            for uid in removed
        }
        mapping, reason = name_bijection_uid_remap(
            removed, added, old_keys, connections
        )
        host = host_from_config(self.config)
        if mapping is None:
            _LOGGER.error(
                LOG_MSG_UID_REMAP_REFUSED,
                host,
                reason or "unknown",
                sorted(added),
                sorted(removed),
            )
            return

        applied = remap_connection_uids(self.hass, self.entry_id, mapping)
        skipped = set(mapping) - set(applied)
        if skipped:
            _LOGGER.error(
                "UID remap partially skipped for %s; refused=%s applied=%s",
                host,
                sorted(skipped),
                sorted(applied),
            )
        for old_uid, new_uid in applied.items():
            self._uid_remap[old_uid] = new_uid
            self._seen_uids.discard(old_uid)
            self._seen_uids.add(new_uid)
            name = self._uid_names.pop(old_uid, None)
            if name is not None:
                self._uid_names[new_uid] = name
            else:
                payload = connections.get(new_uid)
                if isinstance(payload, dict) and payload.get(API_KEY_NAME):
                    self._uid_names[new_uid] = str(payload[API_KEY_NAME])
            self._uid_keys.pop(old_uid, None)
            payload = connections.get(new_uid)
            if isinstance(payload, dict):
                self._uid_keys[new_uid] = (
                    self._uid_names.get(new_uid, ""),
                    vpn_protocol_label(payload),
                    True,
                )
            self._missing_uid_counts.pop(old_uid, None)
            self._confirmed_orphan_uids.discard(old_uid)
            _LOGGER.warning(
                LOG_MSG_UID_REMAP,
                host,
                old_uid,
                new_uid,
                self._uid_names.get(new_uid, new_uid),
            )
        if applied:
            _LOGGER.info(
                "Remapped %d connection UID(s) for entry %s",
                len(applied),
                self.entry_id,
            )

    def _previous_unmapped_uids(self) -> set[str]:
        """Previous poll UIDs that were not replaced by a remap."""
        if not self.data:
            return set()
        return {uid for uid in self.data if uid not in self._uid_remap}

    def _track_missing_uids(self, current_uids: set[str]) -> set[str]:
        """Return UIDs newly confirmed missing after ORPHAN_CONFIRM_POLLS polls."""
        previous = self._previous_unmapped_uids()
        if previous and self.data:
            self._seen_uids |= previous
            self._remember_connection_names({uid: self.data[uid] for uid in previous})
        self._seen_uids |= current_uids
        for uid in current_uids:
            self._missing_uid_counts.pop(uid, None)
            self._confirmed_orphan_uids.discard(uid)

        newly_confirmed: set[str] = set()
        for uid in self._seen_uids - current_uids:
            count = self._missing_uid_counts.get(uid, 0) + 1
            self._missing_uid_counts[uid] = count
            if count >= ORPHAN_CONFIRM_POLLS and uid not in self._confirmed_orphan_uids:
                self._confirmed_orphan_uids.add(uid)
                newly_confirmed.add(uid)
        return newly_confirmed

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch latest VPN data from Fritz!Box."""
        try:
            connections = await self.fritz_session.async_get_vpn_connections()
            had_connections = bool(self._seen_uids) or bool(self.data)
            if not connections and self._in_recovery() and had_connections:
                seen_count = len(self._seen_uids) or len(self.data or {})
                if self._recovery_max_elapsed():
                    max_seconds = recovery_max_seconds(self._update_interval_seconds)
                    _LOGGER.warning(
                        LOG_MSG_RECOVERY_EMPTY_ACCEPTED,
                        host_from_config(self.config),
                        max_seconds,
                        seen_count,
                    )
                    self._clear_recovery()
                else:
                    _LOGGER.warning(
                        LOG_MSG_EMPTY_DURING_RECOVERY,
                        host_from_config(self.config),
                        seen_count,
                    )
                    self._reset_orphan_miss_streaks()
                    self._recovery_stable_polls = 0
                    self._note_poll_failure()
                    raise UpdateFailed(
                        "VPN list empty while recovering after connectivity outage",
                        retry_after=RETRY_AFTER_SECONDS,
                    )

            await self._async_enrich_provider_names(connections)
            await self._async_refresh_box_info()

            current_uids = set(connections.keys())
            self._seed_registry_identity(connections)
            self._remember_connection_names(connections)
            self._log_uid_delta(current_uids)
            self._apply_uid_remap_if_needed(connections)
            self._sync_connection_device_labels(connections)
            if not self._in_recovery():
                self._drop_superseded_generations(connections)

            if self._in_recovery():
                self._reset_orphan_miss_streaks()
                self._seen_uids |= self._previous_unmapped_uids()
                self._seen_uids |= current_uids
                newly_confirmed: set[str] = set()
            else:
                newly_confirmed = self._track_missing_uids(current_uids)

            if newly_confirmed:
                names = [self._uid_names.get(uid, uid) for uid in newly_confirmed]
                _LOGGER.warning(
                    LOG_MSG_VPN_CONNECTIONS_REMOVED,
                    NAME_FRITZBOX,
                    names or list(newly_confirmed),
                    sorted(newly_confirmed),
                )
                _LOGGER.info(LOG_MSG_VPN_CONNECTIONS_REMOVED_HINT)
                if self._on_orphaned_removed and self.entry_id:
                    self._on_orphaned_removed(self.entry_id, current_uids)

            self._note_successful_poll(connections)
            self._note_poll_success()
            self._reauth_scheduled = False
            return connections
        except UpdateFailed:
            raise
        except (ConnectionError, ValueError) as err:
            self._prepare_session_for_retry(err)
            if self._is_auth_error(err):
                # Flag first: entities_trusted() short-circuits to
                # unavailable immediately while HA drives the reauth flow.
                self._reauth_scheduled = True
                raise ConfigEntryAuthFailed(
                    f"Authentication failed for {NAME_FRITZBOX}: {err}"
                ) from err
            self._arm_recovery()
            self._note_poll_failure()
            raise UpdateFailed(
                f"Error fetching VPN data: {err}",
                retry_after=RETRY_AFTER_SECONDS,
            ) from err
        except TimeoutError as err:
            self._arm_recovery()
            self._prepare_session_for_retry(err)
            self._note_poll_failure()
            raise UpdateFailed(
                f"Error fetching VPN data: {err}",
                retry_after=RETRY_AFTER_SECONDS,
            ) from err
        except Exception as err:
            self._prepare_session_for_retry(err)
            if self._is_auth_error(err):
                # Flag first: entities_trusted() short-circuits to
                # unavailable immediately while HA drives the reauth flow.
                self._reauth_scheduled = True
                raise ConfigEntryAuthFailed(
                    f"Authentication failed for {NAME_FRITZBOX}: {err}"
                ) from err
            self._arm_recovery()
            _LOGGER.exception("Unexpected error fetching VPN data")
            self._note_poll_failure()
            raise UpdateFailed(
                f"Unexpected error fetching VPN data: {err}",
                retry_after=RETRY_AFTER_SECONDS,
            ) from err

    async def toggle_vpn(self, connection_uid: str, enable: bool) -> bool:
        """Toggle VPN on/off; schedule reauth on authentication errors."""
        resolved = self.resolve_connection_uid(connection_uid)
        try:
            return await self.fritz_session.async_toggle_vpn(resolved, enable)
        except Exception as err:
            if self._is_auth_error(err):
                self._schedule_reauth()
            raise
