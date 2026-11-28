"""Datos de prueba ANONIMIZADOS.

Nada aquí corresponde a una empresa real. Los RUC inventados empiezan por 99, que no
es un prefijo válido en Perú: así ni el guardián de commits ni una búsqueda los
confunden con los de verdad.

Los fragmentos de HTML reproducen la estructura observada en el visor de SUNAT
(clases y textos), nunca contenido real de un buzón.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "robot"))

RUC_FALSO = "99900000001"
OTRO_RUC_FALSO = "99900000002"


def _tarjeta(asunto: str, fecha: str, etiqueta: str) -> str:
    return f"""<div class="list-group-item">
      <span>ASUNTO: {asunto}</span><p><small>{fecha}</small></p>
      <span class="label">{etiqueta}</span></div>"""


@pytest.fixture
def html_con_datos() -> str:
    """Buzón con 3 notificaciones y su contador."""
    tarjetas = "".join([
        _tarjeta("Notificación de Resolución de Determinación N° 000-000-0000001",
                 "10/11/2026 20:33:55", "VALORES"),
        _tarjeta("Notificación Resolución Coactiva Retención a Terceros N° 0000000000001",
                 "02/11/2026 15:53:49", "RESOLUCIONES DE COBRANZA"),
        _tarjeta("Notificación de RCA - Liberación de Fondos Procedente N.° 0000000000002",
                 "29/10/2026 16:40:31", "RESOLUCIONES NO CONTENCIOSAS"),
    ])
    return f"""<html><body><div>Buscar por asunto</div>
      <span class="cant-correo">1-3 de 3</span>{tarjetas}</body></html>"""


@pytest.fixture
def html_vacio() -> str:
    """Buzón vacío tal como lo escribe SUNAT: el 'hasta' es menor que el 'desde'."""
    return """<html><body><div>Buscar por asunto</div><div>MIS CARPETAS</div>
      <span class="cant-correo">1-0 de 0</span></body></html>"""


@pytest.fixture
def html_tramo_parcial() -> str:
    """El contador anuncia 17 pero solo hay 2 tarjetas en el DOM (carga por tramos)."""
    tarjetas = "".join([
        _tarjeta("Notificación de Orden de Pago N° 000-000-0000002", "26/06/2026 19:55:48", "VALORES"),
        _tarjeta("Notificación Esquela N° 000000000000E0000", "30/07/2026 15:24:10", ""),
    ])
    return f"""<html><body><div>Buscar por asunto</div>
      <span class="cant-correo">1-17 de 17</span>{tarjetas}</body></html>"""


@pytest.fixture
def empresa() -> dict:
    return {"ruc": RUC_FALSO, "alias": "EMPRESA UNO", "razon": "EMPRESA UNO S.A.C.",
            "monitorear": "SÍ"}
