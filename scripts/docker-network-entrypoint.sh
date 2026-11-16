#!/bin/sh
set -eu

# Docker Desktop runs containers inside its Linux VM. In host-network mode the
# VM can reach the macOS host through host.docker.internal, but it does not
# automatically install routes for the host's physical LAN. Add the requested
# LAN routes at startup so application traffic goes directly through the host
# gateway. Linux hosts can use the same entrypoint; an already existing route
# is safely replaced with the requested gateway.
if [ -n "${DOCKER_LAN_ROUTES:-}" ]; then
    if ! command -v ip >/dev/null 2>&1; then
        echo "DOCKER_LAN_ROUTES requires iproute2 (ip)" >&2
        exit 78
    fi
    if ! command -v getent >/dev/null 2>&1; then
        echo "DOCKER_LAN_ROUTES requires getent" >&2
        exit 78
    fi

    gateway_name="${DOCKER_LAN_GATEWAY:-host.docker.internal}"
    gateway_ip="$(getent ahostsv4 "$gateway_name" | awk 'NR == 1 { print $1; exit }')"
    if [ -z "$gateway_ip" ]; then
        echo "Unable to resolve IPv4 gateway: $gateway_name" >&2
        exit 78
    fi

    interface="${DOCKER_LAN_INTERFACE:-}"
    if [ -z "$interface" ]; then
        interface="$(ip -4 route get "$gateway_ip" 2>/dev/null | awk '
            { for (i = 1; i <= NF; i++) if ($i == "dev") { print $(i + 1); exit } }
        ')"
    fi
    if [ -z "$interface" ]; then
        echo "Unable to determine network interface for gateway: $gateway_ip" >&2
        exit 78
    fi

    old_ifs="$IFS"
    IFS=,
    for route in $DOCKER_LAN_ROUTES; do
        route="$(printf '%s' "$route" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')"
        [ -n "$route" ] || continue
        ip -4 route replace "$route" via "$gateway_ip" dev "$interface"
        echo "Docker LAN route: $route via $gateway_ip dev $interface" >&2
    done
    IFS="$old_ifs"
fi

exec "$@"
