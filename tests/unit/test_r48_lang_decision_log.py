"""
Evento lang_decision (13/12/2026) -- SOLO observacion: una linea por mensaje con lo que dijo cada senal de idioma
(texto, cuerpo de la peticion, cabecera, conversacion) y el idioma final, para elegir con trafico real entre R-48b
(activo), R-48c y "NAV". Nunca lleva el texto del mensaje y nunca cambia la respuesta.
Interruptor LANG_DECISION_LOG_ENABLED (apagado por defecto). Pruebas con el endpoint REAL (fixture de R-48b).
"""

import pytest

from src.api.utils import language_detection as ld
from tests.unit.test_r48b_language_memory import (   # noqa: F401 -- fixtures y textos compartidos
    router_call, model_on, history_on, FR_LONG, EN_LONG,
)


@pytest.fixture
def decision_log_on(monkeypatch):
    monkeypatch.setenv("LANG_DECISION_LOG_ENABLED", "true")
    yield


def _decision_events(events):
    return [e for e in events if e.get("event") == "lang_decision"]


class TestSwitch:
    def test_off_by_default(self, monkeypatch):
        monkeypatch.delenv("LANG_DECISION_LOG_ENABLED", raising=False)
        assert ld.lang_decision_log_enabled() is False

    @pytest.mark.parametrize("value,expected", [("true", True), (" TRUE ", True), ("false", False), ("1", False)])
    def test_values(self, monkeypatch, value, expected):
        monkeypatch.setenv("LANG_DECISION_LOG_ENABLED", value)
        assert ld.lang_decision_log_enabled() is expected


class TestRouterEvent:
    def test_no_event_when_off(self, router_call, model_on, history_on, monkeypatch):
        import structlog
        monkeypatch.delenv("LANG_DECISION_LOG_ENABLED", raising=False)
        with structlog.testing.capture_logs() as events:
            router_call("baskets blanches 41", "es", [FR_LONG])
        assert _decision_events(events) == []

    def test_event_fields_short_message_in_conversation(self, router_call, model_on, history_on, decision_log_on):
        import structlog
        with structlog.testing.capture_logs() as events:
            assert router_call("baskets blanches 41", "es", [FR_LONG]) == "fr"
        (event,) = _decision_events(events)
        assert event == {
            "event": "lang_decision", "log_level": "info", "session_id": "s-test",
            "text_lang": None, "body_lang": "es", "header_lang": None, "history_lang": "fr",
            "short_unmarked": True, "previous_turns": 1, "final_lang": "fr", "method": "conversation_history",
        }

    def test_event_when_text_decides(self, router_call, model_on, history_on, decision_log_on):
        import structlog
        with structlog.testing.capture_logs() as events:
            router_call(EN_LONG, "fr", [FR_LONG])
        (event,) = _decision_events(events)
        assert (event["text_lang"], event["history_lang"], event["short_unmarked"], event["final_lang"],
                event["method"]) == ("en", "fr", False, "en", "text_content")

    def test_event_first_message(self, router_call, model_on, history_on, decision_log_on):
        import structlog
        with structlog.testing.capture_logs() as events:
            router_call("dispo en M ?", "fr", [])
        (event,) = _decision_events(events)
        assert (event["history_lang"], event["previous_turns"], event["short_unmarked"]) == (None, 0, True)

    def test_never_contains_message_text(self, router_call, model_on, history_on, decision_log_on):
        import structlog
        with structlog.testing.capture_logs() as events:
            router_call("baskets blanches 41 pour Clara Dupont", "es", [FR_LONG])
        (event,) = _decision_events(events)
        flat = " ".join(str(v) for k, v in event.items() if k != "session_id")
        assert "baskets" not in flat and "Clara" not in flat and "Bonjour" not in flat

    def test_observation_does_not_change_language(self, router_call, model_on, history_on, monkeypatch):
        # Mismo caso con el evento apagado y encendido: el idioma recibido por el handler es identico
        monkeypatch.delenv("LANG_DECISION_LOG_ENABLED", raising=False)
        off = [router_call(q, b, h) for q, b, h in (("dispo en M ?", "fr", [FR_LONG]), (EN_LONG, "es", []))]
        monkeypatch.setenv("LANG_DECISION_LOG_ENABLED", "true")
        on = [router_call(q, b, h) for q, b, h in (("dispo en M ?", "fr", [FR_LONG]), (EN_LONG, "es", []))]
        assert off == on

    def test_failure_warns_and_request_continues(self, router_call, model_on, history_on, decision_log_on,
                                                 monkeypatch):
        import structlog
        def boom(_text):
            raise RuntimeError("fallo de prueba")
        monkeypatch.setattr(ld, "is_short_unmarked_message", boom)
        with structlog.testing.capture_logs() as events:
            assert router_call("baskets blanches 41", "es", [FR_LONG]) == "fr"    # la peticion sigue igual
        assert {"event": "lang_decision_log_error", "error": "RuntimeError", "log_level": "warning"} in events
        assert _decision_events(events) == []
