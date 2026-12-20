# HAProxy Monitoring Stack

Vollständiger Monitoring-Stack für HAProxy mit Prometheus, Alertmanager, Grafana und Blackbox Exporter. Das Setup simuliert eine Microservice-Landschaft mit 23 HAProxy-Backends, die alle ein interner nginx-Container bedient. Vier Backends verhalten sich absichtlich schlecht. Sie antworten langsam, liefern Fehler, fallen zeitweise aus oder sind tot. Vier Grafana-Dashboards zeigen Serverzustände, Traffic und Latenz, Backend-Erreichbarkeit per Blackbox-Probing sowie eine Backend-Registry. Alert-Regeln in Prometheus melden Ausfälle an den Alertmanager.

## Architektur

```text
                  ┌────────────────────────────────────────────────┐
                  │             Docker Compose Stack               │
                  │                                                │
  :8080 ─────────►│  HAProxy 3.3 (non-root, unprivileged Port)     │
  :8404 ──────────│  ├── :8404/stats   → Stats-UI                  │
                  │  ├── :8404/metrics → Prometheus-Exporter       │
                  │  └── /tmp/haproxy.sock → Runtime-API           │
                  │          │                          │          │
                  │          │                          ▼          │
                  │          │            nginx (intern)           │
                  │          │            ├── :80   normal         │
                  │          │            └── :8081-8084 Demo-     │
                  │          │                Fehlerbilder         │
                  │          ▼                                     │
                  │  haproxy-config-generator (Sidecar, alle 60s)  │
                  │  └── liest instances.txt und /stats;csv,       │
                  │      schreibt Prometheus file_sd-Targets       │
                  │          │                                     │
                  │          ▼                                     │
                  │  Prometheus :9090 ──────► Alertmanager :9093   │
                  │  ├── scrape: HAProxy /metrics (file_sd)        │
                  │  ├── scrape: blackbox:9115 (file_sd)           │
                  │  └── Recording- und Alert-Regeln               │
                  │          │                                     │
                  │          ▼                                     │
                  │  Blackbox Exporter :9115                       │
                  │  └── http_2xx Probing                          │
                  │          │                                     │
                  │          ▼                                     │
  :3000 ──────────│  Grafana                                       │
                  │  ├── Dashboard: HAProxy Backend Monitor        │
                  │  ├── Dashboard: HAProxy Traffic                │
                  │  ├── Dashboard: HAProxy Registry               │
                  │  └── Dashboard: Blackbox Exporter              │
                  │                                                │
                  │  loadgen (optional, Profil "load")             │
                  └────────────────────────────────────────────────┘

  HAProxy Backends (alle zeigen intern auf nginx):
  ├── gitea_backend       ├── api_backend        ├── auth_backend
  ├── users_backend       ├── orders_backend *   ├── payments_backend *
  ├── inventory_backend   ├── notifications_backend ├── search_backend *
  ├── reporting_backend * ├── logging_backend    ├── config_backend
  ├── gateway_backend     ├── scheduler_backend  ├── cache_backend
  ├── media_backend       ├── mail_backend       ├── webhook_backend
  ├── audit_backend       ├── metrics_backend    ├── session_backend
  └── gmk8090_backend / gmk9443_backend

  * nutzt Demo-Ports mit Fehlerbildern, siehe "Demo-Backends"
```

## Voraussetzungen

- Docker Engine ≥ 24
- Docker Compose ≥ 2.24

> Es gibt keine externen DNS-Abhängigkeiten, alle Backends laufen intern über den `nginx`-Container im selben Docker-Netzwerk.

## Schritt-für-Schritt-Anleitung

### 1. Repository klonen

```bash
git clone <repository-url>
cd haproxy-monitoring
```

### 2. Stack starten

```bash
./start.sh
```

Das Script legt beim ersten Lauf `.env` im Repo-Root an und erzeugt dabei Zufallspasswörter für die HAProxy-Stats-Seite und den Grafana-Admin. Es gibt beide Passwörter einmal aus. Danach baut es das `haproxy-config-generator`-Image und startet den Stack per `docker compose up -d`. Alternativ manuell:

```bash
cp .env.example .env   # einmalig, Passwörter eintragen
docker compose up -d
```

Ohne `.env` mit beiden Passwörtern bricht `docker compose` mit einer Meldung ab.

Alle Container starten nacheinander. Der erste vollständige Prometheus-Scrape erfolgt nach ca. 15 Sekunden.

### 3. Verfügbarkeit prüfen

```bash
docker compose ps
```

Erwartete Ausgabe (gekürzt):

```text
SERVICE                    STATUS          PORTS
nginx                      Up
haproxy                    Up (healthy)    0.0.0.0:8080->8080/tcp, 0.0.0.0:8404->8404/tcp
haproxy-config-generator   Up
blackbox                   Up              127.0.0.1:9115->9115/tcp
prometheus                 Up (healthy)    127.0.0.1:9090->9090/tcp
alertmanager               Up (healthy)    127.0.0.1:9093->9093/tcp
grafana                    Up (healthy)    0.0.0.0:3000->3000/tcp
```

Die Container heißen `haproxy-monitoring-<dienst>-1`. Befehle sprechen sie über den Dienstnamen an, z. B. `docker compose logs haproxy`.

### 4. HAProxy Stats-UI öffnen

Öffne im Browser: **<http://localhost:8404/stats>**

Der Browser fragt nach Zugangsdaten. Benutzer und Passwort stehen in `.env` (`HAPROXY_STATS_USER`, `HAPROXY_STATS_PASSWORD`).

Alle 23 Backends sind sofort sichtbar. Die meisten Server sind grün. `reporting3` ist rot, `search3` wechselt alle zwei Minuten die Farbe, beides ist gewollt (siehe [Demo-Backends](#demo-backends)).

### 5. Prometheus prüfen

Öffne: **<http://localhost:9090/targets>**

Zwei Job-Gruppen müssen den Status **UP** haben:

- `haproxy` scrapt die HAProxy-Metriken, ein Target pro Instanz aus `config-generator/instances.txt`
- `blackbox-http` hat 69 Probing-Targets, eins pro Server (23 Backends × 3 Server)

Unter **<http://localhost:9090/alerts>** stehen die Alert-Regeln. Im Demo-Setup feuern nach einigen Minuten `HAProxyServerDown`, `HAProxyBackendDegraded` und `BlackboxProbeFailed` für `reporting_backend`. Mit Traffic kommt `HAProxyBackendHigh5xxRate` für `orders_backend` dazu. `search3` ist jeweils nur rund 90 Sekunden DOWN. Für dieses Backend erscheinen die Alerts deshalb oft nur als „pending“ und werden selten „firing“.

Testabfragen:

```promql
# Anzahl aktiver Server pro Backend im Status UP (hier 3, 0 = Backend komplett DOWN)
haproxy_backend_active_servers

# Blackbox HTTP-Erreichbarkeit (1 = OK, 0 = Fehler)
probe_success
```

### 6. Grafana Dashboards öffnen

Öffne: **<http://localhost:3000>**

Benutzer und Passwort stehen in `.env` (`GRAFANA_ADMIN_USER`, `GRAFANA_ADMIN_PASSWORD`).

| Dashboard | Inhalt |
| --- | --- |
| **HAProxy Backend Monitor** | Zähler für Server UP/DOWN und Tabelle mit aktiven Servern und Verfügbarkeit pro Backend als Ampel |
| **HAProxy Traffic** | Requests/s, Statusklassen, 5xx-Anteil, Antwortzeit, Sessions, Queue, Health-Checks und Frontend-Fehler |
| **HAProxy Registry** | Zustand jedes Servers, ein Panel pro Backend |
| **Blackbox Exporter** | HTTP-Erreichbarkeit und Latenzen aller 69 Server (23 Services) |

Der Link „Dashboards“ oben rechts wechselt zwischen den Dashboards und behält Zeitraum, HAProxy-Instanz und Backend bei. Panels, PromQL-Abfragen und Provisioning der Dashboards beschreibt [grafana/dashboards.md](grafana/dashboards.md).

### 7. Passwörter ändern

Die Passwörter stehen in `.env`. Nach einer Änderung übernimmt `docker compose up -d` sie, Compose erzeugt die betroffenen Container neu.

Grafana liest `GRAFANA_ADMIN_PASSWORD` nur beim ersten Start mit leerem Volume `grafana_data`. Danach gilt das in Grafana gespeicherte Passwort. Ändern lässt es sich in Grafana unter **Avatar oben rechts → Profile → Change Password** oder per CLI:

```bash
docker compose exec grafana grafana cli admin reset-admin-password '<neues-passwort>'
```

Beim Umstieg von einer älteren Version dieses Repos behält ein vorhandenes Volume deshalb das alte Grafana-Passwort.

---

## Dienste und Ports

| Dienst | Port | URL | Zugang |
| --- | --- | --- | --- |
| Grafana | 3000 | <http://localhost:3000> | aus `.env` |
| Prometheus | 9090 | <http://localhost:9090> | ohne Login |
| Alertmanager | 9093 | <http://localhost:9093> | ohne Login |
| Blackbox Exporter UI | 9115 | <http://localhost:9115> | ohne Login |
| Blackbox Exporter Metrics | 9115 | <http://localhost:9115/metrics> | ohne Login |
| HAProxy Stats-UI | 8404 | <http://localhost:8404/stats> | aus `.env` |
| HAProxy Prometheus-Metrics | 8404 | <http://localhost:8404/metrics> | ohne Login |
| HAProxy Proxy | 8080 | <http://localhost:8080> | ohne Login |

Prometheus (9090), Alertmanager (9093) und Blackbox Exporter (9115) sind nur an `127.0.0.1` gebunden. Alle drei sind ohne Login erreichbar. Über `/probe?target=…` würde der Blackbox Exporter beliebige URLs aus dem Docker-Netz abrufen. Prometheus gibt alle gesammelten Metriken und die Ziel-Liste preis, über den Alertmanager ließen sich Alerts stummschalten. Von einem anderen Rechner aus geht der Zugriff per SSH-Tunnel, z. B. `ssh -L 9090:localhost:9090 <host>`.

## Dokumentation

Jeder Bestandteil des Stacks hat eine eigene Beschreibung:

| Aspekt | Datei |
| --- | --- |
| Compose, Start, `.env`, Härtung | [docker-compose.md](docker-compose.md) |
| HAProxy | [haproxy/haproxy.md](haproxy/haproxy.md) |
| Demo-Backends (nginx) | [nginx/nginx.md](nginx/nginx.md) |
| Prometheus und Alert-Regeln | [prometheus/prometheus.md](prometheus/prometheus.md) |
| Alertmanager | [alertmanager/alertmanager.md](alertmanager/alertmanager.md) |
| Blackbox Exporter | [blackbox/blackbox.md](blackbox/blackbox.md) |
| Config-Generator (Sidecar) | [config-generator/README.md](config-generator/README.md) |
| Grafana-Dashboards | [grafana/dashboards.md](grafana/dashboards.md) |
| Lastgenerator | [loadgen/loadgen.md](loadgen/loadgen.md) |
| Ausfälle vorführen | [scripts/chaos.md](scripts/chaos.md) |
| Stats-Skript | [stats/README.md](stats/README.md) |

## HAProxy-Konfiguration

Die Konfiguration verteilt sich auf vier Dateien unter [haproxy/](haproxy/). Von Hand gepflegt werden `backends.yml` (Backends, Server, Hosts) und `haproxy.cfg` (`global`, `defaults`, Stats-Frontend und HTTP-Frontend). [scripts/generate_haproxy.py](scripts/generate_haproxy.py) erzeugt aus `backends.yml` die Dateien `backends.cfg` und `hosts.map`. Das Frontend auf Port 8080 wählt das Backend über den Host-Header. Im Demo-Setup gibt es 23 Backends mit je 3 Servern auf dem Container `nginx`.

Frontends, Health-Checks, Stats-Seite, Runtime-API und die Felder von `backends.yml` erklärt [haproxy/haproxy.md](haproxy/haproxy.md).

## Demo-Backends

nginx bedient neben Port 80 vier Demo-Ports mit absichtlich schlechtem Verhalten. Die Antworten erzeugt ein kleines njs-Skript ([nginx/demo.js](nginx/demo.js)), die Ports stehen in [nginx/nginx.conf](nginx/nginx.conf).

| Port | Verhalten | Backend | Was man sieht |
| --- | --- | --- | --- |
| 8081 | 200 nach 0,2 bis 1,5 Sekunden | `payments_backend` (2 von 3 Servern) | höhere Antwortzeit im Traffic-Dashboard |
| 8082 | 20 % HTTP 500, `/health` immer 200 | `orders_backend` (alle Server) | 5xx-Anteil um 20 %, Alert `HAProxyBackendHigh5xxRate` |
| 8083 | wechselt alle zwei Minuten zwischen 200 und 503 | `search_backend` (1 von 3) | Server wechselt zwischen UP und DOWN, Statuswechsel-Tabelle |
| 8084 | antwortet nie | `reporting_backend` (1 von 3) | Server dauerhaft DOWN, Alerts `HAProxyServerDown` und `HAProxyBackendDegraded` |

Die Zuordnung steht in `haproxy/backends.yml`. Wer die Fehlerbilder nicht haben will, stellt die vier Backends dort auf `nginx:80` um und erzeugt die Dateien neu (siehe [Neues Backend hinzufügen](#neues-backend-hinzufügen)).

## Last erzeugen

Ohne Requests bleibt das Traffic-Dashboard leer. Der Dienst `loadgen` schickt in einer Endlosschleife je eine Anfrage an jeden Host aus `haproxy/hosts.map`, standardmäßig vier gleichzeitig mit 0,2 Sekunden Pause zwischen den Runden. Er gehört zum Compose-Profil `load` und startet deshalb nicht mit dem Rest des Stacks:

```bash
docker compose --profile load up -d loadgen     # starten
docker compose logs -f loadgen                  # Statuscodes alle 50 Runden
docker compose --profile load stop loadgen      # stoppen
```

Mehr Last über `.env`:

```bash
LOAD_CONCURRENCY=8
LOAD_PAUSE=0.05
```

## Ausfälle vorführen

[scripts/chaos.sh](scripts/chaos.sh) setzt einzelne Server über die Runtime-API von HAProxy in Wartung:

```bash
scripts/chaos.sh list                          # Zustand aller Server
scripts/chaos.sh maint api_backend/api1        # Server in Wartung (MAINT)
scripts/chaos.sh drain api_backend/api2        # keine neuen Verbindungen (DRAIN)
scripts/chaos.sh ready api_backend/api1        # wieder aktiv
scripts/chaos.sh backend-down auth_backend     # alle Server eines Backends auf MAINT
scripts/chaos.sh random 300                    # zufälliger Server für 300 s auf MAINT
scripts/chaos.sh reset                         # alle Server wieder aktiv
```

Ein Backend ohne aktiven Server löst nach einer Minute `HAProxyBackendDown` aus. Ein einzelner Server in Wartung führt nach fünf Minuten zu `HAProxyBackendDegraded`, aber nicht zu `HAProxyServerDown`, weil Wartung gewollt ist. Die Änderungen gelten bis zum nächsten Reload oder Neustart von HAProxy.

## Alerting

Prometheus wertet die Regeln aus [prometheus/rules/haproxy.yml](prometheus/rules/haproxy.yml) aus und schickt feuernde Alerts an den Alertmanager. Die Alerts, ihre Schwellen und die Regel-Tests mit `promtool` beschreibt [prometheus/prometheus.md](prometheus/prometheus.md#regeln-und-alertmanager).

Der Alertmanager ([alertmanager/alertmanager.yml](alertmanager/alertmanager.yml)) hat keinen Empfänger eingetragen. Die Alerts erscheinen nur in seiner Oberfläche unter <http://localhost:9093>. Für E-Mail oder Webhook einen Receiver ergänzen, die Datei enthält auskommentierte Beispiele. Danach lädt `docker compose kill -s HUP alertmanager` die Konfiguration neu.

## Mehrere HAProxy-Instanzen

Der Stack überwacht alle Instanzen aus [config-generator/instances.txt](config-generator/instances.txt), im Demo-Setup nur `haproxy:8404`. Für echte Load Balancer weitere Zeilen eintragen, im selben Format wie bei `stats/haproxy.txt`:

```text
haproxy:8404
lb1.example.com
lb2.example.com:9000
https://lb3.example.com/haproxy?stats
```

Danach `docker compose restart haproxy-config-generator`. Der Generator schreibt daraus die Scrape-Targets für den Prometheus-Job `haproxy` und die Blackbox-Targets für alle Server aller Instanzen. Alle Instanzen müssen dieselben Stats-Zugangsdaten aus `.env` akzeptieren und `/metrics` ohne Login ausliefern. In den Dashboards wählt die Variable „HAProxy“ die Instanz aus. Details stehen in [config-generator/README.md](config-generator/README.md#instanzliste).

## Neues Backend hinzufügen

1. Einen Eintrag in `haproxy/backends.yml` ergänzen.
2. `uv run scripts/generate_haproxy.py` ausführen.
3. HAProxy mit `docker compose kill -s HUP haproxy` ohne Unterbrechung neu laden.

Die Felder und Prüfungen des Generators stehen in [haproxy/haproxy.md](haproxy/haproxy.md#backend-hinzufügen).

Das Blackbox-Target für Prometheus muss **nicht** manuell gepflegt werden. Der Sidecar `haproxy-config-generator` liest alle 60 Sekunden alle Backends und deren Server-Adressen aus dem Stats-CSV-Endpunkt jeder Instanz (`http://haproxy:8404/stats;csv`). Er schreibt sie als [file_sd-Target-Datei](https://prometheus.io/docs/guides/file-sd/) nach `prometheus_targets:/haproxy_backends.json`, allerdings nur, wenn sich die Zielliste geändert hat. Prometheus liest diese Datei über `file_sd_configs` und übernimmt neue Targets anhand von `refresh_interval: 30s` ohne Reload.

Der Generator erkennt das neue Backend beim nächsten Durchlauf (spätestens nach 60 Sekunden, einstellbar über `INTERVAL` in `config-generator/.env`) und schreibt die Zielliste neu. Im Log steht dann z. B. `Zielliste geändert (+3/-0)`. Prometheus übernimmt die Datei innerhalb von weiteren 30 Sekunden.

## Logs anzeigen

```bash
# Alle Container
docker compose logs -f

# Einzelner Container
docker compose logs -f haproxy
docker compose logs -f prometheus
docker compose logs -f alertmanager
docker compose logs -f blackbox
docker compose logs -f grafana
```

## Troubleshooting

### docker compose bricht mit "HAPROXY_STATS_PASSWORD fehlt in .env" ab

Die Datei `.env` im Repo-Root fehlt oder enthält kein Passwort. `./start.sh` legt sie an, alternativ `.env.example` kopieren und die Passwörter eintragen.

### Generator startet nicht oder schreibt keine Targets

```bash
docker compose logs haproxy-config-generator
```

- `Authentifizierung an ... fehlgeschlagen (HTTP 401)`: Die Instanz akzeptiert die Zugangsdaten aus `.env` nicht. Bei der Demo-Instanz passiert das nur, wenn HAProxy noch mit alten Werten läuft. `docker compose up -d` erzeugt den Container dann neu.
- `Instanzliste ungültig`: `config-generator/instances.txt` enthält eine doppelte oder unlesbare Zeile.
- `Schreiben von /output/haproxy_backends.json fehlgeschlagen: [Errno 13] Permission denied`: Das Volume `prometheus_targets` stammt noch aus der Zeit, als der Generator als root lief. Seit er als UID 10001 läuft, gehört ihm ein bereits vorhandenes Volume nicht. Einmalig umstellen:

  ```bash
  docker compose run --rm --no-deps --user root --entrypoint chown \
      haproxy-config-generator -R 10001:10001 /output
  docker compose restart haproxy-config-generator
  ```

  Alternativ das Volume löschen (es enthält nur generierte Daten): `docker compose down` und danach `docker volume rm haproxy-monitoring_prometheus_targets`.
- Der Generator wartet, bis HAProxy `healthy` ist (Healthcheck auf `http://127.0.0.1:8404/healthz`, siehe `monitor-uri` in `haproxy.cfg`). Fällt eine Instanz später aus, behält er ihre zuletzt geschriebenen Targets und versucht es im nächsten Durchlauf erneut.

### Backend bleibt rot / DOWN

Bei `reporting3` und zeitweise `search3` ist das gewollt, siehe [Demo-Backends](#demo-backends). Für andere Server:

```bash
# HAProxy-Logs prüfen
docker compose logs haproxy

# Health-Check manuell aus dem Container testen
docker compose exec haproxy wget -qO- http://nginx:80/

# Zustand laut Runtime-API, auch MAINT und DRAIN
scripts/chaos.sh list
```

Steht ein Server auf MAINT oder DRAIN, setzt `scripts/chaos.sh ready <backend>/<server>` ihn zurück.

### Prometheus scraped keine Daten

```bash
# HAProxy Metrics-Endpoint direkt testen
curl http://localhost:8404/metrics | grep haproxy_backend

# Blackbox Probe manuell testen
curl "http://localhost:9115/probe?target=http://nginx:80/&module=http_2xx"
```

### Grafana zeigt "No data"

- Prometheus-Targets müssen UP sein: <http://localhost:9090/targets>
- Scrape muss mindestens einmal erfolgt sein (nach ~15s)
- Dashboard-Zeitraum prüfen: Standardmäßig „Letzte 1 Stunde"
- Das Traffic-Dashboard braucht Requests, siehe [Last erzeugen](#last-erzeugen)
