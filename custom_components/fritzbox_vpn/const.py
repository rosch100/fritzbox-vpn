"""Constants for FritzBox VPN integration."""

from collections.abc import Mapping
from typing import Any

from fritzboxvpn import const as fritzboxvpn_const
from homeassistant.const import CONF_HOST, CONF_PASSWORD

DEFAULT_NAME_UNKNOWN = fritzboxvpn_const.DEFAULT_NAME_UNKNOWN
NAME_FRITZBOX = fritzboxvpn_const.NAME_FRITZBOX
API_KEY_NAME = fritzboxvpn_const.API_KEY_NAME
API_KEY_ACCESS_TYPE = fritzboxvpn_const.API_KEY_ACCESS_TYPE
ACCESS_TYPE_WIREGUARD = fritzboxvpn_const.ACCESS_TYPE_WIREGUARD
ACCESS_TYPE_IPSEC_USER = fritzboxvpn_const.ACCESS_TYPE_IPSEC_USER

DOMAIN = "fritzbox_vpn"
CONF_UPDATE_INTERVAL = "update_interval"
CONF_AVAILABILITY_MODE = "availability_mode"
CONF_WHOIS_LOOKUP = "whois_lookup"
DEFAULT_WHOIS_LOOKUP = False

AVAILABILITY_MODE_STRICT = "strict"
AVAILABILITY_MODE_GRACEFUL = "graceful"
AVAILABILITY_MODE_PERSISTENT = "persistent"
AVAILABILITY_MODES = (
    AVAILABILITY_MODE_STRICT,
    AVAILABILITY_MODE_GRACEFUL,
    AVAILABILITY_MODE_PERSISTENT,
)
DEFAULT_AVAILABILITY_MODE = AVAILABILITY_MODE_GRACEFUL
AVAILABILITY_GRACE_MIN_SECONDS = 60
AVAILABILITY_GRACE_INTERVAL_FACTOR = 2
AVAILABILITY_GRACE_MAX_FAILURES = 2

DEFAULT_HOST = "192.168.178.1"
HOST_FALLBACK_UNKNOWN = "unknown"
DEFAULT_UPDATE_INTERVAL = 30
UPDATE_INTERVAL_MIN = 5
UPDATE_INTERVAL_MAX = 3600
# Short enough for Fritz!Box reboot recovery; long enough to avoid hammering
# during temporary outages / login BlockTime (see issue #42).
RETRY_AFTER_SECONDS = 60
# Consecutive successful polls a UID must be missing before we treat it as removed
# (avoids reboot/partial-list noise; see issue #37 residual).
ORPHAN_CONFIRM_POLLS = 3
# After connectivity outage: minimum recovery window and stable non-empty polls
# before orphan tracking resumes (see issue #37 / reboot empty-list churn).
RECOVERY_STABLE_POLLS = 2
RECOVERY_MIN_INTERVAL_FACTOR = 3
# Cap recovery so a permanently empty VPN list cannot block forever
# (max = factor × minimum recovery window).
RECOVERY_MAX_WINDOW_FACTOR = 2

ATTR_UID = "uid"
ATTR_VPN_UID = "vpn_uid"
ATTR_STATUS = "status"
ATTR_VPN_PROTOCOL = "vpn_protocol"
ATTR_ENDPOINT = "endpoint"
ATTR_PROVIDER = "provider"
UNIQUE_ID_PREFIX = f"{DOMAIN}_"
UNIQUE_ID_SUFFIX_SWITCH = "switch"
UNIQUE_ID_SUFFIX_STATUS = "status"
UNIQUE_ID_SUFFIX_UID = "uid"
UNIQUE_ID_SUFFIX_VPN_UID = "vpn_uid"
UNIQUE_ID_SUFFIX_CONNECTED = "connected"
UNIQUE_ID_SUFFIX_ENDPOINT = "endpoint"
UNIQUE_ID_SUFFIX_PROVIDER = "provider"
UNIQUE_ID_SUFFIXES = (
    UNIQUE_ID_SUFFIX_VPN_UID,
    UNIQUE_ID_SUFFIX_CONNECTED,
    UNIQUE_ID_SUFFIX_STATUS,
    UNIQUE_ID_SUFFIX_SWITCH,
    UNIQUE_ID_SUFFIX_ENDPOINT,
    UNIQUE_ID_SUFFIX_PROVIDER,
    UNIQUE_ID_SUFFIX_UID,
)

OPTIONS_ACTION_CONFIGURE = "configure"
OPTIONS_ACTION_CLEANUP = "cleanup"
OPTIONS_ACTION_REPAIR_ENTITY_IDS = "repair_entity_ids"
SERVICE_REMOVE_UNAVAILABLE_ENTITIES = "remove_unavailable_entities"
SERVICE_REPAIR_ENTITY_ID_SUFFIXES = "repair_entity_id_suffixes"
CONF_CONFIG_ENTRY_ID = "config_entry_id"

LOG_MSG_VPN_CONNECTIONS_REMOVED = (
    "VPN connection(s) no longer available on the %s; "
    "related entities will show as unavailable: %s (uids=%s)"
)
LOG_MSG_VPN_CONNECTIONS_REMOVED_HINT = (
    "You can remove obsolete entities under Settings > Devices & Services > "
    "Entities (filter by Fritz!Box VPN), or use the cleanup option."
)
LOG_MSG_RECOVERY_ARMED = (
    "Connectivity outage for %s; recovery window armed for at least %ss "
    "(seen_uids=%d). Orphan tracking paused until stable non-empty polls."
)
LOG_MSG_RECOVERY_CLEARED = (
    "Recovery window cleared for %s after %d stable non-empty poll(s)."
)
LOG_MSG_EMPTY_DURING_RECOVERY = (
    "Empty VPN list from %s while recovering after outage "
    "(seen_uids=%d); treating as outage, not connection removal."
)
LOG_MSG_RECOVERY_EMPTY_ACCEPTED = (
    "Empty VPN list from %s persisted past max recovery (%ss); "
    "accepting empty result and clearing recovery (seen_uids=%d)."
)
LOG_MSG_UID_DELTA = "VPN UID delta on %s: added=%s removed=%s"
LOG_MSG_UID_REMAP = "VPN connection UID remapped on %s: %s → %s (name=%r)"
LOG_MSG_UID_REMAP_REFUSED = (
    "VPN UID set changed on %s but name bijection remap was refused "
    "(%s). added=%s removed=%s"
)
LOG_MSG_AVAILABILITY_STALE = (
    "VPN entity data for %s is stale after %d consecutive poll failure(s); "
    "entities will show as unavailable until the next successful poll."
)
LOG_MSG_SESSION_MODE_FALLBACK = (
    "Fritzconnection WireGuard support unavailable; using fritzboxvpn web-API "
    "for host %s (expected fallback, not an error)."
)
LOG_MSG_ORPHAN_BASE_MERGE = (
    "Merged orphan base entity_id with live suffixed entity: %s → %s "
    "(removed orphan unique_id=%s)"
)

MANUFACTURER_AVM = "AVM"
MODEL_FRITZBOX = "Fritz!Box"
MODEL_WIREGUARD_VPN = "WireGuard VPN"
MODEL_IPSEC_VPN = "IPSec VPN"
VPN_PROTOCOL_WIREGUARD = "WireGuard"
VPN_PROTOCOL_IPSEC = "IPSec"


def vpn_protocol_label(
    connection_payload: Mapping[str, Any] | None,
) -> str | None:
    """Display label for the connection protocol, from the payload access_type.

    Legacy listings carry no access_type; they only ever contained
    WireGuard connections, so a missing value maps to WireGuard.
    Unknown future access types yield None (no protocol indication).
    """
    if connection_payload is None:
        return None
    access_type = connection_payload.get(API_KEY_ACCESS_TYPE)
    if access_type is None:
        return VPN_PROTOCOL_WIREGUARD
    normalized = str(access_type).strip()
    if normalized == ACCESS_TYPE_IPSEC_USER:
        return VPN_PROTOCOL_IPSEC
    if normalized == ACCESS_TYPE_WIREGUARD:
        return VPN_PROTOCOL_WIREGUARD
    return None


def connection_device_name(connection_payload: Mapping[str, Any] | None) -> str:
    """Device display name with protocol suffix, e.g. ``Office (IPSec)``."""
    name = DEFAULT_NAME_UNKNOWN
    if connection_payload is not None:
        name = connection_payload.get(API_KEY_NAME) or DEFAULT_NAME_UNKNOWN
    protocol = vpn_protocol_label(connection_payload)
    if protocol is not None:
        return f"{name} ({protocol})"
    return str(name)


def connection_device_model(connection_payload: Mapping[str, Any] | None) -> str:
    """Device registry model matching the connection protocol."""
    if vpn_protocol_label(connection_payload) == VPN_PROTOCOL_IPSEC:
        return MODEL_IPSEC_VPN
    return MODEL_WIREGUARD_VPN


def protocol_for_device_model(model: str | None) -> str | None:
    """Protocol encoded in our device model; None for any other model."""
    if model == MODEL_IPSEC_VPN:
        return VPN_PROTOCOL_IPSEC
    if model == MODEL_WIREGUARD_VPN:
        return VPN_PROTOCOL_WIREGUARD
    return None


def undecorated_device_name(
    device_name: str, model: str | None, live_names: set[str] | None = None
) -> tuple[str, bool]:
    """(raw name, resolved) with our decoration removed if provably ours.

    The device model must be one of ours (``IPSec VPN``/``WireGuard
    VPN``). With live context (``live_names`` = current poll's raw
    names) the suffix strips only when the stripped name is live and
    the full name is not. Every other suffixed shape is ambiguous —
    the display name could be our decoration of one connection or
    the genuine name of a same-group sibling — and returns
    ``resolved=False``: callers must not use such a key for cleanup
    or remapping. Without live context the model alone decides.
    """
    protocol = protocol_for_device_model(model)
    if protocol is None:
        return (device_name, True)
    suffix = f" ({protocol})"
    if not device_name.endswith(suffix):
        return (device_name, True)
    stripped = device_name[: -len(suffix)]
    if live_names is None:
        return (stripped, True)
    if stripped in live_names and device_name not in live_names:
        return (stripped, True)
    return (device_name, False)


INTEGRATION_TITLE = "Fritz!Box VPN"
NOTIFICATION_TITLE_AUTH_ERROR = "Fritz!Box VPN: Authentifizierungsfehler"

ERROR_KEY_UNKNOWN = "unknown"
ERROR_KEY_CANNOT_CONNECT = "cannot_connect"
ERROR_KEY_INVALID_AUTH = "invalid_auth"
ERROR_KEY_INVALID_HOST = "invalid_host"
ERROR_KEY_CONFIG_ENTRY_NOT_FOUND = "config_entry_not_found"

CONFIG_URL_INTEGRATIONS = "/config/integrations"


def auth_error_notification_id(host: str) -> str:
    """Return the persistent notification ID for auth errors."""
    return f"{DOMAIN}_auth_error_{host or HOST_FALLBACK_UNKNOWN}"


def host_from_config(config: Mapping[str, Any]) -> str:
    """Host from config/entry data; HOST_FALLBACK_UNKNOWN if missing."""
    return config.get(CONF_HOST, HOST_FALLBACK_UNKNOWN)


def mask_config_for_log(data: dict) -> dict:
    """Return a copy of the config dict with sensitive keys masked."""
    return {k: "***" if k in SENSITIVE_CONFIG_KEYS else v for k, v in data.items()}


def password_from_source(source: Mapping[str, Any] | None) -> str:
    """Return password from one dict (CONF_PASSWORD, 'password', or 'pass'), or empty string."""
    if not source:
        return ""
    return str(
        source.get(CONF_PASSWORD) or source.get("password") or source.get("pass") or ""
    )


def password_from_sources(*sources: Mapping[str, Any] | None) -> str:
    """Return first non-empty password from any of the given dicts."""
    for src in sources:
        p = password_from_source(src)
        if p:
            return p
    return ""


STATUS_CONNECTED = "connected"
STATUS_ENABLED = "enabled"
STATUS_DISABLED = "disabled"
STATUS_UNKNOWN = "unknown"

VPN_STATUS_OPTIONS = (
    STATUS_CONNECTED,
    STATUS_ENABLED,
    STATUS_DISABLED,
    STATUS_UNKNOWN,
)

FRITZBOX_SSDP_INDICATORS = (
    "fritz.box",
    "fritzbox",
    "fritz!box",
    "avm",
    "fritz",
)

FRITZ_INTEGRATION_DOMAINS = (
    "fritz",
    "fritzbox_tools",
    "fritzbox",
    "fritzbox_tools_plus",
)
SENSITIVE_CONFIG_KEYS = ("password", "pass", "username", "user")

REPEATER_INDICATORS = (
    "repeater",
    "wlan repeater",
    "fritz!wlan repeater",
    "fritz!wlanrepeater",
)

# Credential/login failures only — session-expiry "Invalid SID (...)" must not
# trigger reauth or ConfigEntryAuthFailed (see issue #42).
ERROR_INDICATOR_AUTH = ("login failed",)
ERROR_INDICATOR_CONNECT = ("failed to get login page", "connection")
AUTH_INDICATORS = (
    "login failed",
    "authentication failed",
    "invalid credentials",
    "unauthorized",
    "access denied",
)
