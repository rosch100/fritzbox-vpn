# Fritz!Box VPN for Home Assistant

[🇩🇪 Deutsch](README.de.md) | [🇬🇧 English](README.md)

Control WireGuard and supported IPSec user VPN connections on an AVM Fritz!Box from Home Assistant.

## Features

- Automatic detection of WireGuard and IPSec user VPN connections
- Switch entities to turn connections on/off
- SSDP/UPnP discovery; credentials from Fritz!Box Tools reused when available
- Multiple connections; configurable update interval (5 s–1 h, default 30 s)
- Session caching (one login per load — fewer router login notifications)

## Installation

Requires **Home Assistant 2026.8.2** or newer.

1. Open HACS (Marketplace) → **Integrations**
2. Search for "Fritz!Box VPN" and install it
3. Restart Home Assistant

### Testing beta versions

In HACS: open the integration card → **⋮ → Redownload** → enable **Show beta versions** → select a beta (e.g. `1.3.0b1`) → restart Home Assistant. Betas are GitHub pre-releases (`v1.3.0b1`).

## Configuration

**TR-064 is always required** (see [Requirements](#requirements)). UPnP is recommended for automatic discovery; manual setup works without it.

### Automatic discovery (recommended)

1. **Settings → Devices & Services → Add Integration**
2. Select the discovered Fritz!Box; credentials from Fritz!Box Tools are reused when available — otherwise enter yours.

### Manual configuration

1. **Settings → Devices & Services → Add Integration**
2. Enter host (e.g. `192.168.178.1`), username, and password.

The integration detects the connections exposed by the FRITZ!OS VPN REST API (verified on FRITZ!OS 8.26 and 8.40) and creates a switch per connection. If REST is unavailable, WireGuard falls back to the legacy API (warning in the log) and IPSec connections are unavailable. Switching uses REST.

### Update interval

Set it under **Configure** (5–3600 s, default 30 s). Failed polls retry after 60 s. For fewer reconnects and router load, raise the interval (e.g. 300 s).

Under **Configure** you can also set how entities behave when polls fail: **strict** (unavailable at once), **graceful** (default — keep last state during short outages), or **persistent** (keep last state until authentication fails or the VPN is gone).

### Fritz!Box reboot and connectivity outages

No manual reload needed after a reboot or outage. With the default availability mode, entities keep their last state briefly, then show as unavailable while the box is unreachable — and recover on their own.

- The first failed poll arms a recovery window (≥180 s at defaults, longer if the interval is >60 s); further failures can extend it.
- While active, empty/incomplete lists are not treated as deletions — no orphaned entities or `_2` duplicates.
- When the box returns, connections whose names match uniquely (1:1) keep their devices/entities even if the box assigned new UIDs.
- Cleanup resumes only after the window plus two stable non-empty polls; a really deleted VPN is confirmed after three consecutive misses. If the list stays empty, recovery ends at twice the minimum window.

Log lines like "recovery window armed" are expected.

### Options and services

Under **Configure**:

- **Remove unavailable entities** — shown when entities reference deleted connections; removes them (and their devices) and reloads. Also as service `fritzbox_vpn.remove_unavailable_entities`.
- **Repair entity IDs** — restores original entity IDs after `_2` to `_4` suffixes. Also as service `fritzbox_vpn.repair_entity_id_suffixes`.

Without `config_entry_id`, both services act on all entries.

### Security

Credentials are stored by Home Assistant as config-entry data and never written to logs.

## Usage

Per connection:

| Entity | Meaning |
|--------|---------|
| Switch (`switch.<device_name_slug>`) | Turn the connection on/off |
| Connected binary sensor (`binary_sensor.<device_name_slug>_connected`) | `on` while connected |
| Status sensor (`sensor.<device_name_slug>_status`) | `connected`, `enabled`, `disabled`, or `unknown` |
| Endpoint sensor (`sensor.<device_name_slug>_endpoint`) | Configured WireGuard endpoint (`wgEndpoint`), otherwise remote IP |
| Provider sensor (`sensor.<device_name_slug>_provider`, opt-in) | Provider name for the endpoint IP from public RDAP data |
| UID / VPN UID sensors (disabled by default) | Internal connection identifiers |

Entity IDs are built from the connection name in lower case (spaces become underscores), including the protocol suffix, e.g. `sensor.office_vpn_wireguard_endpoint`; IPSec: `sensor.office_vpn_ipsec_endpoint`. The UID is part of the internal `unique_id` — copy the actual entity ID from Home Assistant if it differs.

The provider sensor exists only with **“Look up endpoint provider via public Whois/RDAP”** enabled in the options (off by default). The resolved endpoint IP is then sent to the responsible regional RDAP server (selected via the IANA RDAP bootstrap); hostnames are resolved via DNS first.

Switch attributes: `name`, `uid`, `vpn_uid`, `active`, `connected`, `status`, plus `vpn_protocol` when known.

## Supported devices

Any AVM Fritz!Box router with WireGuard in FRITZ!OS (e.g. 7590, 7530, 6690, 4060 — where WireGuard is available in the web UI). Repeaters are not discovered.

## Example automation

Notify when a VPN should be connected but is not:

```yaml
alias: Fritz VPN disconnected alert
triggers:
  - trigger: state
    entity_id: binary_sensor.<device_name_slug>_connected
    to: "off"
conditions:
  - condition: state
    entity_id: switch.<device_name_slug>
    state: "on"
actions:
  - action: notify.notify
    data:
      message: "VPN {{ states('sensor.<device_name_slug>_status') }} is not connected"
```

Replace `<device_name_slug>` with the connection name in lower case with underscores, including the protocol suffix (e.g. `office_vpn_wireguard`) — or copy the entity ID from Home Assistant.

## Diagnostics and support

For bugs or ideas, open a [GitHub issue](https://github.com/rosch100/fritzbox-vpn/issues/new/choose) and attach the diagnostics JSON (**⋮ → Download diagnostics**: host, interval, availability mode, per-connection name, active/connected state and endpoint IP — no passwords; redact VPN names and endpoint IPs if needed). Do not attach `home-assistant.log`.

For debug logging: enable **Enable debug logging** on the integration page, reload, reproduce the issue, disable it again, and paste a redacted excerpt into the issue.

## Troubleshooting

| Symptom | What to check |
|--------|---------------|
| **Invalid authentication** | Username/password; TR-064 enabled; complete **Reauthenticate** when prompted |
| **Cannot connect** | Correct IP/hostname; HA can reach the Fritz!Box; try HTTP if HTTPS fails |
| **No VPN entities** | WireGuard/IPSec connection configured on the Fritz!Box; reload integration |
| **Entities unavailable after reboot** | Wait 1–3 min after the box returns (longer with larger intervals); do not reload immediately — see [reboot section](#fritzbox-reboot-and-connectivity-outages) |
| **Entities unavailable (VPN deleted)** | **Remove unavailable entities** in options |
| **Entity IDs with `_2` suffix** | Wait for automatic recovery, or use **Repair entity IDs** |
| **Log: Fritzconnection WireGuard support unavailable** | Info only — the integration uses its web-API path. Not an error |

## Removal

1. **Settings → Devices & Services → Fritz!Box VPN → Delete**
2. Optionally remove leftover entities under **Entities** (filter `fritzbox_vpn`)
3. Restart Home Assistant if devices still appear

## Requirements

- AVM Fritz!Box with WireGuard; FRITZ!OS 8.25+ (tested), IPSec/REST verified on 8.26 and 8.40
- FritzBox user with web-UI access
- **TR-064 enabled** (required for API access)
- **UPnP enabled** (recommended for SSDP discovery)

In the FritzBox web interface under **Home Network > Network > Network settings > Access Settings in the Home Network**, enable **TR-064 (Permit access for apps)** and **UPnP (Transmit status information over UPnP)**, then apply.

## Buy me a coffee

Like this integration? [Buy me a coffee](https://www.buymeacoffee.com/rosch100) ☕

[![Buy Me A Coffee](https://img.buymeacoffee.com/button-api/?text=Buy%20me%20a%20coffee&emoji=&slug=rosch100&button_colour=FFDD00&font_colour=000000&font_family=Cookie&outline_colour=000000&coffee_colour=ffffff)](https://buymeacoffee.com/rosch100)

## License

This project is licensed under the [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0), the same license as [Home Assistant](https://github.com/home-assistant/core/blob/dev/LICENSE.md), to ensure compatibility and consistency with the Home Assistant ecosystem.
