# fritzboxvpn

Async Python library for the AVM Fritz!Box Web UI API (WireGuard and supported IPSec user VPN connections).

Used by the Home Assistant `fritzbox_vpn` integration (HACS and Core).

Set `include_ipsec=True` on `FritzBoxVPNSession` to include IPSec user
connections from the FRITZ!OS VPN REST API (FRITZ!OS 8.40 or newer). Where
that endpoint is unavailable, listing falls back to the legacy WireGuard API
(tested from FRITZ!OS 8.25) with a warning; IPSec user connections are then
unavailable.
