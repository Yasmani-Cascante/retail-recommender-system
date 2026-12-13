"""
R-48c (13/12/2026) -- en mitad de una conversacion, un mensaje CORTO (1-4 palabras) y SIN marca exclusiva de
idioma toma el idioma de la conversacion antes que el que diga su texto. Motivo (ronda 2 de la validacion, 270
conversaciones): los 10 errores que quedaban con la memoria de R-48b los decidia el texto corto, y mal
("dispo en M ?" -> es con 0,90; "stock ?" -> es por una sola palabra), y la memoria no llegaba a actuar.
Interruptor propio LANG_DETECT_HISTORY_SHORT_ENABLED; solo actua con la memoria (LANG_DETECT_HISTORY_ENABLED).
Las pruebas del router usan el endpoint REAL (fixture router_call de test_r48b_language_memory.py).
"""

import pytest

from src.api.utils import language_detection as ld
from tests.unit.test_r48b_language_memory import (   # noqa: F401 -- fixtures y textos compartidos
    router_call, model_on, history_on, FR_LONG, EN_LONG, ES_LONG,
)


@pytest.fixture
def short_on(monkeypatch):
    monkeypatch.setenv("LANG_DETECT_HISTORY_SHORT_ENABLED", "true")
    yield


# ============================================================================
# 1. La funcion is_short_unmarked_message y el interruptor
# ============================================================================

class TestShortUnmarked:
    @pytest.mark.parametrize("text", [
        "dispo en M ?", "stock ?", "robe midi", "tee-shirt blanc S", "Code promo cumulable ?",
        "Disponible en S ?", "100% merino wool", "aceptan Paypal?", "silver necklaces", "Bestellung #77412?",
    ])
    def test_short_without_marks(self, text):
        assert ld.is_short_unmarked_message(text) is True

    @pytest.mark.parametrize("text", [
        "¿tienen en M?", "¡genial!", "niña S", "n'est-ce pas", "Puis-je payer ?", "j'adore",   # con marca
        "Je cherche des baskets blanches en cuir", "I'm looking for a silver necklace",       # 5+ palabras
        "", "   ", "👍", "?!", None, 42,                                                     # sin palabras
    ])
    def test_not_short_unmarked(self, text):
        assert ld.is_short_unmarked_message(text) is False

    def test_four_words_yes_five_no(self):
        assert ld.is_short_unmarked_message("uno dos tres cuatro") is True
        assert ld.is_short_unmarked_message("uno dos tres cuatro cinco") is False

    def test_switch_off_by_default(self, monkeypatch):
        monkeypatch.delenv("LANG_DETECT_HISTORY_SHORT_ENABLED", raising=False)
        assert ld.language_history_short_enabled() is False

    @pytest.mark.parametrize("value,expected", [("true", True), (" TRUE ", True), ("false", False), ("1", False)])
    def test_switch_values(self, monkeypatch, value, expected):
        monkeypatch.setenv("LANG_DETECT_HISTORY_SHORT_ENABLED", value)
        assert ld.language_history_short_enabled() is expected

    def test_text_detector_unchanged(self, model_on):
        # R-48c no toca la deteccion del texto: "dispo en M ?" sigue saliendo es SIN conversacion
        assert ld.detect_language_from_text("dispo en M ?", {"es", "en", "fr", "de", "it"}) == "es"


# ============================================================================
# 2. El endpoint real
# ============================================================================

class TestRouterShort:
    @pytest.mark.parametrize("query", ["dispo en M ?", "stock ?", "robe midi", "Code promo cumulable ?"])
    def test_short_unmarked_takes_conversation_language(self, router_call, model_on, history_on, short_on, query):
        # Caso de la ronda 2: el texto dice es (mal); la conversacion es francesa; navegador en espanol
        assert router_call(query, "es", [FR_LONG]) == "fr"

    def test_event_has_rule_short_unmarked(self, router_call, model_on, history_on, short_on):
        import structlog      # solo en las pruebas del router (la app completa); el resto corre sin structlog
        with structlog.testing.capture_logs() as events:
            router_call("dispo en M ?", "fr", [FR_LONG])
        assert {"event": "lang_from_history", "lang": "fr", "replaced": "es", "replaced_method": "text_content",
                "rule": "short_unmarked", "log_level": "info"} in events

    def test_switch_off_text_decides(self, router_call, model_on, history_on, monkeypatch):
        monkeypatch.delenv("LANG_DETECT_HISTORY_SHORT_ENABLED", raising=False)
        assert router_call("dispo en M ?", "fr", [FR_LONG]) == "es"         # comportamiento de R-48b

    def test_needs_memory_switch_too(self, router_call, model_on, short_on, monkeypatch):
        monkeypatch.delenv("LANG_DETECT_HISTORY_ENABLED", raising=False)
        assert router_call("dispo en M ?", "fr", [FR_LONG]) == "es"

    def test_marked_short_message_keeps_text(self, router_call, model_on, history_on, short_on):
        # "¿" es marca espanola: cambia de idioma de verdad, aunque sea corto
        assert router_call("¿tienen en M?", "en", [EN_LONG]) == "es"

    def test_long_message_keeps_text(self, router_call, model_on, history_on, short_on):
        assert router_call(EN_LONG, "fr", [FR_LONG]) == "en"

    def test_first_message_keeps_text(self, router_call, model_on, history_on, short_on):
        # Sin mensajes anteriores no hay conversacion: decide el texto (arreglo de abril: "aceptan Paypal?" -> es)
        assert router_call("aceptan Paypal?", "en", []) == "es"

    def test_history_without_language_keeps_text(self, router_call, model_on, history_on, short_on):
        assert router_call("dispo en M ?", "fr", ["ok", "M 38"]) == "es"

    def test_known_cost_short_switch_without_marks(self, router_call, model_on, history_on, short_on):
        # COSTE CONOCIDO (documentado): cambiar de idioma con un mensaje corto y sin marca no se detecta
        assert router_call("aceptan Paypal?", "en", [EN_LONG]) == "en"

    def test_no_event_when_text_decides(self, router_call, model_on, history_on, short_on):
        import structlog
        with structlog.testing.capture_logs() as events:
            router_call(EN_LONG, "fr", [FR_LONG])
        assert not [e for e in events if e.get("event") == "lang_from_history"]
