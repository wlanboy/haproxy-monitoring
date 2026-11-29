# HAProxy Monitoring Stack

Vollständiger Monitoring-Stack für HAProxy mit Prometheus, Grafana und Blackbox Exporter. Das Setup simuliert eine Microservice-Landschaft mit 23 HAProxy-Backends, die alle über einen internen nginx-Container bedient werden. Drei Grafana-Dashboards zeigen HAProxy-Metriken, Backend-Erreichbarkeit per Blackbox-Probing sowie eine Backend-Registry.

## Architektur

```text
                  ┌────────────────────────────────────────────────┐
                  │             Docker Compose Stack               │
                  │                                                │
  :8080 ─────────►│  HAProxy 3.x (non-root, unprivileged Port)     │
  :8404 ──────────│  ├── :8404/stats   → Stats-UI                  │
                  │  └── :8404/metrics → Prometheus-Exporter       │
                  │          │                          │          │
                  │          │                          ▼          │
                  │          │               nginx (intern :80)    │
                  │          │               └── Demo-Backend      │
                  │          │               für alle 23 Backends  │
                  │          ▼                                     │
                  │  haproxy-config-generator (Sidecar, alle 60s)  │
                  │  └── liest haproxy:8404/stats;csv und          │
                  │      schreibt Prometheus file_sd-Targets       │
                  │          │                                     │
                  │          ▼                                     │
                  │  Prometheus :9090                              │
                  │  ├── scrape: haproxy:8404/metrics (15s)        │
                  │  └── scrape: blackbox:9115 (file_sd, dynamisch)│
                  │          │                                     │
                  │          ▼                                     │
                  │  Blackbox Exporter :9115                       │
                  │  └── http_2xx Probing                          │
                  │          │                                     │
                  │          ▼                                     │
  :3000 ──────────│  Grafana                                       │
                  │  ├── Dashboard: HAProxy Backend Monitor        │
                  │  ├── Dashboard: Blackbox Exporter              │
                  │  └── Dashboard: HAProxy Registry               │
                  └────────────────────────────────────────────────┘

  HAProxy Backends (alle zeigen intern auf nginx:80):
  ├── gitea_backend       ├── api_backend        ├── auth_backend
  ├── users_backend       ├── orders_backend     ├── payments_backend
  ├── inventory_backend   ├── notifications_backend ├── search_backend
  ├── reporting_backend   ├── logging_backend    ├── config_backend
  ├── gateway_backend     ├── scheduler_backend  ├── cache_backend
  ├── media_backend       ├── mail_backend       ├── webhook_backend
  ├── audit_backend       ├── metrics_backend    ├── session_backend
  └── gmk8090_backend / gmk9443_backend
```

## Voraussetzungen

- Docker Engine ≥ 24
- Docker Compose ≥ 2.x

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

Das Script legt beim ersten Lauf `config-generator/.env` an (Stats-Auth-Credentials
passend zu `haproxy/haproxy.cfg`), baut das `haproxy-config-generator`-Image und
startet den Stack per `docker compose up -d`. Alternativ manuell:

```bash
cp config-generator/.env.example config-generator/.env   # einmalig, Credentials eintragen
docker compose up -d
```

Alle Container starten nacheinander. Der erste vollständige Prometheus-Scrape erfolgt nach ca. 15 Sekunden.

### 3. Verfügbarkeit prüfen

```bash
docker compose ps
```

Erwartete Ausgabe:

```text
NAME                      STATUS          PORTS
nginx                     Up
haproxy                   Up (healthy)    0.0.0.0:8080->8080/tcp, 0.0.0.0:8404->8404/tcp
haproxy-config-generator  Up
blackbox                  Up              127.0.0.1:9115->9115/tcp
prometheus                Up              127.0.0.1:9090->9090/tcp
grafana                   Up              0.0.0.0:3000->3000/tcp
```

### 4. HAProxy Stats-UI öffnen

Öffne im Browser: **<http://localhost:8404/stats>**

Der Browser fragt nach Zugangsdaten (`stats auth` in `haproxy.cfg`): **stats / statssecret**.

Alle 23 Backends sind sofort sichtbar. Da alle Server auf `nginx:80` zeigen, sollten sie den Status **grün/UP** haben.

### 5. Prometheus prüfen

Öffne: **<http://localhost:9090/targets>**

Zwei Job-Gruppen müssen den Status **UP** haben:

- `haproxy` scrapt HAProxy-Metriken direkt
- `blackbox-http` hat 69 Probing-Targets, eins pro Server (23 Backends × 3 Server)

Testabfragen:

```promql
# Anzahl aktiver Server pro Backend im Status UP (hier 3, 0 = Backend komplett DOWN)
haproxy_backend_active_servers

# Blackbox HTTP-Erreichbarkeit (1 = OK, 0 = Fehler)
probe_success
```

### 6. Grafana Dashboards öffnen

Öffne: **<http://localhost:3000>**

Anmeldedaten: `admin` / `admin` (bitte nach dem ersten Login ändern)

| Dashboard | Inhalt |
| --- | --- |
| **HAProxy Backend Monitor** | Zähler für Server UP/DOWN und Tabelle mit aktiven Servern pro Backend als Ampel |
| **Blackbox Exporter** | HTTP-Erreichbarkeit und Latenzen aller 69 Server (23 Services) |
| **HAProxy Registry** | Zustand jedes Servers, ein Panel pro Backend |

Panels, PromQL-Abfragen und Provisioning der Dashboards beschreibt [grafana/dashboards.md](grafana/dashboards.md).

### 7. Passwort ändern (empfohlen)

In Grafana: **Avatar oben rechts → Profile → Change Password**

Oder vorab in `docker-compose.yml`:

```yaml
environment:
  - GF_SECURITY_ADMIN_PASSWORD=MeinSicheresPasswort
```

---

## Dienste und Ports

| Dienst | Port | URL | Zugang |
| --- | --- | --- | --- |
| Grafana | 3000 | <http://localhost:3000> | admin / admin |
| Prometheus | 9090 | <http://localhost:9090> | ohne Login |
| Blackbox Exporter UI | 9115 | <http://localhost:9115> | ohne Login |
| Blackbox Exporter Metrics | 9115 | <http://localhost:9115/metrics> | ohne Login |
| HAProxy Stats-UI | 8404 | <http://localhost:8404/stats> | stats / statssecret |
| HAProxy Prometheus-Metrics | 8404 | <http://localhost:8404/metrics> | ohne Login |
| HAProxy Proxy | 8080 | <http://localhost:8080> | ohne Login |

Prometheus (9090) und Blackbox Exporter (9115) sind nur an `127.0.0.1` gebunden. Beide sind ohne Login erreichbar. Über `/probe?target=…` würde der Blackbox Exporter beliebige URLs aus dem Docker-Netz abrufen. Prometheus gibt alle gesammelten Metriken und die Ziel-Liste preis. Von einem anderen Rechner aus geht der Zugriff per SSH-Tunnel, z. B. `ssh -L 9090:localhost:9090 <host>`.

## HAProxy-Konfiguration

Die Konfiguration verteilt sich auf vier Dateien unter [haproxy/](haproxy/). Von Hand gepflegt werden `backends.yml` (Backends, Server, Hosts) und `haproxy.cfg` (`global`, `defaults`, Stats-Frontend und HTTP-Frontend). [scripts/generate_haproxy.py](scripts/generate_haproxy.py) erzeugt aus `backends.yml` die Dateien `backends.cfg` und `hosts.map`. Das Frontend auf Port 8080 wählt das Backend über den Host-Header, im Demo-Setup gibt es 23 Backends mit je 3 Servern auf `nginx:80`.

Frontends, Health-Checks, Stats-Seite und die Felder von `backends.yml` erklärt [haproxy/haproxy.md](haproxy/haproxy.md).

## Neues Backend hinzufügen

1. Einen Eintrag in `haproxy/backends.yml` ergänzen.
2. `uv run scripts/generate_haproxy.py` ausführen.
3. HAProxy mit `docker compose kill -s HUP haproxy` ohne Unterbrechung neu laden.

Die Felder und Prüfungen des Generators stehen in [haproxy/haproxy.md](haproxy/haproxy.md#backend-hinzufügen).

Das Blackbox-Target für Prometheus muss **nicht** manuell gepflegt werden.
Der Sidecar `haproxy-config-generator` liest alle 60 Sekunden alle Backends
und deren Server-Adresse direkt aus dem HAProxy-Stats-CSV-Endpunkt
(`http://haproxy:8404/stats;csv`) aus und schreibt sie als
[file_sd-Target-Datei](https://prometheus.io/docs/guides/file-sd/) nach
`prometheus_targets:/haproxy_backends.json`, allerdings nur, wenn sich die
Zielliste geändert hat. Prometheus liest diese Datei
über `file_sd_configs` und übernimmt neue Targets anhand von
`refresh_interval: 30s` ohne Reload.

Der Generator erkennt das neue Backend beim nächsten
Durchlauf (spätestens nach 60s, einstellbar über `INTERVAL` in
`config-generator/.env`) und schreibt die Zielliste neu. Im Log steht dann
z. B. `Zielliste geändert (+1/-0)`. Prometheus übernimmt die Datei innerhalb
von weiteren 30s.

## Logs anzeigen

```bash
# Alle Container
docker compose logs -f

# Einzelner Container
docker compose logs -f haproxy
docker compose logs -f prometheus
docker compose logs -f blackbox
docker compose logs -f grafana
```

## Troubleshooting

### Generator startet nicht oder schreibt keine Targets

```bash
docker compose logs haproxy-config-generator
```

- `Authentifizierung ... fehlgeschlagen (HTTP 401)`: `HAPROXY_STATS_USER`/
  `HAPROXY_STATS_PASSWORD` in `config-generator/.env` passen nicht zu
  `stats auth` in `haproxy.cfg`.
- `Schreiben von /output/haproxy_backends.json fehlgeschlagen: [Errno 13] Permission denied`:
  Das Volume `prometheus_targets` stammt noch aus der Zeit, als der Generator als
  root lief. Seit er als UID 10001 läuft, gehört ihm ein bereits vorhandenes Volume
  nicht. Einmalig umstellen:

  ```bash
  docker compose run --rm --no-deps --user root --entrypoint chown \
      haproxy-config-generator -R 10001:10001 /output
  docker compose restart haproxy-config-generator
  ```

  Alternativ das Volume löschen (es enthält nur generierte Daten):
  `docker compose down` und danach `docker volume rm haproxy-monitoring_prometheus_targets`.
- Der Generator wartet, bis HAProxy `healthy` ist (Healthcheck auf
  `http://127.0.0.1:8404/healthz`, siehe `monitor-uri` in `haproxy.cfg`).
  Fällt HAProxy später aus, behält er die zuletzt geschriebenen Targets und
  versucht es im nächsten Durchlauf erneut.

### Backend bleibt rot / DOWN

```bash
# HAProxy-Logs prüfen
docker compose logs haproxy

# Health-Check manuell aus dem Container testen
docker compose exec haproxy wget -qO- http://nginx:80/
```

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
