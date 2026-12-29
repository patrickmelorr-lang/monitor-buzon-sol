#!/usr/bin/env bash
# Instala el Monitor de Notificaciones SUNAT. Uso:  sudo bash instalar.sh
# Se puede repetir: la 1a vez deja todo preparado; tras completar secretos y datos,
# la 2a vez activa el portal y el timer. No toca LiciFast (/opt/licifast, puerto 8731).
set -Eeuo pipefail
trap 'echo "ERROR en la linea $LINENO: instalacion detenida" >&2' ERR
# shellcheck source=comun.sh
source "$(dirname "${BASH_SOURCE[0]}")/comun.sh"

exigir_root

# ── BLOQUE 1: comprobaciones y paquetes del sistema ──────────────────────────
# Deshacer: nada (los paquetes apt se pueden dejar).
comprobar_origen
[ -x /usr/bin/python3.14 ] || fallo "falta python3.14"
faltan=()
/usr/bin/python3.14 -c 'import ensurepip' 2>/dev/null || faltan+=(python3.14-venv)
command -v xvfb-run >/dev/null || faltan+=(xvfb)
command -v xauth    >/dev/null || faltan+=(xauth)
command -v curl     >/dev/null || faltan+=(curl)
if [ "${#faltan[@]}" -gt 0 ]; then
    apt-get update
    apt-get install -y "${faltan[@]}"
fi
[ "$(timedatectl show -p Timezone --value)" = "America/Lima" ] \
    || aviso "la zona horaria no es America/Lima (corregir: sudo timedatectl set-timezone America/Lima)"
if ! systemctl is-active --quiet sunat-monitor-web.service && ss -Hltn "sport = :8732" | grep -q .; then
    fallo "el puerto 8732 ya esta ocupado por otro programa"
fi
echo "BLOQUE-1-OK"

# ── BLOQUE 2: usuario de sistema sin acceso ──────────────────────────────────
# Deshacer: sudo userdel sunatmon
if ! id "$USUARIO" >/dev/null 2>&1; then
    useradd --system --user-group --no-create-home --home-dir /nonexistent \
        --shell /usr/sbin/nologin "$USUARIO"
fi
echo "BLOQUE-2-OK"

# ── BLOQUE 3: carpetas y permisos ────────────────────────────────────────────
# Deshacer: sudo bash desinstalar.sh (pregunta antes de borrar datos y secretos)
install -d -m 755 -o root -g root "$BASE"
install -d -m 750 -o "$USUARIO" -g "$USUARIO" "$DATOS" "$DATOS/logs"
install -d -m 750 -o root -g "$USUARIO" "$ETC"
echo "BLOQUE-3-OK"

# ── BLOQUE 4: codigo (solo lectura para el servicio) ─────────────────────────
# Deshacer: sudo bash actualizar.sh --revertir   (vuelve a app.anterior)
instalar_codigo
echo "BLOQUE-4-OK"

# ── BLOQUE 5: entorno virtual y librerias ────────────────────────────────────
# Deshacer: sudo rm -rf /opt/sunat-monitor/venv
instalar_dependencias
echo "BLOQUE-5-OK"

# ── BLOQUE 6: Chromium de Playwright y prueba dentro de Xvfb ─────────────────
# Deshacer: sudo rm -rf /opt/sunat-monitor/pw-browsers
instalar_navegador
probar_navegador
echo "BLOQUE-6-OK"

# ── BLOQUE 7: archivo de secretos (vacio; lo completa una persona) ───────────
# Deshacer: sudo rm /etc/sunat-monitor/sunat-monitor.env
if [ ! -f "$ENVF" ]; then
    sed 's/\r$//' "$AQUI/sunat-monitor.env.ejemplo" > "$ETC/.env.tmp"
    install -m 600 -o root -g "$USUARIO" "$ETC/.env.tmp" "$ENVF"
    rm -f "$ETC/.env.tmp"
    echo "Creado $ENVF con los secretos VACIOS."
else
    chown root:"$USUARIO" "$ENVF"; chmod 600 "$ENVF"
    echo "Ya existe $ENVF: no se modifica su contenido."
fi
echo "BLOQUE-7-OK"

# ── BLOQUE 8: unidades systemd (sin activarlas todavia) ──────────────────────
# Deshacer: sudo rm /etc/systemd/system/sunat-monitor* && sudo systemctl daemon-reload
instalar_unidades
echo "BLOQUE-8-OK"

# ── BLOQUE 9: firewall, solo por la interfaz de Tailscale (pide confirmacion) ─
# Deshacer: sudo ufw delete allow in on tailscale0 to any port 8732 proto tcp
if ufw show added | grep -q 'allow in on tailscale0 to any port 8732 proto tcp'; then
    echo "La regla ya existe."
elif confirmar "Se abrira el puerto 8732/tcp SOLO en tailscale0."; then
    ufw allow in on tailscale0 to any port 8732 proto tcp
else
    aviso "firewall sin cambios"
fi
echo "BLOQUE-9-OK"

# ── BLOQUE 10: activar portal y timer si ya estan los secretos y los datos ────
# Deshacer: sudo systemctl disable --now sunat-monitor.timer sunat-monitor-web.service
pendiente=()
for v in TG_TOKEN TG_CHAT_ID COFRE_PASSWORD PORTAL_PASSWORD ADMIN_PASSWORD SESSION_SECRET DATA_DIR HOST PORT; do
    [ -n "$(valor_env "$v")" ] || pendiente+=("variable $v en $ENVF")
done
[ "$(valor_env PORT)" = "8732" ] || aviso "PORT no es 8732: la regla de firewall no coincidira"
for f in REGISTRO-NOTIFICACIONES-SUNAT.xlsx credenciales.cifradas; do
    if [ -f "$DATOS/$f" ]; then
        chown "$USUARIO:$USUARIO" "$DATOS/$f"; chmod 640 "$DATOS/$f"
    else
        pendiente+=("archivo $DATOS/$f")
    fi
done
if [ "${#pendiente[@]}" -gt 0 ]; then
    echo "BLOQUE-10-PENDIENTE. Falta:"
    printf '  - %s\n' "${pendiente[@]}"
    echo "Completalo (ver LEEME.md) y vuelve a ejecutar: sudo bash instalar.sh"
    exit 0
fi
systemctl enable sunat-monitor-web.service sunat-monitor.timer
systemctl restart sunat-monitor-web.service sunat-monitor.timer
echo "BLOQUE-10-OK"

# ── BLOQUE 11: verificacion final ────────────────────────────────────────────
# Deshacer: nada (solo consulta).
for u in $UNIDADES; do
    systemctl cat "$u" >/dev/null || fallo "no existe la unidad $u"
    echo "Existe: $u"
done
systemctl is-enabled --quiet sunat-monitor.timer || fallo "el timer no esta habilitado"
systemctl is-active  --quiet sunat-monitor.timer || fallo "el timer no esta activo"
systemctl list-timers sunat-monitor.timer --no-pager
verificar_portal || fallo "el portal no responde (ver: journalctl -u sunat-monitor-web -n 50)"
echo "BLOQUE-11-OK"
echo "Primera revision a mano: sudo systemctl start sunat-monitor.service"
