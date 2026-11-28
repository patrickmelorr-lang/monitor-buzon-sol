"""Identidad de las notificaciones y persistencia del estado."""
from __future__ import annotations

import json

import pytest

import registro
from conftest import OTRO_RUC_FALSO, RUC_FALSO


class TestIdentidad:
    """El identificador se deriva del contenido. De él depende no avisar dos veces
    lo mismo ni perder una notificación."""

    def test_es_estable(self):
        a = registro.hacer_id(RUC_FALSO, "10/11/2026 20:33:55", "Resolución X")
        b = registro.hacer_id(RUC_FALSO, "10/11/2026 20:33:55", "Resolución X")
        assert a == b

    def test_ignora_espacios_y_saltos(self):
        """Sin normalizar, un cambio de maquetado en SUNAT generaría un aviso repetido
        del mismo documento."""
        a = registro.hacer_id(RUC_FALSO, "10/11/2026 20:33:55", "Resolución   X")
        b = registro.hacer_id(RUC_FALSO, "10/11/2026 20:33:55", "Resolución\n X")
        assert a == b

    @pytest.mark.parametrize("ruc, fecha, asunto", [
        (OTRO_RUC_FALSO, "10/11/2026 20:33:55", "Resolución X"),
        (RUC_FALSO, "11/11/2026 20:33:55", "Resolución X"),
        (RUC_FALSO, "10/11/2026 20:33:55", "Resolución Y"),
    ])
    def test_cambiar_cualquier_parte_cambia_el_id(self, ruc, fecha, asunto):
        base = registro.hacer_id(RUC_FALSO, "10/11/2026 20:33:55", "Resolución X")
        assert registro.hacer_id(ruc, fecha, asunto) != base

    def test_dos_empresas_con_el_mismo_asunto_no_colisionan(self):
        """SUNAT manda textos idénticos a empresas distintas el mismo día."""
        asunto, fecha = "Comunicación Ley_00000 N° 000000000000E0000", "25/06/2026 17:30:16"
        assert (registro.hacer_id(RUC_FALSO, fecha, asunto)
                != registro.hacer_id(OTRO_RUC_FALSO, fecha, asunto))


class TestEstado:
    @pytest.fixture
    def estado_aislado(self, tmp_path, monkeypatch):
        """Aísla AMBOS almacenes. Sin aislar también SQLite, una prueba escribiría en
        la base real del equipo."""
        import almacen
        import config
        monkeypatch.setattr(config, "ESTADO_VISTOS", tmp_path / "vistos.json")
        monkeypatch.setattr(almacen, "RUTA", tmp_path / "monitor.db")
        return tmp_path / "vistos.json"

    def test_guarda_y_recupera(self, estado_aislado):
        """`guardar_estado` persiste lo que describe a las empresas. Los identificadores
        de notificaciones NO se guardan aquí: se anotan uno a uno al confirmarse, para
        que un corte a mitad de vuelta no pierda lo ya avisado."""
        registro.guardar_estado({"ids": set(), "rucs": {RUC_FALSO},
                                 "ultimo": {RUC_FALSO: "OK"}, "latido": "2026-11-28",
                                 "correos": []})
        leido = registro.cargar_estado()
        assert leido["rucs"] == {RUC_FALSO}
        assert leido["ultimo"][RUC_FALSO] == "OK"
        assert leido["latido"] == "2026-11-28"

    def test_una_notificacion_confirmada_queda_registrada(self, estado_aislado):
        n = {"id": "n1", "asunto": "Notificación de prueba", "fecha_txt": "2026-11-28 10:00:00",
             "tipo": "Resolución", "numero": "000-1", "etiqueta": "VALORES",
             "prioridad": "ALTA", "buzon": "Notificaciones"}
        registro.fila_notificacion(n, {"ruc": RUC_FALSO, "alias": "UNO"}, True)
        assert "n1" in registro.cargar_estado()["ids"]

    def test_la_escritura_es_atomica(self, estado_aislado):
        """Se escribe en un temporal y se renombra: un corte de luz deja el archivo
        anterior intacto en vez de un JSON a medias."""
        registro.guardar_estado({"ids": {"a1"}, "rucs": set(), "ultimo": {},
                                 "latido": "", "correos": []})
        assert json.loads(estado_aislado.read_text(encoding="utf-8"))["ids"] == ["a1"]
        assert not estado_aislado.with_suffix(".tmp").exists()
