# Endpoint-Sensor mit Anbieter-Abfrage (Opt-in) — Design

Datum: 2026-12-29

Status: **Entwurf (Promote-and-Gapfill)**. Vorlage ist der grok-bot-Vorschlag
im Issue [rosch100/fritzbox-vpn#87](https://github.com/rosch100/fritzbox-vpn/issues/87)
(Spec/Plan, Judge `looks_good`, 2026-12-29). Diese Spec übernimmt ihn und
füllt zwei Punkte nach: die Whois-Frage (Maintainer: „Public Whois darf auch
abgefragt werden“; Nutzer-Klarstellung: nur explizit eingeschaltet) und die
Schnittstellen-Gaps (REST-Feldnamen auf FRITZ!OS 8.40, FritzConnection-Pfad).

## Ziel

Pro WireGuard-VPN-Verbindung ein neuer Sensor **„Endpunkt“/„Endpoint“**, der
zeigt, gegen welche Stelle die Verbindung konfiguriert ist (Domain oder
Adresse der Gegenstelle). Damit lässt sich erkennen, welcher Anbieter
dahintersteht. Auf ausdrücklichen Wunsch („icing on the cake“) kommt ein
zweiter Sensor **„Anbieter/Provider“** hinzu, der den Namen aus einer
öffentlichen Whois-/RDAP-Abfrage zeigt — **nur wenn der Nutzer die Abfrage
in den Optionen explizit einschaltet** (Standard: aus).

## Entscheidungen (fest)

| Thema | Wahl |
| --- | --- |
| Endpoint-Sensor | Pro Verbindung, standardmäßig aktiv (Registry-Default), `translation_key="endpoint"`, Suffix `endpoint` |
| Wert-Auflösung (SSOT in der Library) | 1. `wgEndpoint` (konfigurierter Endpunkt), 2. `remoteIp` (Adresse der Gegenstelle), 3. sonst unbekannt (`None` → HA `unknown`, kein Leerstring/Dummy) |
| Feldschreibweisen | data.lua: `wgEndpoint`, `remoteIp` (belegt, z. B. Payloads in bb-Ricardo/fritzinfluxdb#108). REST (8.40): `wgEndpoint`/`wg_endpoint` bzw. `remoteIp`/`remote_ip`/`remoteIP` werden behalten, falls die Box sie sendet, und auf die data.lua-Schreibweise normalisiert. Nur String-Werte zählen; der erste getrimmte, nicht-leere String in der Reihenfolge `wgEndpoint`, `wg_endpoint`, `remoteIp`, `remote_ip`, `remoteIP` gewinnt (Nicht-Strings werden übersprungen, nie aufgerufen/`str()`-konvertiert) |
| Kanonischer Schlüssel | Die Library setzt zusätzlich `endpoint` (berechnet) in der normalisierten Verbindungs-Nutzlast; Verbrauchsregel ist überall `connection_endpoint(conn)` (Library-Funktion, in `fritzboxvpn/__init__.py` exportiert) — Integrations-Code liest nie direkt `conn["endpoint"]`. Der Schlüssel dient externen Konsumenten und der Diagnostics |
| Provider-Sensor | Pro Verbindung, `translation_key="provider"`, Suffix `provider`; wird **nur** erzeugt, wenn `whois_lookup` eingeschaltet ist |
| Whois-Schalter | Option `whois_lookup` (bool, Standard `false`) in Configure **und** Reconfigure; nur der echte Wert `True` gilt. Ohne Freigabe: keine externen Requests, kein Provider-Sensor |
| Whois-Quelle | Öffentliches RDAP: `GET https://rdap.org/ip/{ip}` (HTTPS, Timeout 5 s). RDAP ist der moderne Nachfolger von Whois und liefert JSON |
| Name aus RDAP | 1. `fn` der Entity mit Rolle `registrant`, 2. `fn` mit Rolle `administrative`, 3. Top-Level-`name` (Netzname). Sonst unbekannt |
| Wann wird gefragt | Nur für globale IPs (`ipaddress.is_global`). Hostnamen werden per DNS (Executor) aufgelöst; private/nicht-routbare Adressen werden nie extern angefragt. Host für die Cache-/Abfrage-Kette ist der reine Host (`endpoint_host`: IP direkt per `ipaddress` erkannt — auch nackte IPv6 ohne Klammern/Port —, sonst `urlsplit(...).hostname`, womit Port und `[IPv6]:Port` korrekt behandelt sind). Die aiohttp-Session bezieht der Coordinator einmal je Anreicherungslauf über `async_get_clientsession(hass)` (keine Session je Verbindung) |
| Cache-Regel | Nur definitive Ergebnisse werden je Host gecached: RDAP-Antwort mit HTTP 200 (mit oder ohne Namen), HTTP 404 sowie „keine globale IP“. Transiente Status (429, 5xx), Transport-/Timeout-/JSON-/DNS-Fehler werden **nicht** gecached (nächster Poll versucht es erneut; innerhalb eines Polls nur ein Versuch je Host) |
| Fehlerverhalten | RDAP-/DNS-Fehler → Provider unbekannt (`None`), Hinweis-Log, Poll bleibt erfolgreich. Die Anreicherung ist je Verbindung in einen eigenen Fehlerrahmen gekapselt (unerwartete Fehler inklusive): sie darf `_async_update_data` nie mit `UpdateFailed`/Recovery treffen und läuft erst nach dem erfolgreichen FritzBox-Fetch. Kein stilles Erfinden von Werten |
| Fetch-Vertrag | `async_fetch_provider_name(session, ip)`: `text()` + `json.loads` (kein `.json()` — so auch mit dem Test-Mock nutzbar). HTTP 200 → geparst (ggf. `None`), HTTP 404 → `None` (beides definitiv). 429/5xx/sonstige Status, `ClientError`, Timeout oder kaputtes JSON werden als Ausnahme an den Coordinator durchgereicht (nicht gecached); auch die DNS-Auflösung ist per `wait_for` auf dasselbe Timeout begrenzt |
| Library-Publish-Reihenfolge | Erst Library-Code + Versions-Bump `1.0.5` auf den Branch, dann Publish nach PyPI (`publish-pypi.yml`, `workflow_dispatch` mit `confirm=publish`), danach Manifest-Pin `fritzboxvpn==1.0.5`. Eine veröffentlichte `1.0.5` ist unveränderlich — spätere Library-Änderungen brauchen `1.0.6` |
| Opt-in wieder ausschalten | Wird `whois_lookup` ausgeschaltet (Neuladen), wird der Provider-Sensor nicht mehr erzeugt; die vorhandene Registry-Zeile bleibt ohne Live-Entität (HA zeigt „nicht verfügbar“) und kann vom Nutzer gelöscht werden. Es werden keine weiteren externen Anfragen gestellt |
| Library-Release | `fritzboxvpn` 1.0.5 (PyPI) **vor** Merge veröffentlichen; `manifest.json` pinnt dann `fritzboxvpn==1.0.5`. Integrations-Version (`1.2.x`) bleibt unverändert (separater Release-PR) |
| Diagnostics | Der aufgelöste `endpoint`-Wert wird in die Diagnostics-`vpn_connections` aufgenommen. Die tatsächlich von der Box gesendeten Feldnamen zeigt die Diagnostics nicht (unbekannte Felder verwirft der Parser); zur Prüfung der Schreibweisen an echten Boxen meldet die Library bei aktiviertem Debug-Log die Feldnamen je REST-Verbindung (nur Schlüssel, keine Werte) |

## Nicht-Ziele

- Kein Whois per Default und keine Abfrage ohne das Opt-in.
- Keine klassische Port-43-Whois-Parserei je Regionalregister; RDAP/JSON genügt.
- Keine Änderung am FritzConnection-Upstream in diesem Repo (siehe offene
  Punkte); keine neuen Config-Felder in der FritzBox selbst.
- Kein IPSec-Support (bleibt PR #82) und keine Umbenennung bestehender
  Sensoren.

## Datenfluss

1. `fritzboxvpn` parst data.lua (`boxConnections`, Felder bleiben erhalten)
   oder REST 8.40 (`_rest_wireguard_entry` behält ab jetzt die
   Endpunkt-Felder) und normalisiert zu `endpoint`.
2. Der Coordinator holt die Verbindungen wie bisher. Ist `whois_lookup`
   aktiv, reichert er jede Verbindung um `provider_name` an (siehe
   `whois.py`): Host aus dem Endpunkt bestimmen (Port/Brackets abtrennen),
   bei Hostnamen DNS auflösen, erste globale IP per RDAP abfragen, Ergebnis
   cachen.
3. Die Sensor-Plattform erzeugt je Verbindung Status-, UID-, VPN-UID- und
   Endpoint-Sensor — und nur bei aktivem Opt-in zusätzlich den
   Provider-Sensor.

## Schnittstellen und offene Punkte

| Grenze | Art | Stand |
| --- | --- | --- |
| Sensor-Plattform (`async_setup_entry`) | entry | Bestehender Einstieg; neue Sensoren über dieselbe Factory wie bisher |
| `fritzboxvpn`-Parser | contract | Unit-Tests mit dokumentierten Payloads (data.lua belegt; REST-Schreibweisen defensiv behalten) |
| `https://rdap.org/ip/{ip}` | adapter | Nur mit Opt-in, nur globale IPs, Timeout, Cache. Kein Live-Abruf in CI; die JSON-Form (Org-`fn`, `name`) ist per Unit-Test fixiert |
| Option `whois_lookup` | capability | Standard `false`; Tests belegen: aus → kein Request und kein Provider-Sensor |
| FRITZ!OS-8.40-REST-Endpunktfelder | corpus | **Offen:** keine echte 8.40-Antwort mit Endpunkt-Feldern belegt. Kommen die Felder nicht mit, bleibt der Sensor `unknown` (ehrlich, kein Dummy). Prüfung an echter Box über das Debug-Log der Library (Feldnamen je Verbindung) |
| FritzConnection-Pfad | neighbor | **Offen (Upstream):** `FritzWireguard._normalize_connection` (kbr/fritzconnection#266) übernimmt nur uid/name/active/activated/connected. Das Release 1.15.1 enthält noch kein `fritzwireguard`-Modul, daher greift in Produktion der fritzboxvpn-Fallback dieses Repos. Sobald Upstream WireGuard liefert, muss dort `wgEndpoint`/`remoteIp` durchgereicht werden |
