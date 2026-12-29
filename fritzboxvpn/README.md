# fritzboxvpn

Async Python library for the AVM Fritz!Box Web UI API (WireGuard and supported IPSec user VPN connections).

Used by the Home Assistant `fritzbox_vpn` integration (HACS and Core).

Set `include_ipsec=True` on `FritzBoxVPNSession` to include IPSec user
connections from the FRITZ!OS VPN REST API. This mode requires that endpoint
(FRITZ!OS 8.40 or newer) and raises an explicit error when it is unavailable;
there is no legacy fallback in this mode.
