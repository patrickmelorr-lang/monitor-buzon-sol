"""Crea un `monitor.db` de mentira para probar el portal sin tocar la base real.

    python crear_base_de_prueba.py C:\\ruta\\a\\una\\carpeta-vacia
    DATA_DIR=C:\\ruta\\a\\una\\carpeta-vacia python app.py

Los datos son inventados a propósito: los RUC empiezan por 99, prefijo que no existe
en el padrón peruano, y los nombres son "EMPRESA UNO"… Así ningún dato de un cliente
entra nunca al repositorio, que es público.

El esquema se copia tal cual de robot/almacen.py; este archivo no importa ese módulo
para no arrastrar sus dependencias (openpyxl, keyring) solo para una prueba.
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS notificaciones (
    id          TEXT PRIMARY KEY,
    ruc         TEXT NOT NULL,
    alias       TEXT,
    buzon       TEXT,
    deposito    TEXT,
    detectada   TEXT NOT NULL,
    asunto      TEXT NOT NULL,
    tipo        TEXT,
    numero      TEXT,
    etiqueta    TEXT,
    prioridad   TEXT,
    avisada     INTEGER NOT NULL DEFAULT 0,
    silenciosa  INTEGER NOT NULL DEFAULT 0,
    fecha_aviso TEXT,
    estado      TEXT NOT NULL DEFAULT 'PENDIENTE',
    observacion TEXT
);
CREATE INDEX IF NOT EXISTS idx_notif_ruc      ON notificaciones(ruc);
CREATE INDEX IF NOT EXISTS idx_notif_deposito ON notificaciones(deposito DESC);

CREATE TABLE IF NOT EXISTS empresas (
    ruc             TEXT PRIMARY KEY,
    inicial_hecha   INTEGER NOT NULL DEFAULT 0,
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

PALABRAS = ["UNO", "DOS", "TRES", "CUATRO", "CINCO", "SEIS",
            "SIETE", "OCHO", "NUEVE", "DIEZ", "ONCE"]

# RUC con prefijo 99: inválido en Perú, imposible de confundir con uno real.
EMPRESAS = [{"ruc": f"99{100000001 + i:09d}", "alias": f"EMPRESA {p}"}
            for i, p in enumerate(PALABRAS)]

ESTADOS = ["OK", "OK", "VACIO", "OK", "SIN_CONFIRMAR", "OK",
           "TIMEOUT", "VACIO", "OK", "CAPTCHA", "OK"]


def sembrar(data_dir: Path) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    ruta = data_dir / "monitor.db"
    cx = sqlite3.connect(ruta)
    cx.executescript(ESQUEMA)

    vuelta = datetime.now() - timedelta(minutes=12)
    for i, (e, estado) in enumerate(zip(EMPRESAS, ESTADOS)):
        nuevas = 1 if i in (0, 3) else 0
        en_lista = 4 + i if estado in ("OK", "VACIO") else 0
        momento = (vuelta + timedelta(seconds=i * 40)).isoformat(timespec="seconds")
        cx.execute("INSERT OR REPLACE INTO empresas(ruc, inicial_hecha, ultimo_estado, "
                   "ultima_revision) VALUES (?, 1, ?, ?)", (e["ruc"], estado, momento))
        cx.execute("INSERT INTO revisiones(fecha, ruc, alias, estado, en_lista, nuevas, "
                   "segundos, detalle) VALUES (?,?,?,?,?,?,?,?)",
                   (momento, e["ruc"], e["alias"], estado, en_lista, nuevas, 31.5, "prueba"))

    muestras = [
        ("EMPRESA UNO", "RESOLUCIONES DE EJECUCIÓN COACTIVA", "ALTA",
         "Resolución de ejecución coactiva de prueba", "0000000001"),
        ("EMPRESA CUATRO", "ÓRDENES DE PAGO", "ALTA",
         "Orden de pago de prueba", "0000000002"),
        ("EMPRESA DOS", "RESOLUCIONES DE FRACCIONAMIENTO", "MEDIA",
         "Resolución de fraccionamiento de prueba", "0000000003"),
        ("EMPRESA TRES", "COMUNICACIONES", "BAJA",
         "Comunicación informativa de prueba", "0000000004"),
    ]
    alias_a_ruc = {e["alias"]: e["ruc"] for e in EMPRESAS}
    for j, (alias, tipo, prio, asunto, numero) in enumerate(muestras):
        deposito = (datetime.now() - timedelta(hours=6 * (j + 1))).isoformat(timespec="seconds")
        cx.execute(
            "INSERT OR REPLACE INTO notificaciones(id, ruc, alias, buzon, deposito, detectada, "
            "asunto, tipo, numero, etiqueta, prioridad, avisada, silenciosa, estado) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,0,'PENDIENTE')",
            (f"prueba{j:03d}", alias_a_ruc[alias], alias, "Notificaciones", deposito,
             deposito, asunto, tipo, numero, tipo, prio, 1 if j else 0))

    cx.execute("INSERT OR REPLACE INTO meta VALUES ('latido', ?)",
               (datetime.now().isoformat(timespec="seconds"),))
    cx.commit()
    cx.close()
    return ruta


if __name__ == "__main__":
    destino = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else \
        Path(__file__).resolve().parent / "datos-de-prueba"
    print(f"base de prueba creada en {sembrar(destino)}")
    print(f"ahora:  DATA_DIR={destino}  PORTAL_PASSWORD=prueba  python app.py")
