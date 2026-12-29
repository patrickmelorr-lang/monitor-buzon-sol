"""Configuración del portal, toda por variables de entorno.

El portal no guarda nada en archivos de configuración: en el servidor los valores
llegan desde la unidad de systemd (`EnvironmentFile=`), que es donde vive el secreto.
Así el repositorio no contiene ninguna clave.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

AQUI = Path(__file__).resolve().parent


def _texto(nombre: str, por_defecto: str = "") -> str:
    return (os.environ.get(nombre) or por_defecto).strip()


def _entero(nombre: str, por_defecto: int) -> int:
    try:
        return int(_texto(nombre) or por_defecto)
    except ValueError:
        return por_defecto


# Dónde vive monitor.db. En el servidor: /opt/monitor-sunat/data.
# En local, por omisión, la carpeta data/ del robot de este mismo repositorio.
DATA_DIR = Path(_texto("DATA_DIR") or (AQUI.parent.parent / "robot" / "data")).resolve()
BASE = DATA_DIR / "monitor.db"

# Archivos de señal: lo ÚNICO que el portal escribe.
SOLICITUD = DATA_DIR / "solicitud.json"
AUTOMATICO = DATA_DIR / "automatico.json"

PORTAL_PASSWORD = _texto("PORTAL_PASSWORD")
ADMIN_PASSWORD = _texto("ADMIN_PASSWORD")        # opcional: si falta, nadie es administrador

# Sin SESSION_SECRET el portal igual arranca, pero con una clave de un solo uso:
# al reiniciar el servicio todas las sesiones caducan. En el servidor hay que fijarla.
SESSION_SECRET = _texto("SESSION_SECRET") or secrets.token_urlsafe(32)
SECRETO_EFIMERO = not _texto("SESSION_SECRET")

HOST = _texto("HOST", "127.0.0.1")
PORT = _entero("PORT", 8732)

# Cada cuántos minutos corre el timer de systemd. Solo sirve para estimar la próxima
# vuelta en pantalla; quien manda de verdad es el timer.
INTERVALO_MIN = _entero("INTERVALO_MIN", 30)

# Cookie marcada como segura solo si se sirve por HTTPS (detrás de nginx con TLS).
COOKIE_SEGURA = _texto("COOKIE_SEGURA", "no").lower() in ("1", "si", "sí", "true", "yes")
HORAS_SESION = _entero("HORAS_SESION", 12)

LIMITE_NOTIFICACIONES = _entero("LIMITE_NOTIFICACIONES", 300)

MARCA = {
    "titulo": "Monitor de Notificaciones SUNAT",
    "organizacion": "Grupo Zaragoza",
}


def configuracion_valida() -> list[str]:
    """Problemas que impiden o desaconsejan arrancar. Vacío = todo en orden."""
    fallas = []
    if not PORTAL_PASSWORD:
        fallas.append("Falta PORTAL_PASSWORD: sin contraseña nadie podría entrar.")
    if ADMIN_PASSWORD and ADMIN_PASSWORD == PORTAL_PASSWORD:
        fallas.append("ADMIN_PASSWORD no puede ser igual a PORTAL_PASSWORD: "
                      "entonces cualquiera sería administrador.")
    return fallas
