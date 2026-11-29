# Grafana-Dashboards

Diese Datei beschreibt die drei Grafana-Dashboards unter `grafana/dashboards/`, ihre Panels mit den PromQL-Abfragen und das Provisioning, über das Grafana Datenquelle und Dashboards beim Start lädt.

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
| `allowUiUpdates` | `true` | Änderungen lassen sich in der Oberfläche speichern |
| `disableDeletion` | `false` | provisionierte Dashboards lassen sich in der Oberfläche löschen |

Eine geänderte JSON-Datei übernimmt Grafana also ohne Neustart. Ein Dashboard, das in der Oberfläche bearbeitet wurde, überschreibt Grafana wieder, sobald sich die Datei ändert. Dauerhafte Änderungen gehören deshalb in die JSON-Datei.

`docker-compose.yml` setzt `GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH` auf `haproxy.json`. Nach dem Login erscheint daher das Dashboard „HAProxy Backend Monitor“ als Startseite.

## Gemeinsame Einstellungen

Alle drei Dashboards laden sich alle 30 Sekunden neu und zeigen standardmäßig die letzte Stunde. Sie haben zwei Variablen:

| Variable | Typ | Inhalt |
| --- | --- | --- |
| `datasource` | Datenquelle | alle Prometheus-Datenquellen, die Panels nutzen `${datasource}` |
| `backend` | Abfrage | Mehrfachauswahl mit „All“, Werte siehe die einzelnen Dashboards |

Die Variable `backend` aktualisiert ihre Werte bei jeder Änderung des Zeitraums und sortiert sie alphabetisch.

## HAProxy Backend Monitor (`haproxy.json`)

UID `haproxy-backend-monitor`, Tags `haproxy` und `monitoring`. Die Metriken stammen aus dem Prometheus-Job `haproxy`, also vom Exporter auf `haproxy:8404/metrics`. Die Variable `backend` liest ihre Werte mit `label_values(haproxy_server_active, proxy)`, das sind die Namen der HAProxy-Backends wie `api_backend`.

Die vier Stat-Panels in der Zeile „Zusammenfassung“ fragen jeweils nur den aktuellen Wert ab (`instant`):

| Panel | PromQL | Farbe |
| --- | --- | --- |
| Instanzen gesamt | `count(haproxy_server_active{proxy=~"$backend"})` | blau |
| UP | `sum(haproxy_server_status{proxy=~"$backend",state="UP"})` | grün |
| DOWN | `count(haproxy_server_status{proxy=~"$backend",state="UP"} == 0) or vector(0)` | grün bei 0, rot ab 1 |
| Backends | `count(count by (proxy) (haproxy_server_active{proxy=~"$backend"}))` | blau |

`haproxy_server_status` hat pro Server eine Zeitreihe je möglichem Zustand im Label `state`. Die Reihe mit `state="UP"` ist 1, wenn der Server UP ist, sonst 0. „UP“ summiert diese Werte, „DOWN“ zählt die Server, bei denen sie 0 ist. Ohne `or vector(0)` würde „DOWN“ bei null ausgefallenen Servern keinen Wert anzeigen statt 0.

Die Tabelle „Backend / Server Status“ verbindet zwei Abfragen im Tabellenformat:

| Spalte | PromQL |
| --- | --- |
| Aktiv | `sum by (proxy) (haproxy_server_status{proxy=~"$backend",state="UP"})` |
| Gesamt | `count by (proxy) (haproxy_server_active{proxy=~"$backend"})` |

Die Transformation `merge` führt beide Ergebnisse über das Label `proxy` zu einer Zeile pro Backend zusammen. `organize` blendet `Time`, `__name__`, `instance` und `job` aus und benennt die Spalten in „Backend“, „Aktiv“ und „Gesamt“ um. Die Spalte „Aktiv“ hat einen farbigen Hintergrund nach festen Schwellen. Bei 0 aktiven Servern ist sie rot, bei 1 oder 2 gelb und ab 3 grün. Die Schwellen passen zu den drei Servern pro Backend im Demo-Setup. Die Tabelle lässt sich nach Spaltenwerten filtern.

## HAProxy Backend Registry (`haproxy-registry.json`)

UID `haproxy-backend-registry`, Tags `haproxy` und `monitoring`. Die Variable `backend` und die vier Stat-Panels der Zeile „Zusammenfassung“ sind identisch mit dem HAProxy Backend Monitor.

In der Zeile „Backend Registry“ steht ein Stat-Panel mit dem Titel `$backend`, das Grafana für jedes ausgewählte Backend wiederholt (`repeat: backend`, untereinander). Jede Kopie fragt die Server genau dieses Backends ab:

```promql
haproxy_server_status{proxy="$backend",state="UP"}
```

Das Panel zeigt pro Server den Namen aus `{{server}}` und den Wert als Text. Ein Value-Mapping macht aus 1 ein grünes „UP“ und aus 0 ein rotes „DOWN“. Mit „All“ entsteht so eine Liste aller 23 Backends mit dem Zustand jedes Servers.

## Blackbox Exporter, HTTP Probe Status (`blackbox.json`)

UID `blackbox-http`, Tags `blackbox`, `http` und `probe`. Die Metriken stammen aus dem Prometheus-Job `blackbox-http`. Dort ist ein Target ein einzelner HAProxy-Server, das Label `instance` hat die Form `<service>-<server>`, zum Beispiel `api-api1`. Die Variable `backend` liest ihre Werte mit `label_values(probe_success{job="blackbox-http"}, instance)` und enthält damit Server, keine Backends.

Zeile „Zusammenfassung“:

| Panel | PromQL | Einheit, Farbe |
| --- | --- | --- |
| Services gesamt | `count(probe_success{job="blackbox-http",instance=~"$backend"})` | blau |
| Services UP | `sum(probe_success{job="blackbox-http",instance=~"$backend"})` | rot bei 0, grün ab 1 |
| Services DOWN | `count(probe_success{job="blackbox-http",instance=~"$backend"}) - sum(probe_success{job="blackbox-http",instance=~"$backend"})` | grün bei 0, rot ab 1 |
| Ø Antwortzeit | `avg(probe_duration_seconds{job="blackbox-http",instance=~"$backend"})` | Sekunden, gelb ab 0,5 s, rot ab 1 s |

Obwohl die Titel „Services“ sagen, zählen die Panels Probe-Targets. Im Demo-Setup sind das 69 Server in 23 Backends.

Zeile „Zeitverlauf“:

| Panel | PromQL | Legende |
| --- | --- | --- |
| Probe-Dauer pro Service | `probe_duration_seconds{job="blackbox-http",instance=~"$backend"}` | `{{instance}}` |
| Probe Ergebnis pro Service (1=UP, 0=DOWN) | `probe_success{job="blackbox-http",instance=~"$backend"}` | `{{instance}}`, Werte als „UP“ und „DOWN“ |

Zeile „HTTP Probe Phasen“:

| Panel | PromQL | Legende |
| --- | --- | --- |
| Ø HTTP Probe-Dauer nach Phase | `avg by (phase) (probe_http_duration_seconds{job="blackbox-http",instance=~"$backend"})` | `{{phase}}` |

`probe_http_duration_seconds` teilt die Dauer einer Probe in Phasen wie Verbindungsaufbau, Verarbeitung und Übertragung auf. Das Panel mittelt jede Phase über alle ausgewählten Server.

Die Probes nutzen das Modul `http_2xx` aus `blackbox/blackbox.yml`. Es schickt `GET`, folgt Redirects, akzeptiert HTTP/1.1 und HTTP/2.0 und wertet nur 2xx-Antworten als Erfolg. Der Timeout liegt bei 10 Sekunden.

## Dashboard ändern oder hinzufügen

1. Das Dashboard in Grafana bearbeiten und über „Export“ als JSON speichern, oder die JSON-Datei direkt bearbeiten.
2. Die Datei unter `grafana/dashboards/` ablegen. Neue Dashboards brauchen eine eigene `uid`.
3. Innerhalb von 10 Sekunden lädt Grafana die Datei neu, ein Neustart ist nicht nötig.

Panels sollten die Datenquelle über `${datasource}` ansprechen, so wie die vorhandenen Dashboards.
