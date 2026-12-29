# Fritz!Box VPN für Home Assistant

[🇩🇪 Deutsch](README.de.md) | [🇬🇧 English](README.md)

Diese Integration ermöglicht die Steuerung von WireGuard VPN-Verbindungen und unterstützter IPSec-Benutzer-VPN-Verbindungen auf einer AVM Fritz!Box direkt über Home Assistant.

## Features

- Automatische Erkennung von WireGuard und unterstützten IPSec-Benutzer-VPN-Verbindungen
- Ein-/Ausschalten von VPN-Verbindungen über Switch Entities
- Einfache Konfiguration über die Home Assistant UI
- Unterstützung mehrerer VPN-Verbindungen
- Automatische Konfiguration aus vorhandenen Fritz!Box Tools
- Automatische FritzBox-Erkennung via SSDP/UPnP
- Konfigurierbares Update-Intervall (5 Sekunden bis 1 Stunde; Standard 30 s)
- Session-Caching: nur ein Login pro Integrations-Load (kein Login bei jedem Poll), dadurch bleiben Router-Zugangs-Benachrichtigungen per E-Mail gering

## Installation

Es wird **Home Assistant 2026.8.2** oder neuer benötigt.

1. Öffne den Marketplace (HACS) in Home Assistant
2. Geh zu Integrations
3. Such nach "Fritz!Box VPN" und installiere es
4. Starte Home Assistant neu

### Beta-Version zum Testen

Um eine Beta-Version zu installieren (z. B. zum Testen von Fixes vor der nächsten stabilen Version):

1. In HACS die Karte der Integration **Fritz!Box VPN** öffnen.
2. Auf **⋮** (drei Punkte) oben rechts klicken und **Erneut herunterladen** wählen.
3. **Beta-Versionen anzeigen** aktivieren und kurz warten, bis die Liste aktualisiert ist.
4. Gewünschte Beta-Version (z. B. `0.10.0b1`) auswählen und bestätigen.
5. Home Assistant neu starten.

Beta-Releases erscheinen als GitHub-Vorabversionen (Tags wie `v0.10.0b1`).

## Konfiguration

**Wichtig:** TR-064 ist immer für API-Zugriffe erforderlich (siehe Abschnitt Voraussetzungen). Für die automatische Erkennung sollte UPnP in deiner FritzBox aktiviert sein (empfohlen, aber nicht erforderlich). Wenn UPnP deaktiviert ist, kannst du die Integration weiterhin manuell konfigurieren.

### Automatische Erkennung (Empfohlen)

1. Geh zu Einstellungen > Geräte & Dienste
2. Klicke auf Integration hinzufügen
3. Falls eine FritzBox im Netzwerk gefunden wird, wird sie automatisch erkannt
4. Die Integration versucht, Zugangsdaten aus Fritz!Box Tools zu verwenden, falls verfügbar
5. Gib bei Bedarf deine Zugangsdaten ein und klicke auf Absenden

### Manuelle Konfiguration

1. Geh zu Einstellungen > Geräte & Dienste
2. Klicke auf Integration hinzufügen
3. Gib die folgenden Informationen ein:
   - FritzBox IP-Adresse: z.B. `192.168.178.1`
   - Benutzername: dein FritzBox Benutzername
   - Passwort: dein FritzBox Passwort
4. Klicke auf Absenden

Die Integration erkennt WireGuard-VPN-Verbindungen und IPSec-Benutzer-VPN-Verbindungen, die die FRITZ!OS-VPN-REST-API bereitstellt (verifiziert auf FRITZ!OS 8.26 und 8.40), und erstellt für jede eine Switch-Entity. Ist der REST-Endpunkt nicht verfügbar, fällt das Auflisten der WireGuard-Verbindungen mit einer Warnung im Log auf die Legacy-API zurück; IPSec-Benutzerverbindungen sind dann nicht verfügbar, und auch das Schalten nutzt den REST-Endpunkt.

### Update-Intervall konfigurieren

Du kannst das Update-Intervall (wie oft die Integration den VPN-Status prüft) in den Integrations-Optionen konfigurieren:

1. Geh zu Einstellungen > Geräte & Dienste
2. Finde deine Fritz!Box VPN Integration
3. Klicke auf Konfigurieren
4. Passe das Update-Intervall an (5–3600 Sekunden, Standard: 30 Sekunden; maximal 1 Stunde).
5. Klicke auf Absenden

Das Update-Intervall legt fest, wie oft die Integration die FritzBox abfragt. Niedrigere Werte = häufigere Updates, höhere Werte (bis 3600 s = 1 h) reduzieren Reconnects und Last.

**Reconnects und Last reduzieren:** Die Integration nutzt Session-Caching (ein Login pro Ladevorgang) und bei Abfragefehlern einen **60‑Sekunden**-Backoff vor dem nächsten Versuch (damit Fritz!Box-Reboots ohne manuelles Reload wieder verfügbar werden). Für noch weniger Reconnects und FritzBox-Last das Update-Intervall auf 300 Sekunden (5 Min) oder höher setzen; Maximum ist 3600 (1 h).

### Fritz!Box-Reboot und Verbindungsausfälle

Nach einem Router-Reboot oder längerem Ausschalten solltest du die Integration **nicht** manuell neu laden müssen. Entitäten können unavailable bleiben, solange die Box nicht erreichbar ist, und danach von selbst zurückkommen.

**Ablauf:**

1. Beim **ersten fehlgeschlagenen Verbindungsversuch** zur Fritz!Box startet ein Recovery-Fenster (mindestens **180 Sekunden** bei Standardeinstellungen; länger, wenn das Update-Intervall über 60 s liegt). Jeder weitere Fehlversuch kann das Fenster **verlängern**.
2. Während der Recovery gilt eine vorübergehend leere oder unvollständige VPN-Liste **nicht** als „Verbindungen gelöscht“. So entstehen keine verwaisten Entitäten und keine `_2`/`_3`-Duplikate.
3. Sobald die Box wieder erreichbar ist und die VPN-Namen zu den bisherigen **eindeutig (1:1)** passen, werden geänderte Connection-UIDs **an Ort und Stelle remappt** (gleiche Geräte/Entitäten).
4. Erst wenn das Mindestfenster vorbei ist **und** einige stabile, nicht-leere Abfragen gelungen sind, läuft die Orphan-Bereinigung wieder. Eine wirklich auf der Box gelöschte VPN wird erst nach mehreren fehlenden Polls bestätigt.
5. Bleibt die VPN-Liste lange leer, obwohl die Box wieder antwortet (Harte Obergrenze: etwa **das Doppelte** des Mindest-Recovery-Fensters), endet die Recovery, damit nichts ewig hängen bleibt. Mehrstündiger Stromausfall ist unproblematisch: Recovery bleibt während des Ausfalls aktiv; Remapping läuft, wenn die Box zurück ist.

Logzeilen wie „recovery window armed“ oder „VPN connection UID remapped“ sind erwartet. Eine spätere Meldung „no longer available“ zu **alten** UIDs nach einem Remap betrifft die ersetzten IDs, keine neuen Duplikate.

### Optionen und Dienste

Unter **Einstellungen > Geräte & Dienste** die Fritz!Box-VPN-Integration auswählen und **Konfigurieren** öffnen:

- **Unavailable-Entitäten entfernen**: Wird nur angezeigt, wenn Entitäten zu VPN-Verbindungen gehören, die auf der Fritz!Box nicht mehr existieren. Entfernt diese Entitäten und Geräte und lädt die Integration neu.
- **Entitäts-ID-Suffixe reparieren**: Falls Entitäten ein Suffix `_2`, `_3`, … bekommen haben (z. B. nach Deaktivieren/Reaktivieren), werden die ursprünglichen Entitäts-IDs wiederhergestellt, damit Automatisierungen weiter funktionieren.

Die gleichen Aktionen stehen als **Dienste** zur Verfügung (Entwicklerwerkzeuge > Dienste): `fritzbox_vpn.remove_unavailable_entities` und `fritzbox_vpn.repair_entity_id_suffixes`. Optional kann bei mehreren Fritz!Box-VPN-Integrationen `config_entry_id` übergeben werden.

### Sicherheit

Alle Zugangsdaten (Benutzername und Passwort) werden sicher von Home Assistant gespeichert:
- Zugangsdaten werden verschlüsselt im sicheren Speicher von Home Assistant gespeichert
- Du wirst niemals in Logs oder Konfigurationsdateien exponiert
- Der Zugriff ist auf die Integration selbst beschränkt

## Verwendung

Nach der Konfiguration findest du für jede VPN-Verbindung folgende Entitäten:

Die Entitäts-ID setzt sich aus dem Slug des vollständigen Gerätenamens einschließlich Protokollsuffix (bei von dieser Integrationsversion angelegten Verbindungen) und einem festen Suffix zusammen — der Endpunkt-Sensor einer „Office VPN“-WireGuard-Verbindung heißt `sensor.office_vpn_wireguard_endpoint` (IPSec: `sensor.office_vpn_ipsec_endpoint`). Die Verbindungs-UID ist Teil der internen `unique_id`, nicht der Entitäts-ID; bei Abweichungen die tatsächliche Entitäts-ID aus Home Assistant kopieren.

### Switch
- Zweck: VPN-Verbindungen ein- und ausschalten (Aktiviert/Deaktiviert)
- Entitäts-ID: `switch.<device_name_slug>`
- Name: Verwendet den VPN-Verbindungsnamen vom Gerät
- Status: Zeigt an, ob die VPN aktiviert (ein) oder deaktiviert (aus) ist

### Binary Sensor

1. Connected Binary Sensor
   - Zweck: Zeigt an, ob die VPN-Verbindung aktiv verbunden ist
   - Entitäts-ID: `binary_sensor.<device_name_slug>_connected`
   - Wert: `on` wenn verbunden, `off` wenn nicht verbunden

### Sensor

1. Status Sensor
   - Zweck: Zeigt den kombinierten VPN-Status als Text an
   - Entitäts-ID: `sensor.<device_name_slug>_status`
   - Werte:
     - `connected` - VPN ist aktiviert und verbunden
     - `enabled` - VPN ist aktiviert, aber nicht verbunden
     - `disabled` - VPN ist deaktiviert
     - `unknown` - Status konnte nicht ermittelt werden

2. UID Sensor (standardmäßig deaktiviert)
   - Zweck: Zeigt die eindeutige Verbindungs-ID (Connection UID)
   - Entitäts-ID: `sensor.<device_name_slug>_uid`
   - Wert: Die Connection UID als Zeichenkette (UID-Teil der `unique_id` der Entität)

3. VPN UID Sensor (standardmäßig deaktiviert)
   - Zweck: Zeigt die interne VPN UID der FritzBox
   - Entitäts-ID: `sensor.<device_name_slug>_vpn_uid`
   - Wert: Die interne VPN UID als Zeichenkette (aus `conn.get('uid')`)

4. Endpunkt-Sensor
   - Zweck: Zeigt den konfigurierten WireGuard-Endpunkt der VPN-Verbindung (Domain oder entfernte IP-Adresse)
   - Entitäts-ID: `sensor.<device_name_slug>_endpoint`
   - Wert: Der konfigurierte Endpunkt (`wgEndpoint`), sonst die entfernte IP-Adresse (`remoteIp`), sonst `unknown`

5. Endpunkt-Anbieter-Sensor (nur bei aktivierter Whois/RDAP-Abfrage)
   - Zweck: Zeigt den Namen des Endpunkt-Anbieters für die Endpunkt-IP aus öffentlichen RDAP-Daten
   - Entitäts-ID: `sensor.<device_name_slug>_provider`
   - Wert: Der Name des Endpunkt-Anbieters bzw. Netzname oder `unknown`, wenn kein Abfrageergebnis vorliegt
   - Datenschutz: Dieser Sensor existiert nur, wenn du „Endpunkt-Anbieter über öffentliches Whois/RDAP suchen“ in den Integrationsoptionen ausdrücklich aktivierst (standardmäßig deaktiviert). Die aufgelöste Endpunkt-IP wird dann an den zuständigen regionalen RDAP-Server (Auswahl über die IANA-RDAP-Bootstrapdatei) gesendet; Hostnamen werden vorher per DNS aufgelöst.

Du kannst diese Entitäten verwenden, um:
- VPN-Verbindungen ein- und auszuschalten (switch)
- Verbindungsstatus zu überwachen (connected binary sensor)
- Detaillierte Statusinformationen anzuzeigen (status sensor)
- Technische Identifikatoren abzurufen (UID sensors, disabled by default)
- Automatisierungen basierend auf dem Verbindungsstatus zu erstellen

### Status-Attribute

Jede VPN-Switch-Entity bietet folgende Attribute:

- name: Der Name der VPN-Verbindung (wie auf der FritzBox konfiguriert)
- uid: Die eindeutige Verbindungs-ID (Connection UID)
- vpn_uid: Die interne VPN-UID der FritzBox
- active: `true` wenn die VPN-Verbindung aktiviert ist, `false` wenn deaktiviert
- connected: `true` wenn die VPN-Verbindung aktiv verbunden ist, `false` wenn nicht verbunden
- status: Textuelle Statusbeschreibung:
  - `"connected"` - VPN ist aktiviert und verbunden
  - `"enabled"` - VPN ist aktiviert, aber nicht verbunden
  - `"disabled"` - VPN ist deaktiviert
  - `"unknown"` - Status konnte nicht ermittelt werden

## Unterstützte Geräte

**AVM Fritz!Box-Router** mit **WireGuard VPN** in Fritz!OS (z. B. FRITZ!Box 7590, 7530, 6690, 4060 – wenn WireGuard in der Oberfläche verfügbar ist). Repeater werden von dieser Integration nicht per SSDP erkannt.

## Anwendungsfälle

- VPN beim Verlassen des Hauses einschalten, beim Zurückkommen ausschalten
- Benachrichtigung, wenn eine aktivierte VPN-Verbindung nicht mehr verbunden ist
- VPN-Status im Dashboard anzeigen (Switch, Status-Sensor, Verbunden-Binärsensor)

## Beispiel-Automation

Benachrichtigung, wenn VPN aktiviert, aber nicht verbunden:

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

`<device_name_slug>` durch den kleingeschriebenen, bindestrichfreien Verbindungsnamen ersetzen (z. B. `office_vpn` für „Office VPN“) — oder die in Home Assistant angezeigte Entitäts-ID übernehmen.

## Diagnose

Unter **Einstellungen → Geräte & Dienste → Fritz!Box VPN → ⋮ → Diagnose herunterladen** erhältst du eine JSON-Datei ohne Passwörter: Host, Intervall, Anzahl VPNs, Namen/Status je Verbindung. Diese JSON kannst du einem [GitHub-Bug-Report](https://github.com/rosch100/fritzbox-vpn/issues/new/choose) anhängen (Formulare sind auf Englisch). VPN-Namen bei Bedarf schwärzen. Nicht `home-assistant.log` anhängen.

## Fehlerbehebung

| Symptom | Prüfen |
|--------|--------|
| **Authentifizierung fehlgeschlagen** | Zugangsdaten; TR-064 aktiv; **Erneut anmelden**, wenn angeboten |
| **Verbindung fehlgeschlagen** | IP/Hostname; Erreichbarkeit von HA; ggf. HTTP statt HTTPS |
| **Keine VPN-Entitäten** | WireGuard auf der Fritz!Box eingerichtet; Integration neu laden |
| **Entitäten unavailable nach Fritz!Box-Reboot** | Beim Standard-Update-Intervall 1–3 Minuten warten, nachdem die Box wieder da ist (bei größerem Intervall ggf. länger); **nicht** sofort neu laden. Siehe [Fritz!Box-Reboot und Verbindungsausfälle](#fritzbox-reboot-und-verbindungsausfälle) |
| **Entitäten unavailable (VPN auf der Box gelöscht)** | **Unavailable-Entitäten entfernen** in den Optionen |
| **Entitäts-IDs mit `_2`** | Nach einem Reboot zuerst auf automatische Recovery warten; sonst **Entitäts-ID-Suffixe reparieren** in den Optionen |
| **Log: Fritzconnection WireGuard support unavailable** | Nur Info: die Integration nutzt den Web-API-Pfad. Kein Fehler |

## Deinstallation

1. **Einstellungen → Geräte & Dienste → Fritz!Box VPN**
2. Integration öffnen → **Löschen**
3. Optional verbleibende Entitäten unter **Entitäten** filtern (`fritzbox_vpn`) und entfernen
4. Bei Bedarf Home Assistant neu starten

## Voraussetzungen

- AVM FritzBox mit WireGuard VPN-Unterstützung
- FRITZ!OS 8.25 oder neuer (getestet); IPSec/REST verifiziert auf FRITZ!OS 8.26 und 8.40
- FritzBox Firmware mit aktiviertem WireGuard
- Benutzer mit entsprechenden Berechtigungen auf der FritzBox
- **TR-064 muss aktiviert sein** in den FritzBox-Einstellungen (erforderlich für API-Zugriff)
- **UPnP empfohlen** für automatische Erkennung via SSDP (optional, aber empfohlen)

### FritzBox-Einstellungen

Vor der Konfiguration der Integration musst du die erforderlichen Einstellungen in deiner FritzBox aktivieren:

1. Öffne die FritzBox-Benutzeroberfläche
2. Geh zu **Heimnetz** > **Netzwerk** > **Netzwerkeinstellungen**
3. Klicke auf **Zugriffseinstellungen im Heimnetz**
4. Aktiviere **TR-064 (Zugriff für Apps erlauben)** - **Erforderlich** für API-Zugriff
5. Aktiviere **UPnP (Statusinformationen über UPnP übertragen)** - **Empfohlen** für automatische Erkennung
6. Klicke auf **Übernehmen**

## Unterstützung

Bei Problemen oder Ideen öffne ein [GitHub-Issue](https://github.com/rosch100/fritzbox-vpn/issues/new/choose) (Bug report oder Feature request; Formulare auf Englisch). Bevorzuge **Diagnose herunterladen** gegenüber Home-Assistant-Logdateien (siehe unten).

### Debug-Logging

1. Öffne die Integrationsseite: **Einstellungen → Geräte & Dienste → Fritz!Box VPN**.
2. Öffne das **Optionsmenü (⋮)** (oben rechts) und wähle **Enable debug logging**.
3. Klicke **Neu laden**, damit das nächste Update den neuen Log-Level nutzt.
4. Reproduziere das Problem (oder warte auf das nächste Update).
5. Wähle **Disable debug logging**. Home Assistant bietet ggf. einen Log-Download an — **diese Datei nicht** an das GitHub-Issue anhängen.
6. Füge einen **redigierten Ausschnitt** (nur relevante Zeilen) als Text in das Bug-Formular ein. Bevorzuge **Diagnose herunterladen** (JSON) im selben Menü.
7. **Nicht** unter **Einstellungen → System → Logs → Download** die `home-assistant.log` verwenden.

## Buy me a coffee

Gefällt dir diese Integration? Dann lade mich gerne auf einen Kaffee ein! ☕ Deine Unterstützung hilft mir dabei, weiter an coolen Features zu arbeiten.

[![Buy Me A Coffee](https://img.buymeacoffee.com/button-api/?text=Buy%20me%20a%20coffee&emoji=&slug=rosch100&button_colour=FFDD00&font_colour=000000&font_family=Cookie&outline_colour=000000&coffee_colour=ffffff)](https://buymeacoffee.com/rosch100)

## Lizenz

Dieses Projekt ist unter der [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) lizenziert, der gleichen Lizenz wie [Home Assistant](https://github.com/home-assistant/core/blob/dev/LICENSE.md), um Kompatibilität und Konsistenz mit dem Home Assistant Ökosystem sicherzustellen.
