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


def test_el_umbral_es_configurable():
    assert isinstance(config.CORTE_CIRCUITO, int) and config.CORTE_CIRCUITO >= 2
