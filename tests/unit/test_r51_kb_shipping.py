"""
R-51 envios (10/12/2026): pregunta de COMPRA cuando el enrutador dice envios en la ruta de PAGINA DE AYUDA.

Problema medido (DCT_Pregunta_Compra_Envios_10122026.md): el enrutador T5p manda a la pagina de envios busquedas de
producto con condicion de envio. "hi do u sell silk scarves with free shipping?" o "botas marrones con envio gratis y
devolucion gratis" reciben la pagina de envios entera, sin el producto. En 5 conjuntos ya grabados, 29 respuestas de
compras acaban asi (frente a 124 de preguntas de envios de verdad, que deben quedarse en la pagina).
Cambio: con INTENT_ROUTER_SHIPPING_SHOPPING encendido, si el enrutador dice envios en la ruta de pagina de ayuda,
una pregunta PROPIA (no la de momento, que habla de devoluciones) decide:
  shopping -> productos (R-41 anade coste, plazo o destino de envio);
  order / policy / invalid / fallo / corte abierto -> la pagina de envios (como hoy).
Lo que se comprueba aqui:
  1. Interruptor: apagado por defecto en el codigo; valores aceptados como los demas interruptores.
  2. El prompt propio: hash fijo, no toca el prompt del enrutador ni el de momento.
  3. parse_shipping_label y apply_kb_shipping (funciones puras).
  4. route_with_llm en la ruta de pagina de ayuda: cada respuesta, fallos, corte abierto, temas que NO se preguntan,
     interruptor apagado, independencia de R-54/R-58 y que el log no lleva el texto del cliente.
  5. Handler de extremo a extremo: shopping llega a la rama de compra y R-41 se lanza; policy responde con la pagina.
Sin red: el cliente del LLM se sustituye por uno falso.
"""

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


def result(primary=IntentType.INFORMATIONAL, sub="unknown", confidence=0.75) -> IntentDetectionResult:
    """Por defecto: el menu de ayuda (tema "unknown") con confianza suficiente: T5p consulta al enrutador."""
    return IntentDetectionResult(primary_intent=primary, sub_intent=sub, confidence=confidence,
                                 reasoning="test", matched_patterns=[])


class FakeRouterClient:
    """
    Sustituto de UnifiedLLMClient. Responde `content` al enrutador, `shipping` a la pregunta de compra de envios y
    `moment` a la pregunta de momento (se distinguen por el prompt de sistema). `shipping_error` solo falla la de
    envios. Guarda los textos de usuario de cada uso.
    """

    def __init__(self, content="policy_shipping", shipping="shopping", moment="shopping", shipping_error=None):
        self.content, self.shipping, self.moment, self.shipping_error = content, shipping, moment, shipping_error
        self.calls, self.shipping_calls, self.moment_calls = [], [], []

    async def complete(self, system, user):
        if system == router.SHIPPING_CHECK_PROMPT:
            self.shipping_calls.append(user)
            if self.shipping_error is not None:
                raise self.shipping_error
            answer = self.shipping
        elif system == router.MOMENT_CHECK_PROMPT:
            self.moment_calls.append(user)
            answer = self.moment
        else:
            self.calls.append(user)
            answer = self.content
        return SimpleNamespace(content=answer, model="openai/gpt-4.1-mini", input_tokens=400, output_tokens=3)


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    """Configuracion de produccion de hoy (00358-2th): enrutador T5p, R-47, R-54 y R-58 encendidos; R-51 apagado."""
    monkeypatch.setenv("INTENT_ROUTER_ENABLED", "true")
    monkeypatch.setenv("INTENT_ROUTER_TRIGGER", "t5p")
    monkeypatch.setenv("INTENT_ROUTER_CHECK_SIZING_RULES", "true")
    monkeypatch.setenv("INTENT_ROUTER_CHECK_POST_PURCHASE", "true")
    monkeypatch.setenv("INTENT_ROUTER_MOMENT_KB_ROUTE", "true")
    for name in ("INTENT_ROUTER_SHIPPING_SHOPPING", "INTENT_ROUTER_BREAKER_FAILURES",
                 "INTENT_ROUTER_BREAKER_COOLDOWN_S", "INTENT_ROUTER_TIMEOUT_S"):
        monkeypatch.delenv(name, raising=False)
    router.reset_breaker()
    yield
    router.reset_breaker()


@pytest.fixture
def llm(monkeypatch):
    """Instala un cliente falso y lo devuelve para ver si se le llamo."""
    def install(**kwargs):
        client = FakeRouterClient(**kwargs)
        monkeypatch.setattr(router, "_get_router_client", lambda: client)
        monkeypatch.setattr(router, "record_llm_route", lambda use, route: None)
        return client
    return install


@pytest.fixture
def shipping_on(monkeypatch):
    monkeypatch.setenv("INTENT_ROUTER_SHIPPING_SHOPPING", "true")


# Mensajes de ejemplo (de los conjuntos de desarrollo ya vistos, no del de validacion)
PURCHASE_Q = "hi do u sell silk scarves with free shipping?"
POLICY_Q = "cuanto tarda el envio a canarias?"
ORDER_Q = "mon collier devait arriver mardi et toujours rien, y a un probleme avec la livraison?"


async def _route(query=PURCHASE_Q, intent=None):
    return await router.route_with_llm(intent or result(), query, 0.5, "ml_fallback")


# ============================================================================
# 1. Interruptor
# ============================================================================

class TestSwitch:

    @pytest.mark.parametrize("value, expected", [("true", True), ("TRUE", True), ("1", True), ("yes", True),
                                                 ("false", False), ("0", False), ("", False), ("si", False)])
    def test_values(self, monkeypatch, value, expected):
        monkeypatch.setenv("INTENT_ROUTER_SHIPPING_SHOPPING", value)
        assert router.check_shipping_shopping_enabled() is expected

    def test_off_by_default_in_code(self):
        assert router.check_shipping_shopping_enabled() is False

    def test_independent_from_r54_and_r58_switches(self, monkeypatch):
        # R-54 y R-58 encendidos (fixture) no encienden R-51
        assert router.check_post_purchase_enabled() and router.check_kb_moment_enabled()
        assert router.check_shipping_shopping_enabled() is False
        monkeypatch.setenv("INTENT_ROUTER_SHIPPING_SHOPPING", "true")
        monkeypatch.setenv("INTENT_ROUTER_MOMENT_KB_ROUTE", "false")
        assert router.check_shipping_shopping_enabled() is True and router.check_kb_moment_enabled() is False


# ============================================================================
# 2. Prompt propio
# ============================================================================

class TestPrompt:

    def test_hash_frozen(self):
        # Si cambia el prompt, cambia este hash: hay que volver a medir (DCT_Pregunta_Compra_Envios_10122026.md)
        assert router.SHIPPING_PROMPT_SHA256 == "fbba07ab4dcc93b389634935db833a5a81262b1e24d3b87c5b4231b89ae69abc"

    def test_other_prompts_untouched(self):
        # El enrutador (v3) y la pregunta de momento (v3) siguen siendo los de produccion
        assert router.MOMENT_PROMPT_SHA256.startswith("7ee1e1ca")
        assert router.SHIPPING_CHECK_PROMPT not in (router.MOMENT_CHECK_PROMPT,)

    def test_lists_exactly_the_three_labels(self):
        assert router.SHIPPING_LABELS == ("shopping", "order", "policy")
        assert "Reply with exactly one label: shopping, order or policy." in router.SHIPPING_CHECK_PROMPT

    def test_only_policy_shipping_is_checked(self):
        assert router.SHIPPING_CHECK_TOPICS == frozenset({"policy_shipping"})
        # Disjunto de los temas de la pregunta de momento: nunca se hacen las dos preguntas al mismo mensaje
        assert not (router.SHIPPING_CHECK_TOPICS & router.MOMENT_CHECK_TOPICS)


# ============================================================================
# 3. Funciones puras
# ============================================================================

class TestParse:

    @pytest.mark.parametrize("text, expected", [
        ("shopping", "shopping"), ("Order", "order"), (" policy. ", "policy"), ("`shopping`", "shopping"),
        ("label: policy", "policy"), ("shopping or policy", "invalid"), ("", "invalid"), (None, "invalid"),
        ("shop", "invalid"), ("return_exchange", "invalid"),
    ])
    def test_parse(self, text, expected):
        assert router.parse_shipping_label(text) == expected


class TestApply:

    def _decision(self):
        return router.RouterDecision(label="policy_shipping", route=router.ROUTE_ROUTER_TOPIC, elapsed_ms=321.0,
                                     model="m")

    def test_shopping_goes_to_product_search(self):
        final = router.apply_kb_shipping(self._decision(), "shopping")
        assert final.route == router.ROUTE_ROUTER_PRODUCT_SEARCH and final.label == router.LABEL_PRODUCT_SEARCH
        assert final.elapsed_ms == 321.0 and final.model == "m"

    @pytest.mark.parametrize("answer", ["order", "policy", "invalid", "failed", "breaker_open", "shopping "])
    def test_anything_else_keeps_the_router_decision(self, answer):
        decision = self._decision()
        assert router.apply_kb_shipping(decision, answer) is decision


# ============================================================================
# 4. route_with_llm en la ruta de pagina de ayuda
# ============================================================================

class TestRoute:

    async def test_shopping_goes_to_products(self, llm, shipping_on):
        client = llm(content="policy_shipping", shipping="shopping")
        new = await _route()
        assert new.primary_intent == IntentType.TRANSACTIONAL and new.sub_intent == "product_search"
        assert router.current_route(new, 0.5) == router.ROUTE_NOW_PRODUCTS
        assert len(client.calls) == 1 and len(client.shipping_calls) == 1 and client.moment_calls == []
        assert PURCHASE_Q in client.shipping_calls[0]                  # mensaje delimitado, como el de momento

    @pytest.mark.parametrize("answer", ["order", "policy", "something else"])
    async def test_other_answers_keep_shipping_page(self, llm, shipping_on, answer):
        client = llm(content="policy_shipping", shipping=answer)
        new = await _route(POLICY_Q)
        assert new.primary_intent == IntentType.INFORMATIONAL and new.sub_intent == "policy_shipping"
        assert len(client.shipping_calls) == 1

    async def test_failure_keeps_shipping_page(self, llm, shipping_on):
        llm(content="policy_shipping", shipping_error=TimeoutError())
        new = await _route()
        assert new.sub_intent == "policy_shipping"

    async def test_switch_off_is_today(self, llm):
        client = llm(content="policy_shipping", shipping="shopping")
        new = await _route()
        assert new.sub_intent == "policy_shipping" and client.shipping_calls == []

    @pytest.mark.parametrize("label", ["policy_payment", "product_sizing", "account_orders", "product_search"])
    async def test_other_topics_are_not_asked(self, llm, shipping_on, label):
        client = llm(content=label, shipping="shopping")
        await _route()
        assert client.shipping_calls == []

    async def test_moment_topics_still_use_moment_question(self, llm, shipping_on):
        # policy_return sigue con la pregunta de momento de R-58 y nunca con la de envios
        client = llm(content="policy_return", moment="shopping", shipping="policy")
        new = await _route()
        assert new.sub_intent == "product_search"
        assert len(client.moment_calls) == 1 and client.shipping_calls == []

    async def test_product_route_is_not_touched(self, llm, shipping_on):
        # Ruta de productos (R-54): el enrutador dice envios -> se queda en productos, sin la pregunta de envios
        intent = result(primary=IntentType.TRANSACTIONAL, sub="product_search", confidence=0.55)
        client = llm(content="policy_shipping", shipping="policy")
        new = await router.route_with_llm(intent, PURCHASE_Q, 0.5, "ml_fallback")
        assert new is intent and client.shipping_calls == []

    async def test_safe_rule_is_not_consulted(self, llm, shipping_on):
        # Regla segura (>= 0,8): T5p no consulta al enrutador; tampoco se hace la pregunta de envios
        intent = result(sub="policy_shipping", confidence=0.80)
        client = llm(content="policy_shipping", shipping="shopping")
        new = await router.route_with_llm(intent, PURCHASE_Q, 0.5, "rule_based")
        assert new is intent and client.calls == [] and client.shipping_calls == []

    async def test_breaker_open_keeps_page_without_calling(self, llm, shipping_on, monkeypatch):
        client = llm(content="policy_shipping", shipping="shopping")
        calls = {"n": 0}
        real = router._breaker_allows_call

        def allow_only_router():
            # La primera llamada (enrutador) pasa; la segunda (pregunta de envios) encuentra el corte abierto
            calls["n"] += 1
            return calls["n"] == 1 and real()
        monkeypatch.setattr(router, "_breaker_allows_call", allow_only_router)
        new = await _route()
        assert new.sub_intent == "policy_shipping" and client.shipping_calls == []

    async def test_logs_without_customer_text(self, llm, shipping_on, caplog):
        llm(content="policy_shipping", shipping="shopping")
        with caplog.at_level("INFO", logger=router.logger.name):
            await _route()
        text = "\n".join(r.getMessage() for r in caplog.records)
        assert f"intent_llm_router_shipping_check result=shopping" in text
        assert f"query_chars={len(PURCHASE_Q)}" in text
        assert "intent_llm_router_kb_shipping label=policy_shipping answer=shopping page=products changed=yes" in text
        assert PURCHASE_Q not in text and "silk" not in text

    async def test_log_when_page_kept(self, llm, shipping_on, caplog):
        llm(content="policy_shipping", shipping="order")
        with caplog.at_level("INFO", logger=router.logger.name):
            await _route(ORDER_Q)
        text = "\n".join(r.getMessage() for r in caplog.records)
        assert "intent_llm_router_kb_shipping label=policy_shipping answer=order page=policy_shipping changed=no" in text


# ============================================================================
# 5. Handler de extremo a extremo (mismo aislamiento que test_r58_kb_moment)
# ============================================================================

class FakeKB:
    def __init__(self):
        self.calls = []

    async def get_answer(self, sub_intent, language="es", category=None):
        self.calls.append(sub_intent)
        return KnowledgeBaseAnswer(answer=f"## Documento {sub_intent.value}", sub_intent=sub_intent)


@pytest.fixture
def handler_env(monkeypatch):
    """Handler con intencion fija (menu de ayuda, 0,75) y base de conocimiento falsa."""
    monkeypatch.setenv("ENABLE_INTENT_DETECTION", "true")
    monkeypatch.setenv("ML_INTENT_ENABLED", "false")
    import src.api.core.intent_detection as intent_detection
    monkeypatch.setattr(intent_detection, "detect_intent", lambda query: result())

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
    return SimpleNamespace(kb=kb)


async def _ask(query):
    from src.api.core.mcp_conversation_handler import get_mcp_conversation_recommendations
    return await get_mcp_conversation_recommendations(
        validated_user_id="test_user", validated_product_id=None, conversation_query=query,
        market_id="US", session_id="test_session_r51", language="es",
    )


class _ReachedR41(BaseException):
    """Centinela (BaseException: el `except Exception` del handler no la captura)."""


def _stop_at_r41(monkeypatch):
    """Detiene el handler cuando lanza el clasificador de R-41, al empezar la ruta de productos."""
    import src.api.core.combined_policy_answer as cpa
    seen = []

    def fake_start(query, language):
        seen.append((query, language))
        raise _ReachedR41()
    monkeypatch.setattr(cpa, "start_policy_classification", fake_start)
    return seen


async def test_handler_on_purchase_reaches_products_and_r41(handler_env, llm, shipping_on, monkeypatch):
    client = llm(content="policy_shipping", shipping="shopping")
    seen = _stop_at_r41(monkeypatch)
    with pytest.raises(_ReachedR41):
        await _ask(PURCHASE_Q)
    assert handler_env.kb.calls == []                      # ninguna pagina de ayuda
    assert seen == [(PURCHASE_Q, "es")]                    # R-41 se lanza con el mensaje
    assert len(client.calls) == 1 and len(client.shipping_calls) == 1


async def test_handler_on_policy_question_answers_with_shipping_page(handler_env, llm, shipping_on, monkeypatch):
    client = llm(content="policy_shipping", shipping="policy")
    seen = _stop_at_r41(monkeypatch)
    await _ask(POLICY_Q)
    assert handler_env.kb.calls == [InformationalSubIntent.POLICY_SHIPPING]
    assert seen == [] and len(client.shipping_calls) == 1


async def test_handler_off_purchase_answers_with_shipping_page(handler_env, llm, monkeypatch):
    # Interruptor apagado: como hoy, la pagina de envios (y no se llega a R-41)
    client = llm(content="policy_shipping", shipping="shopping")
    seen = _stop_at_r41(monkeypatch)
    await _ask(PURCHASE_Q)
    assert handler_env.kb.calls == [InformationalSubIntent.POLICY_SHIPPING]
    assert seen == [] and client.shipping_calls == []
