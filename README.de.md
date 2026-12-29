# Fritz!Box VPN für Home Assistant

[🇩🇪 Deutsch](README.de.md) | [🇬🇧 English](README.md)

Steuere WireGuard- und unterstützte IPSec-Benutzer-VPN-Verbindungen auf einer AVM Fritz!Box direkt über Home Assistant.

## Features

- Automatische Erkennung von WireGuard- und IPSec-Benutzer-VPN-Verbindungen
- Schalter zum Ein-/Ausschalten von Verbindungen
- SSDP/UPnP-Erkennung; Zugangsdaten aus Fritz!Box Tools werden übernommen, wenn vorhanden
- Mehrere Verbindungen; konfigurierbares Update-Intervall (5 s–1 h, Standard 30 s)
- Anmeldung wird wiederverwendet (ein Login pro Ladevorgang — weniger Zugangsbenachrichtigungen des Routers)

## Installation

Benötigt wird **Home Assistant 2026.8.2** oder neuer.

1. HACS (Marketplace) öffnen → **Integrationen**
2. Nach „Fritz!Box VPN“ suchen und installieren
3. Home Assistant neu starten

### Beta-Versionen testen

In HACS: Integrationskarte öffnen → **⋮ → Erneut herunterladen** → **Beta-Versionen anzeigen** aktivieren → Beta wählen (z. B. `1.3.0b1`) → Home Assistant neu starten. Betas sind GitHub-Vorabversionen (`v1.3.0b1`).

## Konfiguration

**TR-064 ist immer erforderlich** (siehe [Voraussetzungen](#voraussetzungen)). UPnP wird für die automatische Erkennung empfohlen; manuelle Einrichtung geht auch ohne.

### Automatische Erkennung (empfohlen)

1. **Einstellungen → Geräte & Dienste → Integration hinzufügen**
2. Die erkannte Fritz!Box auswählen; Zugangsdaten aus Fritz!Box Tools werden übernommen, falls vorhanden — sonst eigene eingeben.

### Manuelle Konfiguration

1. **Einstellungen → Geräte & Dienste → Integration hinzufügen**
2. Host (z. B. `192.168.178.1`), Benutzername und Passwort eingeben.

Die Integration erkennt die Verbindungen der FRITZ!OS-VPN-REST-API (verifiziert auf FRITZ!OS 8.26 und 8.40) und erstellt je Verbindung einen Switch. Ist REST nicht verfügbar, kommen WireGuard-Verbindungen mit Warnung im Log von der Legacy-API; IPSec-Verbindungen sind dann nicht verfügbar. Geschaltet wird per REST.

### Update-Intervall

Einstellbar unter **Konfigurieren** (5–3600 s, Standard 30 s). Fehlgeschlagene Abfragen werden nach 60 s wiederholt. Für weniger Neuverbindungen und Routerlast das Intervall erhöhen (z. B. 300 s).

Unter **Konfigurieren** lässt sich außerdem einstellen, wie sich Entitäten bei fehlgeschlagenen Abfragen verhalten: **Strikt** (sofort nicht verfügbar), **Graceful** (Standard — letzten Zustand bei kurzen Ausfällen behalten) oder **Persistent** (letzten Zustand behalten, bis die Anmeldung fehlschlägt oder die VPN weg ist).

### Fritz!Box-Reboot und Verbindungsausfälle

Nach Reboot oder Ausfall ist kein manuelles Neuladen nötig. Mit dem Standard-Verfügbarkeitsmodus behalten Entitäten ihren letzten Zustand kurz bei und zeigen dann „nicht verfügbar“, solange die Box nicht erreichbar ist — und kommen danach von selbst zurück.

- Der erste Fehlversuch startet ein Wiederherstellungsfenster (mindestens 180 s bei Standardeinstellungen, länger bei Intervall >60 s); weitere Fehler können es verlängern.
- Solange es aktiv ist, gelten leere oder unvollständige Listen nicht als Löschungen — keine verwaisten Entitäten oder `_2`-Duplikate.
- Kommt die Box zurück und passen die Namen eindeutig (1:1), behalten Verbindungen ihre Geräte und Entitäten, auch wenn die Box neue UIDs vergeben hat.
- Die Bereinigung läuft erst nach dem Fenster plus zwei stabilen, nicht leeren Abfragen wieder; eine wirklich gelöschte VPN ist nach drei aufeinanderfolgenden Fehlabfragen bestätigt. Bleibt die Liste leer, endet die Wiederherstellung nach dem doppelten Mindestfenster.

Logzeilen wie „recovery window armed“ sind normal.

### Optionen und Dienste

Unter **Konfigurieren**:

- **Nicht verfügbare Entitäten entfernen** — erscheint, wenn Entitäten gelöschte Verbindungen referenzieren; entfernt Entitäten und Geräte und lädt neu. Auch als Dienst `fritzbox_vpn.remove_unavailable_entities`.
- **Entitäts-IDs reparieren** — stellt ursprüngliche Entitäts-IDs nach Suffixen `_2` bis `_4` wieder her. Auch als Dienst `fritzbox_vpn.repair_entity_id_suffixes`.

Ohne `config_entry_id` wirken beide Dienste auf alle Einträge.

### Sicherheit

Zugangsdaten speichert Home Assistant als Konfigurationsdaten und schreibt sie nie in Logs.

## Verwendung

Je Verbindung:

| Entität | Bedeutung |
|--------|-----------|
| Switch (`switch.<device_name_slug>`) | Verbindung ein-/ausschalten |
| Connected-Binärsensor (`binary_sensor.<device_name_slug>_connected`) | `on`, solange verbunden |
| Status-Sensor (`sensor.<device_name_slug>_status`) | `connected`, `enabled`, `disabled` oder `unknown` |
| Endpunkt-Sensor (`sensor.<device_name_slug>_endpoint`) | Konfigurierter WireGuard-Endpunkt (`wgEndpoint`), sonst Remote-IP |
| Anbieter-Sensor (`sensor.<device_name_slug>_provider`, optional) | Anbietername zur Endpunkt-IP aus öffentlichen RDAP-Daten |
| UID-/VPN-UID-Sensoren (standardmäßig deaktiviert) | Interne Verbindungs-IDs |

Entitäts-IDs entstehen aus dem Verbindungsnamen in Kleinbuchstaben (Leerzeichen werden Unterstriche) inklusive Protokollsuffix, z. B. `sensor.office_vpn_wireguard_endpoint`; IPSec: `sensor.office_vpn_ipsec_endpoint`. Die UID steckt in der internen `unique_id` — bei Abweichung die tatsächliche Entitäts-ID aus Home Assistant kopieren.

Der Anbieter-Sensor existiert nur mit aktivierter Option **„Endpunkt-Anbieter über öffentliches Whois/RDAP suchen“** (standardmäßig aus). Die aufgelöste Endpunkt-IP geht dann an den zuständigen regionalen RDAP-Server (Auswahl über die IANA-RDAP-Bootstrapdatei); Hostnamen werden vorher per DNS aufgelöst.

Switch-Attribute: `name`, `uid`, `vpn_uid`, `active`, `connected`, `status` sowie `vpn_protocol`, wenn bekannt.

## Unterstützte Geräte

Jeder AVM-Fritz!Box-Router mit WireGuard in FRITZ!OS (z. B. 7590, 7530, 6690, 4060 — wo WireGuard in der Oberfläche verfügbar ist). Repeater werden nicht erkannt.

## Beispiel-Automation

Benachrichtigung, wenn eine VPN aktiv sein sollte, aber nicht verbunden ist:

```yaml
alias: Fritz VPN getrennt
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
      message: "VPN {{ states('sensor.<device_name_slug>_status') }} ist nicht verbunden"
```

`<device_name_slug>` durch den Verbindungsnamen in Kleinbuchstaben mit Unterstrichen ersetzen, inklusive Protokollsuffix (z. B. `office_vpn_wireguard`) — oder die Entitäts-ID aus Home Assistant kopieren.

## Diagnose und Support

Für Bugs oder Ideen ein [GitHub-Issue](https://github.com/rosch100/fritzbox-vpn/issues/new/choose) öffnen und die Diagnose-JSON anhängen (**⋮ → Diagnose herunterladen**: Host, Intervall, Verfügbarkeitsmodus, Namen, Aktiv-/Verbunden-Status und Endpunkt-IP je Verbindung — ohne Passwörter; VPN-Namen und Endpunkt-IPs bei Bedarf schwärzen). Nicht `home-assistant.log` anhängen.

Für Debug-Logging: auf der Integrationsseite **Enable debug logging** aktivieren, neu laden, Problem reproduzieren, wieder deaktivieren und einen redigierten Ausschnitt ins Issue einfügen.

## Fehlerbehebung

| Symptom | Prüfen |
|--------|--------|
| **Authentifizierung fehlgeschlagen** | Zugangsdaten; TR-064 aktiv; **Erneut anmelden**, wenn angeboten |
| **Verbindung fehlgeschlagen** | IP/Hostname korrekt; HA erreicht die Fritz!Box; ggf. HTTP statt HTTPS |
| **Keine VPN-Entitäten** | WireGuard-/IPSec-Verbindung auf der Fritz!Box eingerichtet; Integration neu laden |
| **Entitäten nicht verfügbar nach Reboot** | 1–3 Min. nach Rückkehr der Box warten (bei größerem Intervall länger); nicht sofort neu laden — siehe [Reboot-Abschnitt](#fritzbox-reboot-und-verbindungsausfälle) |
| **Entitäten nicht verfügbar (VPN gelöscht)** | **Nicht verfügbare Entitäten entfernen** in den Optionen |
| **Entitäts-IDs mit `_2`-Suffix** | Automatische Wiederherstellung abwarten oder **Entitäts-IDs reparieren** |
| **Log: Fritzconnection WireGuard support unavailable** | Nur Info — die Integration nutzt den Web-API-Pfad. Kein Fehler |

## Deinstallation

1. **Einstellungen → Geräte & Dienste → Fritz!Box VPN → Löschen**
2. Optional verbleibende Entitäten unter **Entitäten** entfernen (Filter `fritzbox_vpn`)
3. Home Assistant neu starten, falls Geräte noch erscheinen

## Voraussetzungen

- AVM Fritz!Box mit WireGuard; FRITZ!OS 8.25+ (getestet), IPSec/REST verifiziert auf 8.26 und 8.40
- FritzBox-Benutzer mit Web-UI-Zugriff
- **TR-064 aktiviert** (für API-Zugriff erforderlich)
- **UPnP aktiviert** (empfohlen für SSDP-Erkennung)

In der FritzBox-Oberfläche unter **Heimnetz > Netzwerk > Netzwerkeinstellungen > Zugriffseinstellungen im Heimnetz** **TR-064 (Zugriff für Apps erlauben)** und **UPnP (Statusinformationen über UPnP übertragen)** aktivieren und übernehmen.

## Buy me a coffee

Gefällt dir diese Integration? [Buy me a coffee](https://www.buymeacoffee.com/rosch100) ☕

[![Buy Me A Coffee](https://img.buymeacoffee.com/button-api/?text=Buy%20me%20a%20coffee&emoji=&slug=rosch100&button_colour=FFDD00&font_colour=000000&font_family=Cookie&outline_colour=000000&coffee_colour=ffffff)](https://buymeacoffee.com/rosch100)

## Lizenz

Dieses Projekt ist unter der [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) lizenziert, der gleichen Lizenz wie [Home Assistant](https://github.com/home-assistant/core/blob/dev/LICENSE.md), um Kompatibilität und Konsistenz mit dem Home Assistant Ökosystem sicherzustellen.
