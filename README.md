# Fritz!Box VPN for Home Assistant

[🇩🇪 Deutsch](README.de.md) | [🇬🇧 English](README.md)

This integration allows you to control WireGuard VPN connections and supported IPSec user VPN connections on an AVM Fritz!Box directly through Home Assistant.

## Features

- Automatic detection of WireGuard and supported IPSec user VPN connections
- Turn VPN connections on/off via Switch entities
- Easy configuration through the Home Assistant UI
- Support for multiple VPN connections
- Automatic configuration from existing Fritz!Box Tools
- Automatic FritzBox discovery via SSDP/UPnP
- Configurable update interval (5 seconds to 1 hour; default 30 s)
- Session caching: only one login per integration load (no login on every poll), so router access notifications by email stay minimal

## Installation

Requires **Home Assistant 2026.8.2** or newer.

1. Open the Marketplace (HACS) in Home Assistant
2. Go to Integrations
3. Search for "Fritz!Box VPN" and install it
4. Restart Home Assistant

### Testing beta versions

To install a beta release (e.g. for testing fixes before the next stable release):

1. In HACS, open the **Fritz!Box VPN** integration card.
2. Click the **⋮** (three dots) in the top right and choose **Redownload**.
3. Enable **Show beta versions**, wait for the list to refresh.
4. Select the desired beta version (e.g. `0.10.0b1`) and confirm.
5. Restart Home Assistant.

Beta releases are published as GitHub Pre-releases (tags like `v0.10.0b1`).

## Configuration

**Important:** TR-064 is always required for API access (see Requirements section). For automatic discovery to work, UPnP should be enabled in your FritzBox (recommended, but not required). If UPnP is disabled, you can still configure the integration manually.

### Automatic Discovery (Recommended)

1. Go to Settings > Devices & Services
2. Click on Add Integration
3. If a FritzBox is found on your network, it will be automatically discovered
4. The integration will try to use credentials from Fritz!Box Tools if available
5. Enter your credentials if needed and click Submit

### Manual Configuration

1. Go to Settings > Devices & Services
2. Click on Add Integration
3. Enter the following information:
   - FritzBox IP Address: e.g. `192.168.178.1`
   - Username: Your FritzBox username
   - Password: Your FritzBox password
4. Click Submit

The integration detects WireGuard VPN connections and IPSec user VPN connections exposed by the FRITZ!OS VPN REST API (verified on FRITZ!OS 8.26 and 8.40), and creates a switch entity for each. Where the REST endpoint is unavailable, WireGuard listing falls back to the legacy API with a warning in the log; IPSec user connections are then unavailable, and switching uses the REST endpoint as well.

### Update Interval Configuration

You can configure the update interval (how often the integration checks for VPN status changes) in the integration options:

1. Go to Settings > Devices & Services
2. Find your Fritz!Box VPN integration
3. Click on Configure
4. Adjust the Update interval (5–3600 seconds, default: 30 seconds; maximum 1 hour).
5. Click Submit

The update interval determines how frequently the integration polls the FritzBox for VPN status updates. Lower values give more frequent updates; higher values (e.g. 300–3600 s) reduce reconnects. You can set up to 1 hour (3600 s) for minimal load.

**Reducing reconnects and load:** The integration uses session caching (one login per load) and, on fetch errors, a **60‑second** backoff before retrying (so Fritz!Box reboots recover without a manual reload). To further reduce reconnects and FritzBox load, set the update interval to 300 seconds (5 min) or higher; maximum is 3600 (1 h).

### Fritz!Box reboot and connectivity outages

After a router reboot or longer power-off, you should **not** need to reload the integration. Entities may stay unavailable while the box is unreachable, then come back on their own.

**What happens:**

1. On the **first failed connection** to the Fritz!Box, a recovery window starts (at least **180 seconds** with the default settings; longer if your update interval is above 60 s). Each further failed poll can **extend** that window.
2. While recovery is active, a temporarily empty or incomplete VPN list is **not** treated as “connections deleted”. That avoids orphaned entities and `_2` / `_3` duplicates.
3. When the box is reachable again and VPN names match the previous ones **uniquely (1:1)**, connection UIDs that changed after reboot are **remapped** in place (same devices/entities).
4. Only after the minimum window has elapsed **and** a few stable non-empty polls succeed does orphan cleanup resume. A VPN that was really removed on the box is confirmed only after several consecutive misses.
5. If the VPN list stays empty for a long time after the box answers again (hard cap: about **twice** the minimum recovery window), recovery ends so cleanup cannot hang forever. A multi-hour power-off is fine: recovery stays active for the outage; remapping runs when the box returns.

You may see log lines such as “recovery window armed” or “VPN connection UID remapped”. That is expected. A later “no longer available” line for **old** UIDs after a remap refers to the replaced IDs, not new duplicates.

### Options and services

In **Settings > Devices & Services**, select your Fritz!Box VPN integration and click **Configure** to open the options menu:

- **Remove unavailable entities**: Shown only when some entities refer to VPN connections that no longer exist on the Fritz!Box. Removes those entities and devices from Home Assistant and reloads the integration.
- **Repair entity ID suffixes**: If entities got a `_2`, `_3`, … suffix (e.g. after disabling/reactivating), this restores the original entity IDs so automations keep working.

The same actions are available as **services** (Developer Tools > Services): `fritzbox_vpn.remove_unavailable_entities` and `fritzbox_vpn.repair_entity_id_suffixes`. You can pass an optional `config_entry_id` when you have multiple Fritz!Box VPN entries.

### Security

All credentials (username and password) are securely stored by Home Assistant:
- Credentials are encrypted and stored in Home Assistant's secure storage
- They are never exposed in logs or configuration files
- Access is restricted to the integration itself

## Usage

After configuration, you will find the following entities for each VPN connection:

Entity IDs combine the slugified device name — including the protocol suffix for connections created by this integration version — with a fixed suffix: the endpoint sensor of an "Office VPN" WireGuard connection is `sensor.office_vpn_wireguard_endpoint` (IPSec: `sensor.office_vpn_ipsec_endpoint`). The connection UID is part of the internal `unique_id`, not of the entity ID; copy the actual entity ID from Home Assistant if it differs.

### Switch
- Purpose: Turn VPN connections on and off (Enabled/Disabled)
- Entity ID: `switch.<device_name_slug>`
- Name: Uses the VPN connection name from the device
- Status: Shows if the VPN is activated (on) or deactivated (off)

### Binary Sensor

1. Connected Binary Sensor
   - Purpose: Shows if the VPN connection is actively connected
   - Entity ID: `binary_sensor.<device_name_slug>_connected`
   - Value: `on` if connected, `off` if not connected

### Sensor

1. Status Sensor
   - Purpose: Shows the combined VPN status as text
   - Entity ID: `sensor.<device_name_slug>_status`
   - Values:
     - `connected` - VPN is enabled and connected
     - `enabled` - VPN is enabled but not connected
     - `disabled` - VPN is disabled
     - `unknown` - Status could not be determined

2. UID Sensor (disabled by default)
   - Purpose: Shows the unique connection ID (Connection UID)
   - Entity ID: `sensor.<device_name_slug>_uid`
   - Value: The connection UID string (the UID part of the entity's `unique_id`)

3. VPN UID Sensor (disabled by default)
   - Purpose: Shows the internal VPN UID of the FritzBox
   - Entity ID: `sensor.<device_name_slug>_vpn_uid`
   - Value: The internal VPN UID string (from `conn.get('uid')`)

4. Endpoint Sensor
   - Purpose: Shows the configured WireGuard endpoint of the VPN connection (domain or remote IP)
   - Entity ID: `sensor.<device_name_slug>_endpoint`
   - Value: The configured endpoint (`wgEndpoint`), otherwise the remote IP (`remoteIp`), otherwise `unknown`

5. Endpoint Provider Sensor (only with the Whois/RDAP lookup enabled)
   - Purpose: Shows the endpoint provider name for the endpoint IP from public RDAP data
   - Entity ID: `sensor.<device_name_slug>_provider`
   - Value: The endpoint provider/network name, or `unknown` if no lookup result is available
   - Privacy: This sensor exists only after you explicitly enable "Look up endpoint provider via public Whois/RDAP" in the integration options (off by default). The resolved endpoint IP is then sent to the responsible regional RDAP server (selected via the IANA RDAP bootstrap); hostnames are resolved via DNS first.

You can use these entities to:
- Turn VPN connections on and off (switch)
- Monitor connection status (connected binary sensor)
- View detailed status information (status sensor)
- Access technical identifiers (UID sensors, disabled by default)
- Create automations based on connection status

### Status Attributes

Each VPN switch entity provides the following attributes:

- name: The name of the VPN connection (as configured on the FritzBox)
- uid: The unique connection ID (Connection UID)
- vpn_uid: The internal VPN UID of the FritzBox
- active: `true` if the VPN connection is activated, `false` if deactivated
- connected: `true` if the VPN connection is actively connected, `false` if not connected
- status: Textual status description:
  - `"connected"` - VPN is activated and connected
  - `"enabled"` - VPN is activated but not connected
  - `"disabled"` - VPN is deactivated
  - `"unknown"` - Status could not be determined

## Supported devices

Any **AVM Fritz!Box router** with **WireGuard VPN** support in Fritz!OS (e.g. FRITZ!Box 7590, 7530, 6690, 4060 – when WireGuard is available in the web UI). Repeater-only devices are not discovered by this integration.

## Use cases

- Turn a WireGuard VPN on when leaving home and off when returning
- Notify when a VPN connection drops while it should stay connected
- Show VPN status on a dashboard (switch + status sensor + connected binary sensor)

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

Replace `<device_name_slug>` with the slugified VPN connection name (e.g. `office_vpn` for "Office VPN") — or copy the entity ID shown in Home Assistant.

## Diagnostics

Under **Settings → Devices & Services → Fritz!Box VPN → ⋮ → Download diagnostics** you get a JSON report without passwords: host, update interval, VPN count, and per-connection names/status. Attach that JSON on a [GitHub bug report](https://github.com/rosch100/fritzbox-vpn/issues/new/choose). Redact VPN names if they should not be public. Do not attach `home-assistant.log`.

## Troubleshooting

| Symptom | What to check |
|--------|----------------|
| **Invalid authentication** | Username/password; TR-064 enabled; complete **Reauthenticate** flow when prompted |
| **Cannot connect** | Correct IP/hostname; HA can reach the Fritz!Box; try HTTP if HTTPS fails |
| **No VPN entities** | WireGuard connections configured on the Fritz!Box; reload integration |
| **Entities unavailable after Fritz!Box reboot** | With the default update interval, wait 1–3 minutes after the box is back (longer if you configured a larger interval); do **not** reload immediately. See [Fritz!Box reboot and connectivity outages](#fritzbox-reboot-and-connectivity-outages) |
| **Entities unavailable (VPN deleted on router)** | Use **Remove unavailable entities** in options |
| **Entity IDs with `_2` suffix** | Prefer waiting for automatic recovery after a reboot; otherwise use **Repair entity ID suffixes** in options |
| **Log: Fritzconnection WireGuard support unavailable** | Info only: the integration uses its web-API path. Not an error |

## Removal

1. **Settings → Devices & Services → Fritz!Box VPN**
2. Open the integration → **Delete** (or remove each config entry)
3. Optionally delete leftover entities under **Entities** (filter by `fritzbox_vpn`)
4. Restart Home Assistant if devices still appear

## Requirements

- AVM FritzBox with WireGuard VPN support
- FRITZ!OS 8.25 or newer (tested); IPSec/REST verified on FRITZ!OS 8.26 and 8.40
- FritzBox firmware with WireGuard enabled
- User with appropriate permissions on the FritzBox
- **TR-064 must be enabled** in the FritzBox settings (required for API access)
- **UPnP recommended** for automatic discovery via SSDP (optional, but recommended)

### FritzBox Settings

Before configuring the integration, you need to enable the required settings in your FritzBox:

1. Open the FritzBox web interface
2. Go to **Home Network** > **Network** > **Network settings**
3. Click on **Access Settings in the Home Network**
4. Enable **TR-064 (Permit access for apps)** - **Required** for API access
5. Enable **UPnP (Transmit status information over UPnP)** - **Recommended** for automatic discovery
6. Click **Apply**

**Note:**
- **TR-064 is required** - The integration cannot work without it
- **UPnP is recommended** - Enables automatic discovery of your FritzBox via SSDP. If UPnP is disabled, you can still configure the integration manually by entering the IP address

## Support

For problems or ideas, open a [GitHub issue](https://github.com/rosch100/fritzbox-vpn/issues/new/choose) (Bug report or Feature request). Prefer **Download diagnostics** over Home Assistant log files (see below).

### Debug logging

1. Open the integration page: **Settings → Devices & Services → Fritz!Box VPN**.
2. Open the **options menu (⋮)** (top right) and select **Enable debug logging**.
3. Click **Reload** so the next update uses the new log level.
4. Reproduce the issue (or wait for the next update).
5. Select **Disable debug logging**. Home Assistant may download a log file — **do not attach that file** to the GitHub issue.
6. Paste a **redacted excerpt** (relevant lines only) into the bug form. Prefer **Download diagnostics** (JSON) on the same menu.
7. Do **not** use **Settings → System → Logs → Download** (`home-assistant.log`).

## Buy me a coffee

Like this integration? Feel free to buy me a coffee! ☕ Your support helps me continue working on cool features.

[![Buy Me A Coffee](https://img.buymeacoffee.com/button-api/?text=Buy%20me%20a%20coffee&emoji=&slug=rosch100&button_colour=FFDD00&font_colour=000000&font_family=Cookie&outline_colour=000000&coffee_colour=ffffff)](https://buymeacoffee.com/rosch100)

## License

This project is licensed under the [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0), the same license as [Home Assistant](https://github.com/home-assistant/core/blob/dev/LICENSE.md), to ensure compatibility and consistency with the Home Assistant ecosystem.
