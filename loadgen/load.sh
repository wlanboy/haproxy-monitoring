#!/bin/sh
# Lastgenerator für das Traffic-Dashboard. Schickt in einer Endlosschleife je
# eine Anfrage an jeden Host aus hosts.map, CONCURRENCY davon gleichzeitig.
# --connect-to leitet alle Verbindungen an HAProxy, der Host-Header bleibt
# der Name aus der Map, so wählt HAProxy das Backend.
#
# Start:  docker compose --profile load up -d loadgen
# Stopp:  docker compose --profile load stop loadgen
set -eu

CONCURRENCY="${CONCURRENCY:-4}"
PAUSE="${PAUSE:-0.2}"
TARGET="${TARGET:-haproxy:8080}"

hosts=$(sed -e 's/#.*//' /hosts.map | awk 'NF { print $1 }')
count=$(echo "$hosts" | wc -l)

set --
for host in $hosts; do
    set -- "$@" -o /dev/null "http://${host}/"
done

echo "Lastgenerator: ${count} Hosts, ${CONCURRENCY} parallel, Pause ${PAUSE}s, Ziel ${TARGET}"

round=0
while true; do
    codes=$(curl -s --parallel --parallel-max "$CONCURRENCY" --max-time 5 \
        --connect-to "::${TARGET}" -w '%{http_code}\n' "$@" || true)
    round=$((round + 1))
    # Alle 50 Runden die Statuscodes der letzten Runde ausgeben
    if [ $((round % 50)) -eq 1 ]; then
        echo "Runde ${round}: $(echo "$codes" | sort | uniq -c | awk '{ printf "%s×%s ", $1, $2 }')"
    fi
    sleep "$PAUSE"
done
