"""El lado del robot de las señales que escribe el portal.

El portal no lanza procesos: deja una nota en la carpeta de datos y el robot la recoge
al despertar. Este módulo es la otra mitad de `servidor/portal/senales.py` y respeta su
mismo formato:

    solicitud.json    {"solicitado": ..., "por": ..., "origen": ..., "atendido": null}
    automatico.json   {"activo": true|false, "cambiado": ..., "por": ...}

Por qué el robot decide y no el portal: así hay **un solo dueño del navegador y del
candado**. Si la web pudiera arrancar revisiones, dos podrían solaparse y abrir once
sesiones de Chrome a la vez contra SUNAT.

El temporizador despierta al robot cada pocos minutos; en cada despertar decide si
toca trabajar. Un despertar que no toca cuesta milisegundos y no abre el navegador.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import config

SOLICITUD = config.DIR_DATOS / "solicitud.json"
AUTOMATICO = config.DIR_DATOS / "automatico.json"


def _leer(ruta: Path) -> dict:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except Exception:                          # no existe, o quedó a medias
        return {}


def _escribir(ruta: Path, datos: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(ruta.suffix + ".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, ruta)                      # atómico: nunca se lee media nota


def hay_solicitud(maxima_edad_min: int = 120) -> bool:
    """¿Alguien pulsó «Revisar ahora» y sigue sin atenderse?

    Una solicitud vieja se ignora a propósito: si el servidor estuvo apagado toda la
    noche, al encenderlo nadie quiere que dispare la revisión que se pidió ayer.
    """
    nota = _leer(SOLICITUD)
    if not nota or nota.get("atendido"):
        return False
    try:
        pedida = datetime.fromisoformat(nota["solicitado"])
    except Exception:
        return False
    return datetime.now() - pedida < timedelta(minutes=maxima_edad_min)


def atender_solicitud() -> None:
    """Se marca atendida ANTES de revisar, no después.

    Si se marcara al final y la revisión fallara a la mitad, el siguiente despertar
    la vería pendiente otra vez y entraría en un bucle de reintentos."""
    nota = _leer(SOLICITUD)
    if nota:
        nota["atendido"] = datetime.now().isoformat(timespec="seconds")
        _escribir(SOLICITUD, nota)


def automatico_activo() -> bool:
    """En pausa solo si el portal lo dice. Si el archivo falta o está ilegible, se
    asume activo: lo caro es dejar de mirar el buzón, no una vuelta de más."""
    nota = _leer(AUTOMATICO)
    return bool(nota["activo"]) if "activo" in nota else True


def por_que_corre(minutos_desde_ultima: float | None, intervalo_min: int) -> str | None:
    """Decide si este despertar debe revisar, y por qué.

    Devuelve "solicitud", "programada" o None (no toca). Separarlo así lo hace fácil
    de probar sin temporizadores ni relojes.
    """
    if hay_solicitud():
        return "solicitud"
    if not automatico_activo():
        return None
    if minutos_desde_ultima is None or minutos_desde_ultima >= intervalo_min:
        return "programada"
    return None
