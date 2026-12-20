# Blackbox Exporter

Diese Datei beschreibt den Blackbox Exporter, also das Modul `http_2xx` in `blackbox/blackbox.yml`, die Anbindung an Prometheus und die Metriken, die daraus entstehen.

## Betrieb

| Eigenschaft | Wert |
| --- | --- |
| Image | `prom/blackbox-exporter:latest`, Benutzer `nobody`, `read_only: true` |
| Port | `127.0.0.1:9115`, nur lokal, kein Login |
| Konfiguration | `blackbox/blackbox.yml` unter `/etc/blackbox_exporter/config.yml` |

Der Exporter prüft jeden Server von außen, so wie ein Client ihn sieht. Er ergänzt die HAProxy-Metriken, die nur den Blick des Load Balancers zeigen. Fällt ein Server aus, zeigen beide Quellen ihn, bei einem Fehler zwischen Prometheus und HAProxy bleibt nur das Probing übrig.

Der Port ist nur an `127.0.0.1` gebunden, weil `/probe?target=…` sonst beliebige URLs aus dem Docker-Netz abrufen würde (SSRF).

## Modul http_2xx

```yaml
modules:
  http_2xx:
    prober: http
    timeout: 10s
    http:
      valid_http_versions: ["HTTP/1.1", "HTTP/2.0"]
      valid_status_codes: []  # 2xx
      method: GET
      follow_redirects: true
      preferred_ip_protocol: "ip4"
```

| Einstellung | Wirkung |
| --- | --- |
| `timeout: 10s` | nach 10 Sekunden gilt die Probe als fehlgeschlagen. Der Wert liegt unter dem Scrape-Timeout in Prometheus |
| `valid_status_codes: []` | leer heißt: jeder 2xx-Status ist Erfolg |
| `follow_redirects: true` | 3xx werden verfolgt, das Endergebnis zählt |
| `preferred_ip_protocol: ip4` | im Docker-Netz gibt es kein IPv6, das spart den Fallback |

ICMP-Probes sind nicht eingerichtet. Sie bräuchten die Capability `NET_RAW`, die der Stack bewusst entfernt.

## Anbindung an Prometheus

Der Job `blackbox-http` in `prometheus/prometheus.yml` liest die Ziele aus `haproxy_backends.json`, die der [config-generator](../config-generator/README.md) schreibt. Per `relabel_configs` wird die Server-Adresse zum Parameter `target`, der Scrape geht an `blackbox:9115/probe`. Der `instance`-Label lautet `<service>-<haproxy_server>`. Details stehen in [prometheus.md](../prometheus/prometheus.md#job-blackbox-http).

Im Demo-Setup gibt es 69 Targets, 23 Backends mit je 3 Servern.

## Wichtige Metriken

| Metrik | Bedeutung |
| --- | --- |
| `probe_success` | 1 bei Erfolg, 0 bei Fehler |
| `probe_http_status_code` | HTTP-Status der letzten Antwort |
| `probe_duration_seconds` | Gesamtdauer der Probe |
| `probe_http_duration_seconds{phase}` | Dauer je Phase (resolve, connect, processing, transfer) |

Alert-Regeln dazu: `BlackboxProbeFailed` (Probe seit 2 Minuten fehlgeschlagen) und `BlackboxTargetsMissing` (keine Targets mehr da). Das Dashboard **Blackbox Exporter** steht in [grafana/dashboards.md](../grafana/dashboards.md).

## Prüfen

```bash
# Probe von Hand auslösen
curl "http://localhost:9115/probe?target=http://nginx:80/&module=http_2xx"

# Mit Details zur Probe
curl "http://localhost:9115/probe?target=http://nginx:80/&module=http_2xx&debug=true"
```

Die Probe läuft im Container, deshalb lösen `nginx` und andere Dienstnamen auf. Von der Weboberfläche unter <http://localhost:9115> sind die letzten Probes mit Debug-Log abrufbar.

## Neues Modul ergänzen

Ein weiteres Modul (etwa `http_post` oder `tcp_connect`) unter `modules:` eintragen und in `prometheus.yml` über `params: module: [...]` oder einen eigenen Job verwenden. Danach `docker compose restart blackbox` und Prometheus neu laden.
