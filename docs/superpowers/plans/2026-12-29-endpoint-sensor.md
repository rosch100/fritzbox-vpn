# Plan: Endpoint-Sensor mit Anbieter-Abfrage (Opt-in)

Datum: 2026-12-29. Spec: `docs/superpowers/specs/2026-12-29-endpoint-sensor-design.md`.
Issue: [#87](https://github.com/rosch100/fritzbox-vpn/issues/87) (`Fixes #87` im PR).

Jeder Task: erst RED (fachlicher Assert), dann Implementierung in der
entdeckten Schicht, dann GREEN. Bestehende Assertions nicht schwächen.

## Task 1 — Library: Endpunkt-Felder behalten und normalisieren

Dateien: `fritzboxvpn/fritzboxvpn/const.py`, `parsing.py`, `__init__.py`;
Tests: `tests/test_coordinator_parsing.py` (dort liegen die Parser-Tests).

- Neue Konstanten `API_KEY_ENDPOINT = "endpoint"`,
  `API_KEY_WG_ENDPOINT = "wgEndpoint"`, `API_KEY_REMOTE_IP = "remoteIp"`
  und Export in `fritzboxvpn/__init__.py`.
- `connection_endpoint(conn) -> str | None` (SSOT, in `__init__.py`
  exportiert): erster getrimmter, nicht-leerer **String** aus
  `wgEndpoint`, `wg_endpoint`, `remoteIp`, `remote_ip`, `remoteIP` (in
  dieser Reihenfolge). Nicht-Strings werden übersprungen (nie `.strip()`/
  `str()` darauf); sonst `None`.
- `normalize_box_connections`: setzt `endpoint`, wenn die Auflösung einen
  Wert ergibt (data.lua-Pfad damit abgedeckt).
- `_rest_wireguard_entry`: Abbildung über dieselbe Kandidatenfolge — erster
  nicht-leerer String aus `wgEndpoint`/`wg_endpoint` wird als
  `wgEndpoint`, erster aus `remoteIp`/`remote_ip`/`remoteIP` als `remoteIp`
  übernommen (auch wenn der CamelCase-Wert leer ist und nur Snake_case
  trägt). Fehlende Felder bleiben fehlend — kein Dummy.
- Tests: REST-Payload mit `wg_endpoint`/`remote_ip`, mit
  `wgEndpoint`/`remoteIp` und nur mit `remoteIP`; `wgEndpoint=""` plus
  gesetztes `wg_endpoint`; Nicht-String-Werte (Zahl, Liste) → übersprungen
  bzw. `None`, Parser stürzt nicht ab; data.lua mit leerem `wgEndpoint`
  und gesetztem `remoteIp`; beide fehlen/leer → kein `endpoint`-Schlüssel
  und `connection_endpoint(...) is None`; Vorrang wg vor remote.

## Task 2 — Integration: Endpoint-Sensor

Dateien: `custom_components/fritzbox_vpn/const.py`, `sensor.py`,
`translations/en.json`, `translations/de.json`;
Tests: `tests/test_entities.py`, `tests/test_platform_setup.py`,
`tests/test_const.py` (Suffixe).

- `UNIQUE_ID_SUFFIX_ENDPOINT = "endpoint"` in `UNIQUE_ID_SUFFIXES`
  aufnehmen (Registry-Parsing/Suffix-Reparatur mitversorgen).
- `FritzBoxVPNEndpointSensor`: `translation_key="endpoint"`, Wert über
  `connection_endpoint(self._vpn_connection())` — frisch aus dem Coordinator
  (`_vpn_connection()`), **nicht** aus dem beim Bau eingefrorenen
  `_connection_data`. `None` bei fehlenden Daten (kein `""`).
- In `_sensors_for_connection` zur Factory hinzufügen (immer, Standard aktiv;
  kein `_attr_entity_registry_enabled_default = False`).
- Übersetzungen: EN `Endpoint`, DE `Endpunkt`.
- Tests: Wertpriorität (wgEndpoint > remoteIp > None), leere Strings →
  `None`, Mutationstest (Nutzlast nach Erzeugung ändern → `native_value`
  folgt), Registry-Default nicht deaktiviert
  (`getattr(entity, "_attr_entity_registry_enabled_default", True) is True`),
  Suffix-Zerlegung des `unique_id` liefert `endpoint`;
  Plattform-Zählung `* 4` statt `* 3`.

## Task 3 — Whois/RDAP-Modul (nur Opt-in)

Datei: `custom_components/fritzbox_vpn/whois.py` (neu);
Tests: `tests/test_whois.py` (neu).

- `CONF_WHOIS_LOOKUP = "whois_lookup"` und `DEFAULT_WHOIS_LOOKUP = False`
  in `const.py`; `resolve_whois_lookup(config, options)`: **Anwesenheit**
  entscheidet (Schlüssel in Optionen gewinnt, sonst Schlüssel in Config,
  sonst `False` — keine `or`-Kette, damit explizites `False` in Optionen
  nicht von `True` in der Config überschrieben wird; `options=None` wie
  leer); nur `value is True` schaltet ein.
- `API_KEY_PROVIDER_NAME = "provider_name"` (Schlüssel in der
  Coordinator-Nutzlast).
- `endpoint_host(endpoint) -> str | None`: Wert trimmen; zuerst
  `ipaddress.ip_address(value)` versuchen (deckt auch **nackte IPv6** ohne
  Klammern/Port ab) und kanonischen String zurückgeben; sonst
  `urlsplit("//" + value).hostname` (lowercase; deckt Domain, `:Port`,
  `[IPv6]` und `[IPv6]:Port` ab). Leer/ungültig → `None`.
- `parse_provider_name(payload) -> str | None`: `fn` aus `vcardArray` der
  Entity mit Rolle `registrant` bzw. `administrative`, sonst
  Top-Level-`name`; getrimmt, sonst `None`. Defekte Strukturen → `None`.
- `async_fetch_provider_name(session, ip) -> str | None`:
  `GET https://rdap.org/ip/{ip}` mit `ClientTimeout(total=5)`; Antwort per
  `text()` + `json.loads` lesen. HTTP 404 → `None` (definitiv); HTTP
  429/5xx und sonstige Status werden als Ausnahme durchgereicht
  (nicht gecached; nächster Poll versucht es erneut).
  `aiohttp.ClientError`, Timeout und JSON-Fehler werden **nicht** geschluckt,
  sondern durchgereicht (Vertrag: Coordinator fängt und cached nicht).
- `async_resolve_global_ips(hass, host) -> list[str]`: bleibt global
  (`ipaddress.is_global`); IP-Host direkt, sonst `socket.getaddrinfo` im
  Executor (eigene Funktion `_resolve_host_ips` als Test-Seam), Duplikate
  entfernt, Reihenfolge stabil. DNS-Fehler (`OSError`) wird durchgereicht;
  leere globale Liste ist ein definitives Ergebnis.
- Tests: Host-Extraktion (Domain, Domain:Port, IPv4, IPv4:Port, nackte
  IPv6, `[IPv6]`, `[IPv6]:Port`, leer); RDAP-Parsing (registrant vor
  administrative vor `name`; kaputte vcard; leere Werte); Fetch mit
  `QueuedAiohttpSession` (200 → Name, URL enthält `/ip/1.2.3.4`,
  Timeout-Kwarg gesetzt; 404 → `None`; 200 mit kaputtem JSON → `ValueError`;
  `ClientError` in der Queue → `ClientError` propagated); Resolver (private
  IP → `[]`, globale IP → sich selbst, Hostname über gepatchtes
  `_resolve_host_ips`, DNS-Fehler propagiert); `resolve_whois_lookup`
  (Optionen `False` + Config `True` → `False`; Optionen `None` + Config
  `True` → `True`; String `"true"` → `False`).

## Task 4 — Coordinator: Anreicherung nur mit Opt-in

Dateien: `custom_components/fritzbox_vpn/coordinator.py`;
Tests: `tests/test_whois.py` bzw. Coordinator-Tests.

- `__init__`: `self._whois_lookup_enabled = resolve_whois_lookup(config, options)`,
  `self._provider_cache: dict[str, str | None] = {}`, Property
  `whois_lookup_enabled`.
- Session-Bezug: einmal je Anreicherungslauf
  `async_get_clientsession(self.hass)` (Import oben aus
  `homeassistant.helpers.aiohttp_client`, wie in `fritzconnection_session.py`);
  Test-Seam ist das Patchen von `async_fetch_provider_name` und
  `async_resolve_global_ips` im Coordinator-Namespace (Zähler dort).
- `_async_enrich_provider_names(connections)`: nur wenn aktiviert; je
  Verbindung **in eigenem `try/except Exception`** (mit Warn-Log):
  Endpunkt (`connection_endpoint`) → Host (`endpoint_host`) → Cache →
  bei Miss globale IPs auflösen, je IP bis zum ersten Namen RDAP fragen;
  definitive Ergebnisse (auch leere globale Liste / HTTP 404 / 200 ohne
  Name) cachen, Ausnahmen – auch transiente Status wie 429/5xx –
  **nicht** cachen. Ergebnis als `provider_name` setzen
  oder den Schlüssel entfernen. Läuft in `_async_update_data` nach
  erfolgreichem FritzBox-Fetch **vor** der Rückgabe; die Anreicherung
  selbst wirft nie (der breite `except`-Zweig von `_async_update_data`
  mit Recovery darf nie durch Whois ausgelöst werden).
- `get_vpn_provider(connection_uid) -> str | None` (wie `get_vpn_status`,
  mit UID-Remap-Auflösung).
- Imports der Whois-Funktionen oben (keine Inline-Imports).
- Tests: aktiv + IP-Endpunkt → `provider_name` gesetzt und Cache-Treffer
  beim zweiten Poll (Fetch-Zähler bleibt 1); aktiv + private IP → kein
  Fetch; aktiv + Fetch wirft `RuntimeError` → Poll liefert Verbindungen
  trotzdem (kein `UpdateFailed`, kein `provider_name`); aktiv + Fetch
  wirft `TimeoutError` im ersten Poll, Erfolg im zweiten → Provider wird
  gesetzt (Fehler nicht gecached); deaktiviert (Default) → kein Fetch,
  kein `provider_name`.

## Task 5 — Provider-Sensor + Options-Schalter

Dateien: `sensor.py`, `flow_forms.py`, `translations/en.json`,
`translations/de.json`; Tests: `tests/test_entities.py`,
`tests/test_platform_setup.py`, `tests/test_flow_forms.py`.

- `FritzBoxVPNProviderSensor`: `translation_key="provider"`, Suffix
  `provider` (in `UNIQUE_ID_SUFFIXES`), Wert `coordinator.get_vpn_provider(uid)`.
- Factory: Provider-Sensor nur bei `coordinator.whois_lookup_enabled is True`
  (expliziter Bool-Check, damit Mocks/Altstände keinen Sensor erzeugen).
- `configure_schema`: Feld `whois_lookup` (bool, Default aus
  Optionen/Config/Default `False`) — gilt für Configure **und** Reconfigure.
- `config_and_options_from_configure_input`: `whois_lookup` ins Options-Dict
  (nur echtes `True` wird `True`).
- Übersetzungen: `whois_lookup` in **allen vier Blöcken** (`config.step.reconfigure`
  und `options.step.configure`, jeweils `data` und `data_description`) auf EN
  und DE, mit Datenschutz-Hinweis (Endpunkt-IP/Host geht an rdap.org bzw.
  das zuständige RIR; nur mit Freigabe); Sensor-Name EN `Provider`, DE
  `Anbieter`. Ausschalt-Verhalten (Spec): Provider-Sensor wird nach Reload
  nicht mehr erzeugt, Registry-Zeile bleibt „unavailable“.
- Tests: Schema-Default `False`, gespeicherte Option `True` wird Default;
  `config_and_options_from_configure_input` rundet `whois_lookup` korrekt
  (fehlend → `False`, nur echtes `True` → `True`); Provider-Suffix-Zerlegung
  liefert `provider`; Plattform: mit aktivem Opt-in `* 5` Sensoren inkl.
  Provider, ohne `* 4`.

## Task 6 — Library-Release-Pin, Diagnostics, Doku

Dateien: `fritzboxvpn/pyproject.toml`, `custom_components/fritzbox_vpn/manifest.json`,
`custom_components/fritzbox_vpn/diagnostics.py`, `README.md`, `README.de.md`.

- `fritzboxvpn` Version `1.0.4` → `1.0.5`; Manifest-Requirement
  `fritzboxvpn==1.0.5`. **Reihenfolge (fest):** Library-Bump auf den Branch
  pushen → Publish per `workflow_dispatch` (`confirm=publish`) gegen diesen
  Branch → prüfen, dass PyPI `1.0.5` liefert → erst dann ist der Pin
  installierbar (bis dahin kann CI/Hassfest wegen des Pins rot sein — im PR
  vermerken). Eine veröffentlichte `1.0.5` kann nicht überschrieben werden;
  weitere Library-Änderungen brauchen `1.0.6`. Publish ist Maintainer-Aktion
  (Umgebung `pypi`), wird in diesem PR nicht ausgeführt.
- Diagnostics: aufgelösten `endpoint`-Wert je Verbindung ausgeben. Zusätzlich
  meldet die Library im Debug-Log die REST-Feldnamen je Verbindung (nur
  Schlüssel, keine Werte), um die Schreibweisen an echten Boxen zu prüfen —
  die Diagnostics selbst zeigt Feldnamen nicht.
- README (EN) und README.de (DE): Endpoint-Sensor (Standard aktiv) und
  Provider-Sensor (nur mit Opt-in `whois_lookup`) in der Entitätenliste
  sowie einen Satz zur Datenweitergabe an rdap.org bei aktivem Opt-in.

## Task 7 — Outer (P3) und Ship (P4)

- Volle Suite + Ruff/Format, Coverage der geänderten Units, CRAP-Gate
  (Default 5, nur Diff-Units), Pflicht-Deslop, frischer Judge
  (`/codereview` + Quality-Bar).
- Commit ohne Cursor-Co-Author, PR mit `Fixes #87`, `draft=false`,
  CI abwarten. **Nicht mergen** (Feature-Gate aus Issue-Dev: Halt vor
  Merge). Vor dem Merge muss `fritzboxvpn==1.0.5` auf PyPI sein.
