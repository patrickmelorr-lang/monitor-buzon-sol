"""El almacén en SQLite: la memoria de la que depende no repetir ni perder avisos."""
from __future__ import annotations

import json

import pytest

import almacen
import config
from conftest import OTRO_RUC_FALSO, RUC_FALSO


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ESTADO_VISTOS", tmp_path / "vistos.json")
    monkeypatch.setattr(almacen, "RUTA", tmp_path / "monitor.db")
    return tmp_path


def _notif(nid: str, **extra) -> dict:
    base = {"id": nid, "asunto": "Notificación de prueba", "fecha_txt": "2026-11-28 10:00:00",
            "tipo": "Resolución", "numero": "000-000-0000001", "etiqueta": "VALORES",
            "prioridad": "ALTA", "buzon": "Notificaciones"}
    return {**base, **extra}


class TestMigracion:
    def test_trae_el_estado_del_formato_anterior(self, db):
        config.ESTADO_VISTOS.parent.mkdir(parents=True, exist_ok=True)
        config.ESTADO_VISTOS.write_text(json.dumps({
            "ids": ["aaa", "bbb"], "rucs": [RUC_FALSO],
            "ultimo": {RUC_FALSO: "OK"}, "latido": "2026-11-28", "correos": ["m1"]}),
            encoding="utf-8")
        with almacen.conectar() as cx:
            e = almacen.cargar_estado(cx)
        assert e["ids"] == {"aaa", "bbb"}
        assert e["rucs"] == {RUC_FALSO}
        assert e["ultimo"][RUC_FALSO] == "OK"
        assert e["latido"] == "2026-11-28"

    def test_no_borra_el_archivo_anterior(self, db):
        """Queda como respaldo por si hubiera que volver atrás."""
        config.ESTADO_VISTOS.parent.mkdir(parents=True, exist_ok=True)
        config.ESTADO_VISTOS.write_text(json.dumps({"ids": ["aaa"], "rucs": []}), encoding="utf-8")
        with almacen.conectar() as cx:
            almacen.cargar_estado(cx)
        assert config.ESTADO_VISTOS.exists()

    def test_recupera_lo_que_falte_en_cada_apertura(self, db):
        """El respaldo se compara con lo que hay, no con una marca de 'ya migrado'.

        Con la marca, una base que no pudo escribir (por ejemplo tras un cambio de
        esquema) se quedaba vacía para siempre y el monitor volvía a ver todo como
        nuevo en cada vuelta. Reimportar lo que falte es inofensivo y repara eso."""
        config.ESTADO_VISTOS.parent.mkdir(parents=True, exist_ok=True)
        config.ESTADO_VISTOS.write_text(json.dumps({"ids": ["aaa"], "rucs": []}), encoding="utf-8")
        with almacen.conectar() as cx:
            assert almacen.cargar_estado(cx)["ids"] == {"aaa"}
        config.ESTADO_VISTOS.write_text(json.dumps({"ids": ["aaa", "zzz"], "rucs": []}),
                                        encoding="utf-8")
        with almacen.conectar() as cx:
            assert almacen.cargar_estado(cx)["ids"] == {"aaa", "zzz"}

    def test_no_duplica_al_reimportar(self, db):
        config.ESTADO_VISTOS.parent.mkdir(parents=True, exist_ok=True)
        config.ESTADO_VISTOS.write_text(json.dumps({"ids": ["aaa"], "rucs": []}), encoding="utf-8")
        for _ in range(3):
            with almacen.conectar() as cx:
                almacen.cargar_estado(cx)
        with almacen.conectar() as cx:
            assert cx.execute("SELECT COUNT(*) c FROM notificaciones").fetchone()["c"] == 1


class TestEsquema:
    def test_anade_columnas_a_una_base_vieja(self, db, monkeypatch):
        """Reproduce el fallo real: una base creada por una versión anterior no tenía
        la columna 'silenciosa' y toda consulta que la nombraba reventaba."""
        import sqlite3
        almacen.RUTA.parent.mkdir(parents=True, exist_ok=True)
        vieja = sqlite3.connect(almacen.RUTA)
        vieja.executescript(
            "CREATE TABLE notificaciones (id TEXT PRIMARY KEY, ruc TEXT, alias TEXT, "
            "buzon TEXT, deposito TEXT, detectada TEXT, asunto TEXT, tipo TEXT, numero TEXT, "
            "etiqueta TEXT, prioridad TEXT, avisada INTEGER DEFAULT 0, fecha_aviso TEXT, "
            "estado TEXT, observacion TEXT);")
        vieja.execute("INSERT INTO notificaciones(id, ruc, asunto, avisada) "
                      "VALUES ('viejo', ?, 'Previa', 1)", (RUC_FALSO,))
        vieja.commit()
        vieja.close()

        with almacen.conectar() as cx:                     # debe repararse sola
            cols = {r[1] for r in cx.execute("PRAGMA table_info(notificaciones)")}
            assert "silenciosa" in cols
            assert "viejo" in almacen.cargar_estado(cx)["ids"]   # y no perder lo que había

    def test_arranca_vacio_sin_archivo_previo(self, db):
        with almacen.conectar() as cx:
            e = almacen.cargar_estado(cx)
        assert e["ids"] == set() and e["rucs"] == set()


class TestNotificaciones:
    def test_la_misma_no_se_duplica(self, db):
        """La huella es la clave primaria: insertarla dos veces deja un solo registro.
        Es lo que impide avisar repetido si una vuelta se solapa con otra."""
        with almacen.conectar() as cx:
            almacen.anotar_notificacion(cx, _notif("n1"), {"ruc": RUC_FALSO, "alias": "UNO"}, True)
            almacen.anotar_notificacion(cx, _notif("n1", asunto="otro texto"),
                                        {"ruc": RUC_FALSO, "alias": "UNO"}, True)
            assert almacen.resumen(cx)["notificaciones"] == 1

    def test_guarda_si_fue_avisada(self, db):
        with almacen.conectar() as cx:
            almacen.anotar_notificacion(cx, _notif("n1"), {"ruc": RUC_FALSO, "alias": "UNO"}, True)
            almacen.anotar_notificacion(cx, _notif("n2"), {"ruc": RUC_FALSO, "alias": "UNO"}, False)
            por_id = {n["id"]: n for n in almacen.notificaciones(cx)}
        assert por_id["n1"]["avisada"] == 1 and por_id["n1"]["fecha_aviso"]
        assert por_id["n2"]["avisada"] == 0 and por_id["n2"]["fecha_aviso"] is None

    def test_ordena_de_mas_reciente_a_mas_antigua(self, db):
        with almacen.conectar() as cx:
            for i, f in enumerate(["2026-01-01 10:00:00", "2026-11-01 10:00:00",
                                   "2026-06-01 10:00:00"]):
                almacen.anotar_notificacion(cx, _notif(f"n{i}", fecha_txt=f),
                                            {"ruc": RUC_FALSO, "alias": "UNO"}, True)
            fechas = [n["deposito"] for n in almacen.notificaciones(cx)]
        assert fechas == sorted(fechas, reverse=True)

    def test_separa_por_empresa(self, db):
        with almacen.conectar() as cx:
            almacen.anotar_notificacion(cx, _notif("a"), {"ruc": RUC_FALSO, "alias": "UNO"}, True)
            almacen.anotar_notificacion(cx, _notif("b"), {"ruc": OTRO_RUC_FALSO, "alias": "DOS"}, True)
            rucs = {n["ruc"] for n in almacen.notificaciones(cx)}
        assert rucs == {RUC_FALSO, OTRO_RUC_FALSO}


class TestEstado:
    def test_marca_la_carga_inicial_por_empresa(self, db):
        with almacen.conectar() as cx:
            almacen.guardar_estado(cx, {"rucs": {RUC_FALSO}, "ultimo": {RUC_FALSO: "OK"},
                                        "latido": "2026-11-28", "correos": []})
            e = almacen.cargar_estado(cx)
        assert RUC_FALSO in e["rucs"] and OTRO_RUC_FALSO not in e["rucs"]

    def test_recuerda_el_ultimo_estado_para_no_repetir_avisos(self, db):
        with almacen.conectar() as cx:
            almacen.guardar_estado(cx, {"rucs": set(), "ultimo": {RUC_FALSO: "CAPTCHA"},
                                        "latido": "", "correos": []})
            almacen.guardar_estado(cx, {"rucs": set(), "ultimo": {RUC_FALSO: "OK"},
                                        "latido": "", "correos": []})
            assert almacen.cargar_estado(cx)["ultimo"][RUC_FALSO] == "OK"


class TestConcurrencia:
    def test_wal_activo(self, db):
        with almacen.conectar() as cx:
            assert cx.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"

    def test_un_lector_ve_lo_que_el_escritor_confirmo(self, db):
        """El panel lee mientras el robot escribe: ninguno debe bloquear al otro."""
        escritor, lector = almacen.conectar(), almacen.conectar()
        try:
            almacen.anotar_notificacion(escritor, _notif("n1"),
                                        {"ruc": RUC_FALSO, "alias": "UNO"}, True)
            assert almacen.resumen(lector)["notificaciones"] == 1
        finally:
            escritor.close()
            lector.close()
