# Demo-Backends (nginx)

Diese Datei beschreibt den Container `nginx`, der alle 23 HAProxy-Backends bedient, und die vier Demo-Ports mit absichtlich schlechtem Verhalten. Die Konfiguration steht in `nginx/nginx.conf`, die Antworten erzeugt `nginx/demo.js`.

## Betrieb

| Eigenschaft | Wert |
| --- | --- |
| Image | `nginx:alpine`, enthält das njs-Modul |
| Ports | nur im Docker-Netz, nicht nach außen veröffentlicht |
| Dateien | `nginx.conf` und `demo.js`, beide read-only eingebunden |
| Capabilities | `CHOWN`, `SETUID`, `SETGID`, `NET_BIND_SERVICE`, der Rest ist entfernt |

Der Master-Prozess startet als root, weil er Port 80 bindet und danach auf den Benutzer `nginx` wechselt. Deshalb gibt Compose genau diese vier Capabilities zurück. `access_log` ist aus, weil HAProxy jeden Request schon loggt.

## Ports und Verhalten

| Port | Funktion in `demo.js` | Verhalten | Backend |
| --- | --- | --- | --- |
| 80 | (statische Seite) | normal, `/health` liefert 200 | alle übrigen Backends |
| 8081 | `slow` | 200 nach 0,2 bis 1,5 Sekunden | `payments_backend` (2 von 3 Servern) |
| 8082 | `flaky` | 20 % HTTP 500, `/health` immer 200 | `orders_backend` (alle Server) |
| 8083 | `flapping` | zwei Minuten 200, zwei Minuten 503 | `search_backend` (1 von 3) |
| 8084 | `hang` | antwortet erst nach 120 Sekunden mit 504 | `reporting_backend` (1 von 3) |

Die Zuordnung von Backend zu Port steht in `haproxy/backends.yml`, nicht in nginx.

## Was die Fehlerbilder auslösen

| Port | Zu sehen in | Alert |
| --- | --- | --- |
| 8081 | Traffic-Dashboard: höhere Antwortzeit | keiner |
| 8082 | Traffic-Dashboard: 5xx-Anteil um 20 % | `HAProxyBackendHigh5xxRate` (nur mit Traffic, siehe [loadgen](../loadgen/loadgen.md)) |
| 8083 | Statuswechsel-Tabelle, Server wechselt zwischen UP und DOWN | meist nur „pending“, weil `search3` nur rund 90 Sekunden DOWN ist |
| 8084 | Server dauerhaft DOWN | `HAProxyServerDown`, `HAProxyBackendDegraded`, `BlackboxProbeFailed` |

Auf Port 8083 hängt der Zustand von der Uhrzeit ab (`floor(Date.now() / 120000) % 2`). Alle Server dieses Ports wechseln gleichzeitig, unabhängig vom Startzeitpunkt des Containers.

Auf Port 8084 ist `hang` so gewählt, dass alle Prüfer vorher aufgeben. Das sind der HAProxy-Check (`inter 10s`), Blackbox (10 s) und der HAProxy-Timeout (30 s).

## Fehlerbilder abschalten oder ändern

1. In `haproxy/backends.yml` die betroffenen Server auf `nginx:80` umstellen.
2. `uv run scripts/generate_haproxy.py` ausführen.
3. HAProxy mit `docker compose kill -s HUP haproxy` neu laden.

Ein neues Verhalten braucht eine Funktion in `demo.js` (am Ende in `export default` eintragen), einen `server`-Block mit eigenem Port in `nginx.conf` und danach `docker compose restart nginx`.

## Prüfen

```bash
# Die Demo-Ports direkt aus dem Netz ansprechen
docker compose exec haproxy wget -qO- http://nginx:8081/
docker compose exec haproxy wget -qO- http://nginx:8082/

# nginx-Konfiguration testen
docker compose exec nginx nginx -t
```
