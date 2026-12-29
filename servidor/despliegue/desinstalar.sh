#!/usr/bin/env bash
# Quita el Monitor SUNAT. Por defecto CONSERVA datos, secretos, respaldos y el usuario.
# Uso: sudo bash desinstalar.sh
set -Eeuo pipefail

BASE=/opt/sunat-monitor
ETC=/etc/sunat-monitor
[ "$(id -u)" -eq 0 ] || { echo "Ejecutalo con sudo: sudo bash $0" >&2; exit 1; }

echo "Se quitaran: unidades sunat-monitor*, codigo, venv, navegador y la regla de firewall 8732."
echo "No se tocan LiciFast ni los paquetes del sistema."
read -r -p "Escribe DESINSTALAR para continuar: " r || true
[ "${r:-}" = "DESINSTALAR" ] || { echo "Cancelado: no se cambio nada."; exit 0; }

# ── BLOQUE 1: detener y quitar unidades. Deshacer: sudo bash instalar.sh ─────
systemctl disable --now sunat-monitor.timer sunat-monitor-web.service 2>/dev/null || true
systemctl stop sunat-monitor.service 2>/dev/null || true
rm -f /etc/systemd/system/sunat-monitor.service /etc/systemd/system/sunat-monitor.timer \
      /etc/systemd/system/sunat-monitor-web.service
systemctl daemon-reload
systemctl reset-failed 'sunat-monitor*' 2>/dev/null || true
echo "BLOQUE-1-OK"

# ── BLOQUE 2: firewall. Deshacer: sudo ufw allow in on tailscale0 to any port 8732 proto tcp
if ufw show added | grep -q 'allow in on tailscale0 to any port 8732 proto tcp'; then
    ufw delete allow in on tailscale0 to any port 8732 proto tcp
fi
echo "BLOQUE-2-OK"

# ── BLOQUE 3: codigo y entornos. Deshacer: sudo bash instalar.sh ─────────────
cd /
rm -rf "$BASE/app" "$BASE/app.anterior" "$BASE/app.nuevo" "$BASE/venv" "$BASE/pw-browsers"
echo "BLOQUE-3-OK"

# ── BLOQUE 4: datos y secretos (opcional). NO TIENE VUELTA ATRAS ─────────────
echo "Quedan: $BASE/data, $BASE/respaldos, $ETC y el usuario sunatmon."
echo "Borrarlos es PERMANENTE: se pierde el historial y habria que volver a subir claves."
read -r -p "Escribe BORRAR DATOS para eliminarlos, o Enter para conservarlos: " r || true
if [ "${r:-}" = "BORRAR DATOS" ]; then
    rm -rf "$BASE" "$ETC"
    userdel sunatmon 2>/dev/null || true
    echo "Datos, secretos y usuario eliminados."
else
    echo "Conservados: $BASE/data, $BASE/respaldos (si existe), $ETC, usuario sunatmon."
fi
echo "BLOQUE-4-OK"
