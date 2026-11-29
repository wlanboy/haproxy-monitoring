# HAProxy-Konfiguration

Diese Datei erklärt die HAProxy-Konfiguration unter `haproxy/`. Sie beschreibt die Aufteilung auf vier Dateien, die Sektionen `global` und `defaults`, die Frontends `stats` und `http_in`, die erzeugten Backends und den Weg zu Stats-Seite, CSV-Export und Prometheus-Metriken.

## Dateien

| Datei | Inhalt | Pflege |
| --- | --- | --- |
| `backends.yml` | Liste der Backends mit Servern, Hosts und optionalem Check-Pfad | von Hand |
| `haproxy.cfg` | `global`, `defaults`, Frontend `stats` und Frontend `http_in` | von Hand |
| `backends.cfg` | ein `backend`-Block pro Eintrag in `backends.yml` | erzeugt |
| `hosts.map` | Zuordnung Host-Header zu Backend | erzeugt |

`scripts/generate_haproxy.py` erzeugt `backends.cfg` und `hosts.map` aus `backends.yml`. Beide Dateien beginnen mit dem Hinweis, dass sie nicht von Hand zu ändern sind. Sie liegen trotzdem im Repo, damit der Stack ohne vorherigen Generator-Lauf startet.

Der Container `haproxy` (Image `haproxy:3.3-alpine`, Benutzer `haproxy`) bindet alle drei Laufzeitdateien read-only unter `/usr/local/etc/haproxy/` ein. Das `command` in `docker-compose.yml` lädt `haproxy.cfg` und `backends.cfg` nacheinander mit zwei `-f`-Optionen. Die Map liest HAProxy über ihren absoluten Pfad im Frontend `http_in`.

## global und defaults

`global` schreibt das Log im Format `raw` nach stdout, sodass es in `docker compose logs haproxy` erscheint, und begrenzt die Verbindungen auf `maxconn 4096`.

`defaults` gilt für alle Frontends und Backends:

| Einstellung | Wirkung |
| --- | --- |
| `mode http` | HAProxy arbeitet auf HTTP-Ebene |
| `option httplog`, `option dontlognull` | HTTP-Logformat, Verbindungen ohne Daten erscheinen nicht im Log |
| `option forwardfor` | HAProxy setzt den Header `X-Forwarded-For` mit der Client-Adresse |
| `timeout connect 5s`, `timeout client 30s`, `timeout server 30s` | Timeouts für Verbindungsaufbau, Client und Server |
| `retries 3` | bis zu drei neue Verbindungsversuche zu einem Server |
| `option httpchk` | aktive HTTP-Health-Checks |
| `http-check send meth GET uri /` | der Check ruft `GET /` auf |
| `http-check expect rstatus 2[0-9][0-9]\|3[0-9][0-9]` | Status 2xx und 3xx gelten als gesund |
| `default-server check inter 10s fall 3 rise 2` | jeder Server wird alle 10 Sekunden geprüft, nach 3 Fehlschlägen gilt er als DOWN, nach 2 Erfolgen wieder als UP |

## Frontend stats auf Port 8404

Das Frontend `stats` bündelt alle Endpunkte zur Überwachung. Es schreibt kein Log (`no log`).

| Pfad | Quelle in `haproxy.cfg` | Zugang | Nutzer |
| --- | --- | --- | --- |
| `/healthz` | `monitor-uri /healthz` | ohne Login | Healthcheck des Containers in `docker-compose.yml` |
| `/metrics` | `http-request use-service prometheus-exporter if { path /metrics }` | ohne Login | Prometheus-Job `haproxy` |
| `/stats` | `stats uri /stats` | Basic Auth `stats` / `statssecret` | Browser |
| `/stats;csv` | CSV-Export der Stats-Seite | Basic Auth `stats` / `statssecret` | `haproxy-config-generator` und `stats/stats.py` |

`/healthz` und `/metrics` beantwortet HAProxy, bevor die Stats-Seite und damit `stats auth` greift. Die Stats-Seite lädt sich alle 10 Sekunden neu (`stats refresh 10s`), zeigt den Node-Namen (`stats show-node`) und eine Legende der Statusfarben (`stats show-legends`).

Der Sidecar `haproxy-config-generator` liest den CSV-Export, um daraus die Probing-Targets für den Blackbox Exporter zu erzeugen. Seine Zugangsdaten in `config-generator/.env` müssen zu `stats auth` passen, sonst bricht er mit HTTP 401 ab. `start.sh` trägt `stats` und `statssecret` beim ersten Lauf ein.

Einen Stats-Socket (`stats socket`) für die Runtime-API definiert `haproxy.cfg` nicht. Der Zugriff auf Statistiken läuft ausschließlich über HTTP auf Port 8404.

## Frontend http_in auf Port 8080

Das Frontend `http_in` verteilt Anfragen anhand des Host-Headers:

```haproxy
http-request set-var(txn.host) req.hdr(host),field(1,:),lower
use_backend %[var(txn.host),map(/usr/local/etc/haproxy/hosts.map,gitea_backend)]
default_backend gitea_backend
```

1. Die erste Zeile schneidet einen Port vom Host-Header ab (`api.localhost:8080` wird zu `api.localhost`), schreibt den Namen klein und speichert ihn in der Variable `txn.host`.
2. Die zweite Zeile schlägt den Namen in `hosts.map` nach. Fehlt der Host in der Map, nimmt HAProxy den Default `gitea_backend`.
3. `default_backend gitea_backend` greift, wenn die Map ein Backend nennt, das es nicht gibt.

Unter `*.localhost` erreicht man die Backends vom Docker-Host aus direkt im Browser, weil diese Namen auf 127.0.0.1 zeigen:

```bash
curl -H 'Host: api.localhost' http://localhost:8080/
curl http://api.localhost:8080/
```

## Backends

`backends.yml` setzt `domain: localhost` und listet 23 Backends mit je drei Servern. Alle Server zeigen auf `nginx:80` im internen Docker-Netz. Die Beschreibungen nennen teilweise andere Adressen, zum Beispiel `API Service (gmk.lan:8090)`, die tatsächliche Adresse ist aber in allen Fällen `nginx:80`.

| Feld | Pflicht | Bedeutung |
| --- | --- | --- |
| `name` | ja | Das Backend heißt `<name>_backend`, die Server `<name>1` bis `<name>n`. Endet der Name auf eine Ziffer, kommt ein Bindestrich dazu (`gmk8090-1`). |
| `description` | nein | Text in der Stats-UI, ohne Anführungszeichen und Zeilenumbrüche |
| `servers` | ja | Liste im Format `host:port` |
| `hosts` | nein | Host-Header für das Routing, Standard `<name>.<domain>` |
| `health_uri` | nein | eigener Check-Pfad statt `/` |

Mit `health_uri` schreibt der Generator eine eigene `http-check send`-Zeile und wiederholt die `http-check expect`-Zeile im Backend. Eigene Check-Regeln in einem Backend ersetzen die aus `defaults` vollständig, ohne die Wiederholung gäbe es dort keine Erwartung an den Status.

Ein erzeugter Block sieht so aus:

```haproxy
backend api_backend
    description "API Service (gmk.lan:8090)"
    server api1 nginx:80
    server api2 nginx:80
    server api3 nginx:80
```

## Backend hinzufügen

1. Einen Eintrag in `haproxy/backends.yml` ergänzen:

   ```yaml
     - name: mein
       description: "Mein Service"
       servers: [mein-host:8080, mein-host2:8080]
       hosts: [mein.localhost, mein.example.org]   # optional, Standard mein.localhost
       health_uri: /health                         # optional, Standard / aus defaults
   ```

2. `backends.cfg` und `hosts.map` neu erzeugen:

   ```bash
   uv run scripts/generate_haproxy.py
   ```

   Das Skript bricht bei doppelten Namen oder Hosts, ungültigen Zeichen und Servern ohne Port mit Exit-Code 2 ab. Es schreibt die Dateien an Ort und Stelle statt sie zu ersetzen, weil Docker sie einzeln einbindet und ein neuer Inode im Container nicht sichtbar wäre. Mit `--check` schreibt es nichts und endet mit Exit-Code 1, wenn `backends.cfg` oder `hosts.map` nicht mehr zu `backends.yml` passen.

3. HAProxy ohne Unterbrechung neu laden:

   ```bash
   docker compose kill -s HUP haproxy
   ```

Prometheus braucht keine Änderung. Der Generator findet das neue Backend beim nächsten Durchlauf im CSV-Export, spätestens nach `INTERVAL` Sekunden (Default 60), und schreibt die Target-Datei neu. Prometheus übernimmt sie über `refresh_interval: 30s`.

## Prüfen

```bash
# Syntax beider Dateien im laufenden Container prüfen
docker compose exec haproxy haproxy -c -f /usr/local/etc/haproxy/haproxy.cfg -f /usr/local/etc/haproxy/backends.cfg

# Erzeugte Dateien gegen backends.yml prüfen
uv run scripts/generate_haproxy.py --check

# Stats als CSV abrufen
curl -u stats:statssecret 'http://localhost:8404/stats;csv'

# Metriken des Exporters
curl -s http://localhost:8404/metrics | grep haproxy_backend_active_servers
```
