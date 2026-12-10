"""
R-54 (07/12/2026): preguntas post-compra que el detector manda a la busqueda de productos.

Problema medido (DCT 7.100-7.101): "quiero devolver el vestido verde que compre..." o "je voudrais annuler ma
commande du jean" -> el detector no encuentra reglas (TRANSACTIONAL 0,50), el mensaje va a productos y T5p nunca
consultaba al enrutador en esa ruta. El cliente recibia una lista de productos.

Cambio (diseno asimetrico): con INTENT_ROUTER_CHECK_POST_PURCHASE encendido, un mensaje de la ruta de productos con
confianza < 0,60 se consulta al enrutador, y SOLO pasa a una pagina si es post-compra (pedidos, cambios de pedido,
garantia, devoluciones). Lo que se comprueba aqui:
  1. Interruptor apagado (valor por defecto del codigo): todo como antes (no se llama al LLM en productos).
  2. Encendido: una pregunta post-compra pasa a su pagina; product_search, otras paginas y none la dejan en productos.
  3. Encendido: confianza >= 0,60, reglas seguras, disparador t1 o rutas que no son productos -> sin consulta nueva.
  4. Si el cambio se aplica, la confianza sube hasta el umbral del handler (si no, el handler lo ignoraria).
  5. Si el enrutador falla (error, tiempo agotado, corte abierto), el mensaje sigue en productos.
  6. Lo anterior (R-38 regla 2, R-47) no cambia.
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


def result(primary=IntentType.TRANSACTIONAL, sub=None, confidence=0.5) -> IntentDetectionResult:
    """Resultado de prueba: por defecto, el valor por defecto de las reglas cuando ninguna coincide (TRANSACTIONAL 0,50)."""
    return IntentDetectionResult(primary_intent=primary, sub_intent=sub, confidence=confidence,
                                 reasoning="test", matched_patterns=[])


class FakeRouterClient:
    """
    Sustituto de UnifiedLLMClient. Responde segun el prompt de sistema: `content` al enrutador y `moment` a la
    pregunta de momento de R-54 (09/12). Si `moment` es None, responde el momento "natural" de la etiqueta del
    enrutador (policy_return -> return_exchange, account_modifications -> order_change, otra -> shopping): asi las
    pruebas anteriores a la pregunta de momento siguen describiendo lo mismo. Lanza `error` (o `moment_error` solo en
    la pregunta de momento) o tarda `delay_s`. Guarda el texto de usuario en `calls` (enrutador) y `moment_calls`.
    """

    NATURAL = {"policy_return": "return_exchange", "account_modifications": "order_change"}

    def __init__(self, content="product_search", error=None, delay_s=0.0, moment=None, moment_error=None):
        self.content, self.error, self.delay_s = content, error, delay_s
        self.moment, self.moment_error = moment, moment_error
        self.calls, self.moment_calls = [], []

    async def complete(self, system, user):
        is_moment = system == router.MOMENT_CHECK_PROMPT
        (self.moment_calls if is_moment else self.calls).append(user)
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        if self.error is not None:
            raise self.error
        if is_moment and self.moment_error is not None:
            raise self.moment_error
        if is_moment:
            answer = self.moment if self.moment is not None else self.NATURAL.get(self.content, "shopping")
        else:
            answer = self.content
        return SimpleNamespace(content=answer, model="openai/gpt-4.1-mini", input_tokens=400, output_tokens=3)


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    """Configuracion de produccion antes de R-54: enrutador encendido, T5p, R-47 encendido, R-54 apagado, corte cerrado."""
    monkeypatch.setenv("INTENT_ROUTER_ENABLED", "true")
    monkeypatch.setenv("INTENT_ROUTER_TRIGGER", "t5p")
    monkeypatch.setenv("INTENT_ROUTER_CHECK_SIZING_RULES", "true")
    for name in ("INTENT_ROUTER_CHECK_POST_PURCHASE", "INTENT_ROUTER_BREAKER_FAILURES",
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
def post_purchase_on(monkeypatch):
    monkeypatch.setenv("INTENT_ROUTER_CHECK_POST_PURCHASE", "true")


RETURN_Q = "quiero devolver el vestido verde que compre la semana pasada"
CANCEL_Q = "je voudrais annuler ma commande du jean"
PURCHASE_Q = "busco un vestido que pueda devolver si no me queda bien"


class TestSwitchAndConstants:

    @pytest.mark.parametrize("value, expected", [("true", True), ("TRUE", True), ("1", True), ("yes", True),
                                                 ("false", False), ("0", False), ("", False), ("si", False)])
    def test_values(self, monkeypatch, value, expected):
        monkeypatch.setenv("INTENT_ROUTER_CHECK_POST_PURCHASE", value)
        assert router.check_post_purchase_enabled() is expected

    def test_off_by_default_in_code(self):
        assert router.check_post_purchase_enabled() is False

    def test_only_post_purchase_pages(self):
        # Si alguien amplia la lista, esta prueba obliga a medirlo y documentarlo (DCT 7.101: con todas las paginas
        # se perdian 33 compras con condicion)
        assert router.POST_PURCHASE_TOPICS == frozenset(
            {"account_orders", "account_modifications", "policy_warranty", "policy_return"})

    def test_post_purchase_pages_are_router_pages(self):
        # Cada etiqueta debe ser una pagina real del enrutador (y por tanto de InformationalSubIntent)
        assert router.POST_PURCHASE_TOPICS <= router.ROUTER_KB_TOPICS

    def test_threshold_below_safe_rules(self):
        assert router.PRODUCT_ROUTE_CHECK_CONFIDENCE == 0.60 < router.SAFE_RULE_CONFIDENCE


class TestShouldCheckProductRoute:

    def test_off_no_check(self):
        assert router.should_check_product_route(result(), 0.5, "rule_based", "t5p") is False

    @pytest.mark.parametrize("method", ["rule_based", "", "miniml_semantic", "ml_fallback"])
    def test_on_doubtful_product_decision_is_checked(self, post_purchase_on, method):
        assert router.should_check_product_route(result(confidence=0.5), 0.5, method, "t5p") is True
        assert router.should_check_product_route(result(confidence=0.599), 0.5, method, "t5p") is True

    @pytest.mark.parametrize("confidence", [0.60, 0.75, 0.95])
    def test_on_confident_product_decision_not_checked(self, post_purchase_on, confidence):
        assert router.should_check_product_route(result(confidence=confidence), 0.5, "miniml_semantic", "t5p") is False

    def test_on_t1_not_checked(self, post_purchase_on):
        assert router.should_check_product_route(result(), 0.5, "rule_based", "t1") is False

    def test_on_kb_route_not_checked_here(self, post_purchase_on):
        # Una pagina de ayuda con confianza suficiente no es la ruta de productos: la decide should_route_with_llm
        res = result(IntentType.INFORMATIONAL, "policy_shipping", 0.55)
        assert router.should_check_product_route(res, 0.5, "miniml_semantic", "t5p") is False

    def test_on_informational_below_threshold_is_products_and_checked(self, post_purchase_on):
        # INFORMATIONAL por debajo del umbral del handler (0,70) -> hoy va a productos -> se consulta
        res = result(IntentType.INFORMATIONAL, "policy_return", 0.55)
        assert router.should_check_product_route(res, 0.7, "rule_based", "t5p") is True

    def test_on_safe_rule_never_checked_even_with_higher_threshold(self, post_purchase_on, monkeypatch):
        # Si alguien sube el umbral por encima de 0,8, las reglas seguras siguen sin consultarse
        monkeypatch.setattr(router, "PRODUCT_ROUTE_CHECK_CONFIDENCE", 0.95)
        assert router.should_check_product_route(result(confidence=0.9), 0.5, "rule_based", "t5p") is False
        assert router.should_check_product_route(result(confidence=0.9), 0.5, "miniml_semantic", "t5p") is True

    def test_none_result(self, post_purchase_on):
        assert router.should_check_product_route(None, 0.5, "rule_based", "t5p") is False

    def test_never_both_predicates(self, post_purchase_on):
        # Las dos puertas son excluyentes: un mensaje nunca se consulta dos veces
        cases = [result(), result(confidence=0.9),
                 result(IntentType.INFORMATIONAL, "unknown", 0.8),
                 result(IntentType.INFORMATIONAL, "policy_return", 0.55),
                 result(IntentType.INFORMATIONAL, "policy_shipping", 0.75),
                 result(IntentType.GREETING, None, 0.75)]
        for res in cases:
            for method in ("rule_based", "miniml_semantic"):
                both = (router.should_check_product_route(res, 0.7, method, "t5p")
                        and router.should_route_with_llm(res, 0.7, method, "t5p"))
                assert both is False


class TestApplyPostPurchaseDecision:

    def decision(self, label, route=router.ROUTE_ROUTER_TOPIC):
        return router.RouterDecision(label=label, route=route, elapsed_ms=800.0)

    @pytest.mark.parametrize("label", sorted(router.POST_PURCHASE_TOPICS))
    def test_post_purchase_page_switches(self, label):
        res = result()
        new = router.apply_post_purchase_decision(res, self.decision(label), 0.5)
        assert (new.primary_intent, new.sub_intent) == (IntentType.INFORMATIONAL, label)
        assert res.primary_intent == IntentType.TRANSACTIONAL   # el original no cambia

    @pytest.mark.parametrize("label", ["policy_shipping", "product_material", "product_sizing", "policy_payment"])
    def test_other_pages_keep_products(self, label):
        res = result()
        assert router.apply_post_purchase_decision(res, self.decision(label), 0.5) is res

    @pytest.mark.parametrize("label, route", [("product_search", router.ROUTE_ROUTER_PRODUCT_SEARCH),
                                              ("none", router.ROUTE_ROUTER_NO_LABEL),
                                              ("invalid", router.ROUTE_ROUTER_NO_LABEL),
                                              ("", router.ROUTE_ROUTER_FAILED),
                                              ("", router.ROUTE_ROUTER_BREAKER_OPEN)])
    def test_no_page_keeps_products(self, label, route):
        res = result()
        assert router.apply_post_purchase_decision(res, self.decision(label, route), 0.5) is res

    def test_confidence_raised_to_handler_threshold(self):
        # El handler solo entra en la rama informativa con confidence >= umbral
        res = result(IntentType.INFORMATIONAL, "policy_return", 0.55)
        new = router.apply_post_purchase_decision(res, self.decision("account_orders"), 0.7)
        assert new.confidence == 0.7 and new.sub_intent == "account_orders"
        assert "confidence=0.550" in new.reasoning

    def test_confidence_never_lowered(self):
        res = result(confidence=0.58)
        new = router.apply_post_purchase_decision(res, self.decision("policy_return"), 0.5)
        assert new.confidence == 0.58


class TestRouteWithLlm:

    async def test_on_return_question_goes_to_return_page(self, llm, post_purchase_on):
        client = llm(content="policy_return")
        new = await router.route_with_llm(result(), RETURN_Q, 0.5, "rule_based")
        assert (new.primary_intent, new.sub_intent) == (IntentType.INFORMATIONAL, "policy_return")
        assert new.confidence >= 0.5   # el handler entrara en la rama informativa
        assert client.calls == [RETURN_Q]

    async def test_on_cancel_question_goes_to_modifications(self, llm, post_purchase_on):
        llm(content="account_modifications")
        new = await router.route_with_llm(result(confidence=0.54), CANCEL_Q, 0.5, "miniml_semantic")
        assert (new.primary_intent, new.sub_intent) == (IntentType.INFORMATIONAL, "account_modifications")

    @pytest.mark.parametrize("content", ["product_search", "policy_shipping", "product_material", "none", "no se"])
    async def test_on_purchase_stays_in_products(self, llm, post_purchase_on, content):
        client = llm(content=content)
        res = result()
        assert await router.route_with_llm(res, PURCHASE_Q, 0.5, "rule_based") is res
        assert client.calls == [PURCHASE_Q]

    async def test_off_no_call(self, llm):
        client = llm(content="policy_return")
        res = result()
        assert await router.route_with_llm(res, RETURN_Q, 0.5, "rule_based") is res
        assert client.calls == []

    async def test_on_confident_product_no_call(self, llm, post_purchase_on):
        client = llm(content="policy_return")
        res = result(confidence=0.85)
        assert await router.route_with_llm(res, "vestidos rojos de fiesta", 0.5, "miniml_semantic") is res
        assert client.calls == []

    async def test_on_router_disabled_no_call(self, llm, post_purchase_on, monkeypatch):
        monkeypatch.setenv("INTENT_ROUTER_ENABLED", "false")
        client = llm(content="policy_return")
        res = result()
        assert await router.route_with_llm(res, RETURN_Q, 0.5, "rule_based") is res
        assert client.calls == []

    async def test_on_error_keeps_products(self, llm, post_purchase_on):
        llm(error=RuntimeError("test: OpenRouter caido (p. ej. HTTP 402)"))
        res = result()
        assert await router.route_with_llm(res, RETURN_Q, 0.5, "rule_based") is res

    async def test_on_timeout_keeps_products(self, llm, post_purchase_on, monkeypatch):
        monkeypatch.setenv("INTENT_ROUTER_TIMEOUT_S", "0.05")
        llm(content="policy_return", delay_s=0.5)
        res = result()
        assert await router.route_with_llm(res, RETURN_Q, 0.5, "rule_based") is res

    async def test_on_breaker_open_no_call_keeps_products(self, llm, post_purchase_on, monkeypatch):
        # Tres fallos seguidos abren el corte (compartido con T5p); despues no se llama y se queda en productos
        monkeypatch.setenv("INTENT_ROUTER_BREAKER_FAILURES", "3")
        client = llm(error=RuntimeError("test"))
        for _ in range(3):
            await router.route_with_llm(result(), RETURN_Q, 0.5, "rule_based")
        assert len(client.calls) == 3
        res = result()
        assert await router.route_with_llm(res, RETURN_Q, 0.5, "rule_based") is res
        assert len(client.calls) == 3

    async def test_on_log_line_applied(self, llm, post_purchase_on, caplog):
        llm(content="account_orders")
        with caplog.at_level("INFO", logger=router.logger.name):
            await router.route_with_llm(result(), "where is my order #1234", 0.5, "rule_based")
        lines = [r.getMessage() for r in caplog.records if "intent_llm_router_post_purchase" in r.getMessage()]
        assert len(lines) == 1 and "applied=yes" in lines[0] and "label=account_orders" in lines[0]
        assert "where is my order" not in " ".join(r.getMessage() for r in caplog.records)   # nunca el texto
        assert any("before=products" in r.getMessage() for r in caplog.records)


class TestPreviousBehaviourUnchanged:

    def test_rule_2_still_never_products(self, post_purchase_on):
        # La regla (2) de should_route_with_llm no cambia: R-54 es una puerta aparte
        assert router.should_route_with_llm(result(), 0.5, "rule_based", "t5p") is False

    async def test_r47_sizing_still_checked(self, llm, post_purchase_on):
        llm(content="product_search")
        res = result(IntentType.INFORMATIONAL, "product_sizing", 1.0)
        new = await router.route_with_llm(res, "¿tienen vestidos midi en talla XL?", 0.7, "rule_based")
        assert (new.primary_intent, new.sub_intent) == (IntentType.TRANSACTIONAL, "product_search")

    async def test_kb_route_can_still_go_anywhere(self, llm, post_purchase_on):
        # Fuera de la ruta de productos, T5p sigue aplicando cualquier pagina (apply_router_decision)
        llm(content="policy_shipping")
        res = result(IntentType.INFORMATIONAL, "unknown", 0.8)
        new = await router.route_with_llm(res, "cuanto tarda el envio a Ginebra", 0.7, "miniml_semantic")
        assert new.sub_intent == "policy_shipping"


# ============================================================================
# Handler de extremo a extremo (mismo aislamiento que test_r38_t5p_trigger.py: sin Redis ni base de datos;
# ML apagado -> detector de reglas solo -> _detected_method = "rule_based"). Comprueba lo que la simulacion no
# podia: que el handler REALMENTE entra en la rama informativa con el resultado que devuelve R-54.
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
        market_id="US", session_id="test_session_r54", language="es",
    )


class _StopAtProductBranch(BaseException):
    """Centinela (BaseException: el `except Exception` del handler no la captura)."""


def _stop_at_product_branch(monkeypatch):
    """Detiene el handler al entrar en la rama de compra (ver test_r38_t5p_trigger.py)."""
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


async def test_handler_on_return_question_answers_with_return_page(handler_env, llm, post_purchase_on):
    # Valor por defecto de las reglas (TRANSACTIONAL 0,50): hoy productos; con R-54, pagina de devoluciones
    client = llm(content="policy_return")
    response = await _ask(RETURN_Q)
    assert handler_env.kb.calls == [InformationalSubIntent.POLICY_RETURN]
    assert response["type"] == "informational"
    assert client.calls == [RETURN_Q]


async def test_handler_on_informational_below_threshold_is_honoured(handler_env, llm, post_purchase_on):
    # INFORMATIONAL de reglas con 0,55 < umbral 0,70 -> hoy productos. Sin subir la confianza, el cambio se
    # ignoraria en silencio; con la subida, el handler responde con la pagina de pedidos.
    handler_env.fixed["result"] = result(IntentType.INFORMATIONAL, "policy_return", 0.55)
    llm(content="account_orders")
    response = await _ask("mi pedido no ha llegado todavia")
    assert handler_env.kb.calls == [InformationalSubIntent.ACCOUNT_ORDERS]
    assert response["type"] == "informational"


async def test_handler_on_purchase_with_condition_stays_in_products(handler_env, llm, post_purchase_on, monkeypatch):
    client = llm(content="product_search")
    _stop_at_product_branch(monkeypatch)
    with pytest.raises(_StopAtProductBranch):
        await _ask(PURCHASE_Q)
    assert handler_env.kb.calls == []
    assert client.calls == [PURCHASE_Q]


async def test_handler_off_return_question_stays_in_products(handler_env, llm, monkeypatch):
    client = llm(content="policy_return")
    _stop_at_product_branch(monkeypatch)
    with pytest.raises(_StopAtProductBranch):
        await _ask(RETURN_Q)
    assert handler_env.kb.calls == []
    assert client.calls == []


# ============================================================================
# Pregunta de MOMENTO (R-54, 09/12/2026, DCT 7.113-7.115): solo cuando el enrutador dice devoluciones o cambios de
# pedido en la ruta de productos. shopping -> productos (R-41 anade el parrafo); order_change -> cambios de pedido;
# return_exchange -> devoluciones; invalid, fallo o corte abierto -> productos (como hoy).
# ============================================================================

SIZE_SWAP_Q = "I wanna get the ankle boots but might need a half size up, can I swap sizes later?"
ORDER_CHANGE_Q = "can i change the size on my raincoat order from S to M before it ships?"
RECEIVED_SWAP_Q = "my ballet flats pinch my toes, could i get the next size up instead?"
GENERAL_RETURN_Q = "Do I have to pay shipping to return something?"


class TestMomentPrompt:

    def test_checked_topics(self):
        # Devoluciones y cambios de pedido; garantia y "donde esta mi pedido" no se comprueban
        assert router.MOMENT_CHECK_TOPICS == frozenset({"policy_return", "account_modifications"})
        assert router.MOMENT_CHECK_TOPICS <= router.POST_PURCHASE_TOPICS

    def test_moment_to_page(self):
        assert router.MOMENT_TO_TOPIC == {"order_change": "account_modifications", "return_exchange": "policy_return"}
        assert set(router.MOMENT_TO_TOPIC.values()) <= router.POST_PURCHASE_TOPICS
        assert router.LABEL_MOMENT_SHOPPING not in router.MOMENT_TO_TOPIC   # comprar nunca cambia de ruta

    def test_prompt_separate_and_frozen(self):
        assert router.ROUTER_PROMPT_SHA256.startswith("8691b7537ae8")     # el enrutador v3 no cambia
        assert router.MOMENT_PROMPT_SHA256.startswith("7ee1e1ca")   # v3 (09/12, DCT nuevo 18); v2 era 09943715
        for label in router.MOMENT_LABELS:
            assert label in router.MOMENT_CHECK_PROMPT

    @pytest.mark.parametrize("text, expected", [
        ("shopping", "shopping"), ("order_change", "order_change"), ("return_exchange", "return_exchange"),
        (" Return_Exchange. ", "return_exchange"), ("`order_change`", "order_change"),
        ("label: shopping", "shopping"), ("shopping or order_change", "invalid"), ("returns", "invalid"),
        ("not_shopping", "invalid"), ("", "invalid"), (None, "invalid"),
    ])
    def test_parse(self, text, expected):
        assert router.parse_moment_label(text) == expected

    def test_user_message_is_delimited(self):
        assert router.moment_user_message("hola") == 'Customer message:\n"""\nhola\n"""'


class TestMomentFlow:

    @pytest.mark.parametrize("router_label", ["policy_return", "account_modifications"])
    async def test_shopping_stays_in_products(self, llm, post_purchase_on, router_label):
        client = llm(content=router_label, moment="shopping")
        res = result()
        assert await router.route_with_llm(res, SIZE_SWAP_Q, 0.5, "rule_based") is res
        assert client.moment_calls == [router.moment_user_message(SIZE_SWAP_Q)]

    @pytest.mark.parametrize("router_label", ["policy_return", "account_modifications"])
    async def test_order_change_goes_to_modifications(self, llm, post_purchase_on, router_label):
        # La pagina la decide el momento, aunque el enrutador diga devoluciones
        llm(content=router_label, moment="order_change")
        new = await router.route_with_llm(result(), ORDER_CHANGE_Q, 0.5, "rule_based")
        assert (new.primary_intent, new.sub_intent) == (IntentType.INFORMATIONAL, "account_modifications")

    @pytest.mark.parametrize("router_label", ["policy_return", "account_modifications"])
    async def test_received_item_goes_to_returns(self, llm, post_purchase_on, router_label):
        # 7.113: el enrutador decia "cambios de pedido" a un cambio de algo ya recibido
        llm(content=router_label, moment="return_exchange")
        new = await router.route_with_llm(result(), RECEIVED_SWAP_Q, 0.5, "rule_based")
        assert (new.primary_intent, new.sub_intent) == (IntentType.INFORMATIONAL, "policy_return")

    async def test_general_return_question_goes_to_returns(self, llm, post_purchase_on):
        llm(content="policy_return", moment="return_exchange")
        new = await router.route_with_llm(result(), GENERAL_RETURN_Q, 0.5, "rule_based")
        assert new.sub_intent == "policy_return"

    @pytest.mark.parametrize("answer", ["invalid", "no se", "", "not_shopping"])
    async def test_unclear_answer_stays_in_products(self, llm, post_purchase_on, answer):
        llm(content="policy_return", moment=answer)
        res = result()
        assert await router.route_with_llm(res, RETURN_Q, 0.5, "rule_based") is res

    async def test_moment_error_stays_in_products(self, llm, post_purchase_on):
        llm(content="account_modifications", moment_error=RuntimeError("test: HTTP 402"))
        res = result()
        assert await router.route_with_llm(res, ORDER_CHANGE_Q, 0.5, "rule_based") is res

    async def test_timeout_stays_in_products(self, llm, post_purchase_on, monkeypatch):
        monkeypatch.setenv("INTENT_ROUTER_TIMEOUT_S", "0.05")
        llm(content="policy_return", delay_s=0.5)
        res = result()
        assert await router.route_with_llm(res, RETURN_Q, 0.5, "rule_based") is res

    @pytest.mark.parametrize("label", ["policy_warranty", "account_orders"])
    async def test_other_post_purchase_pages_are_not_checked(self, llm, post_purchase_on, label):
        client = llm(content=label, moment="shopping")
        new = await router.route_with_llm(result(), "mi pedido no ha llegado", 0.5, "rule_based")
        assert new.sub_intent == label and client.moment_calls == []

    @pytest.mark.parametrize("label", ["product_search", "policy_shipping", "none"])
    async def test_not_checked_when_router_keeps_products(self, llm, post_purchase_on, label):
        client = llm(content=label)
        await router.route_with_llm(result(), PURCHASE_Q, 0.5, "rule_based")
        assert client.moment_calls == []

    async def test_kb_route_never_checked(self, llm, post_purchase_on):
        # Fuera de la ruta de productos no hay pregunta de momento: T5p aplica la pagina como antes
        client = llm(content="account_modifications", moment="return_exchange")
        new = await router.route_with_llm(result(IntentType.INFORMATIONAL, "unknown", 0.8), RECEIVED_SWAP_Q, 0.7,
                                          "miniml_semantic")
        assert new.sub_intent == "account_modifications" and client.moment_calls == []

    async def test_off_never_checked(self, llm):
        client = llm(content="policy_return", moment="return_exchange")
        await router.route_with_llm(result(), RETURN_Q, 0.5, "rule_based")
        assert client.calls == [] and client.moment_calls == []

    async def test_breaker_shared_with_router(self, llm, post_purchase_on, monkeypatch):
        monkeypatch.setenv("INTENT_ROUTER_BREAKER_FAILURES", "2")
        client = llm(content="policy_return", moment_error=RuntimeError("test"))
        # En cada consulta el enrutador acierta (el contador vuelve a 0) y el momento falla (1): no se abre
        for _ in range(2):
            await router.route_with_llm(result(), RETURN_Q, 0.5, "rule_based")
        assert len(client.calls) == 2 and len(client.moment_calls) == 2
        assert await router.check_purchase_moment(RETURN_Q) == router.MOMENT_FAILED      # 2 seguidos -> se abre
        assert await router.check_purchase_moment(RETURN_Q) == router.MOMENT_BREAKER_OPEN
        res = result()
        assert await router.route_with_llm(res, RETURN_Q, 0.5, "rule_based") is res
        assert len(client.calls) == 2   # el enrutador tampoco se llamo

    async def test_log_lines(self, llm, post_purchase_on, caplog):
        llm(content="account_modifications", moment="return_exchange")
        with caplog.at_level("INFO", logger=router.logger.name):
            await router.route_with_llm(result(), RECEIVED_SWAP_Q, 0.5, "rule_based")
        msgs = [r.getMessage() for r in caplog.records]
        post = [m for m in msgs if m.startswith("intent_llm_router_post_purchase")]
        mom = [m for m in msgs if m.startswith("intent_llm_router_moment")]
        assert len(post) == 1 and "applied=yes" in post[0] and "label=account_modifications" in post[0]
        assert "moment=return_exchange" in post[0] and "page=policy_return" in post[0]
        assert len(mom) == 1 and "result=return_exchange" in mom[0]
        assert "ballet" not in " ".join(msgs)   # nunca el texto del cliente

    async def test_log_line_without_check(self, llm, post_purchase_on, caplog):
        llm(content="account_orders")
        with caplog.at_level("INFO", logger=router.logger.name):
            await router.route_with_llm(result(), "where is my order", 0.5, "rule_based")
        post = [r.getMessage() for r in caplog.records if r.getMessage().startswith("intent_llm_router_post_purchase")]
        assert "applied=yes" in post[0] and "moment=-" in post[0] and "page=account_orders" in post[0]


async def test_handler_on_purchase_with_condition_stays_in_products_moment(handler_env, llm, post_purchase_on,
                                                                          monkeypatch):
    # Extremo a extremo: el enrutador dice cambios de pedido, el momento dice compra -> rama de compra
    client = llm(content="account_modifications", moment="shopping")
    _stop_at_product_branch(monkeypatch)
    with pytest.raises(_StopAtProductBranch):
        await _ask(SIZE_SWAP_Q)
    assert handler_env.kb.calls == [] and len(client.moment_calls) == 1


async def test_handler_on_received_swap_answers_with_return_page(handler_env, llm, post_purchase_on):
    # Extremo a extremo: el enrutador dice cambios de pedido, el momento dice ya recibido -> pagina de devoluciones
    llm(content="account_modifications", moment="return_exchange")
    response = await _ask(RECEIVED_SWAP_Q)
    assert handler_env.kb.calls == [InformationalSubIntent.POLICY_RETURN]
    assert response["type"] == "informational"
