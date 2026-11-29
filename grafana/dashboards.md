# Grafana-Dashboards

Diese Datei beschreibt die vier Grafana-Dashboards unter `grafana/dashboards/`, ihre Panels mit den PromQL-Abfragen und das Provisioning, über das Grafana Datenquelle und Dashboards beim Start lädt.

## Provisioning

Der Container `grafana` bindet zwei Verzeichnisse read-only ein:

| Host | Container | Inhalt |
| --- | --- | --- |
| `grafana/provisioning/` | `/etc/grafana/provisioning` | Datenquelle und Dashboard-Provider |
| `grafana/dashboards/` | `/var/lib/grafana/dashboards` | Dashboard-JSON-Dateien |

`provisioning/datasources/prometheus.yml` legt die Datenquelle `Prometheus` an. Sie hat die UID `prometheus`, zeigt auf `http://prometheus:9090`, ist Standard-Datenquelle und lässt sich in der Oberfläche nicht bearbeiten (`editable: false`). Mit `access: proxy` stellt der Grafana-Server die Anfragen an Prometheus, nicht der Browser. Deshalb funktioniert das, obwohl Prometheus auf dem Host nur an `127.0.0.1` gebunden ist.

`provisioning/dashboards/default.yml` definiert den Provider `default` vom Typ `file`:

| Einstellung | Wert | Wirkung |
| --- | --- | --- |
| `options.path` | `/var/lib/grafana/dashboards` | Grafana lädt alle JSON-Dateien aus diesem Verzeichnis |
| `folder` | `''` | die Dashboards liegen im Ordner „General“ |
| `updateIntervalSeconds` | `10` | Grafana prüft alle 10 Sekunden, ob sich eine Datei geändert hat |
| `allowUiUpdates` | `false` | provisionierte Dashboards lassen sich in der Oberfläche nicht speichern |
| `disableDeletion` | `false` | provisionierte Dashboards lassen sich in der Oberfläche löschen |

Eine geänderte JSON-Datei übernimmt Grafana ohne Neustart. Weil Grafana ein in der Oberfläche gespeichertes Dashboard bei der nächsten Dateiänderung wieder überschreiben würde, ist Speichern abgeschaltet. Wer ein Dashboard in der Oberfläche ändert, exportiert es als JSON und legt es unter `grafana/dashboards/` ab (siehe [Dashboard ändern oder hinzufügen](#dashboard-ändern-oder-hinzufügen)).

`docker-compose.yml` setzt `GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH` auf `haproxy.json`. Nach dem Login erscheint daher das Dashboard „HAProxy Backend Monitor“ als Startseite.

## Gemeinsame Einstellungen

Alle Dashboards laden sich alle 30 Sekunden neu und zeigen standardmäßig die letzte Stunde. Sie haben diese Variablen:

| Variable | Typ | Inhalt |
| --- | --- | --- |
| `datasource` | Datenquelle | alle Prometheus-Datenquellen, die Panels nutzen `${datasource}` |
| `instance` (Anzeige „HAProxy“) | Abfrage | HAProxy-Instanzen im Format `host:port`, Mehrfachauswahl mit „All“ |
| `backend` | Abfrage | HAProxy-Backends wie `api_backend`, nur die der gewählten Instanzen, Mehrfachauswahl mit „All“ |

Die Abfrage-Variablen aktualisieren ihre Werte bei jeder Änderung des Zeitraums und sortieren sie alphabetisch. Im Demo-Setup gibt es nur die Instanz `haproxy:8404`. Weitere Instanzen kommen über `config-generator/instances.txt` dazu.

Alle Dashboards tragen den Tag `haproxy-monitoring`. Oben rechts zeigt der Link „Dashboards“ die anderen Dashboards mit diesem Tag. Er übernimmt Zeitraum und Variablen, ein gewähltes Backend bleibt beim Wechsel also ausgewählt. Die HAProxy-Dashboards haben zusätzlich einen Link auf die Stats-UI.

## HAProxy Backend Monitor (`haproxy.json`)

UID `haproxy-backend-monitor`, Tags `haproxy`, `monitoring` und `haproxy-monitoring`. Die Metriken stammen aus dem Prometheus-Job `haproxy`, also vom Exporter auf `<instanz>/metrics`. Die Variable `instance` liest ihre Werte mit `label_values(haproxy_server_active, instance)`, die Variable `backend` mit `label_values(haproxy_server_active{instance=~"$instance"}, proxy)`.

Die vier Stat-Panels in der Zeile „Zusammenfassung“ fragen jeweils nur den aktuellen Wert ab (`instant`). `$sel` steht in der Tabelle für `instance=~"$instance",proxy=~"$backend"`:

| Panel | PromQL | Farbe |
| --- | --- | --- |
| Instanzen gesamt | `count(haproxy_server_active{$sel})` | blau |
| UP | `sum(haproxy_server_status{$sel,state="UP"})` | grün |
| DOWN | `count(haproxy_server_status{$sel,state="UP"} == 0) or vector(0)` | grün bei 0, rot ab 1 |
| Backends | `count(count by (proxy) (haproxy_server_active{$sel}))` | blau |

„Instanzen“ meint hier Server, nicht HAProxy-Instanzen. `haproxy_server_status` hat pro Server eine Zeitreihe je möglichem Zustand im Label `state`. Die Reihe mit `state="UP"` ist 1, wenn der Server UP ist, sonst 0. „UP“ summiert diese Werte, „DOWN“ zählt die Server, bei denen sie 0 ist. Ohne `or vector(0)` würde „DOWN“ bei null ausgefallenen Servern keinen Wert anzeigen statt 0.

Die Tabelle „Backend / Server Status“ verbindet drei Abfragen im Tabellenformat:

| Spalte | PromQL |
| --- | --- |
| Aktiv | `sum by (proxy) (haproxy_server_status{$sel,state="UP"})` |
| Gesamt | `count by (proxy) (haproxy_server_active{$sel})` |
| Verfügbar | Aktiv geteilt durch Gesamt |

Die Transformation `merge` führt die Ergebnisse über das Label `proxy` zu einer Zeile pro Backend zusammen. `organize` blendet `Time`, `__name__`, `instance` und `job` aus und benennt die Spalten um. Die Spalte „Verfügbar“ zeigt den Anteil in Prozent. Ihr Hintergrund ist rot bei 0 %, gelb darüber und grün bei 100 %. Die Farben passen damit zu jeder Serverzahl pro Backend. Ein Klick auf einen Backend-Namen öffnet das Traffic-Dashboard für dieses Backend. Die Tabelle lässt sich nach Spaltenwerten filtern.

Bei mehreren HAProxy-Instanzen mit gleichnamigen Backends addiert die Tabelle die Server aller gewählten Instanzen. Für die Sicht auf eine Instanz wählt man sie in der Variable „HAProxy“ aus.

## HAProxy Backend Registry (`haproxy-registry.json`)

UID `haproxy-backend-registry`, Tags `haproxy`, `monitoring` und `haproxy-monitoring`. Die Variablen und die vier Stat-Panels der Zeile „Zusammenfassung“ sind identisch mit dem HAProxy Backend Monitor.

In der Zeile „Backend Registry“ steht ein Stat-Panel mit dem Titel `$backend`, das Grafana für jedes ausgewählte Backend wiederholt (`repeat: backend`, untereinander). Jede Kopie fragt die Server genau dieses Backends ab:

```promql
haproxy_server_status{instance=~"$instance",proxy="$backend",state="UP"}
```

Das Panel zeigt pro Server den Namen aus `{{server}}` und den Wert als Text. Ein Value-Mapping macht aus 1 ein grünes „UP“ und aus 0 ein rotes „DOWN“. Mit „All“ entsteht so eine Liste aller 23 Backends mit dem Zustand jedes Servers. Das Menü im Panel-Kopf enthält Links auf das Traffic-Dashboard und das Blackbox-Dashboard des jeweiligen Backends.

## HAProxy Traffic (`haproxy-traffic.json`)

UID `haproxy-traffic`, Tags `haproxy`, `traffic` und `haproxy-monitoring`. Das Dashboard zeigt Requests, Fehler, Latenz und Auslastung pro Backend. Requests und Antworten kommen aus den Recording Rules in `prometheus/rules/haproxy.yml` (siehe [prometheus.md](../prometheus/prometheus.md#regeln-und-alertmanager)), alle anderen Werte direkt vom HAProxy-Exporter. `$sel` steht wieder für `instance=~"$instance",proxy=~"$backend"`.

Ohne Traffic bleiben die meisten Panels leer. Im Demo-Setup erzeugt der Lastgenerator Traffic (siehe README, Abschnitt „Last erzeugen“).

Zeile „Zusammenfassung“:

| Panel | PromQL | Farbe |
| --- | --- | --- |
| Requests/s | `sum(haproxy:backend_http_requests:rate5m{$sel})` | blau |
| 5xx-Anteil | `sum(haproxy:backend_http_responses:rate5m{$sel,code="5xx"}) / sum(haproxy:backend_http_responses:rate5m{$sel})` | grün, gelb ab 1 %, rot ab 5 % |
| Ø Antwortzeit | `avg(haproxy_backend_response_time_average_seconds{$sel} > 0)` | grün, gelb ab 0,5 s, rot ab 1 s |
| Aktive Sessions | `sum(haproxy_backend_current_sessions{$sel})` | blau |
| Queue | `sum(haproxy_backend_current_queue{$sel})` | grün, rot ab 1 |

`> 0` bei der Antwortzeit lässt Backends ohne Traffic aus dem Mittel heraus. HAProxy mittelt `response_time_average_seconds` je Backend über die letzten 1024 Requests.

Zeile „Traffic“:

| Panel | PromQL |
| --- | --- |
| Requests/s pro Backend | `haproxy:backend_http_requests:rate5m{$sel}` |
| Antworten nach Statusklasse | `sum by (code) (haproxy:backend_http_responses:rate5m{$sel})`, gestapelt |
| 5xx-Anteil pro Backend | `haproxy:backend_http_5xx:ratio5m{$sel}`, rote Fläche ab 5 % |
| Bytes/s | `sum(rate(haproxy_backend_bytes_in_total{$sel}[$__rate_interval]))` und dasselbe für `bytes_out_total` |

Die rote Fläche im 5xx-Panel markiert die Schwelle des Alerts `HAProxyBackendHigh5xxRate`.

Zeile „Latenz und Kapazität“:

| Panel | PromQL |
| --- | --- |
| Antwortzeit pro Backend | `haproxy_backend_response_time_average_seconds{$sel}` |
| Queue-Zeit pro Backend | `haproxy_backend_queue_time_average_seconds{$sel}` |
| Aktive Sessions pro Backend | `haproxy_backend_current_sessions{$sel}` |
| Queue-Länge pro Backend | `haproxy_backend_current_queue{$sel}` |

Zeile „Health-Checks“:

| Panel | PromQL |
| --- | --- |
| Fehlgeschlagene Checks pro Server | `sum by (proxy, server) (rate(haproxy_server_check_failures_total{$sel}[$__rate_interval])) > 0` |
| Statuswechsel im Zeitraum | `sum by (proxy, server) (changes(haproxy_server_status{$sel,state="UP"}[$__range])) > 0`, Tabelle |

HAProxy zählt `check_failures_total` nur, solange ein Server UP ist. Ein dauerhaft toter Server wie `reporting3` im Demo-Setup erscheint deshalb nicht im ersten Panel. Die Tabelle zählt, wie oft ein Server im gewählten Zeitraum zwischen UP und einem anderen Zustand gewechselt hat. Ab 10 Wechseln ist die Zelle rot.

Zeile „Frontend“ (alle Frontends außer `stats`):

| Panel | PromQL |
| --- | --- |
| Verbindungen/s | `sum by (proxy) (rate(haproxy_frontend_connections_total[$__rate_interval]))` |
| Abgelehnt und fehlerhaft | Rate von `haproxy_frontend_denied_connections_total` und `haproxy_frontend_request_errors_total` |
| Frontend-Antworten 4xx/5xx | `sum by (code) (rate(haproxy_frontend_http_responses_total{code=~"4xx|5xx"}[$__rate_interval]))`, gestapelt |

Die Frontend-Antworten enthalten auch Fehler, die HAProxy selbst erzeugt, etwa 503, wenn kein Server eines Backends verfügbar ist.

In den Panels „Requests/s“, „5xx-Anteil“, „Antwortzeit“ und „Aktive Sessions“ pro Backend führt ein Klick auf eine Linie zur Registry oder zum Blackbox-Dashboard dieses Backends.

## Blackbox Exporter, HTTP Probe Status (`blackbox.json`)

UID `blackbox-http`, Tags `blackbox`, `http`, `probe` und `haproxy-monitoring`. Die Metriken stammen aus dem Prometheus-Job `blackbox-http`. Dort ist ein Target ein einzelner HAProxy-Server. Das Label `instance` hat die Form `<service>-<server>`, zum Beispiel `api-api1`. Die HAProxy-Instanz und das Backend stehen in den Labels `haproxy_instance` und `haproxy_backend`.

Das Dashboard hat drei Abfrage-Variablen, jede filtert die nächste:

| Variable | Abfrage |
| --- | --- |
| `instance` („HAProxy“) | `label_values(probe_success{job="blackbox-http"}, haproxy_instance)` |
| `backend` | `label_values(probe_success{job="blackbox-http",haproxy_instance=~"$instance"}, haproxy_backend)` |
| `server` | `label_values(probe_success{job="blackbox-http",haproxy_instance=~"$instance",haproxy_backend=~"$backend"}, instance)` |

Die Namen `instance` und `backend` passen zu den HAProxy-Dashboards, deshalb bleibt die Auswahl beim Wechsel über den Link „Dashboards“ erhalten. `$sel` steht hier für `job="blackbox-http",haproxy_instance=~"$instance",haproxy_backend=~"$backend",instance=~"$server"`.

Zeile „Zusammenfassung“:

| Panel | PromQL | Einheit, Farbe |
| --- | --- | --- |
| Probes gesamt | `count(probe_success{$sel})` | blau |
| Probes UP | `sum(probe_success{$sel})` | rot bei 0, grün ab 1 |
| Probes DOWN | `count(probe_success{$sel}) - sum(probe_success{$sel})` | grün bei 0, rot ab 1 |
| Ø Antwortzeit | `avg(probe_duration_seconds{$sel})` | Sekunden, gelb ab 0,5 s, rot ab 1 s |

Im Demo-Setup sind das 69 Probes für 69 Server in 23 Backends.

Zeile „Zeitverlauf“:

| Panel | PromQL | Legende |
| --- | --- | --- |
| Probe-Dauer pro Server | `probe_duration_seconds{$sel}` | `{{instance}}` |
| Probe-Ergebnis pro Server (1=UP, 0=DOWN) | `probe_success{$sel}` | `{{instance}}`, Werte als „UP“ und „DOWN“ |

Zeile „HTTP Probe Phasen“:

| Panel | PromQL | Legende |
| --- | --- | --- |
| Ø HTTP Probe-Dauer nach Phase | `avg by (phase) (probe_http_duration_seconds{$sel})` | `{{phase}}` |

`probe_http_duration_seconds` teilt die Dauer einer Probe in Phasen wie Verbindungsaufbau, Verarbeitung und Übertragung auf. Das Panel mittelt jede Phase über alle ausgewählten Server.

Die Probes nutzen das Modul `http_2xx` aus `blackbox/blackbox.yml`. Es schickt `GET`, folgt Redirects, akzeptiert HTTP/1.1 und HTTP/2.0 und wertet nur 2xx-Antworten als Erfolg. Der Timeout liegt bei 10 Sekunden.

## Dashboard ändern oder hinzufügen

1. Das Dashboard in Grafana bearbeiten und über „Export“ als JSON speichern, oder die JSON-Datei direkt bearbeiten. Speichern in Grafana selbst ist abgeschaltet (`allowUiUpdates: false`).
2. Die Datei unter `grafana/dashboards/` ablegen. Neue Dashboards brauchen eine eigene `uid` und den Tag `haproxy-monitoring`, damit sie im Link „Dashboards“ erscheinen.
3. Innerhalb von 10 Sekunden lädt Grafana die Datei neu, ein Neustart ist nicht nötig.

Panels sollten die Datenquelle über `${datasource}` ansprechen und nach `instance` und `backend` filtern, so wie die vorhandenen Dashboards.
