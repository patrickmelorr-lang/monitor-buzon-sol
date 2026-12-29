#!/bin/sh
# Antes de arrancar el portal: espera (max. 2 min) a que tailscale0 tenga la IP de HOST.
# Rechaza cualquier HOST que no sea de Tailscale o local, para no exponer el portal.
host="${HOST:-}"
case "$host" in
    127.*) exit 0 ;;
    ""|0.0.0.0|::) echo "HOST vacio o abierto a toda la red: corrige sunat-monitor.env" >&2; exit 1 ;;
esac
i=0
while [ "$i" -lt 60 ]; do
    ip -4 -o addr show dev tailscale0 2>/dev/null | grep -qF " $host/" && exit 0
    i=$((i + 1))
    sleep 2
done
echo "tailscale0 no tiene la IP $host" >&2
exit 1
