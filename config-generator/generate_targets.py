#!/usr/bin/env python3
"""Ermittelt alle HAProxy-Backends samt ihrer Server über den Stats-CSV-Endpoint
einer oder mehrerer HAProxy-Instanzen und schreibt zwei Prometheus
file_sd-Dateien:

- INSTANCES_OUTPUT_FILE: eine Gruppe pro Instanz für den Scrape-Job "haproxy"
  (Metriken unter /metrics)
- OUTPUT_FILE: ein Target pro Backend-Server für den Blackbox-Probe-Job

Die Instanzen stehen in INSTANCES_FILE, eine pro Zeile, im selben Format wie
stats/haproxy.txt. Fehlt die Datei, gilt HAPROXY_STATS_URL als einzige Instanz.

Mit INTERVAL > 0 (Default 60) läuft das Script als Sidecar dauerhaft weiter,
fragt die Endpoints alle INTERVAL Sekunden erneut ab und schreibt die Dateien nur,
wenn sich ihr Inhalt geändert hat. Mit INTERVAL=0 läuft es einmalig.
"""

import base64
import csv
import io
import json
import logging
import os
import signal
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

INSTANCES_FILE = os.environ.get("INSTANCES_FILE", "/config/instances.txt")
STATS_URL = os.environ.get("HAPROXY_STATS_URL", "http://haproxy:8404/stats;csv")
INSTANCES_OUTPUT_FILE = os.environ.get("INSTANCES_OUTPUT_FILE", "/output/haproxy_instances.json")
STATS_USER = os.environ.get("HAPROXY_STATS_USER", "")
STATS_PASSWORD = os.environ.get("HAPROXY_STATS_PASSWORD", "")
OUTPUT_FILE = os.environ.get("OUTPUT_FILE", "/output/haproxy_backends.json")
PROBE_SCHEME = os.environ.get("PROBE_SCHEME", "http")
PROBE_PATH = os.environ.get("PROBE_PATH", "/")
RETRY_INTERVAL = float(os.environ.get("RETRY_INTERVAL", "2"))
MAX_RETRIES = int(os.environ.get("MAX_RETRIES", "30"))
INTERVAL = float(os.environ.get("INTERVAL", "60"))
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()

logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s %(levelname)-8s %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("generate_targets")

DEFAULT_PORT = 8404
DEFAULT_PATH = "/stats"


class AuthError(Exception):
    """HTTP 401/403 vom Stats-Endpoint. Warten hilft hier nicht."""


@dataclass(frozen=True)
class Instance:
    name: str  # host:port, gleich dem Label "instance" im Scrape-Job "haproxy"
    scheme: str
    stats_url: str


def parse_instance(entry: str) -> Instance:
    """Wandelt eine Zeile der Instanzliste in eine Instance um. Erlaubt sind
    host, host:port, host[:port]/pfad und vollständige URLs. Ohne Pfad gilt
    /stats, ;csv wird bei Bedarf angehängt (wie in stats/stats.py)."""
    if "://" not in entry:
        host, _, path = entry.partition("/")
        if ":" not in host:
            host = f"{host}:{DEFAULT_PORT}"
        entry = f"http://{host}/{path}" if path else f"http://{host}{DEFAULT_PATH}"
    parsed = urllib.parse.urlsplit(entry)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"keine gültige HAProxy-Adresse: {entry!r}")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    stats_url = entry if entry.endswith(";csv") else entry + ";csv"
    return Instance(name=f"{parsed.hostname}:{port}", scheme=parsed.scheme, stats_url=stats_url)


def load_instances(path: str) -> list:
    """Liest die Instanzliste. '#' leitet Kommentare ein. Fehlt die Datei,
    gilt HAPROXY_STATS_URL als einzige Instanz."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = [line.split("#", 1)[0].strip() for line in f]
    except FileNotFoundError:
        logger.info("Instanzliste %s fehlt, nutze HAPROXY_STATS_URL", path)
        lines = [STATS_URL]

    instances = []
    for line in filter(None, lines):
        instance = parse_instance(line)
        if instance.name in {i.name for i in instances}:
            raise ValueError(f"Instanz {instance.name} steht doppelt in {path}")
        instances.append(instance)
    if not instances:
        raise ValueError(f"{path} enthält keine Instanz")
    return instances


def redact_url(url: str) -> str:
    """Entfernt eingebettete Credentials (user:pass@) aus einer URL, bevor sie
    geloggt wird."""
    scheme_sep = url.find("://")
    prefix, rest = (url[: scheme_sep + 3], url[scheme_sep + 3 :]) if scheme_sep != -1 else ("", url)
    _userinfo, sep, host_part = rest.partition("@")
    if not sep:
        return url
    return f"{prefix}***:***@{host_part}"


def fetch_stats_csv(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "haproxy-config-generator"})
    if STATS_USER:
        credentials = base64.b64encode(f"{STATS_USER}:{STATS_PASSWORD}".encode("utf-8")).decode("ascii")
        request.add_header("Authorization", f"Basic {credentials}")
    try:
        response = urllib.request.urlopen(request, timeout=5)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise AuthError(f"HTTP {exc.code}") from exc
        raise
    with response:
        if response.status != 200:
            raise urllib.error.HTTPError(
                url, response.status, "unerwarteter HTTP-Status", response.headers, None
            )
        body = response.read()
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Antwort konnte nicht als UTF-8 dekodiert werden: {exc}") from exc


def fetch_all(instances: list) -> tuple:
    """Fragt alle Instanzen ab. Liefert {name: [(backend, server, addr), ...]}
    für erreichbare Instanzen und die Menge der Instanzen mit Auth-Fehler.
    Nicht erreichbare Instanzen fehlen im Ergebnis."""
    results = {}
    auth_failed = set()
    for instance in instances:
        try:
            csv_text = fetch_stats_csv(instance.stats_url)
        except AuthError as exc:
            auth_failed.add(instance.name)
            logger.error(
                "Authentifizierung an %s fehlgeschlagen (%s) - "
                "HAPROXY_STATS_USER/HAPROXY_STATS_PASSWORD pruefen",
                redact_url(instance.stats_url), exc,
            )
            continue
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
            logger.warning("%s nicht erreichbar (%s)", redact_url(instance.stats_url), exc)
            continue
        servers = parse_backend_servers(csv_text)
        if servers:
            results[instance.name] = servers
        else:
            logger.warning("%s liefert keine Backend-Server", instance.name)
    return results, auth_failed


def wait_for_stats(instances: list) -> dict:
    """Wartet, bis mindestens eine Instanz Backend-Server liefert. Bricht ab,
    wenn alle Instanzen mit Auth-Fehler antworten oder MAX_RETRIES erreicht ist."""
    logger.info(
        "Warte auf %d HAProxy-Instanz(en) (max. %d Versuch(e), Intervall %ss, auth_user=%s)",
        len(instances), MAX_RETRIES, RETRY_INTERVAL, STATS_USER or "-",
    )
    for attempt in range(1, MAX_RETRIES + 1):
        results, auth_failed = fetch_all(instances)
        if results:
            logger.info(
                "%d von %d Instanz(en) erreichbar (Versuch %d/%d)",
                len(results), len(instances), attempt, MAX_RETRIES,
            )
            return results
        if len(auth_failed) == len(instances):
            # Falsche Credentials werden durch Warten nicht richtig.
            raise SystemExit(1)
        logger.warning("[%d/%d] noch keine Instanz bereit", attempt, MAX_RETRIES)
        if attempt < MAX_RETRIES:
            time.sleep(RETRY_INTERVAL)
    logger.error("Keine HAProxy-Instanz wurde erreichbar")
    raise SystemExit(1)


def parse_backend_servers(csv_text: str) -> list:
    """Liefert (backend_name, server_name, addr) für jede Server-Zeile
    (svname nicht FRONTEND/BACKEND) der Stats-CSV, also für jeden Server
    jedes Backends.
    """
    if not csv_text.strip():
        logger.error("Stats-CSV-Antwort ist leer")
        return []

    header_line, sep, rest = csv_text.partition("\n")
    if not sep:
        logger.error("Stats-CSV enthält keinen Zeilenumbruch nach dem Header")
        return []

    header_line = header_line.lstrip("# ").strip()
    if not header_line:
        logger.error("Stats-CSV enthält keine Header-Zeile")
        return []

    reader = csv.DictReader(io.StringIO(header_line + "\n" + rest))
    if not reader.fieldnames or "pxname" not in reader.fieldnames or "svname" not in reader.fieldnames:
        logger.error(
            "Stats-CSV-Header enthält nicht die erwarteten Spalten pxname/svname: %s",
            reader.fieldnames,
        )
        return []

    servers = []
    row_count = 0
    skipped_no_addr = 0
    for row in reader:
        row_count += 1
        pxname = row.get("pxname")
        svname = row.get("svname")
        addr = (row.get("addr") or "").strip()
        if not pxname or pxname == "stats" or svname in (None, "", "FRONTEND", "BACKEND"):
            continue
        if not addr:
            skipped_no_addr += 1
            logger.debug("Server ohne addr übersprungen: pxname=%s svname=%s", pxname, svname)
            continue
        servers.append((pxname, svname, addr))

    logger.debug(
        "%d CSV-Zeile(n) verarbeitet, %d Server-Adresse(n) gefunden, %d ohne addr übersprungen",
        row_count, len(servers), skipped_no_addr,
    )
    return servers


def build_instance_groups(instances: list) -> list:
    """Eine file_sd-Gruppe pro Instanz für den Scrape-Job "haproxy". Prometheus
    übernimmt __scheme__ und __metrics_path__ aus den Labels."""
    return [
        {
            "targets": [instance.name],
            "labels": {"__scheme__": instance.scheme, "__metrics_path__": "/metrics"},
        }
        for instance in instances
    ]


def build_target_groups(instance_name: str, servers: list) -> list:
    groups = []
    for backend_name, server_name, addr in sorted(servers):
        if ":" not in addr:
            logger.warning(
                "Adresse ohne Port für Backend=%s Server=%s: %r (wird trotzdem verwendet)",
                backend_name, server_name, addr,
            )
        service = backend_name.removesuffix("_backend")
        target_url = f"{PROBE_SCHEME}://{addr}{PROBE_PATH}"
        groups.append(
            {
                "targets": [target_url],
                "labels": {
                    "haproxy_instance": instance_name,
                    "service": service,
                    "haproxy_backend": backend_name,
                    "haproxy_server": server_name,
                },
            }
        )
    return groups


def write_json(target_groups: list, output_file: str) -> None:
    """Schreibt die Zieldatei atomar (tmp-Datei + rename), damit Prometheus/
    Blackbox-Exporter niemals eine unvollständige Datei einliest."""
    output_dir = os.path.dirname(output_file) or "."
    os.makedirs(output_dir, exist_ok=True)

    fd, tmp_path = tempfile.mkstemp(dir=output_dir, prefix=".targets_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(target_groups, f, indent=2)
            f.write("\n")
        # mkstemp erzeugt die Datei mit Modus 0600 (nur Owner). Der Prometheus-
        # Container liest sie aber als User "nobody", daher world-readable machen.
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, output_file)
    except BaseException:
        os.unlink(tmp_path)
        raise


def read_existing_target_groups(output_file: str):
    """Liefert den aktuellen Inhalt der Zieldatei oder None, wenn sie fehlt
    oder nicht lesbar ist (dann wird sie in jedem Fall neu geschrieben)."""
    try:
        with open(output_file) as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        logger.warning("Vorhandene Zieldatei %s nicht lesbar, wird ersetzt: %s", output_file, exc)
        return None


def target_keys(target_groups) -> set:
    keys = set()
    for group in target_groups or []:
        labels = group.get("labels", {})
        keys.add(
            (
                labels.get("haproxy_instance"),
                labels.get("haproxy_backend"),
                labels.get("haproxy_server"),
                tuple(group.get("targets", [])),
            )
        )
    return keys


def write_if_changed(groups: list, output_file: str) -> list | None:
    """Schreibt die Datei, wenn sich der Inhalt geändert hat. Liefert den
    bisherigen Inhalt (None, wenn es keinen gab). Wirft SystemExit(1), wenn
    das Schreiben fehlschlägt."""
    existing = read_existing_target_groups(output_file)
    if existing == groups:
        logger.debug("%s unverändert (%d Gruppe(n))", output_file, len(groups))
        return existing
    try:
        write_json(groups, output_file)
    except OSError as exc:
        logger.error("Schreiben von %s fehlgeschlagen: %s", output_file, exc)
        raise SystemExit(1) from exc
    return existing


def update_instances(instances: list) -> None:
    groups = build_instance_groups(instances)
    if write_if_changed(groups, INSTANCES_OUTPUT_FILE) != groups:
        logger.info("%d Instanz(en) nach %s geschrieben", len(groups), INSTANCES_OUTPUT_FILE)


def update_targets(instances: list, results: dict) -> None:
    """Baut die Blackbox-Zielliste aus den Ergebnissen der erreichbaren
    Instanzen. Für nicht erreichbare Instanzen bleiben ihre bisherigen
    Targets stehen. Wirft SystemExit(1), wenn am Ende keine Targets übrig
    sind oder das Schreiben fehlschlägt."""
    existing = read_existing_target_groups(OUTPUT_FILE)
    target_groups = []
    for instance in instances:
        if instance.name in results:
            target_groups.extend(build_target_groups(instance.name, results[instance.name]))
        else:
            kept = [
                g for g in existing or []
                if g.get("labels", {}).get("haproxy_instance") == instance.name
            ]
            if kept:
                logger.warning("%s nicht erreichbar, behalte %d bisherige Target(s)", instance.name, len(kept))
            target_groups.extend(kept)

    if not target_groups:
        logger.error("Keine HAProxy-Backends über die Stats-Endpoints gefunden")
        raise SystemExit(1)

    write_if_changed(target_groups, OUTPUT_FILE)
    if existing == target_groups:
        return
    if existing is None:
        logger.info("%d Server-Target(s) nach %s geschrieben", len(target_groups), OUTPUT_FILE)
    else:
        old_keys, new_keys = target_keys(existing), target_keys(target_groups)
        logger.info(
            "Zielliste geändert (+%d/-%d), %d Server-Target(s) nach %s geschrieben",
            len(new_keys - old_keys), len(old_keys - new_keys), len(target_groups), OUTPUT_FILE,
        )


def run_loop(instances: list) -> None:
    """Sidecar-Modus: nach dem ersten erfolgreichen Lauf alle INTERVAL
    Sekunden erneut abfragen. Fehler in einzelnen Durchläufen werden geloggt,
    die zuletzt geschriebenen Targets bleiben dann stehen."""
    while True:
        time.sleep(INTERVAL)
        try:
            results, _auth_failed = fetch_all(instances)
            if not results:
                logger.warning("Keine Instanz erreichbar, behalte bisherige Targets")
                continue
            update_targets(instances, results)
        except SystemExit:
            logger.warning("Durchlauf fehlgeschlagen, behalte bisherige Targets")
        except Exception:
            logger.exception("Unerwarteter Fehler im Durchlauf, behalte bisherige Targets")


def handle_sigterm(_signum, _frame) -> None:
    # Als PID 1 im Container gibt es ohne eigenen Handler keine Default-Aktion
    # für SIGTERM; docker stop würde sonst erst nach dem Timeout per SIGKILL enden.
    logger.info("SIGTERM empfangen, beende")
    raise SystemExit(0)


def main() -> None:
    signal.signal(signal.SIGTERM, handle_sigterm)
    try:
        instances = load_instances(INSTANCES_FILE)
    except (OSError, ValueError) as exc:
        logger.error("Instanzliste ungültig: %s", exc)
        raise SystemExit(1) from exc
    logger.info(
        "Starte Target-Generierung (instanzen=%s output=%s probe=%s://...%s interval=%s)",
        ",".join(i.name for i in instances), OUTPUT_FILE, PROBE_SCHEME, PROBE_PATH,
        f"{INTERVAL:g}s" if INTERVAL > 0 else "einmalig",
    )

    # Die Scrape-Targets hängen nur an der Liste, nicht an der Erreichbarkeit.
    update_instances(instances)
    results = wait_for_stats(instances)
    update_targets(instances, results)

    if INTERVAL > 0:
        run_loop(instances)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        logger.exception("Unerwarteter Fehler bei der Target-Generierung")
        sys.exit(1)
