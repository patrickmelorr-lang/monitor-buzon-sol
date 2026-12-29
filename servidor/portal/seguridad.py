"""Entrada al portal: una contraseña compartida y una cookie de sesión firmada.

No hay registro de usuarios ni base de cuentas a propósito. Son dos personas y el
portal solo se publica dentro de la red/VPN del servidor; una tabla de usuarios sería
otra cosa más que mantener y otro sitio donde equivocarse.

Dos contraseñas distintas dan dos papeles:
  · PORTAL_PASSWORD → «lectora» (la contadora): ve todo, no toca nada.
  · ADMIN_PASSWORD  → «administrador» (Patrick): además puede pedir una revisión y
    apagar o encender la revisión automática. Si no se define, nadie es administrador.

La comparación va con `hmac.compare_digest`: tarda lo mismo acierte o falle, así que
no se puede adivinar la clave letra por letra midiendo el tiempo de respuesta.
"""
from __future__ import annotations

import hmac
import time
from collections import defaultdict

from fastapi import HTTPException, Request, status
from fastapi.responses import RedirectResponse

import ajustes

LECTORA = "lectora"
ADMINISTRADOR = "administrador"

# Freno a la fuerza bruta. En memoria y por IP: se pierde al reiniciar, y es suficiente
# para un portal interno. Lo que importa es que no se puedan probar miles de claves.
MAX_INTENTOS = 8
VENTANA_S = 300
_intentos: dict[str, list[float]] = defaultdict(list)


def _ip(peticion: Request) -> str:
    # Detrás de nginx la IP real llega en X-Forwarded-For. Solo se usa para contar
    # intentos, nunca para decidir permisos: una cabecera se falsifica sin esfuerzo.
    reenviada = peticion.headers.get("x-forwarded-for", "")
    if reenviada:
        return reenviada.split(",")[0].strip()
    return peticion.client.host if peticion.client else "desconocida"


def bloqueado(peticion: Request) -> int:
    """Segundos que faltan para poder reintentar. 0 = puede intentar."""
    ahora = time.time()
    recientes = [t for t in _intentos[_ip(peticion)] if ahora - t < VENTANA_S]
    _intentos[_ip(peticion)] = recientes
    if len(recientes) < MAX_INTENTOS:
        return 0
    return int(VENTANA_S - (ahora - recientes[0])) + 1


def anotar_fallo(peticion: Request) -> None:
    _intentos[_ip(peticion)].append(time.time())


def limpiar_fallos(peticion: Request) -> None:
    _intentos.pop(_ip(peticion), None)


def papel_de(clave: str) -> str | None:
    """Qué papel corresponde a esa contraseña, o None si no corresponde ninguno."""
    clave = (clave or "").encode()
    if ajustes.ADMIN_PASSWORD and hmac.compare_digest(clave, ajustes.ADMIN_PASSWORD.encode()):
        return ADMINISTRADOR
    if ajustes.PORTAL_PASSWORD and hmac.compare_digest(clave, ajustes.PORTAL_PASSWORD.encode()):
        return LECTORA
    return None


def abrir_sesion(peticion: Request, papel: str) -> None:
    peticion.session.clear()
    peticion.session["papel"] = papel
    peticion.session["desde"] = int(time.time())


def cerrar_sesion(peticion: Request) -> None:
    peticion.session.clear()


def papel_sesion(peticion: Request) -> str | None:
    papel = peticion.session.get("papel")
    return papel if papel in (LECTORA, ADMINISTRADOR) else None


class NecesitaEntrar(Exception):
    """Sin sesión: la vista HTML redirige al formulario en vez de mostrar un 401 seco."""

    def __init__(self, destino: str = "/"):
        self.destino = destino


def exigir_sesion(peticion: Request) -> str:
    """Dependencia de FastAPI para toda vista HTML protegida."""
    papel = papel_sesion(peticion)
    if not papel:
        raise NecesitaEntrar(peticion.url.path)
    return papel


def exigir_administrador(peticion: Request) -> str:
    papel = exigir_sesion(peticion)
    if papel != ADMINISTRADOR:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Esta sección es solo para el administrador.")
    return papel


def a_login(destino: str = "/") -> RedirectResponse:
    destino = destino if destino.startswith("/") and not destino.startswith("//") else "/"
    return RedirectResponse(f"/login?destino={destino}", status_code=status.HTTP_303_SEE_OTHER)
