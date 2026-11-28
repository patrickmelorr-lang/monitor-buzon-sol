"""Reglas de negocio: tipo, número y prioridad de una notificación."""
from __future__ import annotations

import pytest

import reglas


class TestTipoYNumero:
    @pytest.mark.parametrize("asunto, tipo, numero", [
        ("Notificación de Resolución de Determinación N° 000-000-0000001",
         "Resolución de Determinación", "000-000-0000001"),
        ("Notificación Resolución Coactiva Retención a Terceros N° 0000000000001",
         "Resolución Coactiva Retención a Terceros", "0000000000001"),
        ("Notificación de RCA - Liberación de Fondos Procedente N.° 0000000000002",
         "RCA - Liberación de Fondos Procedente", "0000000000002"),
        # Las Esquelas llevan letras en el número: una versión anterior las truncaba.
        ("Notificación Esquela N° 000000000000E0000", "Esquela", "000000000000E0000"),
    ])
    def test_extrae_tipo_y_numero(self, asunto, tipo, numero):
        assert reglas.tipo_y_numero(asunto) == (tipo, numero)

    def test_asunto_sin_formato_no_revienta(self):
        assert reglas.tipo_y_numero("Comunicación informativa") == ("", "")


class TestPrioridad:
    @pytest.mark.parametrize("etiqueta, asunto", [
        ("RESOLUCIONES DE COBRANZA", "Notificación Resolución Coactiva Retención a Terceros"),
        ("VALORES", "Notificación de Resolución de Determinación"),
        ("RESOLUCIONES DE EJECUCIÓN COACTIVA", "Cualquier cosa"),
        ("", "Notificación de Resolución de Ejecución Coactiva"),
        ("", "Comunicación de Ingreso como Recaudación"),
    ])
    def test_urgentes(self, etiqueta, asunto):
        assert reglas.prioridad(etiqueta, asunto) == "ALTA"

    def test_la_etiqueta_no_rebaja_al_asunto(self):
        """Lo más importante de la regla: un documento de cobranza mal etiquetado
        sigue siendo urgente. Si la etiqueta pudiera mandar, llegaría como leve."""
        assert reglas.prioridad("AVISOS", "Notificación Resolución Coactiva N° 0") == "ALTA"

    def test_el_asunto_no_rebaja_a_la_etiqueta(self):
        assert reglas.prioridad("VALORES", "Texto sin palabras urgentes") == "ALTA"

    def test_sin_senales_es_media_nunca_baja(self):
        """Ante la duda se mira de más, no de menos."""
        assert reglas.prioridad("", "") == "MEDIA"
        assert reglas.prioridad("", "Notificación Esquela N° 0") == "MEDIA"

    def test_informativas_son_bajas(self):
        assert reglas.prioridad("AVISOS", "Comunicación informativa") == "BAJA"

    def test_tildes_no_afectan(self):
        con = reglas.prioridad("", "Resolución de Determinación")
        sin = reglas.prioridad("", "Resolucion de Determinacion")
        assert con == sin == "ALTA"

    def test_siempre_devuelve_un_valor_conocido(self):
        for etq in ("", "VALORES", "DESCONOCIDA"):
            for asu in ("", "x", "coactiva"):
                assert reglas.prioridad(etq, asu) in ("ALTA", "MEDIA", "BAJA")
