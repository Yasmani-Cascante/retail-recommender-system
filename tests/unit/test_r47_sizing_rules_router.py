"""
R-47 (06/12/2026): la pagina de tallas deja de ser "regla segura" en T5p.

Problema medido (DCT 7.88): "¿tienen vestidos midi en talla XL?" -> reglas product_sizing con confianza 1,00
("talla" + "XL" + "tienen"); con T5p una decision de reglas >= 0,8 no se consultaba al enrutador LLM y la pagina
de tallas contestaba "Si, tenemos vestidos midi en talla XL" sin mirar el stock.

Cambio: con INTENT_ROUTER_CHECK_SIZING_RULES encendido, una decision de reglas de product_sizing se consulta al
enrutador aunque sea "segura". Lo que se comprueba aqui:
  1. Interruptor apagado (valor por defecto del codigo): todo como antes (no se llama al LLM).
  2. Encendido: la pregunta de stock va a productos si el enrutador dice product_search; una pregunta de tallas de
     verdad se queda en la pagina de tallas si el enrutador dice product_sizing.
  3. Encendido: las DEMAS reglas seguras (devoluciones, saludo) siguen sin llamar al LLM.
  4. Encendido con el disparador t1: no cambia nada (R-47 solo amplia T5p).
  5. Si el enrutador no responde, se mantiene la ruta de hoy (la pagina de tallas): el cambio nunca empeora la
     disponibilidad del servicio.
Sin red: el cliente del LLM se sustituye por uno falso.
"""

from types import SimpleNamespace

import pytest

from src.api.core import llm_intent_router as router
from src.api.core.intent_types import IntentDetectionResult, IntentType


def result(primary=IntentType.INFORMATIONAL, sub="product_sizing", confidence=1.0) -> IntentDetectionResult:
    """Resultado de intencion de prueba: por defecto, la decision de reglas de X1 (tallas con confianza 1,00)."""
    return IntentDetectionResult(primary_intent=primary, sub_intent=sub, confidence=confidence,
                                 reasoning="test", matched_patterns=[])


class FakeRouterClient:
    """Sustituto de UnifiedLLMClient: devuelve `content` o lanza `error`; guarda las consultas recibidas."""

    def __init__(self, content="product_search", error=None):
        self.content, self.error, self.calls = content, error, []

    async def complete(self, system, user):
        self.calls.append(user)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(content=self.content, model="openai/gpt-4.1-mini", input_tokens=400, output_tokens=3)


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    """Enrutador encendido con T5p (la configuracion de produccion), corte cerrado, R-47 apagado por defecto."""
    monkeypatch.setenv("INTENT_ROUTER_ENABLED", "true")
    monkeypatch.setenv("INTENT_ROUTER_TRIGGER", "t5p")
    for name in ("INTENT_ROUTER_CHECK_SIZING_RULES", "INTENT_ROUTER_BREAKER_FAILURES",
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
def sizing_check_on(monkeypatch):
    monkeypatch.setenv("INTENT_ROUTER_CHECK_SIZING_RULES", "true")


X1 = "¿tienen vestidos midi en talla XL?"


class TestSwitch:

    @pytest.mark.parametrize("value, expected", [("true", True), ("TRUE", True), ("1", True), ("yes", True),
                                                 ("false", False), ("0", False), ("", False), ("si", False)])
    def test_values(self, monkeypatch, value, expected):
        monkeypatch.setenv("INTENT_ROUTER_CHECK_SIZING_RULES", value)
        assert router.check_sizing_rules_enabled() is expected

    def test_off_by_default_in_code(self):
        assert router.check_sizing_rules_enabled() is False

    def test_only_the_sizing_page(self):
        # Si alguien amplia la lista, esta prueba obliga a medirlo y documentarlo
        assert router.ALWAYS_CHECK_RULE_TOPICS == frozenset({"product_sizing"})


class TestShouldRoute:

    def test_off_safe_sizing_rule_is_not_checked(self):
        assert router.should_route_with_llm(result(), 0.7, "rule_based", "t5p") is False

    def test_on_safe_sizing_rule_is_checked(self, sizing_check_on):
        assert router.should_route_with_llm(result(), 0.7, "rule_based", "t5p") is True
        assert router.should_route_with_llm(result(confidence=0.8), 0.7, "", "t5p") is True

    @pytest.mark.parametrize("res", [
        result(sub="policy_return"),                       # regla segura de devoluciones
        result(sub="product_care"),                        # manchas de R-37
        result(IntentType.GREETING, None, 0.95),           # saludo puro de R-36
    ])
    def test_on_other_safe_rules_unchanged(self, sizing_check_on, res):
        assert router.should_route_with_llm(res, 0.7, "rule_based", "t5p") is False

    def test_on_t1_unchanged(self, sizing_check_on):
        assert router.should_route_with_llm(result(), 0.7, "rule_based", "t1") is False

    def test_on_products_still_never_checked(self, sizing_check_on):
        res = result(IntentType.TRANSACTIONAL, "product_search", 0.9)
        assert router.should_route_with_llm(res, 0.7, "rule_based", "t5p") is False


class TestRouteWithLlm:

    async def test_on_stock_question_goes_to_products(self, llm, sizing_check_on):
        client = llm(content="product_search")
        new = await router.route_with_llm(result(), X1, 0.7, "rule_based")
        assert (new.primary_intent, new.sub_intent) == (IntentType.TRANSACTIONAL, "product_search")
        assert client.calls == [X1]

    async def test_on_real_sizing_question_stays(self, llm, sizing_check_on):
        llm(content="product_sizing")
        new = await router.route_with_llm(result(), "Tengo 90 cm de busto, ¿qué talla soy?", 0.7, "rule_based")
        assert (new.primary_intent, new.sub_intent) == (IntentType.INFORMATIONAL, "product_sizing")

    async def test_off_no_call(self, llm):
        client = llm(content="product_search")
        res = result()
        assert await router.route_with_llm(res, X1, 0.7, "rule_based") is res
        assert client.calls == []

    @pytest.mark.parametrize("kwargs", [{"content": "none"}, {"error": RuntimeError("test: OpenRouter caido")}])
    async def test_on_no_answer_keeps_the_sizing_page(self, llm, sizing_check_on, kwargs):
        llm(**kwargs)
        res = result()
        assert await router.route_with_llm(res, X1, 0.7, "rule_based") is res
