"""Lectura de la base del monitor. SOLO LECTURA.

El robot es el único que escribe en `monitor.db`. El portal la abre con
`file:...?mode=ro` y además fija `PRAGMA query_only`, de modo que un error de
programación aquí no puede corromper la memoria del monitor: SQLite rechazaría
la escritura antes de intentarla.

Lo único que el portal escribe son los archivos de señal (`solicitud.json` y
`automatico.json`), y eso vive en `senales.py`.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

import ajustes

# Cómo se le presenta cada estado del robot a una persona de contabilidad.
# Copiado del panel de escritorio (robot/panel.py) para no cambiar el vocabulario
# al que la contadora ya está acostumbrada. La clase define solo el color.
ESTADOS: dict[str, tuple[str, str]] = {
    "OK":              ("Revisada", "bien"),
    "VACIO":           ("Sin notificaciones", "bien"),
    "SIN_CONFIRMAR":   ("No se pudo verificar", "duda"),
    "CAPTCHA":         ("SUNAT pidió verificación", "falla"),
    "LOGIN_FALLIDO":   ("Clave rechazada", "falla"),
    "SESION_ACTIVA":   ("Sesión abierta en SUNAT", "espera"),
    "TIMEOUT":         ("SUNAT no respondió", "espera"),
    "CAMBIO_PAGINA":   ("No se halló el buzón", "falla"),
    "VENTANA_CERRADA": ("Ventana cerrada", "espera"),
    "ERROR":           ("Error", "falla"),
}

ORDEN_PRIORIDAD = {"ALTA": 0, "MEDIA": 1, "BAJA": 2}


class BaseAusente(Exception):
    """La base todavía no existe: el robot aún no ha corrido ni una vez."""


def _conectar() -> sqlite3.Connection:
    if not ajustes.BASE.exists():
        raise BaseAusente(str(ajustes.BASE))
    cx = sqlite3.connect(f"file:{ajustes.BASE.as_posix()}?mode=ro", uri=True, timeout=5)
    cx.row_factory = sqlite3.Row
    # Cinturón y tirantes: mode=ro ya lo impide, query_only lo deja explícito.
    cx.execute("PRAGMA query_only = 1")
    return cx


def _filas(sql: str, parametros: tuple = ()) -> list[sqlite3.Row]:
    with _conectar() as cx:
        return cx.execute(sql, parametros).fetchall()


# ───────────────────────────── formato ─────────────────────────────
def enmascarar_ruc(ruc: str | None) -> str:
    """El RUC identifica a la empresa ante terceros: en pantalla solo van los 4 finales.

    Basta para que la contadora reconozca la fila y no deja el número completo a la
    vista de quien mire el monitor por encima del hombro."""
    ruc = str(ruc or "").strip()
    if len(ruc) <= 4:
        return ruc or "—"
    return "•" * (len(ruc) - 4) + ruc[-4:]


def _momento(valor) -> datetime | None:
    if not valor:
        return None
    if isinstance(valor, datetime):
        return valor
    texto = str(valor).strip().replace("T", " ")[:19]
    for molde in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(texto, molde)
        except ValueError:
            continue
    return None


def fecha_corta(valor) -> str:
    m = _momento(valor)
    return m.strftime("%d/%m %H:%M") if m else (str(valor or "")[:16] or "—")


def fecha_larga(valor) -> str:
    m = _momento(valor)
    return m.strftime("%d/%m/%Y %H:%M") if m else (str(valor or "")[:16] or "—")


def hace_cuanto(valor) -> str:
    """«hace 12 minutos». Es lo que de verdad contesta la pregunta de la contadora:
    ¿esto que veo es de ahora o quedó congelado?"""
    m = _momento(valor)
    if not m:
        return ""
    seg = (datetime.now() - m).total_seconds()
    if seg < 0:
        return "en unos instantes"
    if seg < 90:
        return "hace un momento"
    if seg < 3600:
        return f"hace {int(seg // 60)} minutos"
    if seg < 86400:
        horas = int(seg // 3600)
        return f"hace {horas} hora" + ("s" if horas != 1 else "")
    dias = int(seg // 86400)
    return f"hace {dias} día" + ("s" if dias != 1 else "")


# ───────────────────────────── consultas ─────────────────────────────
def _alias_conocidos() -> dict[str, str]:
    """La tabla `empresas` solo guarda el RUC. El alias aparece en `revisiones` y en
    `notificaciones`, que es lo que el robot va anotando; de ahí se toma."""
    alias: dict[str, str] = {}
    for tabla in ("notificaciones", "revisiones"):
        for f in _filas(f"SELECT ruc, alias FROM {tabla} "
                        f"WHERE alias IS NOT NULL AND alias <> '' AND ruc <> '' "
                        f"GROUP BY ruc"):
            alias.setdefault(str(f["ruc"]), str(f["alias"]))
    return alias


def _ultimas_revisiones() -> dict[str, dict]:
    filas = _filas(
        "SELECT r.* FROM revisiones r "
        "JOIN (SELECT ruc, MAX(id) m FROM revisiones GROUP BY ruc) t "
        "  ON r.ruc = t.ruc AND r.id = t.m")
    return {str(f["ruc"]): dict(f) for f in filas}


def empresas() -> list[dict]:
    """Una fila por empresa conocida, con el resultado de su última revisión.

    Se unen los RUC de `empresas` y los de `revisiones`: así aparece también una
    empresa que el robot acaba de revisar pero que todavía no tiene su carga inicial
    marcada, en vez de desaparecer de la pantalla."""
    registradas = {str(f["ruc"]): dict(f)
                   for f in _filas("SELECT ruc, inicial_hecha, ultimo_estado, ultima_revision "
                                   "FROM empresas WHERE ruc <> ''")}
    revisiones = _ultimas_revisiones()
    alias = _alias_conocidos()

    salida = []
    for ruc in sorted(set(registradas) | set(revisiones)):
        r = revisiones.get(ruc, {})
        crudo = (r.get("estado") or registradas.get(ruc, {}).get("ultimo_estado") or "").strip()
        texto, clase = ESTADOS.get(crudo, (crudo or "Sin revisar", "neutro" if not crudo else "falla"))
        nuevas = int(r.get("nuevas") or 0)
        if nuevas > 0 and clase == "bien":
            # Que haya novedades pesa más que el «revisada»: es lo que la hace entrar a SUNAT.
            texto, clase = ("1 notificación nueva" if nuevas == 1
                            else f"{nuevas} notificaciones nuevas"), "nuevas"
        fecha = r.get("fecha") or registradas.get(ruc, {}).get("ultima_revision")
        salida.append({
            "ruc": ruc,
            "ruc_visible": enmascarar_ruc(ruc),
            "alias": alias.get(ruc) or r.get("alias") or "Empresa sin alias",
            "estado": texto,
            "clase": clase,
            "en_buzon": int(r.get("en_lista") or 0),
            "nuevas": nuevas,
            "revisada": fecha_corta(fecha) if fecha else "—",
            "revisada_hace": hace_cuanto(fecha),
            "inicial_hecha": bool(registradas.get(ruc, {}).get("inicial_hecha")),
        })
    # Primero lo que exige atención: novedades, luego fallas, luego el resto.
    peso = {"nuevas": 0, "falla": 1, "duda": 2, "espera": 3, "neutro": 4, "bien": 5}
    salida.sort(key=lambda e: (peso.get(e["clase"], 9), e["alias"]))
    return salida


def notificaciones(empresa: str = "", prioridad: str = "",
                   limite: int | None = None) -> list[dict]:
    """Notificaciones registradas, de la más reciente a la más antigua.

    Se filtra en SQL con parámetros (nunca con texto pegado a la consulta), aunque la
    base esté en solo lectura: el hábito es lo que evita el descuido del día que no lo esté.
    """
    limite = limite or ajustes.LIMITE_NOTIFICACIONES
    sql = ("SELECT ruc, alias, buzon, deposito, detectada, asunto, tipo, numero, "
           "       etiqueta, prioridad, estado, avisada, silenciosa "
           "FROM notificaciones WHERE asunto <> ''")
    parametros: list = []
    if empresa:
        sql += " AND ruc = ?"
        parametros.append(empresa)
    if prioridad:
        sql += " AND UPPER(COALESCE(prioridad, '')) = ?"
        parametros.append(prioridad.upper())
    sql += " ORDER BY COALESCE(deposito, detectada) DESC LIMIT ?"
    parametros.append(limite)

    filas = []
    for f in _filas(sql, tuple(parametros)):
        prio = (f["prioridad"] or "BAJA").upper()
        filas.append({
            "ruc": str(f["ruc"] or ""),
            "alias": f["alias"] or "—",
            "buzon": f["buzon"] or "",
            "deposito": fecha_larga(f["deposito"]),
            "detectada": fecha_corta(f["detectada"]),
            "detectada_hace": hace_cuanto(f["detectada"]),
            "asunto": f["asunto"] or "",
            "tipo": f["tipo"] or (f["asunto"] or "")[:70],
            "numero": f["numero"] or "—",
            "etiqueta": f["etiqueta"] or "",
            "prioridad": prio,
            "estado": f["estado"] or "",
            "avisada": bool(f["avisada"]),
        })
    return filas


def empresas_para_filtro() -> list[dict]:
    """Solo las que tienen alguna notificación: un filtro con opciones vacías confunde."""
    alias = _alias_conocidos()
    filas = _filas("SELECT ruc, COUNT(*) c FROM notificaciones "
                   "WHERE asunto <> '' AND ruc <> '' GROUP BY ruc")
    salida = [{"ruc": str(f["ruc"]),
               "alias": alias.get(str(f["ruc"]), enmascarar_ruc(f["ruc"])),
               "cantidad": f["c"]} for f in filas]
    salida.sort(key=lambda e: e["alias"])
    return salida


def ultima_vuelta() -> datetime | None:
    f = _filas("SELECT MAX(fecha) f FROM revisiones")
    return _momento(f[0]["f"]) if f else None


def resumen() -> dict:
    """Las cuatro cifras de la cabecera."""
    total = _filas("SELECT COUNT(*) c FROM notificaciones WHERE asunto <> ''")[0]["c"]
    pendientes = _filas("SELECT COUNT(*) c FROM notificaciones "
                        "WHERE asunto <> '' AND estado = 'PENDIENTE'")[0]["c"]
    sin_avisar = _filas("SELECT COUNT(*) c FROM notificaciones "
                        "WHERE asunto <> '' AND avisada = 0 AND silenciosa = 0")[0]["c"]
    alta = _filas("SELECT COUNT(*) c FROM notificaciones "
                  "WHERE asunto <> '' AND estado = 'PENDIENTE' "
                  "AND UPPER(COALESCE(prioridad,'')) = 'ALTA'")[0]["c"]
    ultima = ultima_vuelta()
    return {
        "notificaciones": total,
        "pendientes": pendientes,
        "sin_avisar": sin_avisar,
        "alta_pendiente": alta,
        "ultima_vuelta": ultima,
        "ultima_vuelta_texto": fecha_larga(ultima) if ultima else "todavía no hay vueltas",
        "ultima_vuelta_hace": hace_cuanto(ultima),
    }


def proxima_vuelta(ultima: datetime | None, automatico: bool) -> str:
    """Estimación, no promesa: quien dispara es el timer de systemd. Si ya se pasó la
    hora se dice «en cualquier momento» en vez de mostrar una hora en el pasado, que
    es justo lo que hacía dudar de si el sistema seguía vivo."""
    if not automatico:
        return "revisión automática desactivada"
    if not ultima:
        return "en cuanto el servidor haga la primera vuelta"
    siguiente = ultima + timedelta(minutes=ajustes.INTERVALO_MIN)
    if siguiente <= datetime.now():
        return "en cualquier momento"
    minutos = max(1, int((siguiente - datetime.now()).total_seconds() // 60))
    return f"{siguiente:%H:%M} (en {minutos} min)"


def estado_base() -> dict:
    """Para /api/salud y para avisar en pantalla si la base no está donde se espera."""
    info = {"base": str(ajustes.BASE), "existe": ajustes.BASE.exists(), "legible": False}
    if not info["existe"]:
        return info
    try:
        _filas("SELECT COUNT(*) c FROM meta")
        info["legible"] = True
    except Exception as e:                                   # noqa: BLE001
        info["error"] = type(e).__name__
    return info
