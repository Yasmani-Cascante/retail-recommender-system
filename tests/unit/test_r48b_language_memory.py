"""
R-48b (13/12/2026) -- dos arreglos sobre la deteccion de idioma B' (R-48), encontrados en la validacion
independiente (652 mensajes de tres generadores; DCT_Deteccion_Idioma_13122026.md):

1. Apostrofo italiano: c' d' l' ya NO son marca exclusiva del frances. El italiano tambien las usa
   ("per l'inverno", "c'e del poliestere", "d'oro") y esos mensajes se forzaban a frances.
2. Memoria de idioma de la conversacion: si el texto de un mensaje no dice su idioma ("baskets blanches 41"),
   se usa el del ultimo mensaje ANTERIOR de la clienta en la misma sesion que si lo dice; si ninguno lo dice,
   el navegador, como antes. Interruptor LANG_DETECT_HISTORY_ENABLED (apagado por defecto).

Las pruebas del router usan el endpoint REAL /v1/mcp/conversation (leccion 7.123: no simular el componente que
se prueba): solo se sustituyen el gestor de sesiones (una sesion con turnos de prueba) y el handler (que guarda
el idioma que recibe y corta la peticion ahi).
"""

import logging
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.api.utils import language_detection as ld

SUP = {"es", "en", "fr", "de", "it"}


@pytest.fixture
def model_on(monkeypatch):
    monkeypatch.setenv("LANG_DETECT_MODEL_ENABLED", "true")
    yield


@pytest.fixture
def history_on(monkeypatch):
    monkeypatch.setenv("LANG_DETECT_HISTORY_ENABLED", "true")
    yield


# ============================================================================
# 1. Apostrofo italiano
# ============================================================================

class TestApostrophe:
    @pytest.mark.parametrize("query", [
        # Mensajes del conjunto de validacion 1 (ahora de desarrollo) que antes salian en frances
        "Ciao, sto cercando un cappotto in lana per l'inverno e vorrei sapere se veste grande o piccolo.",
        "Ho fatto l'ordine ieri ma non ho ancora ricevuto il codice di tracciamento, potete controllare?",
        "Di che materiale è fatta questa maglia, è pura lana vergine o c'è del poliestere?",
        "Ho effettuato il pagamento, ma l'ordine risulta ancora in attesa. Potete controllare?",
    ])
    def test_italian_with_apostrophe_is_not_french(self, model_on, query):
        assert not ld._FR_EXCLUSIVE.search(query)                  # ya no es marca francesa
        assert ld.detect_language_from_text(query, SUP) == "it"    # lo decide el modelo

    @pytest.mark.parametrize("contraction", ["c'est", "d'autres", "l'article", "C'EST", "L'été"])
    def test_c_d_l_are_no_longer_marks(self, contraction):
        assert not ld._FR_EXCLUSIVE.search(contraction)

    @pytest.mark.parametrize("contraction", ["j'adore", "qu'il", "n'est", "s'il", "m'a", "t'as", "J'AI", "Qu'est"])
    def test_french_only_contractions_still_marks(self, contraction):
        assert ld._FR_EXCLUSIVE.search(contraction)

    @pytest.mark.parametrize("query", ["d'autres couleurs ?", "l'article existe en 38 ?", "c'est en coton ?"])
    def test_french_with_c_d_l_still_french_by_the_model(self, model_on, query):
        assert ld.detect_language_from_text(query, SUP) == "fr"

    @pytest.mark.parametrize("query", ["I'm looking for a silver necklace for my sister's birthday",
                                       "don't you have it in M?"])
    def test_english_apostrophes_are_not_marks(self, query):
        assert not ld._FR_EXCLUSIVE.search(query)


# ============================================================================
# 2. Memoria de idioma: la funcion
# ============================================================================

def _turn(query):
    """Un turno como los de MCPConversationContext.turns (objeto con user_query)."""
    return SimpleNamespace(user_query=query)


FR_LONG = "Bonjour, je cherche des baskets blanches en cuir pour l'été"
EN_LONG = "I'm looking for a silver necklace for my sister's birthday"
ES_LONG = "Busco un collar de plata para regalar a mi madre"


class TestHistoryFunction:
    def test_switch_off_by_default(self, monkeypatch):
        monkeypatch.delenv("LANG_DETECT_HISTORY_ENABLED", raising=False)
        assert ld.language_history_enabled() is False

    @pytest.mark.parametrize("value,expected", [("true", True), ("TRUE", True), (" true ", True),
                                                ("false", False), ("1", False), ("", False)])
    def test_switch_values(self, monkeypatch, value, expected):
        monkeypatch.setenv("LANG_DETECT_HISTORY_ENABLED", value)
        assert ld.language_history_enabled() is expected

    @pytest.mark.parametrize("turns", [None, [], [_turn("ok")], [_turn("M 38"), _turn("👍")]])
    def test_nothing_decided_returns_none(self, model_on, turns):
        assert ld.language_from_conversation_turns(turns, SUP) is None

    def test_one_long_message(self, model_on):
        assert ld.language_from_conversation_turns([_turn(FR_LONG)], SUP) == "fr"

    def test_most_recent_decided_wins(self, model_on):
        # La clienta empezo en espanol y cambio a ingles: manda el mas reciente que dice su idioma
        turns = [_turn(ES_LONG), _turn(EN_LONG), _turn("ok")]
        assert ld.language_from_conversation_turns(turns, SUP) == "en"

    def test_dict_turns_supported(self, model_on):
        assert ld.language_from_conversation_turns([{"user_query": FR_LONG}], SUP) == "fr"
        assert ld.language_from_conversation_turns([{"query": EN_LONG}], SUP) == "en"

    def test_only_last_max_turns_are_read(self, model_on):
        # El frances esta 7 turnos atras: fuera de la ventana de 6
        turns = [_turn(FR_LONG)] + [_turn("ok")] * 6
        assert ld.language_from_conversation_turns(turns, SUP) is None
        assert ld.language_from_conversation_turns(turns, SUP, max_turns=7) == "fr"

    def test_turns_without_text_are_skipped(self, model_on):
        turns = [_turn(EN_LONG), SimpleNamespace(), {"user_query": None}, _turn(""), {"other": 1}]
        assert ld.language_from_conversation_turns(turns, SUP) == "en"

    def test_respects_supported_languages(self, model_on):
        assert ld.language_from_conversation_turns([_turn(FR_LONG)], {"es", "en"}) in ("es", "en", None)

    def test_never_raises_and_warns(self, model_on, monkeypatch, caplog):
        def boom(*_args, **_kwargs):
            raise RuntimeError("fallo de prueba")
        monkeypatch.setattr(ld, "detect_language_from_text", boom)
        with caplog.at_level(logging.WARNING, logger=ld.__name__):
            assert ld.language_from_conversation_turns([_turn(FR_LONG)], SUP) is None
        assert "lang_history_error error=RuntimeError" in caplog.text

    def test_uses_b_prime_switch(self, monkeypatch):
        # Con B' apagado, la memoria usa el detector de patrones anterior (mismo criterio que el mensaje actual)
        monkeypatch.setenv("LANG_DETECT_MODEL_ENABLED", "false")
        assert ld.language_from_conversation_turns([_turn(ES_LONG)], SUP) == ld._detect_language_regex(ES_LONG, SUP)


# ============================================================================
# 3. Memoria de idioma: el endpoint real del router
# ============================================================================

class _StopAfterLanguage(Exception):
    """El handler falso la lanza en cuanto guarda el idioma: la prueba no necesita el resto de la peticion."""


@pytest.fixture
def router_call(monkeypatch):
    """Llama a POST /v1/mcp/conversation y devuelve el idioma que recibio el handler (y el log)."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from src.api.routers import mcp_router as mr
    from src.api.dependencies import (
        get_mcp_client, get_market_context_manager, get_market_cache_service, get_mcp_recommender,
    )
    from src.api.security_auth import get_current_user

    app = FastAPI()
    app.include_router(mr.router)
    for dependency in (get_mcp_client, get_market_context_manager, get_market_cache_service, get_mcp_recommender):
        app.dependency_overrides[dependency] = lambda: MagicMock()      # objetos "verdaderos": sin camino de fallback
    app.dependency_overrides[get_current_user] = lambda: "test_user"

    state = {"turns": [], "captured": {}}

    class _FakeStateManager:
        async def get_or_create_session(self, session_id=None, user_id=None, market_id=None):
            return SimpleNamespace(session_id=session_id or "s-test", turns=list(state["turns"]))

    async def _fake_get_state_manager():
        return _FakeStateManager()

    async def _fake_handler(**kwargs):
        state["captured"]["language"] = kwargs.get("language")
        raise _StopAfterLanguage()

    monkeypatch.setattr(mr, "get_conversation_state_manager", _fake_get_state_manager)
    monkeypatch.setattr(mr, "get_mcp_conversation_recommendations", _fake_handler)
    client = TestClient(app, raise_server_exceptions=False)

    def call(query, body_language, previous_queries=()):
        state["turns"] = [_turn(q) for q in previous_queries]
        state["captured"].clear()
        client.post("/v1/mcp/conversation", json={
            "query": query, "market_id": "CH", "session_id": "s-test", "language": body_language,
        })
        assert "language" in state["captured"], "la peticion no llego al handler"
        return state["captured"]["language"]

    return call


class TestRouterMemory:
    def test_short_message_inherits_conversation_language(self, router_call, model_on, history_on):
        # El logger del router es structlog: se capturan sus eventos (una version con argumentos %s posicionales
        # rompia la peticion entera con TypeError; esta prueba la encontro)
        import structlog
        with structlog.testing.capture_logs() as events:
            assert router_call("baskets blanches 41", "es", [FR_LONG]) == "fr"
        assert {"event": "lang_from_history", "lang": "fr", "replaced": "es",
                "replaced_method": "explicit_request_body", "rule": "no_text_language",
                "log_level": "info"} in events          # rule: anadido en R-48c

    def test_no_history_event_when_memory_not_used(self, router_call, model_on, history_on):
        import structlog
        with structlog.testing.capture_logs() as events:
            router_call(EN_LONG, "fr", [FR_LONG])
        assert not [e for e in events if e.get("event") == "lang_from_history"]

    def test_switch_off_keeps_browser(self, router_call, model_on, monkeypatch):
        monkeypatch.delenv("LANG_DETECT_HISTORY_ENABLED", raising=False)
        assert router_call("baskets blanches 41", "es", [FR_LONG]) == "es"

    def test_text_wins_over_history(self, router_call, model_on, history_on):
        # El mensaje actual dice su idioma (ingles): la memoria (frances) no se usa
        assert router_call(EN_LONG, "fr", [FR_LONG]) == "en"

    def test_no_previous_turns_keeps_browser(self, router_call, model_on, history_on):
        assert router_call("silver necklaces", "es", []) == "es"

    def test_history_without_language_keeps_browser(self, router_call, model_on, history_on):
        assert router_call("silver necklaces", "es", ["ok", "M 38"]) == "es"

    def test_most_recent_language_in_conversation(self, router_call, model_on, history_on):
        assert router_call("silver necklaces", "es", [FR_LONG, EN_LONG, "ok"]) == "en"
