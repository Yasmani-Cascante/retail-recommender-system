"""
R-38 (02/12/2026): disparador T5p de la capa LLM de enrutado
============================================================

Que protege este fichero
------------------------
1. EL INTERRUPTOR: INTENT_ROUTER_TRIGGER elige t1 (solo el menu de ayuda) o t5p. Sin
   valor, o con un valor desconocido, el codigo se comporta como antes (t1): un error de
   escritura nunca amplia lo que decide el LLM.
2. LA RUTA DE HOY: current_route reproduce la decision del handler (pagina, saludo o
   productos) con la que se simulo T5p en el laboratorio.
3. EL DISPARADOR T5p: el LLM revisa paginas y saludos que no deciden las reglas con
   confianza alta, y el menu siempre. NUNCA lo que hoy va a productos (las compras: la
   variante sin esta proteccion perdia 19-22 en el conjunto independiente) ni las reglas
   seguras (>= 0,8), entre ellas el saludo puro de R-36.
4. LA DECISION: un tema lleva a su pagina (tambien desde un saludo), product_search a
   productos, y "none", fallos o corte abierto dejan la ruta de hoy.
5. EL LOG: la linea sigue empezando por "intent_llm_router route=<ruta>" (filtros de la
   alerta) y anade al final trigger=... before=... para contar en produccion que cambia.
6. HANDLER: con t5p, una pagina decidida por una regla debil puede ir a productos; una
   regla segura no llama al LLM; con t1 la pagina no se toca.

Sin red: el cliente del LLM se sustituye por uno falso. Medicion: DCT 7.41-7.46.
"""

import asyncio
import logging
import sys
import types
from types import SimpleNamespace

import pytest

from src.api.core import llm_intent_router as router
from src.api.core.intent_types import (
    InformationalSubIntent,
    IntentDetectionResult,
    IntentType,
    KnowledgeBaseAnswer,
)
from src.api.core.llm_routes import ROUTE_ROUTER_FAILED


# ─── Utilidades ────────────────────────────────────────────────────────────────

def result(primary=IntentType.INFORMATIONAL, sub="product_sizing", confidence=0.77) -> IntentDetectionResult:
    """Resultado de intencion de prueba (por defecto: una pagina decidida con confianza media)."""
    return IntentDetectionResult(primary_intent=primary, sub_intent=sub, confidence=confidence,
                                 reasoning="test", matched_patterns=[])


class FakeRouterClient:
    """Sustituto de UnifiedLLMClient: devuelve `content` o lanza `error`; guarda las llamadas."""

    def __init__(self, content="product_search", error=None):
        self.content, self.error, self.calls = content, error, []

    async def complete(self, system, user):
        self.calls.append(user)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(content=self.content, model="openai/gpt-4.1-mini", input_tokens=400, output_tokens=3)


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    """Corte cerrado y configuracion por defecto en cada prueba."""
    for name in ("INTENT_ROUTER_TRIGGER", "INTENT_ROUTER_BREAKER_FAILURES", "INTENT_ROUTER_BREAKER_COOLDOWN_S",
                 "INTENT_ROUTER_TIMEOUT_S"):
        monkeypatch.delenv(name, raising=False)
    router.reset_breaker()
    yield
    router.reset_breaker()


@pytest.fixture
def llm(monkeypatch):
    """Enciende la capa e instala un cliente falso; devuelve una funcion para configurarlo."""
    monkeypatch.setenv("INTENT_ROUTER_ENABLED", "true")

    def _install(**kwargs):
        client = FakeRouterClient(**kwargs)
        monkeypatch.setattr(router, "_router_client", client)
        return client
    return _install


@pytest.fixture
def t5p(monkeypatch):
    monkeypatch.setenv("INTENT_ROUTER_TRIGGER", "t5p")


# ============================================================================
# 1. El interruptor
# ============================================================================

class TestRouterTrigger:

    @pytest.mark.parametrize("raw, expected", [
        (None, "t1"), ("", "t1"), ("t1", "t1"), ("t5p", "t5p"), ("T5P", "t5p"), (" t5p ", "t5p"),
        ("t5", "t1"), ("t5g", "t1"), ("always", "t1"),     # desconocido -> lo conservador
    ])
    def test_values(self, monkeypatch, raw, expected):
        if raw is None:
            monkeypatch.delenv("INTENT_ROUTER_TRIGGER", raising=False)
        else:
            monkeypatch.setenv("INTENT_ROUTER_TRIGGER", raw)
        assert router.router_trigger() == expected


# ============================================================================
# 2. La ruta de hoy (misma decision que el handler y que el laboratorio)
# ============================================================================

class TestCurrentRoute:

    @pytest.mark.parametrize("res, threshold, expected", [
        (result(IntentType.INFORMATIONAL, "policy_return", 0.9), 0.7, "kb"),
        (result(IntentType.INFORMATIONAL, "unknown", 0.9), 0.7, "kb"),            # el menu tambien es "kb"
        (result(IntentType.INFORMATIONAL, "policy_return", 0.69), 0.7, "products"),  # bajo el umbral
        (result(IntentType.INFORMATIONAL, "policy_return", 0.5), 0.5, "kb"),       # umbral 0,5 (ml/miniml)
        (result(IntentType.GREETING, None, 0.95), 0.7, "greeting"),
        (result(IntentType.GREETING, None, 0.6), 0.7, "products"),
        (result(IntentType.TRANSACTIONAL, "product_search", 0.95), 0.5, "products"),
        (None, 0.7, "products"),
    ])
    def test_routes(self, res, threshold, expected):
        assert router.current_route(res, threshold) == expected


# ============================================================================
# 3. El disparador
# ============================================================================

class TestShouldRouteWithLlm:

    def test_t1_is_only_the_menu(self):
        assert router.should_route_with_llm(result(sub="unknown", confidence=0.9), 0.7, "ml_fallback", "t1")
        assert not router.should_route_with_llm(result(sub="product_sizing", confidence=0.77), 0.5, "ml_fallback", "t1")
        assert not router.should_route_with_llm(result(IntentType.GREETING, None, 0.68), 0.5, "miniml_semantic", "t1")

    @pytest.mark.parametrize("res, threshold, method, expected, why", [
        (result(sub="unknown", confidence=0.9), 0.7, "rule_based", True, "menu: siempre (T5p incluye T1)"),
        (result(sub="unknown", confidence=0.95), 0.7, "rule_based", True, "menu aunque la regla sea segura"),
        (result(sub="product_sizing", confidence=0.77), 0.5, "ml_fallback", True, "pagina decidida por sklearn"),
        (result(sub="product_availability", confidence=0.53), 0.5, "miniml_semantic", True, "pagina decidida por MiniLM"),
        (result(sub="product_sizing", confidence=0.75), 0.7, "rule_based", True, "regla debil (< 0,8)"),
        (result(sub="policy_return", confidence=0.8), 0.7, "rule_based", False, "regla segura (0,8)"),
        (result(sub="product_care", confidence=0.85), 0.7, "rule_based", False, "manchas R-37"),
        (result(sub="policy_return", confidence=0.85), 0.7, "", False, "reglas solas (fallo del hibrido)"),
        (result(sub="policy_return", confidence=0.9), 0.5, "ml_fallback", True, "sklearn con confianza alta: no es regla"),
        (result(IntentType.GREETING, None, 0.95), 0.7, "rule_based", False, "saludo puro R-36"),
        (result(IntentType.GREETING, None, 0.68), 0.5, "miniml_semantic", True, "saludo de MiniLM"),
        (result(IntentType.TRANSACTIONAL, "product_search", 0.5), 0.5, "rule_based", False, "productos: nunca"),
        (result(IntentType.TRANSACTIONAL, "product_search", 0.88), 0.5, "ml_fallback", False, "productos: nunca"),
        (result(sub="policy_return", confidence=0.6), 0.7, "rule_based", False, "pagina bajo umbral = productos"),
        (None, 0.7, "ml_fallback", False, "sin resultado"),
    ])
    def test_t5p(self, res, threshold, method, expected, why):
        assert router.should_route_with_llm(res, threshold, method, "t5p") is expected, why


# ============================================================================
# 4. La decision
# ============================================================================

class TestApplyDecisionFromT5pRoutes:

    def test_greeting_to_topic_becomes_informational(self):
        original = result(IntentType.GREETING, None, 0.72)
        decision = router.RouterDecision(label="account_orders", route="topic", elapsed_ms=900)
        new = router.apply_router_decision(original, decision)
        assert (new.primary_intent, new.sub_intent, new.confidence) == (IntentType.INFORMATIONAL, "account_orders", 0.72)
        assert original.primary_intent == IntentType.GREETING        # el original no cambia

    def test_page_to_another_page(self):
        new = router.apply_router_decision(result(sub="product_sizing", confidence=0.85),
                                           router.RouterDecision(label="policy_return", route="topic", elapsed_ms=1))
        assert (new.primary_intent, new.sub_intent) == (IntentType.INFORMATIONAL, "policy_return")

    def test_page_to_products(self):
        new = router.apply_router_decision(result(sub="product_sizing"),
                                           router.RouterDecision(label="product_search", route="product_search", elapsed_ms=1))
        assert (new.primary_intent, new.sub_intent) == (IntentType.TRANSACTIONAL, "product_search")


class TestRouteWithLlm:

    async def test_t5p_weak_page_goes_to_products(self, llm, t5p):
        client = llm(content="product_search")
        new = await router.route_with_llm(result(sub="product_sizing", confidence=0.77), "busco botines en talla 38",
                                          0.5, "ml_fallback")
        assert (new.primary_intent, new.sub_intent) == (IntentType.TRANSACTIONAL, "product_search")
        assert client.calls == ["busco botines en talla 38"]

    async def test_t5p_miniml_greeting_goes_to_its_page(self, llm, t5p):
        llm(content="account_orders")
        new = await router.route_with_llm(result(IntentType.GREETING, None, 0.72), "bonjour je veux suivre ma commande",
                                          0.5, "miniml_semantic")
        assert (new.primary_intent, new.sub_intent) == (IntentType.INFORMATIONAL, "account_orders")

    @pytest.mark.parametrize("res, threshold, method", [
        (result(IntentType.TRANSACTIONAL, "product_search", 0.88), 0.5, "ml_fallback"),
        (result(sub="policy_return", confidence=1.0), 0.7, "rule_based"),
        (result(IntentType.GREETING, None, 0.95), 0.7, "rule_based"),
    ])
    async def test_t5p_never_calls_for_products_or_safe_rules(self, llm, t5p, res, threshold, method):
        client = llm(content="policy_shipping")
        assert await router.route_with_llm(res, "x", threshold, method) is res
        assert client.calls == []

    async def test_t1_leaves_pages_alone(self, llm):
        client = llm(content="product_search")                     # INTENT_ROUTER_TRIGGER sin valor -> t1
        res = result(sub="product_sizing", confidence=0.77)
        assert await router.route_with_llm(res, "busco botines en talla 38", 0.5, "ml_fallback") is res
        assert client.calls == []

    async def test_t1_still_rescues_the_menu(self, llm):
        llm(content="policy_warranty")
        new = await router.route_with_llm(result(sub="unknown", confidence=0.9), "se rompio la cremallera", 0.7, "ml_fallback")
        assert new.sub_intent == "policy_warranty"

    @pytest.mark.parametrize("kwargs", [{"content": "none"}, {"content": "no idea"},
                                        {"error": RuntimeError("test: OpenRouter caido")}])
    async def test_t5p_no_answer_keeps_todays_route(self, llm, t5p, kwargs):
        llm(**kwargs)
        res = result(sub="product_sizing", confidence=0.77)
        assert await router.route_with_llm(res, "x", 0.5, "ml_fallback") is res

    async def test_switched_off_never_calls(self, llm, t5p, monkeypatch):
        client = llm(content="product_search")
        monkeypatch.setenv("INTENT_ROUTER_ENABLED", "false")
        res = result(sub="product_sizing", confidence=0.77)
        assert await router.route_with_llm(res, "x", 0.5, "ml_fallback") is res
        assert client.calls == []


# ============================================================================
# 5. El log
# ============================================================================

class TestLog:

    async def test_line_keeps_the_alert_prefix_and_adds_context(self, llm, t5p, caplog):
        llm(error=RuntimeError("test"))
        with caplog.at_level(logging.INFO, logger=router.logger.name):
            await router.route_with_llm(result(sub="product_sizing", confidence=0.77), "mi texto privado", 0.5, "ml_fallback")
        lines = [r.getMessage() for r in caplog.records if "intent_llm_router route=" in r.getMessage()]
        assert len(lines) == 1
        assert lines[0].startswith(f"intent_llm_router route={ROUTE_ROUTER_FAILED} ")   # filtro de la alerta
        assert lines[0].endswith("trigger=t5p before=kb:product_sizing")
        assert "mi texto privado" not in lines[0]

    async def test_greeting_before_label(self, llm, t5p, caplog):
        llm(content="none")
        with caplog.at_level(logging.INFO, logger=router.logger.name):
            await router.route_with_llm(result(IntentType.GREETING, None, 0.68), "bonjour", 0.5, "miniml_semantic")
        assert any(r.getMessage().endswith("trigger=t5p before=greeting") for r in caplog.records)


# ============================================================================
# 6. Handler (mismo aislamiento que test_r32_llm_intent_router.py: sin Redis, sin base de
#    datos; detector de reglas solo -> _detected_method = "rule_based")
# ============================================================================

class FakeKB:
    def __init__(self):
        self.calls = []

    async def get_answer(self, sub_intent, language="es", category=None):
        self.calls.append(sub_intent)
        return KnowledgeBaseAnswer(answer=f"## Documento {sub_intent.value}", sub_intent=sub_intent)


@pytest.fixture
def handler_env(monkeypatch):
    """Handler con intencion fija configurable y base de conocimiento falsa."""
    monkeypatch.setenv("ENABLE_INTENT_DETECTION", "true")
    monkeypatch.setenv("ML_INTENT_ENABLED", "false")
    fixed = {"result": result()}
    import src.api.core.intent_detection as intent_detection
    monkeypatch.setattr(intent_detection, "detect_intent", lambda query: fixed["result"])

    import src.api.mcp.conversation_state_manager as csm

    async def _no_state_manager():
        raise RuntimeError("test: sin gestor de estado")
    monkeypatch.setattr(csm, "get_conversation_state_manager", _no_state_manager)

    import src.api.core.kb_contextualizer as kbc
    monkeypatch.setattr(kbc, "has_specific_entities", lambda **kwargs: False)

    kb = FakeKB()
    import src.api as api_package
    state = types.SimpleNamespace(knowledge_base_v2=kb, knowledge_base=kb)
    fake_main = types.SimpleNamespace(app=types.SimpleNamespace(state=state), knowledge_base_v2=kb, knowledge_base=kb)
    monkeypatch.setitem(sys.modules, "src.api.main_unified_redis", fake_main)
    monkeypatch.setattr(api_package, "main_unified_redis", fake_main, raising=False)
    return SimpleNamespace(kb=kb, fixed=fixed)


async def _ask(query):
    from src.api.core.mcp_conversation_handler import get_mcp_conversation_recommendations
    return await get_mcp_conversation_recommendations(
        validated_user_id="test_user", validated_product_id=None, conversation_query=query,
        market_id="US", session_id="test_session_r38", language="es",
    )


class _StopAtProductBranch(BaseException):
    """Centinela (BaseException: el `except Exception` del handler no la captura)."""


def _stop_at_product_branch(monkeypatch):
    """Detiene el handler al entrar en la rama de compra (ver test_r32_llm_intent_router.py)."""
    import src.api.core.mcp_conversation_handler as handler_module
    real_logger = handler_module.logger

    class _LoggerProxy:
        def __getattr__(self, name):
            return getattr(real_logger, name)

        def info(self, msg, *args, **kwargs):
            if "TRANSACTIONAL intent detected" in str(msg):
                raise _StopAtProductBranch()
            return real_logger.info(msg, *args, **kwargs)

    monkeypatch.setattr(handler_module, "logger", _LoggerProxy())


async def test_handler_t5p_weak_rule_page_can_go_to_products(handler_env, llm, t5p, monkeypatch):
    # Regla debil (0,75 >= umbral 0,7 -> pagina de tallas hoy); con t5p el LLM la manda a productos
    handler_env.fixed["result"] = result(sub="product_sizing", confidence=0.75)
    client = llm(content="product_search")
    _stop_at_product_branch(monkeypatch)
    with pytest.raises(_StopAtProductBranch):
        await _ask("busco botines negros en talla 38")
    assert handler_env.kb.calls == []                       # no se consulto la base de conocimiento
    assert client.calls == ["busco botines negros en talla 38"]


async def test_handler_t5p_safe_rule_does_not_call_the_llm(handler_env, llm, t5p):
    handler_env.fixed["result"] = result(sub="policy_return", confidence=0.9)
    client = llm(content="product_search")
    response = await _ask("¿cuantos dias tengo para devolver?")
    assert handler_env.kb.calls == [InformationalSubIntent.POLICY_RETURN]
    assert response["type"] == "informational"
    assert client.calls == []


async def test_handler_t1_leaves_the_page_alone(handler_env, llm):
    handler_env.fixed["result"] = result(sub="product_sizing", confidence=0.75)
    client = llm(content="product_search")                  # sin INTENT_ROUTER_TRIGGER -> t1
    await _ask("busco botines negros en talla 38")
    assert handler_env.kb.calls == [InformationalSubIntent.PRODUCT_SIZING]
    assert client.calls == []
