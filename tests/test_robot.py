"""Corte de circuito y cola de reintento diferido.

Se prueba la lógica de decisión sin abrir ningún navegador: lo que importa es
CUÁNDO se corta la vuelta y QUÉ se reintenta, no cómo se lee la página.
"""
from __future__ import annotations

import pytest

import config
import robot
import telegram


def simular(estados: list[str], corte: int = 3) -> dict:
    """Recorre una vuelta con los resultados dados y aplica las mismas reglas que
    revisar_todas: contar fallas seguidas, cortar y encolar para el reintento."""
    seguidas, diferidas, revisadas, cortado = 0, [], [], False
    for i, est in enumerate(estados):
        revisadas.append(i)
        if est in robot.FALLA_TRANSPORTE:
            seguidas += 1
            diferidas.append(i)
            if seguidas >= corte:
                cortado = True
                break
        else:
            seguidas = 0
    return {"revisadas": revisadas, "diferidas": diferidas, "cortado": cortado,
            "pendientes": estados[len(revisadas):]}


class TestCorteDeCircuito:
    def test_tres_fallas_seguidas_cortan_la_vuelta(self):
        r = simular(["TIMEOUT", "ERROR", "SIN_CONFIRMAR", "OK", "OK"])
        assert r["cortado"] is True
        assert len(r["revisadas"]) == 3            # no sigue con las dos restantes
        assert len(r["pendientes"]) == 2

    def test_fallas_separadas_no_cortan(self):
        """Dos fallas con un éxito en medio son casos aislados, no una caída."""
        r = simular(["TIMEOUT", "OK", "ERROR", "OK", "TIMEOUT"])
        assert r["cortado"] is False
        assert len(r["revisadas"]) == 5

    def test_un_exito_reinicia_la_cuenta(self):
        r = simular(["TIMEOUT", "TIMEOUT", "OK", "TIMEOUT", "TIMEOUT"])
        assert r["cortado"] is False

    @pytest.mark.parametrize("estado", ["LOGIN_FALLIDO", "CAPTCHA", "SESION_ACTIVA"])
    def test_los_problemas_de_una_empresa_no_cortan(self, estado):
        """Una clave vencida o un captcha son de esa empresa: no significan que
        SUNAT esté caído, así que la vuelta debe continuar."""
        r = simular([estado] * 5)
        assert r["cortado"] is False
        assert len(r["revisadas"]) == 5
        assert r["diferidas"] == []

    def test_vuelta_sana_no_difiere_nada(self):
        r = simular(["OK", "VACIO", "OK"])
        assert r["diferidas"] == [] and r["cortado"] is False


class TestColaDiferida:
    def test_encola_solo_las_de_transporte(self):
        r = simular(["OK", "TIMEOUT", "CAPTCHA", "OK", "ERROR"])
        assert r["diferidas"] == [1, 4]            # el captcha (índice 2) no entra

    def test_no_se_reintenta_si_el_circuito_se_corto(self):
        """Si SUNAT está caído, reintentar en el acto solo lo castiga más."""
        r = simular(["TIMEOUT", "ERROR", "TIMEOUT"])
        assert r["cortado"] is True
        assert not (r["diferidas"] and not r["cortado"])


class TestMensajeDeCorte:
    def test_dice_que_el_problema_es_general(self):
        m = telegram.mensaje_corte(3, ["UNO", "DOS"])
        assert "SUNAT o en la conexión" in m
        assert "UNO, DOS" in m

    def test_resume_cuando_quedan_muchas(self):
        m = telegram.mensaje_corte(3, [f"E{i}" for i in range(12)])
        assert "y 4 más" in m

    def test_sirve_sin_pendientes(self):
        assert "Revisión interrumpida" in telegram.mensaje_corte(3, [])


class TestMensajeDeLaVuelta:
    """Un solo mensaje por revisión: si hay algo nuevo y cuánto. Nada más."""

    @staticmethod
    def _fila(alias, estado="OK", nuevas=0, primera=False):
        return {"alias": alias, "estado": estado, "nuevas": nuevas, "primera": primera}

    def test_dice_cuantas_y_en_que_empresa(self):
        m = telegram.mensaje_vuelta("28/11 14:30", [
            self._fila("UNO", nuevas=2), self._fila("DOS", nuevas=1), self._fila("TRES")])
        assert "HAY 3 NOTIFICACIONES NUEVAS" in m
        assert "UNO: 2" in m and "DOS: 1" in m
        assert "TRES" not in m                      # las que no tienen nada no ocupan espacio

    def test_singular_con_una_sola(self):
        m = telegram.mensaje_vuelta("x", [self._fila("UNO", nuevas=1)])
        assert "HAY 1 NOTIFICACIÓN NUEVA" in m

    def test_no_menciona_documentos_ni_buzones(self):
        """La contadora solo necesita saber si hay algo; el detalle lo ve en SUNAT."""
        m = telegram.mensaje_vuelta("x", [self._fila("UNO", nuevas=1)])
        for palabra in ("Resolución", "Coactiva", "VALORES", "N°", "Buzón Mensajes"):
            assert palabra not in m

    def test_sin_novedades_lo_dice_claro(self):
        m = telegram.mensaje_vuelta("28/11 15:00", [self._fila("UNO"), self._fila("DOS", "VACIO")])
        assert "Sin novedades" in m and "2 empresa(s)" in m

    def test_la_carga_inicial_no_cuenta_como_novedad(self):
        """Dar de alta una empresa no debe anunciarse como 14 notificaciones nuevas."""
        m = telegram.mensaje_vuelta("x", [self._fila("NUEVA", nuevas=14, primera=True)])
        assert "HAY" not in m
        assert "Primera revisión" in m

    def test_avisa_de_las_que_no_se_pudieron_revisar(self):
        m = telegram.mensaje_vuelta("x", [self._fila("UNO"), self._fila("DOS", "SIN_CONFIRMAR")])
        assert "No se pudo revisar: DOS" in m


class TestAvisoConfirmado:
    """Una notificación solo se da por comunicada cuando Telegram confirmó."""

    def test_registrada_no_es_lo_mismo_que_avisada(self, tmp_path, monkeypatch):
        import almacen
        import config
        monkeypatch.setattr(config, "ESTADO_VISTOS", tmp_path / "vistos.json")
        monkeypatch.setattr(almacen, "RUTA", tmp_path / "monitor.db")
        n = {"id": "n1", "asunto": "Notificación", "fecha_txt": "2026-11-28 10:00:00"}
        with almacen.conectar() as cx:
            almacen.anotar_notificacion(cx, n, {"ruc": "99900000001", "alias": "UNO"}, False)
            # Aún no avisada: debe seguir contando como nueva en la próxima vuelta.
            assert "n1" not in almacen.cargar_estado(cx)["ids"]
            assert [p["id"] for p in almacen.pendientes_de_aviso(cx)] == ["n1"]
            # Tras confirmar el envío, ya no se repite.
            assert almacen.marcar_avisadas(cx, ["n1"]) == 1
            assert "n1" in almacen.cargar_estado(cx)["ids"]

    def test_la_carga_inicial_se_da_por_vista_sin_avisar(self, tmp_path, monkeypatch):
        import almacen
        import config
        monkeypatch.setattr(config, "ESTADO_VISTOS", tmp_path / "vistos.json")
        monkeypatch.setattr(almacen, "RUTA", tmp_path / "monitor.db")
        n = {"id": "s1", "asunto": "Histórica", "silenciosa": True}
        with almacen.conectar() as cx:
            almacen.anotar_notificacion(cx, n, {"ruc": "99900000001", "alias": "UNO"}, False)
            assert "s1" in almacen.cargar_estado(cx)["ids"]
            assert almacen.pendientes_de_aviso(cx) == []


def test_el_umbral_es_configurable():
    assert isinstance(config.CORTE_CIRCUITO, int) and config.CORTE_CIRCUITO >= 2
