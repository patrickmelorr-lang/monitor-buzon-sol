#!/usr/bin/env bash
# Despliega una version nueva del codigo sin tocar datos ni secretos.
#   sudo bash actualizar.sh              instala el codigo de la copia recien subida
#   sudo bash actualizar.sh --revertir   vuelve a la version anterior del codigo
set -Eeuo pipefail
trap 'echo "ERROR en la linea $LINENO. El timer puede haber quedado detenido; ver LEEME.md (revertir)" >&2' ERR
# shellcheck source=comun.sh
source "$(dirname "${BASH_SOURCE[0]}")/comun.sh"

exigir_root
[ -d "$APP" ] && [ -f "$ENVF" ] || fallo "no esta instalado: usa instalar.sh"
MODO=${1:-}
case "$MODO" in ""|--revertir) ;; *) fallo "opcion desconocida: $MODO" ;; esac

# ── BLOQUE 1: comprobaciones y pausa (no corta una revision en curso) ────────
# Deshacer: sudo systemctl start sunat-monitor.timer sunat-monitor-web.service
if [ "$MODO" = "--revertir" ]; then
    [ -d "$BASE/app.anterior" ] || fallo "no hay version anterior guardada"
else
    comprobar_origen
fi
timer_activo=no; web_activa=no
systemctl is-active --quiet sunat-monitor.timer && timer_activo=si
systemctl is-enabled --quiet sunat-monitor-web.service 2>/dev/null && web_activa=si
systemctl stop sunat-monitor.timer
while [ "$(systemctl show -p ActiveState --value sunat-monitor.service)" = "activating" ]; do
    echo "Hay una revision en curso; espero..."; sleep 15
done
systemctl stop sunat-monitor-web.service
echo "BLOQUE-1-OK"

# ── BLOQUE 2: respaldo de datos (solo root puede leerlo) ─────────────────────
# Deshacer: sudo tar -C /opt/sunat-monitor -xzf /opt/sunat-monitor/respaldos/<archivo>
install -d -m 700 -o root -g root "$BASE/respaldos"
respaldo=$BASE/respaldos/datos-$(date +%Y%m%d-%H%M%S).tar.gz
( umask 077; tar -C "$BASE" --exclude='data/logs' -czf "$respaldo" data )
# Se conservan los 10 mas recientes.
ls -1t "$BASE"/respaldos/datos-*.tar.gz | tail -n +11 | xargs -r rm -f
echo "Respaldo: $respaldo"
echo "BLOQUE-2-OK"

# ── BLOQUE 3: codigo ─────────────────────────────────────────────────────────
# Deshacer: sudo bash actualizar.sh --revertir
if [ "$MODO" = "--revertir" ]; then
    mv "$APP" "$BASE/app.descartada"
    mv "$BASE/app.anterior" "$APP"
    mv "$BASE/app.descartada" "$BASE/app.anterior"
else
    instalar_codigo
fi
echo "BLOQUE-3-OK"

# ── BLOQUE 4: librerias, navegador y unidades ────────────────────────────────
# Deshacer: sudo bash actualizar.sh --revertir
instalar_dependencias
instalar_navegador
probar_navegador
instalar_unidades
echo "BLOQUE-4-OK"

# ── BLOQUE 5: reactivar y verificar ──────────────────────────────────────────
# Deshacer: sudo bash actualizar.sh --revertir
if [ "$web_activa" = si ]; then
    systemctl start sunat-monitor-web.service
    verificar_portal || fallo "el portal no responde: sudo bash actualizar.sh --revertir"
fi
if [ "$timer_activo" = si ]; then
    systemctl start sunat-monitor.timer
    systemctl list-timers sunat-monitor.timer --no-pager
else
    aviso "el timer no estaba activo antes: se deja detenido"
fi
echo "BLOQUE-5-OK"
