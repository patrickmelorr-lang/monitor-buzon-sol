"""Las señales entre el portal y el robot.

Son los botones de la contadora: si esta lógica falla, «Revisar ahora» no hace nada
o, peor, el robot revisa sin parar.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

import config
import senales


@pytest.fixture
def datos(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DIR_DATOS", tmp_path)
    monkeypatch.setattr(senales, "SOLICITUD", tmp_path / "solicitud.json")
    monkeypatch.setattr(senales, "AUTOMATICO", tmp_path / "automatico.json")
    return tmp_path


def _pedir(datos, cuando: datetime | None = None, atendido=None):
    """Escribe una solicitud con el MISMO formato que usa el portal."""
    (datos / "solicitud.json").write_text(json.dumps({
        "solicitado": (cuando or datetime.now()).isoformat(timespec="seconds"),
        "por": "contadora", "origen": "portal", "atendido": atendido}), encoding="utf-8")


class TestSolicitud:
    def test_una_solicitud_reciente_cuenta(self, datos):
        _pedir(datos)
        assert senales.hay_solicitud() is True

    def test_sin_archivo_no_hay_nada_pendiente(self, datos):
        assert senales.hay_solicitud() is False

    def test_una_solicitud_ya_atendida_no_se_repite(self, datos):
        """Sin esto, el robot revisaría en cada despertar para siempre."""
        _pedir(datos, atendido=datetime.now().isoformat(timespec="seconds"))
        assert senales.hay_solicitud() is False

    def test_una_solicitud_vieja_se_ignora(self, datos):
        """Si el servidor estuvo apagado, al encenderlo no debe disparar la de ayer."""
        _pedir(datos, cuando=datetime.now() - timedelta(hours=5))
        assert senales.hay_solicitud() is False

    def test_atenderla_la_marca(self, datos):
        _pedir(datos)
        senales.atender_solicitud()
        assert senales.hay_solicitud() is False
        assert json.loads((datos / "solicitud.json").read_text(encoding="utf-8"))["atendido"]

    def test_un_archivo_corrupto_no_revienta(self, datos):
        (datos / "solicitud.json").write_text("{ roto", encoding="utf-8")
        assert senales.hay_solicitud() is False


class TestAutomatico:
    def test_sin_archivo_se_asume_activo(self, datos):
        """Ante una señal perdida, es más seguro revisar que callar."""
        assert senales.automatico_activo() is True

    @pytest.mark.parametrize("activo", [True, False])
    def test_respeta_lo_que_diga_el_portal(self, datos, activo):
        (datos / "automatico.json").write_text(
            json.dumps({"activo": activo, "cambiado": "x", "por": "patrick"}), encoding="utf-8")
        assert senales.automatico_activo() is activo

    def test_un_archivo_corrupto_deja_el_monitor_encendido(self, datos):
        (datos / "automatico.json").write_text("{ roto", encoding="utf-8")
        assert senales.automatico_activo() is True


class TestDecisionDelDespertar:
    """El temporizador despierta seguido; aquí se decide si de verdad toca trabajar."""

    def test_sin_nada_pendiente_y_recien_revisado_no_toca(self, datos):
        assert senales.por_que_corre(minutos_desde_ultima=5, intervalo_min=30) is None

    def test_cuando_pasa_el_intervalo_toca(self, datos):
        assert senales.por_que_corre(minutos_desde_ultima=31, intervalo_min=30) == "programada"

    def test_la_primera_vez_toca(self, datos):
        assert senales.por_que_corre(minutos_desde_ultima=None, intervalo_min=30) == "programada"

    def test_el_boton_manda_aunque_no_toque(self, datos):
        _pedir(datos)
        assert senales.por_que_corre(minutos_desde_ultima=1, intervalo_min=30) == "solicitud"

    def test_el_boton_manda_aunque_este_en_pausa(self, datos):
        """Pausar el automático no debe dejar a la contadora sin poder revisar a mano."""
        (datos / "automatico.json").write_text(json.dumps({"activo": False}), encoding="utf-8")
        _pedir(datos)
        assert senales.por_que_corre(minutos_desde_ultima=999, intervalo_min=30) == "solicitud"

    def test_en_pausa_no_revisa_sola(self, datos):
        (datos / "automatico.json").write_text(json.dumps({"activo": False}), encoding="utf-8")
        assert senales.por_que_corre(minutos_desde_ultima=999, intervalo_min=30) is None
