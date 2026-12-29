#!/usr/bin/env bash
# Funciones compartidas por instalar.sh y actualizar.sh. No se ejecuta solo.

BASE=/opt/sunat-monitor
APP=$BASE/app
VENV=$BASE/venv
DATOS=$BASE/data
NAVEGADORES=$BASE/pw-browsers
ETC=/etc/sunat-monitor
ENVF=$ETC/sunat-monitor.env
USUARIO=sunatmon
UNIDADES="sunat-monitor.service sunat-monitor.timer sunat-monitor-web.service"

AQUI=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
ORIGEN=$(cd "$AQUI/../.." && pwd -P)          # raiz del proyecto (contiene robot/ y servidor/)

umask 022

fallo()  { echo "ERROR: $*" >&2; exit 1; }
aviso()  { echo "AVISO: $*" >&2; }
exigir_root() { [ "$(id -u)" -eq 0 ] || fallo "ejecutalo con sudo: sudo bash $0"; }

confirmar() {   # confirmar "pregunta"  -> solo continua si se escribe SI
    local r=""
    read -r -p "$1 Escribe SI para continuar: " r || true
    [ "$r" = "SI" ]
}

valor_env() {   # valor_env CLAVE -> valor en el .env (sin ejecutarlo)
    [ -f "$ENVF" ] || return 0
    sed -n "s/^$1=//p" "$ENVF" | tail -n1 | tr -d '\r' | sed -e "s/^['\"]//" -e "s/['\"]\$//"
}

comprobar_origen() {
    [ -f "$ORIGEN/robot/robot.py" ] || fallo "no encuentro $ORIGEN/robot/robot.py"
    [ -f "$ORIGEN/servidor/portal/app.py" ] || aviso "no esta servidor/portal/app.py: el portal no arrancara (ver PORTAL_APP en LEEME.md)"
    case "$ORIGEN/" in "$BASE"/*) fallo "ejecuta el guion desde la copia subida, no desde $BASE" ;; esac
}

# Copia robot/ y servidor/ a app.nuevo y lo intercambia; la version previa queda en app.anterior.
# Se excluyen datos, claves y hojas de calculo: nunca entran en la carpeta de codigo.
instalar_codigo() {
    local nuevo=$BASE/app.nuevo
    rm -rf "$nuevo"
    install -d -m 750 "$nuevo"
    tar -C "$ORIGEN" \
        --exclude='__pycache__' --exclude='*.pyc' --exclude='data' --exclude='logs' --exclude='images' \
        --exclude='*.cifradas' --exclude='*.xlsx' --exclude='.env' --exclude='*.env' \
        -cf - robot servidor | tar -C "$nuevo" --no-same-owner -xf -
    # Si se subio desde Windows, quitar los retornos de carro de guiones y unidades.
    find "$nuevo" -type f \( -name '*.sh' -o -name '*.service' -o -name '*.timer' \) -exec sed -i 's/\r$//' {} +
    chown -R root:"$USUARIO" "$nuevo"
    chmod -R u=rwX,g=rX,o= "$nuevo"
    if [ -d "$APP" ]; then
        rm -rf "$BASE/app.anterior"
        mv "$APP" "$BASE/app.anterior"
    fi
    mv "$nuevo" "$APP"
}

instalar_dependencias() {
    [ -x "$VENV/bin/python" ] || /usr/bin/python3.14 -m venv "$VENV"
    "$VENV/bin/python" -m pip install --quiet --upgrade pip
    # Robot: lista fija. Portal: su requirements.txt. starlette<1 porque el portal usa la
    # firma antigua de TemplateResponse(nombre, contexto).
    local req=()
    [ -f "$APP/servidor/portal/requirements.txt" ] && req=(-r "$APP/servidor/portal/requirements.txt")
    "$VENV/bin/python" -m pip install --quiet --upgrade \
        playwright openpyxl keyring cryptography truststore \
        fastapi 'starlette<1' uvicorn python-multipart itsdangerous jinja2 "${req[@]}"
    chmod -R a+rX "$VENV"
}

# Chromium y sus librerias. Si Playwright aun no reconoce esta version de Ubuntu,
# se reintenta declarandose como 24.04.
instalar_navegador() {
    install -d -m 755 "$NAVEGADORES"
    if ! PLAYWRIGHT_BROWSERS_PATH=$NAVEGADORES "$VENV/bin/python" -m playwright install --with-deps chromium; then
        aviso "reintento declarando Ubuntu 24.04 a Playwright"
        PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=ubuntu24.04-x64 PLAYWRIGHT_BROWSERS_PATH=$NAVEGADORES \
            "$VENV/bin/python" -m playwright install --with-deps chromium \
            || fallo "no se pudo instalar Chromium"
    fi
    chmod -R a+rX "$NAVEGADORES"
}

# Abre Chromium con ventana (dentro de Xvfb) como sunatmon, sin salir a internet.
probar_navegador() {
    ( cd /tmp && runuser -u "$USUARIO" -- env HOME=/tmp PLAYWRIGHT_BROWSERS_PATH="$NAVEGADORES" \
        xvfb-run -a "$VENV/bin/python" -c '
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(headless=False); b.new_page(); b.close()
' ) || fallo "Chromium no arranca como $USUARIO dentro de Xvfb"
}

instalar_unidades() {
    local u
    for u in $UNIDADES; do
        install -m 644 -o root -g root "$APP/servidor/despliegue/systemd/$u" "/etc/systemd/system/$u"
    done
    systemd-analyze verify /etc/systemd/system/sunat-monitor* || aviso "systemd-analyze reporto observaciones"
    systemctl daemon-reload
}

verificar_portal() {   # cualquier respuesta HTTP vale (login, redireccion...)
    local host puerto codigo i
    host=$(valor_env HOST); puerto=$(valor_env PORT)
    for i in $(seq 1 30); do
        codigo=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "http://$host:$puerto/") || true
        if [ -n "$codigo" ] && [ "$codigo" != "000" ] && [ "$codigo" -lt 500 ]; then
            echo "Portal responde en http://$host:$puerto/ (HTTP $codigo)"; return 0
        fi
        sleep 2
    done
    return 1
}
