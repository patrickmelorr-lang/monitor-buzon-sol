"""Los dos archivos que el portal SÍ escribe.

El portal no lanza procesos. «Revisar ahora» deja una nota en `solicitud.json` y el
timer de systemd la recoge en su próximo tic. Hay tres razones para hacerlo así:

- **Un solo dueño del candado.** Si el portal arrancara el robot por su cuenta, dos
  revisiones podrían pisarse: once sesiones de Chrome abriéndose a la vez contra SUNAT.
- **El portal corre como un usuario sin permisos.** No necesita acceso ni a Chromium ni
  a las credenciales cifradas: una falla en la web no llega a las claves SOL.
- **Si el robot muere, el portal sigue en pie** para contar qué pasó, que es justo
  cuando más falta hace.

La escritura es atómica (archivo temporal + `replace`), así que el timer nunca lee
media nota.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import ajustes


def _escribir(ruta: Path, datos: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(ruta.suffix + ".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, ruta)                      # atómico: o está la nota vieja o la nueva


def _leer(ruta: Path) -> dict:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except Exception:                          # noqa: BLE001  (no existe o quedó a medias)
        return {}


# ───────────────────────── revisar ahora ─────────────────────────
def pedir_revision(quien: str) -> dict:
    nota = {
        "solicitado": datetime.now().isoformat(timespec="seconds"),
        "por": quien,
        "origen": "portal",
        "atendido": None,
    }
    _escribir(ajustes.SOLICITUD, nota)
    return nota


def solicitud() -> dict:
    """Qué hay pendiente. El robot borra el archivo (o rellena `atendido`) cuando la toma."""
    nota = _leer(ajustes.SOLICITUD)
    if not nota:
        return {"pendiente": False}
    return {
        "pendiente": not nota.get("atendido"),
        "solicitado": nota.get("solicitado", ""),
        "por": nota.get("por", ""),
        "atendido": nota.get("atendido"),
    }


# ──────────────────────── revisión automática ────────────────────────
def automatico_activo() -> bool:
    """Si el archivo no existe se asume ACTIVO.

    Es la opción prudente: ante un archivo borrado por accidente, el monitor sigue
    vigilando. Lo caro es dejar de mirar el buzón, no una vuelta de más."""
    nota = _leer(ajustes.AUTOMATICO)
    if "activo" not in nota:
        return True
    return bool(nota["activo"])


def fijar_automatico(activo: bool, quien: str) -> dict:
    nota = {
        "activo": bool(activo),
        "cambiado": datetime.now().isoformat(timespec="seconds"),
        "por": quien,
    }
    _escribir(ajustes.AUTOMATICO, nota)
    return nota


def detalle_automatico() -> dict:
    nota = _leer(ajustes.AUTOMATICO)
    return {
        "activo": automatico_activo(),
        "cambiado": nota.get("cambiado", ""),
        "por": nota.get("por", ""),
    }
