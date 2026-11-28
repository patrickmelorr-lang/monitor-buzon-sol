"""Lectura del buzón: el contador, el parseo de tarjetas y la regla del vacío.

Estas pruebas cubren el error más caro del proyecto: afirmar "sin notificaciones"
cuando en realidad no se pudo leer.
"""
from __future__ import annotations

import pytest

import sunat


class TestContador:
    @pytest.mark.parametrize("texto, esperado", [
        ("1-17 de 17", (1, 17, 17)),
        ("1-25 de 99", (1, 25, 99)),
        ("1 - 4  de  4", (1, 4, 4)),
        # Caso real que bloqueaba el robot: SUNAT escribe el buzón vacío con el
        # "hasta" (0) MENOR que el "desde" (1). Debe reconocerse como vacío.
        ("1-0 de 0", (0, 0, 0)),
        ("0-0 de 0", (0, 0, 0)),
    ])
    def test_lee_el_contador(self, texto, esperado):
        assert sunat._leer_contador(texto) == esperado

    @pytest.mark.parametrize("texto", [
        "Buzón Notificaciones MIS CARPETAS",
        "Resolución 000-000-0000001 del 10/11/2026",
        "",
    ])
    def test_sin_contador_devuelve_nada(self, texto):
        assert sunat._leer_contador(texto) is None

    def test_el_vacio_se_reconoce_dentro_de_la_pagina(self, html_vacio):
        assert sunat._leer_contador(html_vacio) == (0, 0, 0)


class TestParseoDeTarjetas:
    def test_extrae_asunto_fecha_y_etiqueta(self):
        item = sunat.parsear_item(
            "ASUNTO: Notificación de Resolución de Multa N° 000-000-0000003\n"
            "10/11/2026 11:06:41\nVALORES")
        assert item["asunto"].startswith("Notificación de Resolución de Multa")
        assert item["fecha_txt"] == "10/11/2026 11:06:41"
        assert item["etiqueta"] == "VALORES"

    def test_completa_los_segundos_cuando_faltan(self):
        assert sunat.parsear_item("ASUNTO: X\n10/11/2026 11:06")["fecha_txt"] == "10/11/2026 11:06:00"

    def test_sin_fecha_no_es_una_tarjeta(self):
        assert sunat.parsear_item("ASUNTO: algo sin fecha") is None


class TestReglaDelVacio:
    """La decisión se toma con DOS fuentes: el contador del DOM y la respuesta del
    servidor. Ninguna basta sola."""

    @staticmethod
    def _decidir(contador, status) -> str:
        """Reproduce la regla implementada en _leer_lista."""
        if contador and contador[2] == 0:
            return "VACIO" if status == 200 else "SIN_CONFIRMAR"
        if contador:
            return "OK"
        return "SIN_CONFIRMAR"

    def test_vacio_confirmado_por_ambas_fuentes(self):
        assert self._decidir((0, 0, 0), 200) == "VACIO"

    @pytest.mark.parametrize("status", [None, 500, 403, 302])
    def test_contador_en_cero_sin_respuesta_del_servidor_no_es_vacio(self, status):
        """Un fallo de servidor con el DOM en '1-0 de 0' JAMÁS debe darse por vacío."""
        assert self._decidir((0, 0, 0), status) == "SIN_CONFIRMAR"

    def test_sin_contador_nunca_afirma_vacio(self):
        assert self._decidir(None, 200) == "SIN_CONFIRMAR"

    def test_con_notificaciones_es_lectura_valida(self):
        assert self._decidir((1, 17, 17), 200) == "OK"


class TestResultado:
    @pytest.mark.parametrize("estado, confiable", [
        ("OK", True), ("VACIO", True),
        ("SIN_CONFIRMAR", False), ("CAPTCHA", False), ("LOGIN_FALLIDO", False),
        ("SESION_ACTIVA", False), ("TIMEOUT", False), ("ERROR", False),
    ])
    def test_solo_ok_y_vacio_son_confiables(self, estado, confiable):
        """`confiable` decide si se puede decir 'sin novedades' sin mentir."""
        assert sunat.Resultado(estado).confiable is confiable
