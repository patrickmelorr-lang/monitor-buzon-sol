"""Reglas de negocio: qué tipo de documento es y qué tan urgente es."""

from __future__ import annotations
import re

RE_TIPO_NUM = re.compile(
    r"Notificaci[oó]n\s+(?:de\s+)?(?P<tipo>.+?)\s+N\s*\.?\s*[°º]\s*(?P<num>\d[\dA-Z-]{5,})", re.I)   # incluye Esquelas: 003577020267E1600

# Etiquetas de color que pone SUNAT en el buzón (ver hoja ETIQUETAS del Excel)
PRIORIDAD_POR_ETIQUETA = {
    "RESOLUCIONES DE EJECUCIÓN COACTIVA": "ALTA",
    "RESOLUCIONES DE COBRANZA": "ALTA",
    "VALORES": "ALTA",
    "RESOLUCIONES DE FISCALIZACION": "ALTA",
    "ÓRDENES DE PAGO": "ALTA",
    "RESOLUCIONES DE FRACCIONAMIENTO": "MEDIA",
    "RESOLUCIONES NO CONTENCIOSAS": "MEDIA",
    "AVISOS": "BAJA",
    "NOTIFICACIONES ANTERIORES": "BAJA",
}

# Palabras del asunto que por sí solas indican urgencia (embargo, cobranza, multas...)
# Palabras del asunto que por sí solas indican urgencia: cobranza en marcha, deuda
# determinada o un plazo que ya corre. Se escriben sin tildes (ver _sin_tildes).
PALABRAS_URGENTES = ("coactiva", "embargo", "retencion a terceros", "multa",
                     "determinacion", "orden de pago", "requerimiento", "fiscalizacion",
                     "ingreso como recaudacion", "perdida de fraccionamiento")


def tipo_y_numero(asunto: str) -> tuple[str, str]:
    m = RE_TIPO_NUM.search(asunto)
    if not m:
        return "", ""
    return m.group("tipo").strip(" -"), m.group("num")


ORDEN = {"ALTA": 3, "MEDIA": 2, "BAJA": 1}


def prioridad(etiqueta: str, asunto: str) -> str:
    """Urgencia de una notificación: "ALTA", "MEDIA" o "BAJA".

    etiqueta: etiqueta de color de SUNAT, en MAYÚSCULAS (puede venir vacía).
    asunto:   texto completo, p. ej. "Notificación Resolución Coactiva Retención a
              Terceros N° 0300071919581".

    Se consultan las dos fuentes y **gana la más urgente**. La etiqueta es fiable pero
    gruesa; el asunto es específico. Un documento de cobranza mal etiquetado seguiría
    siendo urgente, así que ninguna fuente puede rebajar a la otra.

    Ante la duda, MEDIA y nunca BAJA: subestimar una notificación cuesta mucho más que
    mirar de más una que no era urgente.
    """
    por_etiqueta = PRIORIDAD_POR_ETIQUETA.get((etiqueta or "").strip().upper())
    texto = _sin_tildes((asunto or "").lower())
    por_asunto = "ALTA" if any(p in texto for p in PALABRAS_URGENTES) else None

    candidatas = [p for p in (por_etiqueta, por_asunto) if p]
    if not candidatas:
        return "MEDIA"
    return max(candidatas, key=lambda p: ORDEN[p])


def _sin_tildes(t: str) -> str:
    """Compara sin depender de tildes: SUNAT escribe a veces 'determinacion'."""
    for a, b in (("á", "a"), ("é", "e"), ("í", "i"), ("ó", "o"), ("ú", "u")):
        t = t.replace(a, b)
    return t
