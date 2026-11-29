# prometheus.yml

Konfiguration des Prometheus-Servers für diesen Stack. Sie definiert zwei Scrape-Jobs. Der Job `haproxy` liest die Metriken des nativen Prometheus-Exporters jeder HAProxy-Instanz, der Job `blackbox-http` prüft jeden HAProxy-Backend-Server über den Blackbox Exporter per HTTP auf eine 2xx-Antwort. Dazu kommen Recording- und Alert-Regeln aus `prometheus/rules/`, ausgelöste Alerts schickt Prometheus an den Alertmanager.

## global

```yaml
scrape_interval: 15s
evaluation_interval: 15s
```

Prometheus scrapt alle Targets alle 15 Sekunden und wertet die Regeln im selben Takt aus.

## Regeln und Alertmanager

```yaml
rule_files:
  - /etc/prometheus/rules/*.yml

alerting:
  alertmanagers:
    - static_configs:
        - targets: ['alertmanager:9093']
```

`docker-compose.yml` bindet `prometheus/rules/` read-only unter `/etc/prometheus/rules` ein. Prometheus liest die Regeln beim Start. Nach einer Änderung lädt `docker compose kill -s HUP prometheus` sie neu.

`rules/haproxy.yml` enthält vier Recording Rules. Das Traffic-Dashboard und die Alerts nutzen sie, damit Prometheus die Raten nur einmal berechnet:

| Regel | Inhalt |
| --- | --- |
| `haproxy:backend_http_requests:rate5m` | Requests pro Sekunde je Instanz und Backend, Mittel über 5 Minuten |
| `haproxy:backend_http_responses:rate5m` | Antworten pro Sekunde je Instanz, Backend und Statusklasse (`code`) |
| `haproxy:backend_http_5xx:ratio5m` | Anteil der 5xx-Antworten je Backend, 0 bis 1. Ohne Traffic gibt es keinen Wert. |
| `haproxy:backend_servers_up:ratio` | Anteil der Server je Backend, die UP sind |

Alerts:

| Alert | Bedingung | Dauer | Severity |
| --- | --- | --- | --- |
| `HAProxyBackendDown` | `haproxy_backend_active_servers == 0` | 1m | critical |
| `HAProxyBackendDegraded` | mindestens ein Server aktiv, aber nicht alle UP | 5m | warning |
| `HAProxyServerDown` | `haproxy_server_status{state="DOWN"} == 1` | 2m | warning |
| `HAProxyBackendHigh5xxRate` | 5xx-Anteil über 5 % bei mehr als 0,1 Requests/s | 5m | warning |
| `BlackboxProbeFailed` | `probe_success == 0` | 2m | warning |
| `BlackboxTargetsMissing` | keine `probe_success`-Reihe mehr, etwa weil der Generator keine Targets geschrieben hat | 5m | warning |
| `ScrapeTargetDown` | `up == 0` | 2m | critical |

`HAProxyServerDown` prüft nur den Zustand DOWN. Ein Server, den jemand per `scripts/chaos.sh` oder Runtime-API in MAINT oder DRAIN setzt, löst diesen Alert nicht aus. `HAProxyBackendDegraded` greift dagegen auch bei Wartung, weil dann weniger Server Traffic annehmen. Die Mindestrate beim 5xx-Alert verhindert, dass eine einzelne fehlgeschlagene Anfrage auf einem fast ungenutzten Backend 100 % ergibt.

Im Demo-Setup feuern einige Alerts dauerhaft, weil `haproxy/backends.yml` absichtlich defekte Server enthält (siehe README, Abschnitt „Demo-Backends“).

Den Versand übernimmt der Alertmanager mit der Konfiguration aus `alertmanager/alertmanager.yml`. Er gruppiert nach `alertname`, `instance` und `proxy`. Feuert `HAProxyBackendDown`, unterdrückt er für dasselbe Backend `HAProxyBackendDegraded` und `HAProxyServerDown`. Es ist kein Empfänger eingetragen, die Alerts erscheinen nur in der Oberfläche unter <http://localhost:9093>. Beispiele für Webhook und E-Mail stehen als Kommentar in der Datei.

### Regeln testen

`prometheus/tests/haproxy_test.yml` enthält Unit-Tests für die Regeln. Sie laufen mit `promtool` aus dem Prometheus-Image:

```bash
docker run --rm -v "$PWD/prometheus:/etc/prometheus:ro" --entrypoint promtool \
  prom/prometheus:latest test rules /etc/prometheus/tests/haproxy_test.yml
```

Die Syntax von Konfiguration und Regeln prüft `promtool check config`:

```bash
docker run --rm -v "$PWD/prometheus:/etc/prometheus:ro" --entrypoint promtool \
  prom/prometheus:latest check config /etc/prometheus/prometheus.yml
```

Die Warnungen über fehlende `targets/*.json` sind dabei normal, die Dateien entstehen erst im Volume des Generators.

## job: haproxy

```yaml
- job_name: 'haproxy'
  file_sd_configs:
    - files:
        - /etc/prometheus/targets/haproxy_instances.json
      refresh_interval: 30s
```

Die Instanzen stehen in `config-generator/instances.txt`, im Demo-Setup nur `haproxy:8404`. Der Generator schreibt daraus `haproxy_instances.json` mit einer Gruppe pro Instanz und setzt die Labels `__scheme__` und `__metrics_path__`. Prometheus scrapt damit z. B. `http://haproxy:8404/metrics`, den nativen Prometheus-Exporter von HAProxy (`http-request use-service prometheus-exporter` in `haproxy.cfg`). Er liefert Metriken wie `haproxy_backend_active_servers`, Sessions und Traffic für alle Backends einer Instanz auf einmal. Das Label `instance` hat die Form `host:port` und unterscheidet die Instanzen in den Dashboards.

## job: blackbox-http

```yaml
- job_name: 'blackbox-http'
  metrics_path: /probe
  params:
    module: [http_2xx]
  file_sd_configs:
    - files:
        - /etc/prometheus/targets/haproxy_backends.json
      refresh_interval: 30s
  relabel_configs:
    - source_labels: [__address__]
      target_label: __param_target
    - source_labels: [service, haproxy_server]
      separator: "-"
      target_label: instance
    - target_label: __address__
      replacement: blackbox:9115
```

Nutzt das Blackbox-Exporter-Pattern für aktives HTTP-Probing statt eines statischen Targets:

- **`file_sd_configs`**: Die Zielliste wird nicht fest eingetragen, sondern aus `/etc/prometheus/targets/haproxy_backends.json` gelesen (Docker-Volume `prometheus_targets`). Diese Datei schreibt der Sidecar `haproxy-config-generator` aus dem HAProxy-Stats-CSV, beim Start und danach alle 60s, sofern sich die Zielliste geändert hat. Prometheus ist nicht an den Generator gekoppelt: Fehlt die Datei beim Start noch, bleibt der Job leer, bis sie da ist. `refresh_interval: 30s` sorgt dafür, dass Prometheus Änderungen an der Datei automatisch übernimmt, ganz ohne Reload.
- **`params.module: [http_2xx]`**: Jeder Scrape ruft den Blackbox Exporter mit dem `http_2xx`-Modul auf (aus `blackbox/blackbox.yml`), das prüft, ob die Ziel-URL mit einem 2xx-Statuscode antwortet.
- **`relabel_configs`** (in Reihenfolge wichtig, da Prometheus die Werte sequenziell umschreibt):
  1. `__address__` → `__param_target`: Die eigentliche Backend-URL aus der file_sd-Datei wird als `target`-Query-Parameter an den Blackbox-Probe-Request angehängt (`/probe?target=<url>`).
  2. `service` + `haproxy_server` → `instance`: Baut aus den Labels der file_sd-Datei einen sprechenden `instance`-Label-Wert (z. B. `api-api1`; der Generator entfernt das Suffix `_backend` aus dem Backend-Namen), damit Dashboards die Probe-Ergebnisse einem konkreten Backend/Server zuordnen können. Die HAProxy-Instanz steht im Label `haproxy_instance`, das Prometheus unverändert aus der Datei übernimmt.
  3. `__address__` → `blackbox:9115`: Überschreibt die Scrape-Adresse zuletzt auf den Blackbox-Exporter selbst. Prometheus scrapt also nicht das Backend direkt, sondern lässt Blackbox stellvertretend proben und liest dessen Ergebnis (`probe_success`, `probe_duration_seconds`, …).

Damit entsteht pro registriertem Server automatisch ein Probing-Target, ohne dass `prometheus.yml` bei neuen Backends angefasst werden muss.
