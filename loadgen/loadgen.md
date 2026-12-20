# Lastgenerator

Diese Datei beschreibt den Dienst `loadgen` und das Skript `loadgen/load.sh`. Er erzeugt Traffic, damit das Dashboard **HAProxy Traffic** und der Alert `HAProxyBackendHigh5xxRate` Daten haben.

## Funktionsweise

`load.sh` liest alle Hosts aus `haproxy/hosts.map` und schickt in einer Endlosschleife je eine Anfrage an jeden davon. Mit `curl --parallel` laufen `CONCURRENCY` Anfragen gleichzeitig. `--connect-to "::${TARGET}"` leitet alle Verbindungen an HAProxy um, der Host-Header bleibt der Name aus der Map. So wählt HAProxy wie bei einem echten Client das Backend.

Nach jeder Runde wartet das Skript `PAUSE` Sekunden. Jede 50. Runde schreibt es die Statuscodes der letzten Runde ins Log, etwa `Runde 51: 60×200 9×500`.

| Eigenschaft | Wert |
| --- | --- |
| Image | `curlimages/curl:latest`, `read_only: true` |
| Compose-Profil | `load`, startet nicht mit `docker compose up -d` |
| Abhängigkeit | wartet auf `haproxy` im Zustand `healthy` |
| Timeout | 5 Sekunden pro Anfrage (`--max-time 5`) |

Wegen des Timeouts zählt ein hängender Server (Port 8084) als Fehler mit Code `000`, er bremst die Runde aber nur um fünf Sekunden.

## Bedienung

```bash
docker compose --profile load up -d loadgen     # starten
docker compose logs -f loadgen                  # Statuscodes verfolgen
docker compose --profile load stop loadgen      # stoppen
```

## Einstellungen

Die Werte stehen in `.env` im Repo-Root. Compose reicht sie als Umgebungsvariablen an das Skript.

| Variable in `.env` | Variable im Skript | Standard | Wirkung |
| --- | --- | --- | --- |
| `LOAD_CONCURRENCY` | `CONCURRENCY` | 4 | gleichzeitige Anfragen |
| `LOAD_PAUSE` | `PAUSE` | 0.2 | Pause zwischen den Runden in Sekunden |
| (nicht gesetzt) | `TARGET` | `haproxy:8080` | Ziel der umgeleiteten Verbindungen |

Mehr Last zum Beispiel mit:

```bash
LOAD_CONCURRENCY=8
LOAD_PAUSE=0.05
```

Danach `docker compose --profile load up -d loadgen`, Compose erzeugt den Container mit den neuen Werten neu.

## Erwartete Statuscodes

Mit den Demo-Backends sieht eine Runde ungefähr so aus:

| Code | Quelle |
| --- | --- |
| 200 | fast alle Backends |
| 500 | `orders_backend`, etwa 20 % der Anfragen |
| 503 | `search_backend`, wenn HAProxy keinen Server hat oder der Server gerade 503 liefert |
| 000 | Timeout, etwa durch einen hängenden Server |

## Neue Backends

Der Generator liest `hosts.map` beim Start. Nach `uv run scripts/generate_haproxy.py` den Dienst mit `docker compose --profile load restart loadgen` neu starten, damit er die neuen Hosts kennt.
