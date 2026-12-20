# Ausfälle vorführen (chaos.sh)

Diese Datei beschreibt `scripts/chaos.sh`. Das Skript setzt Server über die Runtime-API von HAProxy in Wartung oder Drain, damit sich Ausfälle in Grafana, Prometheus und Alertmanager vorführen lassen. Den Generator `generate_haproxy.py` beschreibt [haproxy/haproxy.md](../haproxy/haproxy.md#backend-hinzufügen).

## Funktionsweise

HAProxy öffnet in `haproxy.cfg` den Unix-Socket `/tmp/haproxy.sock` (siehe [Runtime-API](../haproxy/haproxy.md#runtime-api)). Das Skript schickt Befehle per `docker compose exec` und `socat` hinein:

```bash
docker compose exec -T haproxy sh -c 'socat stdio unix-connect:/tmp/haproxy.sock'
```

Es setzt den Zustand mit `set server <backend>/<server> state <zustand>` und liest die Liste mit `show servers state` und `show stat`. Das Skript wechselt selbst ins Repo-Verzeichnis und läuft deshalb aus jedem Ordner.

Die Änderungen gelten nur im laufenden HAProxy-Prozess. Ein Reload (`docker compose kill -s HUP haproxy`) oder Neustart setzt alles zurück.

## Befehle

| Befehl | Wirkung |
| --- | --- |
| `list` | Zustand aller Server, auch MAINT und DRAIN |
| `maint <backend>/<server>` | Server in Wartung (MAINT) |
| `drain <backend>/<server>` | keine neuen Verbindungen, laufende bleiben (DRAIN) |
| `ready <backend>/<server>` | Server wieder aktiv |
| `backend-down <backend>` | alle Server eines Backends auf MAINT |
| `random [sekunden]` | zufälliger Server für die angegebene Zeit (Standard 120) auf MAINT, danach wieder ready |
| `reset` | alle Server wieder ready |

Beispiele:

```bash
scripts/chaos.sh list
scripts/chaos.sh maint api_backend/api1
scripts/chaos.sh backend-down auth_backend
scripts/chaos.sh random 300
scripts/chaos.sh reset
```

Fehlerhafte Aufrufe (Server ohne `/`, unbekanntes Backend, Fehlermeldung der API) enden mit einem Exit-Code ungleich 0 und einer Meldung auf stderr.

## Was dabei passiert

| Aktion | Folge | Alert |
| --- | --- | --- |
| ein Server auf MAINT | Backend läuft mit zwei Servern weiter | nach 5 Minuten `HAProxyBackendDegraded` |
| alle Server eines Backends auf MAINT | Backend hat keinen aktiven Server | nach 1 Minute `HAProxyBackendDown`, unterdrückt `Degraded` und `ServerDown` |
| Server auf DRAIN | nimmt keine neuen Sitzungen an | keiner |

`HAProxyServerDown` feuert bei MAINT bewusst nicht, weil Wartung gewollt ist. Regeln und Schwellen stehen in [prometheus.md](../prometheus/prometheus.md#regeln-und-alertmanager), die Unterdrückung in [alertmanager.md](../alertmanager/alertmanager.md#unterdrückung).

## Voraussetzungen

- Der Stack läuft (`docker compose ps`).
- `socat` ist im HAProxy-Image enthalten, auf dem Host ist nichts nötig. `shuf` für `random` stammt aus coreutils.
- Für die Backend-Namen `scripts/chaos.sh list` ausführen oder `haproxy/backends.yml` ansehen.
