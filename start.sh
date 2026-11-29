#!/usr/bin/env bash
# Startet den kompletten Monitoring-Stack:
#   1. legt .env mit Zufallspasswörtern an (falls noch nicht vorhanden)
#   2. baut das haproxy-config-generator Docker-Image
#   3. startet den Stack im Hintergrund (docker compose up -d)
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

ENV_FILE=".env"
ENV_EXAMPLE=".env.example"

random_password() {
    # 32 Hex-Zeichen, ohne Zeichen, die in haproxy.cfg oder YAML stören
    od -An -N16 -tx1 /dev/urandom | tr -d ' \n'
}

echo "==> Pruefe ${ENV_FILE}"
if [[ -f "${ENV_FILE}" ]]; then
    echo "    vorhanden, wird nicht ueberschrieben"
else
    echo "    nicht vorhanden, erzeuge aus ${ENV_EXAMPLE}"
    stats_password=$(random_password)
    grafana_password=$(random_password)
    sed -e "s/^HAPROXY_STATS_PASSWORD=.*/HAPROXY_STATS_PASSWORD=${stats_password}/" \
        -e "s/^GRAFANA_ADMIN_PASSWORD=.*/GRAFANA_ADMIN_PASSWORD=${grafana_password}/" \
        "${ENV_EXAMPLE}" > "${ENV_FILE}"
    chmod 600 "${ENV_FILE}"
    echo "    ${ENV_FILE} erzeugt:"
    echo "      HAProxy Stats-UI: stats / ${stats_password}"
    echo "      Grafana:          admin / ${grafana_password}"
fi

echo "==> Baue Docker-Image(s)"
docker compose build

echo "==> Starte Stack im Hintergrund"
docker compose up -d

echo "==> Container-Status"
docker compose ps

cat <<'EOF'

Fertig. Nuetzliche Befehle:
  docker compose ps                Status der Container anzeigen
  docker compose logs -f           Logs aller Services verfolgen
  docker compose logs -f <service> Logs eines einzelnen Services (z.B. haproxy)
  docker compose --profile load up -d loadgen   Last erzeugen (Traffic-Dashboard)
  scripts/chaos.sh list            Server-Zustaende, maint/drain/ready/random fuer Ausfaelle

Stack wieder beenden:
  docker compose down       Container stoppen und entfernen, Daten (Volumes) bleiben erhalten
  docker compose down -v    Container UND Volumes entfernen (Prometheus-/Grafana-Daten,
                             generierte Blackbox-Targets) - kompletter Reset
EOF
