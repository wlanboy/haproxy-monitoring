#!/usr/bin/env bash
# Setzt einzelne HAProxy-Server über die Runtime-API in Wartung, um Ausfälle
# in Grafana und Alertmanager vorzuführen. Die API hört auf dem Unix-Socket
# /tmp/haproxy.sock im Container haproxy (siehe "stats socket" in haproxy.cfg).
#
# Änderungen gelten bis zum nächsten Reload oder Neustart von HAProxy.
#
# Aufruf:
#   scripts/chaos.sh list                        Zustand aller Server
#   scripts/chaos.sh maint  <backend>/<server>   Server in Wartung (MAINT)
#   scripts/chaos.sh drain  <backend>/<server>   keine neuen Verbindungen (DRAIN)
#   scripts/chaos.sh ready  <backend>/<server>   Server wieder aktiv
#   scripts/chaos.sh random [sekunden]           zufälligen Server auf MAINT, nach
#                                                 Ablauf (Standard 120 s) wieder ready
#   scripts/chaos.sh backend-down <backend>      alle Server eines Backends auf MAINT
#   scripts/chaos.sh reset                       alle Server wieder ready
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

api() {
    docker compose exec -T haproxy sh -c 'socat stdio unix-connect:/tmp/haproxy.sock' <<<"$1"
}

# Zeilen "backend server" aus "show servers state", ohne Kopfzeilen
servers() {
    api "show servers state" | awk 'NF > 3 && $1 ~ /^[0-9]+$/ { print $2, $4 }'
}

set_state() {
    local target="$1" state="$2"
    if [[ "$target" != */* ]]; then
        echo "Fehler: Server im Format <backend>/<server> angeben, z. B. api_backend/api1" >&2
        exit 2
    fi
    local out
    out=$(api "set server ${target} state ${state}")
    if [[ -n "$out" ]]; then
        echo "Fehler: ${out}" >&2
        exit 1
    fi
    echo "${target} -> ${state}"
}

usage() {
    sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]}" | sed -e '$d' -e 's/^# \{0,1\}//'
    exit 2
}

cmd="${1:-}"
case "$cmd" in
    list)
        api "show stat" | awk -F, 'NR > 1 && $2 != "FRONTEND" && $2 != "BACKEND" && $1 != "stats" && NF > 17 {
            printf "%-24s %-14s %s\n", $1, $2, $18 }'
        ;;
    maint | drain | ready)
        [[ $# -eq 2 ]] || usage
        set_state "$2" "$cmd"
        ;;
    random)
        seconds="${2:-120}"
        target=$(servers | shuf -n 1 | tr ' ' '/')
        set_state "$target" maint
        echo "warte ${seconds}s"
        sleep "$seconds"
        set_state "$target" ready
        ;;
    backend-down)
        [[ $# -eq 2 ]] || usage
        found=0
        while read -r backend server; do
            if [[ "$backend" == "$2" ]]; then
                set_state "${backend}/${server}" maint
                found=1
            fi
        done < <(servers)
        if [[ $found -eq 0 ]]; then
            echo "Fehler: Backend $2 nicht gefunden" >&2
            exit 1
        fi
        ;;
    reset)
        while read -r backend server; do
            set_state "${backend}/${server}" ready
        done < <(servers)
        ;;
    *)
        usage
        ;;
esac
