# Stack, Compose und Start

Diese Datei beschreibt, wie `docker-compose.yml`, `start.sh` und `.env` den Stack zusammensetzen. Sie behandelt Dienste, Abhängigkeiten, Volumes, Netzwerk, Zugangsdaten und die gemeinsame Härtung der Container.

## Dienste

| Dienst | Image | Port auf dem Host | Doku |
| --- | --- | --- | --- |
| `nginx` | `nginx:alpine` | keiner | [nginx/nginx.md](nginx/nginx.md) |
| `haproxy` | `haproxy:3.3-alpine` | 8080, 8404 | [haproxy/haproxy.md](haproxy/haproxy.md) |
| `blackbox` | `prom/blackbox-exporter` | 127.0.0.1:9115 | [blackbox/blackbox.md](blackbox/blackbox.md) |
| `haproxy-config-generator` | gebaut aus `config-generator/` | keiner | [config-generator/README.md](config-generator/README.md) |
| `prometheus` | `prom/prometheus` | 127.0.0.1:9090 | [prometheus/prometheus.md](prometheus/prometheus.md) |
| `alertmanager` | `prom/alertmanager` | 127.0.0.1:9093 | [alertmanager/alertmanager.md](alertmanager/alertmanager.md) |
| `grafana` | `grafana/grafana` | 3000 | [grafana/dashboards.md](grafana/dashboards.md) |
| `loadgen` (Profil `load`) | `curlimages/curl` | keiner | [loadgen/loadgen.md](loadgen/loadgen.md) |

Prometheus, Alertmanager und Blackbox Exporter haben keinen Login und sind deshalb nur an `127.0.0.1` gebunden.

## Startreihenfolge

```text
nginx ──► haproxy (healthy) ──► haproxy-config-generator
                           └──► loadgen
prometheus (healthy) ──► grafana
```

- `haproxy` startet nach `nginx`. Sein Healthcheck ruft `/healthz` im Stats-Frontend auf.
- Der Generator und `loadgen` warten mit `condition: service_healthy`, bis HAProxy antwortet.
- `grafana` wartet auf einen gesunden Prometheus (`/-/ready`).
- Prometheus liest die Target-Datei des Generators. Fehlt sie beim ersten Scrape noch, holt er sie nach, sobald sie da ist (`refresh_interval: 30s`).

Prometheus hat nach etwa 15 Sekunden den ersten vollständigen Scrape, die Blackbox-Targets erscheinen bis zu einer Minute später.

## Healthchecks

| Dienst | Prüfung | Intervall |
| --- | --- | --- |
| `haproxy` | `wget http://127.0.0.1:8404/healthz` | 10 s, `start_interval: 1s` |
| `prometheus` | `wget http://127.0.0.1:9090/-/ready` | 10 s |
| `alertmanager` | `wget http://127.0.0.1:9093/-/ready` | 10 s |
| `grafana` | `wget http://127.0.0.1:3000/api/health` | 10 s, `start_period: 60s` |

`start_interval: 1s` lässt Compose während der Startphase jede Sekunde prüfen. Abhängige Dienste starten so früh.

## Volumes

| Volume | Inhalt | Eingebunden in |
| --- | --- | --- |
| `prometheus_data` | Zeitreihen, Aufbewahrung 30 Tage | `prometheus` |
| `prometheus_targets` | vom Generator geschriebene Targets | `haproxy-config-generator` (schreibend), `prometheus` (lesend) |
| `alertmanager_data` | Silences und Notification-Log | `alertmanager` |
| `grafana_data` | Grafana-Datenbank, Benutzer, Passwort | `grafana` |

Konfigurationsdateien aus dem Repo sind read-only eingebunden. Änderungen daran greifen nach einem Reload oder Neustart des jeweiligen Dienstes.

`docker compose down` behält die Volumes. `docker compose down -v` löscht sie und setzt den Stack komplett zurück, inklusive Grafana-Passwort.

## Netzwerk

Alle Dienste hängen im Bridge-Netz `monitoring` und erreichen sich über den Dienstnamen, etwa `http://prometheus:9090`. Nach außen gehen nur die Ports aus der Tabelle oben. Eine Anbindung an das Internet braucht der Stack nicht.

## Härtung

Alle Dienste erben über den YAML-Anker `x-hardening`:

```yaml
cap_drop: [ALL]
security_opt: [no-new-privileges:true]
```

Zusätzlich gilt je nach Dienst:

| Maßnahme | Dienste |
| --- | --- |
| `read_only: true` | `blackbox`, `haproxy-config-generator`, `alertmanager`, `loadgen` |
| Benutzer ohne root | `haproxy` (`haproxy`), `blackbox` (`nobody`), Generator (UID 10001) |
| Capabilities zurück | nur `nginx`: `CHOWN`, `SETUID`, `SETGID`, `NET_BIND_SERVICE` |

## Zugangsdaten: .env und start.sh

`start.sh` richtet den Stack ein:

1. Es legt `.env` aus `.env.example` an, wenn sie fehlt. Beide Passwörter sind 32 Hex-Zeichen aus `/dev/urandom`, die Datei bekommt Modus `600`. Eine vorhandene `.env` fasst es nicht an.
2. Es baut das Image des Generators (`docker compose build`).
3. Es startet den Stack mit `docker compose up -d` und zeigt `docker compose ps`.

Die Passwörter gibt das Skript nur beim Anlegen einmal aus.

| Variable | Zweck | Standard |
| --- | --- | --- |
| `HAPROXY_STATS_USER` | Basic Auth der Stats-Seite | `stats` |
| `HAPROXY_STATS_PASSWORD` | Passwort dazu, Pflicht | leer |
| `GRAFANA_ADMIN_USER` | Grafana-Admin | `admin` |
| `GRAFANA_ADMIN_PASSWORD` | Passwort dazu, Pflicht | leer |
| `LOAD_CONCURRENCY`, `LOAD_PAUSE` | Lastgenerator, optional | 4 und 0.2 |

Fehlt ein Pflichtpasswort, bricht `docker compose` mit einer Meldung ab. Grafana übernimmt sein Passwort nur beim ersten Start mit leerem Volume, wie man es später ändert, steht im [README](README.md#7-passwörter-ändern). `.env` steht in `.gitignore`.

## Betrieb

```bash
docker compose ps                         # Status
docker compose logs -f <dienst>           # Logs
docker compose up -d                      # Änderungen an .env oder Compose übernehmen
docker compose down                       # beenden, Daten bleiben
docker compose down -v                    # beenden und alle Daten löschen
```

Konfiguration neu laden ohne Neustart:

| Dienst | Befehl |
| --- | --- |
| HAProxy | `docker compose kill -s HUP haproxy` |
| Alertmanager | `docker compose kill -s HUP alertmanager` |
| Prometheus | `docker compose kill -s HUP prometheus` |
