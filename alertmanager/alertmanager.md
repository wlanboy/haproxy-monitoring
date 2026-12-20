# Alertmanager

Diese Datei beschreibt `alertmanager/alertmanager.yml`: Routing, Empfänger und Unterdrückungsregeln. Die Alert-Regeln selbst stehen in [prometheus/prometheus.md](../prometheus/prometheus.md#regeln-und-alertmanager).

## Betrieb

| Eigenschaft | Wert |
| --- | --- |
| Image | `prom/alertmanager:latest` |
| Port | `127.0.0.1:9093`, nur lokal, kein Login |
| Konfiguration | `alertmanager/alertmanager.yml`, read-only eingebunden |
| Daten | Volume `alertmanager_data` unter `/alertmanager` (Silences, Notification-Log) |
| Dateisystem | `read_only: true`, geschrieben wird nur ins Volume |
| Healthcheck | `http://127.0.0.1:9093/-/ready` |

Über die Oberfläche lassen sich Alerts stummschalten. Deshalb bindet Compose den Port nur an `127.0.0.1`. Von einem anderen Rechner aus geht der Zugriff per SSH-Tunnel mit `ssh -L 9093:localhost:9093 <host>`.

## Routing

```yaml
route:
  receiver: default
  group_by: [alertname, instance, proxy]
  group_wait: 30s
  group_interval: 5m
  repeat_interval: 4h
```

| Einstellung | Wirkung |
| --- | --- |
| `group_by` | Alerts mit gleichem Namen, gleicher HAProxy-Instanz und gleichem Backend (`proxy`) landen in einer Benachrichtigung |
| `group_wait: 30s` | Wartezeit nach dem ersten Alert einer Gruppe, damit zusammengehörige Alerts gemeinsam rausgehen |
| `group_interval: 5m` | Mindestabstand zwischen Benachrichtigungen, wenn eine Gruppe neue Alerts bekommt |
| `repeat_interval: 4h` | Erinnerung für Alerts, die weiter feuern |

## Empfänger

Der Empfänger `default` hat keine Konfiguration. Die Alerts erscheinen nur unter <http://localhost:9093>, verschickt wird nichts. Für Benachrichtigungen einen Receiver in `receivers:` ergänzen und in `route.receiver` eintragen. Die Datei enthält auskommentierte Beispiele für Webhook und E-Mail.

SMTP-Passwörter gehören nicht in die YAML-Datei. `auth_password_file` liest sie aus einer Datei, die als Volume in den Container gemountet wird.

## Unterdrückung

```yaml
inhibit_rules:
  - source_matchers: [alertname = HAProxyBackendDown]
    target_matchers: [alertname =~ "HAProxyBackendDegraded|HAProxyServerDown"]
    equal: [instance, proxy]
```

Fällt ein ganzes Backend aus, feuern auch `HAProxyBackendDegraded` und `HAProxyServerDown`. Solange `HAProxyBackendDown` für dieselbe Instanz und dasselbe Backend aktiv ist, unterdrückt der Alertmanager diese beiden. Es kommt eine Meldung statt drei.

## Konfiguration ändern

```bash
docker compose kill -s HUP alertmanager     # Konfiguration neu laden
docker compose exec alertmanager amtool check-config /etc/alertmanager/alertmanager.yml
```

## Prüfen

```bash
# Aktive Alerts anzeigen
docker compose exec alertmanager amtool alert --alertmanager.url=http://127.0.0.1:9093

# Prometheus kennt den Alertmanager
curl -s http://localhost:9090/api/v1/alertmanagers
```
