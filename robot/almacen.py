"""Almacén en SQLite: la memoria del monitor.

Sustituye a `vistos.json` y `pendientes.jsonl`. Motivos del cambio:

- **Escritura parcial imposible.** Antes, cada guardado reescribía el archivo entero.
  Con SQLite en modo WAL, una transacción se confirma o no existe.
- **Dos procesos a la vez.** El panel puede leer mientras el robot escribe, sin que
  ninguno vea datos a medias ni se bloqueen entre sí.
- **El Excel pasa a ser una exportación.** Deja de ser la fuente de verdad, así que
  tenerlo abierto ya no puede frenar al robot ni perder filas.

Lo que NO cambia es la regla que sostiene todo: una notificación se marca como avisada
**solo cuando Telegram confirmó la entrega**. Ante un fallo de red, se prefiere un aviso
repetido a uno perdido.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

import config

RUTA = config.ESTADO_VISTOS.parent / "monitor.db"

ESQUEMA = """
CREATE TABLE IF NOT EXISTS notificaciones (
    id          TEXT PRIMARY KEY,          -- huella de contenido (ruc|fecha|asunto)
    ruc         TEXT NOT NULL,
    alias       TEXT,
    buzon       TEXT,
    deposito    TEXT,                      -- fecha en que SUNAT la depositó
    detectada   TEXT NOT NULL,             -- cuándo la vio el monitor
    asunto      TEXT NOT NULL,
    tipo        TEXT,
    numero      TEXT,
    etiqueta    TEXT,
    prioridad   TEXT,
    avisada     INTEGER NOT NULL DEFAULT 0,   -- Telegram confirmó la entrega
    silenciosa  INTEGER NOT NULL DEFAULT 0,   -- carga inicial: no se avisa a propósito
    fecha_aviso TEXT,
    estado      TEXT NOT NULL DEFAULT 'PENDIENTE',
    observacion TEXT
);
CREATE INDEX IF NOT EXISTS idx_notif_ruc     ON notificaciones(ruc);
CREATE INDEX IF NOT EXISTS idx_notif_deposito ON notificaciones(deposito DESC);

CREATE TABLE IF NOT EXISTS empresas (
    ruc             TEXT PRIMARY KEY,
    inicial_hecha   INTEGER NOT NULL DEFAULT 0,  -- ¿ya se cargó su historial en silencio?
    ultimo_estado   TEXT,
    ultima_revision TEXT
);

CREATE TABLE IF NOT EXISTS revisiones (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha    TEXT NOT NULL,
    ruc      TEXT,
    alias    TEXT,
    estado   TEXT,
    en_lista INTEGER,
    nuevas   INTEGER,
    segundos REAL,
    detalle  TEXT
);

CREATE TABLE IF NOT EXISTS meta (clave TEXT PRIMARY KEY, valor TEXT);
"""


# Columnas añadidas después de la primera versión. "CREATE TABLE IF NOT EXISTS" NO
# modifica una tabla que ya existe, así que una base creada antes se quedaba sin ellas
# y toda consulta que las nombrara fallaba con "no such column". Hay que añadirlas a mano.
COLUMNAS_NUEVAS = {
    "notificaciones": [("silenciosa", "INTEGER NOT NULL DEFAULT 0")],
}


def _asegurar_columnas(cx: sqlite3.Connection) -> list[str]:
    """Pone al día el esquema de una base creada por una versión anterior."""
    añadidas = []
    for tabla, columnas in COLUMNAS_NUEVAS.items():
        existentes = {r[1] for r in cx.execute(f"PRAGMA table_info({tabla})")}
        if not existentes:
            continue                                    # la tabla aún no existe: ya nacerá al día
        for nombre, tipo in columnas:
            if nombre not in existentes:
                cx.execute(f"ALTER TABLE {tabla} ADD COLUMN {nombre} {tipo}")
                añadidas.append(f"{tabla}.{nombre}")
    if añadidas:
        cx.commit()
        print(f"[almacen] base actualizada: {', '.join(añadidas)}", flush=True)
    return añadidas


def conectar() -> sqlite3.Connection:
    RUTA.parent.mkdir(parents=True, exist_ok=True)
    cx = sqlite3.connect(RUTA, timeout=20)
    cx.row_factory = sqlite3.Row
    cx.execute("PRAGMA journal_mode=WAL")      # lectores y escritor conviven
    cx.execute("PRAGMA synchronous=FULL")      # no perder lo confirmado ante un corte
    cx.executescript(ESQUEMA)
    _asegurar_columnas(cx)                     # antes de cualquier consulta que las use
    _migrar_desde_json(cx)
    return cx


def _migrar_desde_json(cx: sqlite3.Connection) -> None:
    """Trae el estado del formato anterior la primera vez. El JSON NO se borra: queda
    como respaldo por si hubiera que volver atrás."""
    viejo = config.ESTADO_VISTOS
    if not viejo.exists():
        return
    try:
        d = json.loads(viejo.read_text(encoding="utf-8"))
    except Exception:
        return

    # Se compara contra lo que ya hay en vez de usar una marca de "ya migrado". Si la
    # base se recrea o un cambio de esquema impidió escribir, el respaldo en JSON vuelve
    # a entrar en lugar de quedarse fuera para siempre. Todo es idempotente.
    existentes = {r["id"] for r in cx.execute("SELECT id FROM notificaciones")}
    faltan = [i for i in d.get("ids", []) if i not in existentes]
    ahora = datetime.now().isoformat(timespec="seconds")
    if faltan:
        # Los IDs del formato anterior solo guardaban la huella. Se dan por avisados:
        # ya se comunicaron en su momento y repetirlos sería ruido.
        cx.executemany(
            "INSERT OR IGNORE INTO notificaciones(id, ruc, detectada, asunto, avisada, "
            "silenciosa, observacion) VALUES (?, '', ?, '', 1, 0, 'del registro anterior')",
            [(i, ahora) for i in faltan])
        print(f"[almacen] recuperadas {len(faltan)} notificaciones del registro anterior",
              flush=True)
    cx.executemany("INSERT OR IGNORE INTO empresas(ruc, inicial_hecha) VALUES (?, 1)",
                   [(r,) for r in d.get("rucs", [])])
    for ruc, est in (d.get("ultimo") or {}).items():
        cx.execute("INSERT INTO empresas(ruc, ultimo_estado) VALUES (?, ?) "
                   "ON CONFLICT(ruc) DO UPDATE SET ultimo_estado=excluded.ultimo_estado",
                   (ruc, est))
    if d.get("latido"):
        cx.execute("INSERT OR REPLACE INTO meta VALUES ('latido', ?)", (d["latido"],))
    if d.get("correos"):
        cx.execute("INSERT OR REPLACE INTO meta VALUES ('correos', ?)",
                   (json.dumps(d["correos"]),))
    cx.commit()


# ─────────────────────────── estado ───────────────────────────
def cargar_estado(cx: sqlite3.Connection) -> dict:
    # "Ya vista" NO es lo mismo que "ya registrada". Una notificación anotada pero cuyo
    # aviso no llegó a Telegram debe volver a intentarse en la próxima vuelta, así que
    # no entra aquí. Solo cuentan las avisadas y las de la carga inicial (silenciosas
    # a propósito, para no inundar al dar de alta una empresa).
    ids = {r["id"] for r in cx.execute(
        "SELECT id FROM notificaciones WHERE avisada = 1 OR silenciosa = 1")}
    rucs = {r["ruc"] for r in cx.execute("SELECT ruc FROM empresas WHERE inicial_hecha=1")}
    ultimo = {r["ruc"]: r["ultimo_estado"]
              for r in cx.execute("SELECT ruc, ultimo_estado FROM empresas "
                                  "WHERE ultimo_estado IS NOT NULL")}
    meta = {r["clave"]: r["valor"] for r in cx.execute("SELECT clave, valor FROM meta")}
    return {"ids": ids, "rucs": rucs, "ultimo": ultimo,
            "latido": meta.get("latido", ""),
            "correos": json.loads(meta.get("correos") or "[]")}


def guardar_estado(cx: sqlite3.Connection, estado: dict) -> None:
    """Persiste lo que no son notificaciones. Las notificaciones se guardan una a una
    con `anotar_notificacion`, en el momento en que se confirman."""
    cx.executemany("INSERT INTO empresas(ruc, inicial_hecha) VALUES (?, 1) "
                   "ON CONFLICT(ruc) DO UPDATE SET inicial_hecha=1",
                   [(r,) for r in estado.get("rucs", ())])
    for ruc, est in (estado.get("ultimo") or {}).items():
        cx.execute("INSERT INTO empresas(ruc, ultimo_estado) VALUES (?, ?) "
                   "ON CONFLICT(ruc) DO UPDATE SET ultimo_estado=excluded.ultimo_estado",
                   (ruc, est))
    if estado.get("latido"):
        cx.execute("INSERT OR REPLACE INTO meta VALUES ('latido', ?)", (estado["latido"],))
    cx.execute("INSERT OR REPLACE INTO meta VALUES ('correos', ?)",
               (json.dumps(sorted(estado.get("correos") or [])),))
    cx.commit()


# ───────────────────── notificaciones ─────────────────────
def anotar_notificacion(cx: sqlite3.Connection, n: dict, empresa: dict, avisada: bool,
                        observacion: str | None = None) -> None:
    """Deja constancia de la notificación apenas se lee.

    `avisada` queda en 0 hasta que Telegram confirme: así, si el aviso no sale, la
    próxima vuelta la vuelve a considerar nueva en vez de darla por comunicada."""
    ahora = datetime.now().isoformat(timespec="seconds")
    silenciosa = 1 if n.get("silenciosa") else 0
    cx.execute(
        "INSERT OR IGNORE INTO notificaciones(id, ruc, alias, buzon, deposito, detectada, "
        "asunto, tipo, numero, etiqueta, prioridad, avisada, silenciosa, fecha_aviso, "
        "estado, observacion) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,'PENDIENTE',?)",
        (n["id"], empresa["ruc"], empresa.get("alias"), n.get("buzon"), n.get("fecha_txt"),
         ahora, n["asunto"], n.get("tipo"), n.get("numero"), n.get("etiqueta"),
         n.get("prioridad"), 1 if avisada else 0, silenciosa, ahora if avisada else None,
         observacion))
    cx.commit()


def marcar_avisadas(cx: sqlite3.Connection, ids: list[str]) -> int:
    """Se llama SOLO cuando Telegram confirmó el mensaje de la vuelta."""
    if not ids:
        return 0
    ahora = datetime.now().isoformat(timespec="seconds")
    cur = cx.execute(
        f"UPDATE notificaciones SET avisada = 1, fecha_aviso = ? "
        f"WHERE id IN ({','.join('?' * len(ids))}) AND avisada = 0", [ahora, *ids])
    cx.commit()
    return cur.rowcount


def pendientes_de_aviso(cx: sqlite3.Connection) -> list[dict]:
    """Notificaciones registradas cuyo aviso aún no se confirmó."""
    return [dict(f) for f in cx.execute(
        "SELECT * FROM notificaciones WHERE avisada = 0 AND silenciosa = 0 "
        "ORDER BY COALESCE(deposito, detectada)")]


def anotar_revision(cx: sqlite3.Connection, fila: list) -> None:
    cx.execute("INSERT INTO revisiones(fecha, ruc, alias, estado, en_lista, nuevas, "
               "segundos, detalle) VALUES (?,?,?,?,?,?,?,?)",
               [str(fila[0])] + list(fila[1:8]))
    cx.commit()


def ultimas_revisiones(cx: sqlite3.Connection) -> dict[str, dict]:
    """La última revisión de cada empresa, venga de donde venga.

    Permite que el panel muestre también lo que hizo la tarea programada mientras
    estaba cerrado: sin esto, la pantalla quedaba congelada en la última corrida
    hecha a mano y daba la impresión de que no estaba funcionando."""
    filas = cx.execute(
        "SELECT r.* FROM revisiones r JOIN (SELECT ruc, MAX(id) m FROM revisiones "
        "GROUP BY ruc) t ON r.ruc = t.ruc AND r.id = t.m").fetchall()
    return {f["ruc"]: dict(f) for f in filas}


def notificaciones(cx: sqlite3.Connection, limite: int = 300) -> list[dict]:
    filas = cx.execute(
        "SELECT * FROM notificaciones WHERE asunto <> '' "
        "ORDER BY COALESCE(deposito, detectada) DESC LIMIT ?", (limite,)).fetchall()
    return [dict(f) for f in filas]


def ultima_por_ruc(cx: sqlite3.Connection) -> dict[str, dict]:
    filas = cx.execute(
        "SELECT n.* FROM notificaciones n JOIN (SELECT ruc, MAX(deposito) m "
        "FROM notificaciones WHERE asunto <> '' GROUP BY ruc) t "
        "ON n.ruc = t.ruc AND n.deposito = t.m").fetchall()
    return {f["ruc"]: dict(f) for f in filas}


def resumen(cx: sqlite3.Connection) -> dict:
    n = cx.execute("SELECT COUNT(*) c FROM notificaciones WHERE asunto <> ''").fetchone()["c"]
    p = cx.execute("SELECT COUNT(*) c FROM notificaciones "
                   "WHERE estado='PENDIENTE' AND asunto <> ''").fetchone()["c"]
    return {"notificaciones": n, "pendientes": p}
