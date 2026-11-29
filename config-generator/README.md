# generate_targets.py

Das Script fragt den Stats-Endpoint (CSV-Export) einer oder mehrerer HAProxy-Instanzen ab und schreibt zwei Prometheus-`file_sd`-Dateien:

| Datei | Inhalt | Prometheus-Job |
| --- | --- | --- |
| `haproxy_instances.json` | eine Gruppe pro HAProxy-Instanz | `haproxy`, scrapt `/metrics` jeder Instanz |
| `haproxy_backends.json` | ein Target pro Server jedes Backends | `blackbox-http`, prüft jeden Server per HTTP |

Es läuft als Sidecar (siehe [Dockerfile](Dockerfile), Base-Image `python:3.13-alpine`, unprivilegierter User mit UID 10001) und braucht nur die Standardbibliothek. Alle `INTERVAL` Sekunden fragt es die Instanzen ab und schreibt `haproxy_backends.json` nur, wenn sich die Zielliste geändert hat. Neue Backends in `haproxy/backends.yml` landen so ohne Neustart im Probing. Mit `INTERVAL=0` läuft es einmalig und beendet sich.

## Instanzliste

Die Instanzen stehen in [instances.txt](instances.txt), eine pro Zeile. Das Format ist dasselbe wie bei `stats/haproxy.txt`:

```text
# Kommentar
haproxy:8404                           # -> http://haproxy:8404/stats;csv
lb1.example.com                        # -> http://lb1.example.com:8404/stats;csv
https://lb3.example.com/haproxy?stats  # URL wird übernommen, ;csv angehängt
```

Aus jeder Zeile leitet das Script drei Werte ab:

| Wert | Beispiel für `https://lb3.example.com/haproxy?stats` | Verwendung |
| --- | --- | --- |
| Name `host:port` | `lb3.example.com:443` | Label `instance` im Job `haproxy`, Label `haproxy_instance` an den Blackbox-Targets |
| Stats-URL | `https://lb3.example.com/haproxy?stats;csv` | Abfrage der Backends und Server |
| Metrics-URL | `https://lb3.example.com:443/metrics` | Scrape-Ziel des Jobs `haproxy` |

Alle Instanzen nutzen dieselben Zugangsdaten `HAPROXY_STATS_USER` und `HAPROXY_STATS_PASSWORD`. `/metrics` muss jede Instanz ohne Login ausliefern, so wie im Frontend `stats` in `haproxy/haproxy.cfg`.

`docker-compose.yml` bindet `instances.txt` read-only unter `/config/instances.txt` ein. Das Script liest die Liste nur beim Start, nach einer Änderung also `docker compose restart haproxy-config-generator` ausführen. Fehlt die Datei, nimmt das Script `HAPROXY_STATS_URL` als einzige Instanz.

## Ablauf

1. **Instanzen lesen** (`load_instances`). Doppelte Einträge und eine leere Liste brechen den Start ab.

2. **Scrape-Targets schreiben** (`update_instances`). `haproxy_instances.json` hängt nur an der Liste, nicht an der Erreichbarkeit. Das Script schreibt sie deshalb sofort. Ist eine Instanz nicht erreichbar, meldet Prometheus das über `up == 0`.

3. **Auf HAProxy warten** (`wait_for_stats`). Das Script fragt alle Instanzen ab, bis mindestens eine Backend-Server liefert. Zwischen zwei Versuchen wartet es `RETRY_INTERVAL` Sekunden, nach `MAX_RETRIES` Versuchen bricht es ab. Antworten alle Instanzen mit HTTP 401 oder 403, bricht es sofort ab.

4. **CSV parsen** (`parse_backend_servers`). Die Stats-CSV enthält pro Backend Zeilen für `FRONTEND`, `BACKEND` und die einzelnen Server. Das Script überspringt Zeilen ohne `pxname`, den Proxy `stats` und Zeilen mit `svname` `FRONTEND`, `BACKEND` oder leer. Für jeden übrigen Server merkt es sich `(backend_name, server_name, addr)`.

5. **Target-Groups bauen** (`build_target_groups`). Jeder Server bekommt eine eigene Gruppe, sortiert nach Backend und Server:
   - `targets`: `PROBE_SCHEME://<addr><PROBE_PATH>`, z. B. `http://10.0.0.5:8080/`
   - `labels.haproxy_instance`: Name der Instanz, z. B. `haproxy:8404`
   - `labels.service`: Backend-Name ohne das Suffix `_backend`
   - `labels.haproxy_backend`: vollständiger HAProxy-Backend-Name
   - `labels.haproxy_server`: Name des Servers, z. B. `gitea1`

   Für eine Instanz, die in diesem Durchlauf nicht antwortet, übernimmt das Script ihre Gruppen aus der vorhandenen Datei. Ein kurzer Ausfall einer Instanz entfernt also nicht ihre Probes.

6. **Schreiben** (`update_targets`). Das Script vergleicht das Ergebnis mit der vorhandenen `OUTPUT_FILE` und schreibt nur bei einer Abweichung, atomar über eine tmp-Datei und `rename`. Das Log zeigt dann hinzugekommene und entfallene Targets, z. B. `Zielliste geändert (+2/-0)`.

7. **Schleife** (`run_loop`, nur bei `INTERVAL > 0`). Nach `INTERVAL` Sekunden beginnt der Ablauf ab Schritt 4 erneut, mit einem Abrufversuch pro Instanz. Fehler einzelner Durchläufe landen im Log, die zuletzt geschriebene Datei bleibt dann stehen. `SIGTERM` (z. B. `docker stop`) beendet das Script sofort mit Exit-Code 0.

## Beispielausgabe

`haproxy_instances.json`:

```json
[
  {
    "targets": ["haproxy:8404"],
    "labels": { "__scheme__": "http", "__metrics_path__": "/metrics" }
  }
]
```

Prometheus übernimmt `__scheme__` und `__metrics_path__` aus den Labels als Schema und Pfad des Scrapes.

`haproxy_backends.json`:

```json
[
  {
    "targets": ["http://10.0.0.5:8080/"],
    "labels": {
      "haproxy_instance": "haproxy:8404",
      "service": "webapp",
      "haproxy_backend": "webapp_backend",
      "haproxy_server": "webapp1"
    }
  }
]
```

`prometheus/prometheus.yml` bildet das Label `instance` der Probes aus `service` und `haproxy_server`, z. B. `webapp-webapp1`.

## Umgebungsvariablen

| Variable | Default | Bedeutung |
| --- | --- | --- |
| `INSTANCES_FILE` | `/config/instances.txt` | Instanzliste, siehe oben |
| `HAPROXY_STATS_URL` | `http://haproxy:8404/stats;csv` | einzige Instanz, wenn `INSTANCES_FILE` fehlt |
| `HAPROXY_STATS_USER` | leer | Benutzer für Basic Auth am Stats-Endpoint |
| `HAPROXY_STATS_PASSWORD` | leer | Passwort für Basic Auth. Das Script loggt es nie. |
| `OUTPUT_FILE` | `/output/haproxy_backends.json` | Zieldatei für die Blackbox-Targets |
| `INSTANCES_OUTPUT_FILE` | `/output/haproxy_instances.json` | Zieldatei für die Scrape-Targets des Jobs `haproxy` |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` oder `ERROR` |
| `PROBE_SCHEME` | `http` | Schema der Probe-URLs |
| `PROBE_PATH` | `/` | Pfad der Probe-URLs |
| `RETRY_INTERVAL` | `2` | Sekunden zwischen zwei Verbindungsversuchen beim Start |
| `MAX_RETRIES` | `30` | maximale Anzahl Verbindungsversuche beim Start |
| `INTERVAL` | `60` | Sekunden zwischen zwei Durchläufen. `0` bedeutet einmalig laufen und beenden. Mit `restart: unless-stopped` startet Docker den Container dann aber neu, `0` passt also nur zu `docker run`. |

## Konfiguration im Stack

`docker-compose.yml` setzt die Zugangsdaten, `INSTANCES_FILE` und beide Ausgabedateien unter `environment`. Die Zugangsdaten kommen aus der `.env` im Repo-Root, dieselben Werte nutzt HAProxy für `stats auth`.

Die übrigen Variablen lassen sich optional in `config-generator/.env` setzen. Die Vorlage [.env.example](.env.example) enthält sie mit Defaults und Erklärung:

```bash
cp config-generator/.env.example config-generator/.env
```

Compose liest die Datei nur, wenn sie existiert. Werte unter `environment` haben Vorrang. Zugangsdaten in einer alten `config-generator/.env` wirken deshalb nicht mehr.

## Fehlerfälle

Beim Start:

- **Keine Instanz erreichbar**: Nach `MAX_RETRIES` Versuchen bricht das Script mit Exit-Code 1 ab. In Compose startet Docker den Container danach neu.
- **Authentifizierung fehlgeschlagen (HTTP 401/403)**: Das Script loggt die betroffene Instanz als Fehler. Antworten alle Instanzen so, bricht es ohne weitere Versuche ab, weil falsche Zugangsdaten durch Warten nicht richtig werden. Dann `HAPROXY_STATS_USER` und `HAPROXY_STATS_PASSWORD` in `.env` prüfen.
- **Keine Backends gefunden**: Das Script bricht ab, auch wenn die Instanzen erreichbar waren.
- **Instanzliste ungültig** (doppelter Eintrag, keine gültige Adresse, leere Liste): Das Script bricht mit einer Meldung ab.
- **Zieldatei nicht schreibbar** (`Permission denied`): Meist liegt ein Volume vor, das der frühere root-Container angelegt hat. Die Lösung steht im Troubleshooting des [Haupt-README](../README.md).

In späteren Durchläufen beendet kein Fehler das Script. Auth-Fehler loggt es als Fehler, alle anderen als Warnung, und die bisherigen Targets bleiben stehen.
