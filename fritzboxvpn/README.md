# fritzboxvpn

Async Python library for the AVM Fritz!Box Web UI API (WireGuard and supported IPSec user VPN connections).

Used by the Home Assistant `fritzbox_vpn` integration (HACS and Core).

Set `include_ipsec=True` on `FritzBoxVPNSession` to include IPSec user
connections from the FRITZ!OS VPN REST API (`/api/v0/generic/vpn`, verified
on FRITZ!OS 8.26 and 8.40). Where that endpoint is unavailable, listing
falls back to the legacy WireGuard API with a warning; IPSec user
connections are then unavailable.
