"""
R-58 (09/12/2026): pregunta de MOMENTO tambien en la ruta de PAGINA DE AYUDA.

Problema medido (DCT_Pregunta_Momento_Ambas_Rutas_09122026.md, 1 y 5): el enrutador T5p mira el TEMA, no el momento.
  - "pantalon de pana marron, es gratis devolverlo?" (compra con condicion) -> pagina de devoluciones o de cambios de
    pedido; la clienta no ve el producto. De 114 respuestas de compras cortas (r54g), hoy solo 12 llegan a productos.
  - "my ballet flats pinch my toes, could i get the next size up instead?" (ya lo tiene) -> cambios de pedido (R-56).
Cambio: con INTENT_ROUTER_MOMENT_KB_ROUTE encendido, si el enrutador dice devoluciones o cambios de pedido en la ruta
de pagina de ayuda, la pregunta de momento de R-54 decide:
  shopping -> productos (R-41 anade el parrafo); order_change -> account_modifications;
  return_exchange -> policy_return; invalid / fallo / corte abierto -> la etiqueta del enrutador (como hoy).
Lo que se comprueba aqui:
  1. Interruptor: apagado por defecto en el codigo; valores aceptados como los demas interruptores.
  2. apply_kb_moment (funcion pura): cada momento y cada respuesta no valida.
  3. route_with_llm en la ruta de pagina de ayuda: momentos, fallos, temas que NO se preguntan, interruptor apagado,
     corte abierto, y que el log no lleva el texto del cliente.
  4. Independencia de R-54: cada interruptor solo actua en su ruta.
  5. Handler de extremo a extremo: shopping llega a la rama de compra y R-41 se lanza; order_change y return_exchange
     responden con su pagina.
Sin red: el cliente del LLM se sustituye por uno falso.
"""

import asyncio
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


def result(primary=IntentType.INFORMATIONAL, sub="policy_return", confidence=0.75) -> IntentDetectionResult:
    """Por defecto: una pagina de ayuda decidida por reglas DEBILES (0,75 < 0,8): T5p consulta al enrutador."""
    return IntentDetectionResult(primary_intent=primary, sub_intent=sub, confidence=confidence,
                                 reasoning="test", matched_patterns=[])


class FakeRouterClient:
    """
    Sustituto de UnifiedLLMClient. Responde `content` al enrutador y `moment` a la pregunta de momento (se distinguen
    por el prompt de sistema). `error` falla las dos llamadas; `moment_error` solo la de momento. Guarda los textos de
    usuario en `calls` (enrutador) y `moment_calls` (momento).
    """

    def __init__(self, content="policy_return", moment="return_exchange", error=None, moment_error=None):
        self.content, self.moment, self.error, self.moment_error = content, moment, error, moment_error
        self.calls, self.moment_calls = [], []

    async def complete(self, system, user):
        is_moment = system == router.MOMENT_CHECK_PROMPT
        (self.moment_calls if is_moment else self.calls).append(user)
        if self.error is not None:
            raise self.error
        if is_moment and self.moment_error is not None:
            raise self.moment_error
        answer = self.moment if is_moment else self.content
        return SimpleNamespace(content=answer, model="openai/gpt-4.1-mini", input_tokens=400, output_tokens=3)


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    """Configuracion de produccion de hoy: enrutador encendido, T5p, R-47 encendido; R-54 y R-58 apagados."""
    monkeypatch.setenv("INTENT_ROUTER_ENABLED", "true")
    monkeypatch.setenv("INTENT_ROUTER_TRIGGER", "t5p")
    monkeypatch.setenv("INTENT_ROUTER_CHECK_SIZING_RULES", "true")
    for name in ("INTENT_ROUTER_CHECK_POST_PURCHASE", "INTENT_ROUTER_MOMENT_KB_ROUTE",
                 "INTENT_ROUTER_BREAKER_FAILURES", "INTENT_ROUTER_BREAKER_COOLDOWN_S", "INTENT_ROUTER_TIMEOUT_S"):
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
def kb_moment_on(monkeypatch):
    monkeypatch.setenv("INTENT_ROUTER_MOMENT_KB_ROUTE", "true")


# Mensajes de ejemplo (del desarrollo ya visto, no del conjunto de validacion)
SHORT_PURCHASE_Q = "pantalon de pana marron, es gratis devolverlo?"
ORDER_CHANGE_Q = "pedi la camisa de lino pero me arrepenti, la puedo anular antes d q la envieis?"
RECEIVED_SWAP_Q = "my ballet flats pinch my toes, could i get the next size up instead?"
SHIPPING_Q = "cuanto tarda el envio a canarias?"


# ============================================================================
# 1. Interruptor
# ============================================================================

class TestSwitch:

    @pytest.mark.parametrize("value, expected", [("true", True), ("TRUE", True), ("1", True), ("yes", True),
                                                 ("false", False), ("0", False), ("", False), ("si", False)])
    def test_values(self, monkeypatch, value, expected):
        monkeypatch.setenv("INTENT_ROUTER_MOMENT_KB_ROUTE", value)
        assert router.check_kb_moment_enabled() is expected

    def test_off_by_default_in_code(self):
        assert router.check_kb_moment_enabled() is False

    def test_independent_from_r54_switch(self, monkeypatch):
        monkeypatch.setenv("INTENT_ROUTER_CHECK_POST_PURCHASE", "true")
        assert router.check_kb_moment_enabled() is False
        monkeypatch.delenv("INTENT_ROUTER_CHECK_POST_PURCHASE")
        monkeypatch.setenv("INTENT_ROUTER_MOMENT_KB_ROUTE", "true")
        assert router.check_post_purchase_enabled() is False

    def test_same_topics_as_r54(self):
        # Una sola lista para las dos rutas: si alguien la amplia, cambia las dos (y obliga a medir)
        assert router.MOMENT_CHECK_TOPICS == frozenset({"policy_return", "account_modifications"})


class TestMomentPromptV3:
    """
    Prompt de momento v3 (09/12, DCT nuevo 18): la v2 leia como devolucion las compras muy cortas que solo nombran un
    producto ("<producto>, ¿devolucion gratis?"). Estas pruebas fijan las tres piezas del cambio para que nadie las
    quite sin medir de nuevo.
    """

    def test_frozen(self):
        assert router.MOMENT_PROMPT_SHA256.startswith("7ee1e1ca")

    def test_short_product_question_is_shopping(self):
        shopping = router.MOMENT_CHECK_PROMPT.split("- shopping:")[1].split("- order_change:")[0]
        assert "only name a specific product" in shopping
        assert "nothing in the message shows that they already ordered, received or have it" in shopping

    def test_signs_of_having_the_item(self):
        ret = router.MOMENT_CHECK_PROMPT.split("- return_exchange:")[1]
        for sign in ("arrived", "delivered", "received", "tried on", "wore", "actually fits them", "looks in person", "feels to the touch"):
            assert sign in ret
        # "bought/ordered" solo no es senal de tenerlo: tambien es un pedido sin llegar (order_change)
        assert "bought" not in ret and " got" not in ret

    def test_general_policy_does_not_name_a_product(self):
        ret = router.MOMENT_CHECK_PROMPT.split("- return_exchange:")[1]
        assert "does not name a specific product" in ret

    def test_no_test_set_examples(self):
        # Sin ejemplos de los conjuntos de prueba: el prompt describe el momento, no frases concretas
        assert '"' not in router.MOMENT_CHECK_PROMPT.split("Decide at which moment")[1]


# ============================================================================
# 2. apply_kb_moment (funcion pura)
# ============================================================================

def _topic(label):
    return router.RouterDecision(label=label, route=router.ROUTE_ROUTER_TOPIC, elapsed_ms=812.0, model="m")


class TestApplyKbMoment:

    @pytest.mark.parametrize("router_label", ["policy_return", "account_modifications"])
    def test_shopping_goes_to_products(self, router_label):
        new = router.apply_kb_moment(_topic(router_label), "shopping")
        assert (new.label, new.route) == ("product_search", router.ROUTE_ROUTER_PRODUCT_SEARCH)

    @pytest.mark.parametrize("router_label", ["policy_return", "account_modifications"])
    @pytest.mark.parametrize("moment, page", [("order_change", "account_modifications"),
                                              ("return_exchange", "policy_return")])
    def test_post_purchase_moment_decides_page(self, router_label, moment, page):
        # La pagina la decide el momento, no la etiqueta del enrutador (R-56: "cambios de pedido" para algo recibido)
        new = router.apply_kb_moment(_topic(router_label), moment)
        assert (new.label, new.route) == (page, router.ROUTE_ROUTER_TOPIC)

    @pytest.mark.parametrize("moment", ["invalid", router.MOMENT_FAILED, router.MOMENT_BREAKER_OPEN, "", "none"])
    def test_no_valid_moment_keeps_router_decision(self, moment):
        decision = _topic("account_modifications")
        assert router.apply_kb_moment(decision, moment) is decision

    def test_keeps_router_timing_and_model(self):
        new = router.apply_kb_moment(_topic("policy_return"), "shopping")
        assert (new.elapsed_ms, new.model) == (812.0, "m")


# ============================================================================
# 3. route_with_llm en la ruta de pagina de ayuda
# ============================================================================

class TestKbRoute:

    async def test_off_router_label_applied_as_today(self, llm):
        client = llm(content="policy_return", moment="shopping")
        new = await router.route_with_llm(result(), SHORT_PURCHASE_Q, 0.7, "rule_based")
        assert (new.primary_intent, new.sub_intent) == (IntentType.INFORMATIONAL, "policy_return")
        assert client.moment_calls == []          # apagado: no se pregunta

    async def test_on_shopping_goes_to_products(self, llm, kb_moment_on):
        client = llm(content="policy_return", moment="shopping")
        new = await router.route_with_llm(result(), SHORT_PURCHASE_Q, 0.7, "rule_based")
        assert (new.primary_intent, new.sub_intent) == (IntentType.TRANSACTIONAL, "product_search")
        assert client.calls == [SHORT_PURCHASE_Q] and len(client.moment_calls) == 1
        # Lo que hace el handler con este resultado: la busqueda de productos
        assert router.current_route(new, 0.7) == router.ROUTE_NOW_PRODUCTS

    async def test_on_account_modifications_received_item_goes_to_returns(self, llm, kb_moment_on):
        llm(content="account_modifications", moment="return_exchange")
        new = await router.route_with_llm(result(sub="unknown"), RECEIVED_SWAP_Q, 0.7, "ml_fallback")
        assert (new.primary_intent, new.sub_intent) == (IntentType.INFORMATIONAL, "policy_return")

    async def test_on_order_change_goes_to_modifications(self, llm, kb_moment_on):
        llm(content="policy_return", moment="order_change")
        new = await router.route_with_llm(result(), ORDER_CHANGE_Q, 0.7, "miniml_semantic")
        assert (new.primary_intent, new.sub_intent) == (IntentType.INFORMATIONAL, "account_modifications")

    async def test_on_confidence_unchanged(self, llm, kb_moment_on):
        # En esta ruta el mensaje ya pasaba el umbral: la confianza no se toca (como apply_router_decision)
        llm(content="policy_return", moment="shopping")
        new = await router.route_with_llm(result(confidence=0.75), SHORT_PURCHASE_Q, 0.7, "rule_based")
        assert new.confidence == 0.75

    @pytest.mark.parametrize("moment", ["no se", "shopping, order_change", ""])
    async def test_on_invalid_moment_keeps_router_page(self, llm, kb_moment_on, moment):
        llm(content="account_modifications", moment=moment)
        new = await router.route_with_llm(result(), ORDER_CHANGE_Q, 0.7, "rule_based")
        assert new.sub_intent == "account_modifications"

    async def test_on_moment_error_keeps_router_page(self, llm, kb_moment_on):
        llm(content="policy_return", moment_error=RuntimeError("boom"))
        new = await router.route_with_llm(result(), SHORT_PURCHASE_Q, 0.7, "rule_based")
        assert new.sub_intent == "policy_return"

    async def test_on_moment_timeout_keeps_router_page(self, llm, kb_moment_on, monkeypatch):
        monkeypatch.setenv("INTENT_ROUTER_TIMEOUT_S", "0.05")
        client = llm(content="policy_return", moment="shopping")
        real = client.complete

        async def slow_moment(system, user):
            if system == router.MOMENT_CHECK_PROMPT:
                await asyncio.sleep(0.5)
            return await real(system, user)
        client.complete = slow_moment
        new = await router.route_with_llm(result(), SHORT_PURCHASE_Q, 0.7, "rule_based")
        assert new.sub_intent == "policy_return"

    @pytest.mark.parametrize("label", ["policy_shipping", "policy_warranty", "account_orders", "product_sizing",
                                       "product_search", "none"])
    async def test_on_other_labels_no_moment_question(self, llm, kb_moment_on, label):
        client = llm(content=label, moment="shopping")
        new = await router.route_with_llm(result(sub="unknown"), SHIPPING_Q, 0.7, "ml_fallback")
        assert client.moment_calls == []
        expected = router.apply_router_decision(result(sub="unknown"), router.RouterDecision(
            label=label, route=(router.ROUTE_ROUTER_TOPIC if label in router.ROUTER_KB_TOPICS else
                                router.ROUTE_ROUTER_PRODUCT_SEARCH if label == "product_search" else
                                router.ROUTE_ROUTER_NO_LABEL), elapsed_ms=0.0))
        assert (new.primary_intent, new.sub_intent) == (expected.primary_intent, expected.sub_intent)

    async def test_on_router_failure_no_moment_question(self, llm, kb_moment_on):
        client = llm(error=RuntimeError("boom"))
        before = result()
        new = await router.route_with_llm(before, SHORT_PURCHASE_Q, 0.7, "rule_based")
        assert new is before and client.moment_calls == []

    async def test_on_breaker_open_no_calls(self, llm, kb_moment_on, monkeypatch):
        monkeypatch.setenv("INTENT_ROUTER_BREAKER_FAILURES", "1")
        client = llm(error=RuntimeError("boom"))
        await router.route_with_llm(result(), SHORT_PURCHASE_Q, 0.7, "rule_based")     # abre el corte
        client.error = None
        before = result()
        new = await router.route_with_llm(before, SHORT_PURCHASE_Q, 0.7, "rule_based")
        assert new is before and len(client.calls) == 1 and client.moment_calls == []

    async def test_on_safe_rule_not_consulted(self, llm, kb_moment_on):
        # Regla (3) de T5p sin cambios: reglas >= 0,8 no se consultan (ni enrutador ni momento)
        client = llm(content="policy_return", moment="shopping")
        before = result(confidence=0.8)
        new = await router.route_with_llm(before, "Ribbed knit dress, return policy?", 0.7, "rule_based")
        assert new is before and client.calls == [] and client.moment_calls == []

    async def test_log_line_without_customer_text(self, llm, kb_moment_on, caplog):
        llm(content="account_modifications", moment="shopping")
        with caplog.at_level("INFO", logger=router.logger.name):
            await router.route_with_llm(result(), SHORT_PURCHASE_Q, 0.7, "rule_based")
        lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("intent_llm_router_kb_moment")]
        assert len(lines) == 1
        assert "label=account_modifications" in lines[0] and "moment=shopping" in lines[0]
        assert "page=products" in lines[0] and "changed=yes" in lines[0] and "before=kb:policy_return" in lines[0]
        assert all(SHORT_PURCHASE_Q not in r.getMessage() for r in caplog.records)

    async def test_log_line_unchanged(self, llm, kb_moment_on, caplog):
        llm(content="policy_return", moment="return_exchange")
        with caplog.at_level("INFO", logger=router.logger.name):
            await router.route_with_llm(result(), "cuantos dias tengo pa devolver algo?", 0.7, "rule_based")
        lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("intent_llm_router_kb_moment")]
        assert "page=policy_return" in lines[0] and "changed=no" in lines[0]


# ============================================================================
# 4. Independencia de R-54 (ruta de productos)
# ============================================================================

class TestIndependentFromR54:

    async def test_kb_switch_does_not_touch_product_route(self, llm, kb_moment_on):
        # Ruta de productos (TRANSACTIONAL 0,50) con R-54 apagado: ni enrutador ni momento
        client = llm(content="policy_return", moment="return_exchange")
        before = result(IntentType.TRANSACTIONAL, None, 0.5)
        new = await router.route_with_llm(before, "quiero devolver el vestido verde", 0.5, "rule_based")
        assert new is before and client.calls == [] and client.moment_calls == []

    async def test_r54_switch_does_not_touch_kb_route(self, llm, monkeypatch):
        monkeypatch.setenv("INTENT_ROUTER_CHECK_POST_PURCHASE", "true")
        client = llm(content="policy_return", moment="shopping")
        new = await router.route_with_llm(result(), SHORT_PURCHASE_Q, 0.7, "rule_based")
        assert new.sub_intent == "policy_return" and client.moment_calls == []

    async def test_both_on_each_route_once(self, llm, kb_moment_on, monkeypatch):
        # Con los dos encendidos, cada mensaje pasa por UNA sola rama: una llamada al enrutador y una al momento
        monkeypatch.setenv("INTENT_ROUTER_CHECK_POST_PURCHASE", "true")
        client = llm(content="policy_return", moment="shopping")
        await router.route_with_llm(result(), SHORT_PURCHASE_Q, 0.7, "rule_based")
        await router.route_with_llm(result(IntentType.TRANSACTIONAL, None, 0.5), SHORT_PURCHASE_Q, 0.5, "rule_based")
        assert len(client.calls) == 2 and len(client.moment_calls) == 2


# ============================================================================
# 5. Handler de extremo a extremo (mismo aislamiento que test_r54: sin Redis ni base de datos; ML apagado ->
#    detector de reglas solo -> _detected_method = "rule_based")
# ============================================================================

class FakeKB:
    def __init__(self):
        self.calls = []

    async def get_answer(self, sub_intent, language="es", category=None):
        self.calls.append(sub_intent)
        return KnowledgeBaseAnswer(answer=f"## Documento {sub_intent.value}", sub_intent=sub_intent)


@pytest.fixture
def handler_env(monkeypatch):
    """Handler con intencion fija (pagina de devoluciones de reglas debiles, 0,75) y base de conocimiento falsa."""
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
        market_id="US", session_id="test_session_r58", language="es",
    )


class _ReachedR41(BaseException):
    """Centinela (BaseException: el `except Exception` del handler no la captura)."""


def _stop_at_r41(monkeypatch):
    """
    Detiene el handler cuando lanza el clasificador de R-41 (start_policy_classification), que esta al empezar la
    ruta de productos: demuestra que una compra que venia de la ruta de pagina de ayuda recibe el parrafo de R-41.
    """
    import src.api.core.combined_policy_answer as cpa
    seen = []

    def fake_start(query, language):
        seen.append((query, language))
        raise _ReachedR41()
    monkeypatch.setattr(cpa, "start_policy_classification", fake_start)
    return seen


async def test_handler_on_short_purchase_reaches_products_and_r41(handler_env, llm, kb_moment_on, monkeypatch):
    client = llm(content="policy_return", moment="shopping")
    seen = _stop_at_r41(monkeypatch)
    with pytest.raises(_ReachedR41):
        await _ask(SHORT_PURCHASE_Q)
    assert handler_env.kb.calls == []                      # ninguna pagina de ayuda
    assert seen == [(SHORT_PURCHASE_Q, "es")]              # R-41 se lanza con el mensaje
    assert len(client.calls) == 1 and len(client.moment_calls) == 1


async def test_handler_off_short_purchase_answers_with_return_page(handler_env, llm, monkeypatch):
    # Interruptor apagado: como hoy, la pagina de devoluciones (y no se llega a R-41)
    client = llm(content="policy_return", moment="shopping")
    seen = _stop_at_r41(monkeypatch)
    response = await _ask(SHORT_PURCHASE_Q)
    assert handler_env.kb.calls == [InformationalSubIntent.POLICY_RETURN]
    assert response["type"] == "informational" and seen == [] and client.moment_calls == []


async def test_handler_on_received_swap_answers_with_return_page(handler_env, llm, kb_moment_on):
    handler_env.fixed["result"] = result(sub="account_modifications")
    llm(content="account_modifications", moment="return_exchange")
    response = await _ask(RECEIVED_SWAP_Q)
    assert handler_env.kb.calls == [InformationalSubIntent.POLICY_RETURN]
    assert response["type"] == "informational"


async def test_handler_on_order_change_answers_with_modifications_page(handler_env, llm, kb_moment_on):
    llm(content="policy_return", moment="order_change")
    response = await _ask(ORDER_CHANGE_Q)
    assert handler_env.kb.calls == [InformationalSubIntent.ACCOUNT_MODIFICATIONS]
    assert response["type"] == "informational"
