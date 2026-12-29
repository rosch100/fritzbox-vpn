"""Stable VPN connection UID identity helpers (name bijection remap)."""

from __future__ import annotations

from typing import Any

from fritzboxvpn import API_KEY_NAME

from .const import UNIQUE_ID_PREFIX, vpn_protocol_label


def entity_unique_id(connection_uid: str, suffix: str) -> str:
    """Entity unique_id for a VPN connection and platform suffix (SSOT)."""
    return f"{UNIQUE_ID_PREFIX}{connection_uid}_{suffix}"


def name_bijection_uid_remap(
    old_uids: set[str],
    new_uids: set[str],
    old_keys: dict[str, tuple[str, str | None, bool]],
    new_payloads: dict[str, Any],
) -> tuple[dict[str, str] | None, str | None]:
    """Map old→new UIDs when names form a 1:1 bijection.

    ``old_keys`` maps UID → (raw name, protocol, resolved); the new
    side takes name and protocol from the poll payload. A pairing
    whose known protocols differ is refused: same-name WireGuard and
    IPSec connections are distinct connections and must never merge.
    An unresolved (ambiguous) old identity also refuses the remap.

    Returns ``(mapping, None)`` on success, or ``(None, reason)`` when remap
    must be refused (no silent guessing).
    """
    if not old_uids or not new_uids or old_uids & new_uids:
        return (None, "sets_overlap_or_empty")

    old_by_name: dict[str, tuple[str, str | None]] = {}
    for uid in old_uids:
        key = old_keys.get(uid)
        name = key[0] if key is not None else None
        if name is None or not str(name).strip():
            return (None, "missing_old_name")
        if not key[2]:
            return (None, "unresolved_old_identity")
        name = str(name).strip()
        if name in old_by_name:
            return (None, "duplicate_old_name")
        old_by_name[name] = (uid, key[1])

    new_by_name: dict[str, tuple[str, str | None]] = {}
    for uid in new_uids:
        payload = new_payloads.get(uid)
        if not isinstance(payload, dict):
            return (None, "missing_new_name")
        name = payload.get(API_KEY_NAME)
        if name is None or not str(name).strip():
            return (None, "missing_new_name")
        name = str(name).strip()
        if name in new_by_name:
            return (None, "duplicate_new_name")
        new_by_name[name] = (uid, vpn_protocol_label(payload))

    if set(old_by_name) != set(new_by_name):
        return (None, "name_sets_differ")

    for name, (_old_uid, old_protocol) in old_by_name.items():
        new_protocol = new_by_name[name][1]
        if (
            old_protocol is not None
            and new_protocol is not None
            and old_protocol != new_protocol
        ):
            return (None, "protocol_mismatch")

    return (
        {old_by_name[name][0]: new_by_name[name][0] for name in old_by_name},
        None,
    )
