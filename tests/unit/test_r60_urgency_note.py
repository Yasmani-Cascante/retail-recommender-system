"""
R-60 (frases deterministas para los plazos), 13/12/2026 -- pruebas unitarias.

Problema medido (DCT_Lo_Que_La_Politica_No_Dice_11122026.md, seccion 27, diagnostico 2 en 00361-sln):
  - "vestido negro, ¿me llega en 24h a Madrid?" (ruta de productos): el parrafo R-41 listaba los plazos sin decir
    nada de las 24 horas.
  - "si pido hoy, ¿me llega mañana?" (ruta de ayuda): la pagina de envios salia tal cual, sin responder a "mañana".
Cambio [Y 13/12]: una frase escrita por CODIGO con la ficha, en los dos caminos:
  "La política no indica entregas en 24 horas, el mismo día ni al día siguiente: el envío más rápido es el
   prioritario, de 1-2 días hábiles."
  Con hoy/manana sale SOLO esta frase; la de "fechas concretas" queda para fechas como "para el viernes".

Lo que se comprueba aqui (sin red):
  1. has_urgency_reference: lo que cuenta como urgente y las trampas (por la manana, pasado manana, "si pido hoy,
     ¿me llega el viernes?", 48h, express).
  2. La ficha: el campo nuevo same_or_next_day_delivery es null en las tres fichas de envios Y la pagina real no
     habla de 24 h, mismo dia ni dia siguiente (lo que justifica el null). Las seis fichas siguen verificando.
  3. fastest_method / build_urgency_note: el metodo mas rapido sale de la ficha; empate, plazo ilegible, "1 dia",
     campo ausente o con valor -> ninguna frase.
  4. Parrafo R-41: urgencia -> frase nueva en lugar de la de fechas; fecha sin urgencia -> como antes; sin urgencia
     ni fecha -> como antes; ficha sin la frase -> la de fechas (nunca peor que antes); cada numero esta en la pagina.
  5. finish_policy_answer (flujo completo con clasificador falso): metadatos urgency / urgency_note.
  6. kb_page_urgency_note: solo envios, solo es/en/fr, guardia por hash, nunca lanza excepciones.
  7. Handler REAL de extremo a extremo con una base de conocimiento falsa que sirve el texto REAL de la pagina
     (leccion 7.123: no se sustituye el componente que se quiere probar): la frase va delante de la pagina, la
     pagina sigue entera debajo, y los casos de control no cambian.
"""
import asyncio
import json
import os
import re
import sys
import types
from types import SimpleNamespace

import pytest

from src.api.core import combined_policy_answer as cpa
from src.api.core import policy_facts as pf
from src.api.core.intent_types import (
    InformationalSubIntent,
    IntentDetectionResult,
    IntentType,
    KnowledgeBaseAnswer,
)
from src.api.core.policy_condition import has_date_reference, has_urgency_reference

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures", "r41_policy_pages")
FACTS_FILE = os.path.join(os.path.dirname(cpa.__file__), "policy_facts_data", "ai-shoppings.json")
LANGS = ("es", "en", "fr")

# Frases esperadas, LITERALES (si alguien cambia una plantilla, esta prueba lo dice)
EXPECTED_NOTE = {
    "es": ("La política no indica entregas en 24 horas, el mismo día ni al día siguiente: "
           "el envío más rápido es el prioritario, de 1-2 días hábiles."),
    "en": ("The policy does not indicate 24-hour, same-day or next-day delivery: "
           "the fastest option is priority shipping, 1-2 business days."),
    "fr": ("La politique n'indique pas de livraison en 24 heures, le jour même ni le lendemain : "
           "la livraison la plus rapide est la livraison prioritaire, en 1-2 jours ouvrables."),
}


def page_text(page, lang):
    """Texto de la pagina tal como lo sirve la base de conocimiento (LF: git puede convertir a CRLF en Windows)."""
    with open(os.path.join(FIXTURES, f"{page}_{lang}.md"), encoding="utf-8", newline="") as handle:
        return handle.read().replace("\r\n", "\n")


def shipping_ficha(lang):
    with open(FACTS_FILE, encoding="utf-8") as handle:
        data = json.load(handle)
    return next(f for f in data["fichas"] if f["page"] == "policy_shipping" and f["lang"] == lang)


def paragraph(lang, query, topics=("delivery_time",), ficha=None, page=None):
    """Parrafo R-41 con la ficha real (o la indicada) y el hash de la pagina real (o la indicada)."""
    ficha = ficha if ficha is not None else shipping_ficha(lang)
    current = pf.content_sha256(page if page is not None else page_text("policy_shipping", lang))
    return pf.build_policy_paragraph(
        list(topics), lang, query, {"policy_shipping": ficha}, {"policy_shipping": current},
        {"policy_shipping": ficha.get("page_title")},
        has_date=has_date_reference(query), urgency=has_urgency_reference(query)).text


# ============================================================================
# 1. Que cuenta como urgente
# ============================================================================

class TestUrgencyDetector:
    @pytest.mark.parametrize("query", [
        # las sondas del diagnostico (H1, H3, H4, H6, H7) y las del camino del modelo (H2, H5)
        "vestido negro, ¿me llega en 24h a Madrid?",
        "si pido hoy, ¿me llega mañana?",
        "si je commande aujourd'hui, je suis livrée demain ?",
        "black ankle boots, can I get them by tomorrow?",
        "robe rouge, livraison en 24h possible ?",
        "do you have next day delivery?",
        "¿hacéis entregas el mismo día?",
        # variantes de escritura
        "entrega en 24 horas", "envío 24 hs", "within 24 hours", "livraison dans les 24 heures",
        "same-day delivery?", "le jour même ?", "al día siguiente", "next business day", "overnight shipping",
        "livré le lendemain ?", "¿me llega hoy?", "can it arrive today?", "MAÑANA", "mañana por la mañana",
    ])
    def test_urgent(self, query):
        assert has_urgency_reference(query) is True

    @pytest.mark.parametrize("query", [
        "¿cuánto tarda el envío?", "vestido que llegue rápido", "envío express", "envío en 48h",
        "tacones para el viernes", "si pido hoy, ¿me llega el viernes?", "if I order today, will it arrive Friday?",
        "si je commande aujourd'hui, je suis livrée vendredi ?",
        "un vestido para ir por la mañana", "lo uso esta mañana", "¿llega pasado mañana?",
        "the day after tomorrow", "livraison après-demain ?", "", None,
    ])
    def test_not_urgent(self, query):
        assert has_urgency_reference(query) is False

    def test_date_rule_is_unchanged(self):
        # R-60 no toca la regla de fechas: "pasado mañana" sigue siendo fecha (sale la frase de fechas)
        assert has_date_reference("¿llega pasado mañana?") is True
        assert has_date_reference("tacones negros para el viernes") is True
        assert has_date_reference("un vestido para una boda") is False


# ============================================================================
# 2. La ficha
# ============================================================================

# Lo que la frase dice que la pagina NO indica (texto sin tildes, en minusculas)
_PAGE_MUST_NOT_SAY = re.compile(
    r"24|mismo dia|dia siguiente|manana|hoy|same.day|next.day|overnight|tomorrow|today|"
    r"jour meme|meme jour|lendemain|demain|aujourd")


class TestFicha:
    @pytest.mark.parametrize("lang", LANGS)
    def test_new_field_is_null(self, lang):
        ficha = shipping_ficha(lang)
        assert "same_or_next_day_delivery" in ficha and ficha["same_or_next_day_delivery"] is None

    @pytest.mark.parametrize("lang", LANGS)
    def test_the_real_page_does_not_say_it(self, lang):
        """El null esta justificado: la pagina real no habla de 24 h, mismo dia, dia siguiente, manana ni hoy."""
        text = pf._norm(page_text("policy_shipping", lang))
        assert _PAGE_MUST_NOT_SAY.search(text) is None

    def test_the_six_fichas_still_verify(self):
        with open(FACTS_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        assert len(data["fichas"]) == 6
        for ficha in data["fichas"]:
            assert pf.verify_ficha(ficha, page_text(ficha["page"], ficha["lang"])) == [], (ficha["page"], ficha["lang"])

    def test_return_fichas_have_no_new_field(self):
        with open(FACTS_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        assert all("same_or_next_day_delivery" not in f for f in data["fichas"] if f["page"] == "policy_return")


# ============================================================================
# 3. El metodo mas rapido y la frase
# ============================================================================

def _ficha_with(methods, field="null"):
    """Ficha minima de prueba. field: 'null' (campo a null), 'absent' (sin campo) o un valor."""
    f = {"methods": [{"name": {"value": n, "evidence": n}, "business_days": {"value": d, "evidence": d}}
                     for n, d in methods]}
    if field == "null":
        f["same_or_next_day_delivery"] = None
    elif field != "absent":
        f["same_or_next_day_delivery"] = field
    return f


class TestUrgencyNote:
    @pytest.mark.parametrize("lang", LANGS)
    def test_real_ficha_gives_the_approved_sentence(self, lang):
        assert pf.build_urgency_note(pf.TEXTS[lang], shipping_ficha(lang)) == EXPECTED_NOTE[lang]

    @pytest.mark.parametrize("lang,name", [("es", "prioritario"), ("en", "priority"), ("fr", "prioritaire")])
    def test_fastest_is_priority(self, lang, name):
        assert pf.fastest_method(shipping_ficha(lang)) == (name, "1-2")

    def test_order_does_not_matter(self):
        assert pf.fastest_method(_ficha_with([("b", "1-2"), ("a", "5-7"), ("c", "2-3")])) == ("b", "1-2")

    def test_tie_gives_nothing(self):
        assert pf.fastest_method(_ficha_with([("a", "1-2"), ("b", "1-2")])) is None
        assert pf.build_urgency_note(pf.TEXTS["es"], _ficha_with([("a", "1-2"), ("b", "1-2")])) is None

    def test_same_low_different_high(self):
        assert pf.fastest_method(_ficha_with([("a", "1-3"), ("b", "1-2")])) == ("b", "1-2")

    @pytest.mark.parametrize("days", ["uno", "1-2 aprox", "2-1", "", "24h"])
    def test_unreadable_days_give_nothing(self, days):
        assert pf.build_urgency_note(pf.TEXTS["es"], _ficha_with([("a", "5-7"), ("b", days)])) is None

    @pytest.mark.parametrize("days", ["0-1", "1", "0"])
    def test_page_promising_next_day_gives_nothing(self, days):
        assert pf.build_urgency_note(pf.TEXTS["es"], _ficha_with([("a", days), ("b", "5-7")])) is None

    def test_absent_field_gives_nothing(self):
        assert pf.build_urgency_note(pf.TEXTS["es"], _ficha_with([("a", "1-2")], field="absent")) is None

    def test_field_with_a_value_gives_nothing(self):
        value = {"value": "entrega en 24 horas", "evidence": "entrega en 24 horas"}
        assert pf.build_urgency_note(pf.TEXTS["es"], _ficha_with([("a", "1-2")], field=value)) is None

    def test_no_methods_or_no_template(self):
        assert pf.build_urgency_note(pf.TEXTS["es"], _ficha_with([])) is None
        assert pf.build_urgency_note(None, shipping_ficha("es")) is None
        assert pf.build_urgency_note({"no_dates": "x"}, shipping_ficha("es")) is None

    def test_other_dash_and_spaces(self):
        assert pf.fastest_method(_ficha_with([("a", "1 – 2"), ("b", "5-7")])) == ("a", "1 – 2")


# ============================================================================
# 4. Parrafo R-41 (ruta de productos)
# ============================================================================

class TestParagraph:
    @pytest.mark.parametrize("lang,query", [
        ("es", "vestido negro, ¿me llega en 24h a Madrid?"),
        ("fr", "robe rouge, livraison en 24h possible ?"),
        ("en", "black ankle boots, can I get them by tomorrow?"),
        ("es", "si pido hoy, ¿me llega mañana?"),
    ])
    def test_urgency_replaces_the_date_sentence(self, lang, query):
        text = paragraph(lang, query)
        assert EXPECTED_NOTE[lang] in text
        assert pf.TEXTS[lang]["no_dates"] not in text          # [Y 13/12] solo la nueva
        assert text.count(EXPECTED_NOTE[lang]) == 1

    def test_exact_paragraph_es(self):
        assert paragraph("es", "vestido negro, ¿me llega en 24h a Madrid?") == (
            "Plazos de entrega: estándar 5-7 días hábiles, express 2-3 días hábiles y prioritario 1-2 días hábiles. "
            + EXPECTED_NOTE["es"] + " Más detalles en la página «¿Cómo funcionan los envíos?» de la tienda.")

    def test_date_without_urgency_is_unchanged(self):
        text = paragraph("es", "tacones negros para el viernes")
        assert "La política no indica fechas de entrega concretas" in text
        assert EXPECTED_NOTE["es"] not in text

    def test_no_date_no_urgency_is_unchanged(self):
        text = paragraph("es", "vestido que llegue rápido")
        assert EXPECTED_NOTE["es"] not in text and "fechas de entrega concretas" not in text

    def test_urgency_without_delivery_topic_adds_nothing(self):
        # La frase es del tema plazo de entrega: con solo coste de envio no se anade
        text = paragraph("es", "zapatillas con envío gratis para mañana", topics=("shipping_cost",))
        assert EXPECTED_NOTE["es"] not in text

    def test_ficha_without_field_falls_back_to_date_sentence(self):
        ficha = dict(shipping_ficha("es"))
        del ficha["same_or_next_day_delivery"]
        text = paragraph("es", "si pido hoy, ¿me llega mañana?", ficha=ficha)
        assert EXPECTED_NOTE["es"] not in text
        assert "La política no indica fechas de entrega concretas" in text   # como antes de R-60

    def test_changed_page_gives_no_data_and_no_sentence(self):
        text = paragraph("es", "¿me llega en 24h?", page=page_text("policy_shipping", "es") + "\nEntrega en 24 horas")
        assert text == "Más detalles en la página «¿Cómo funcionan los envíos?» de la tienda."

    @pytest.mark.parametrize("lang", LANGS)
    def test_every_number_is_in_the_page(self, lang):
        text = paragraph(lang, "¿me llega mañana?" if lang == "es" else "tomorrow?" if lang == "en" else "demain ?")
        page = page_text("policy_shipping", lang)
        # "24" es la cifra de la PREGUNTA que la frase dice que la pagina no indica; el resto, de la pagina
        for number in re.findall(r"\d+(?:[.,]\d+)?", text):
            assert number == "24" or number in page, number


# ============================================================================
# 5. Flujo R-41 completo (clasificador falso, base de conocimiento falsa con la pagina real)
# ============================================================================

class FakeKBPages:
    async def get_answer(self, sub_intent, language="es", category=None):
        page = sub_intent.value if hasattr(sub_intent, "value") else str(sub_intent)
        return SimpleNamespace(answer=page_text(page, language))


def _task(topics):
    async def done():
        return cpa.PolicyClassification(tuple(topics), cpa.ORIGIN_LLM, 5.0)
    return asyncio.ensure_future(done())


class TestFinishPolicyAnswer:
    def test_metadata_with_urgency(self):
        async def go():
            return await cpa.finish_policy_answer(_task(["delivery_time"]), "¿me llega en 24h?", "es", FakeKBPages())
        answer = asyncio.run(go())
        assert EXPECTED_NOTE["es"] in answer.paragraph
        assert answer.metadata["urgency"] is True and answer.metadata["urgency_note"] is True

    def test_metadata_without_urgency(self):
        async def go():
            return await cpa.finish_policy_answer(_task(["delivery_time"]), "tacones para el viernes", "es",
                                                  FakeKBPages())
        answer = asyncio.run(go())
        assert answer.metadata["urgency"] is False and answer.metadata["urgency_note"] is False
        assert "fechas de entrega concretas" in answer.paragraph


# ============================================================================
# 6. Ruta de ayuda: la frase para poner delante de la pagina
# ============================================================================

class TestKbPageNote:
    @pytest.mark.parametrize("lang,query", [
        ("es", "si pido hoy, ¿me llega mañana?"),
        ("fr", "si je commande aujourd'hui, je suis livrée demain ?"),
        ("en", "can it arrive tomorrow?"),
    ])
    def test_urgent_question_gets_the_sentence(self, lang, query):
        assert cpa.kb_page_urgency_note(query, lang, "policy_shipping", page_text("policy_shipping", lang)) \
            == EXPECTED_NOTE[lang]

    def test_not_urgent_gets_nothing(self):
        assert cpa.kb_page_urgency_note("¿cuánto tarda el envío?", "es", "policy_shipping",
                                        page_text("policy_shipping", "es")) == ""

    def test_only_the_shipping_page(self):
        assert cpa.kb_page_urgency_note("¿me llega mañana?", "es", "policy_return", page_text("policy_return", "es")) == ""
        assert cpa.kb_page_urgency_note("¿me llega mañana?", "es", "policy_payment", "texto") == ""
        assert cpa.kb_page_urgency_note("¿me llega mañana?", "es", None, "texto") == ""

    def test_changed_page_gets_nothing(self):
        assert cpa.kb_page_urgency_note("¿me llega mañana?", "es", "policy_shipping",
                                        page_text("policy_shipping", "es") + "\nNuevo") == ""

    def test_spanish_page_for_a_french_question_gets_nothing(self):
        # La KB cae al espanol si falta el idioma: el hash no es el de la ficha francesa
        assert cpa.kb_page_urgency_note("livrée demain ?", "fr", "policy_shipping",
                                        page_text("policy_shipping", "es")) == ""

    @pytest.mark.parametrize("lang", ["de", "it", "", None])
    def test_other_languages_get_nothing(self, lang):
        assert cpa.kb_page_urgency_note("morgen?", lang, "policy_shipping", page_text("policy_shipping", "es")) == ""

    def test_empty_page_gets_nothing(self):
        assert cpa.kb_page_urgency_note("¿me llega mañana?", "es", "policy_shipping", "") == ""
        assert cpa.kb_page_urgency_note("¿me llega mañana?", "es", "policy_shipping", None) == ""

    def test_missing_facts_file_gets_nothing(self, monkeypatch):
        monkeypatch.setenv("POLICY_FACTS_FILE", "/no/existe.json")
        assert cpa.kb_page_urgency_note("¿me llega mañana?", "es", "policy_shipping",
                                        page_text("policy_shipping", "es")) == ""

    def test_never_raises(self, monkeypatch):
        def boom():
            raise RuntimeError("x")
        monkeypatch.setattr(cpa, "load_policy_facts", boom)
        assert cpa.kb_page_urgency_note("¿me llega mañana?", "es", "policy_shipping",
                                        page_text("policy_shipping", "es")) == ""

    def test_log_has_no_customer_text(self, caplog):
        import logging
        with caplog.at_level(logging.INFO, logger=cpa.logger.name):
            cpa.kb_page_urgency_note("si pido hoy, ¿me llega mañana?", "es", "policy_shipping",
                                     page_text("policy_shipping", "es"))
        joined = " ".join(r.getMessage() for r in caplog.records)
        assert "kb_urgency_note applied=1" in joined and "mañana" not in joined


# ============================================================================
# 7. Handler REAL de extremo a extremo (base de conocimiento falsa con el texto REAL de la pagina)
# ============================================================================

class FakeKBRealPages:
    """Devuelve el texto real de la pagina pedida (o el indicado en overrides) y apunta las llamadas."""

    def __init__(self, overrides=None):
        self.overrides = overrides or {}
        self.calls = []

    async def get_answer(self, sub_intent, language="es", category=None):
        self.calls.append((sub_intent, language))
        text = self.overrides.get((sub_intent.value, language), page_text(sub_intent.value, language))
        return KnowledgeBaseAnswer(answer=text, sub_intent=sub_intent)


def _intent(sub):
    return IntentDetectionResult(primary_intent=IntentType.INFORMATIONAL, sub_intent=sub, confidence=0.95,
                                 reasoning="test", matched_patterns=[])


@pytest.fixture
def handler_env(monkeypatch):
    """Handler real con intencion fija (pagina de envios, 0,95), enrutador apagado y la KB falsa de arriba."""
    monkeypatch.setenv("ENABLE_INTENT_DETECTION", "true")
    monkeypatch.setenv("ML_INTENT_ENABLED", "false")
    monkeypatch.setenv("INTENT_ROUTER_ENABLED", "false")
    monkeypatch.delenv("POLICY_FACTS_FILE", raising=False)
    import src.api.core.intent_detection as intent_detection
    env = SimpleNamespace(sub="policy_shipping", specific=False, kb=FakeKBRealPages(), contextual_calls=[])
    monkeypatch.setattr(intent_detection, "detect_intent", lambda query: _intent(env.sub))

    import src.api.mcp.conversation_state_manager as csm

    async def _no_state_manager():
        raise RuntimeError("test: sin gestor de estado")
    monkeypatch.setattr(csm, "get_conversation_state_manager", _no_state_manager)

    import src.api.core.kb_contextualizer as kbc
    monkeypatch.setattr(kbc, "has_specific_entities", lambda **kwargs: env.specific)

    async def fake_contextual(**kwargs):
        env.contextual_calls.append(kwargs["query"])
        return "RESPUESTA DEL MODELO"
    monkeypatch.setattr(kbc, "generate_contextual_answer", fake_contextual)

    import src.api as api_package

    def install(kb):
        state = types.SimpleNamespace(knowledge_base_v2=kb, knowledge_base=kb)
        fake_main = types.SimpleNamespace(app=types.SimpleNamespace(state=state), knowledge_base_v2=kb,
                                          knowledge_base=kb)
        monkeypatch.setitem(sys.modules, "src.api.main_unified_redis", fake_main)
        monkeypatch.setattr(api_package, "main_unified_redis", fake_main, raising=False)
        env.kb = kb
    env.install = install
    install(env.kb)
    return env


async def _ask(query, language="es"):
    from src.api.core.mcp_conversation_handler import get_mcp_conversation_recommendations
    return await get_mcp_conversation_recommendations(
        validated_user_id="test_user", validated_product_id=None, conversation_query=query,
        market_id="US", session_id="test_session_r60", language=language,
    )


@pytest.mark.parametrize("lang,query", [
    ("es", "si pido hoy, ¿me llega mañana?"),                         # H3
    ("fr", "si je commande aujourd'hui, je suis livrée demain ?"),    # H4
])
async def test_handler_page_as_is_gets_the_sentence_first(handler_env, lang, query):
    response = await _ask(query, lang)
    page = page_text("policy_shipping", lang)
    assert response["answer"] == f"{EXPECTED_NOTE[lang]}\n\n{page}"     # frase + linea en blanco + pagina entera
    assert response["ai_response"] == response["answer"]
    assert response["metadata"]["kb_urgency_note"] is True
    assert response["metadata"]["kb_contextualised"] is False
    assert "kb_document" not in response                                   # como antes en la rama "tal cual"


async def test_handler_not_urgent_is_exactly_the_page(handler_env):
    response = await _ask("¿cuánto tarda el envío?")
    assert response["answer"] == page_text("policy_shipping", "es")
    assert response["metadata"]["kb_urgency_note"] is False


async def test_handler_changed_page_is_exactly_the_page(handler_env):
    changed = page_text("policy_shipping", "es") + "\nEntrega en 24 horas en Madrid"
    handler_env.install(FakeKBRealPages({("policy_shipping", "es"): changed}))
    response = await _ask("si pido hoy, ¿me llega mañana?")
    assert response["answer"] == changed
    assert response["metadata"]["kb_urgency_note"] is False


async def test_handler_other_page_is_untouched(handler_env):
    handler_env.sub = "policy_return"
    response = await _ask("¿puedo devolverlo mañana?")
    assert response["answer"] == page_text("policy_return", "es")
    assert response["metadata"]["kb_urgency_note"] is False


async def test_handler_contextualised_path_is_untouched(handler_env):
    # El camino del modelo (R-61) no cambia: la respuesta es la del modelo, sin frase
    handler_env.specific = True
    response = await _ask("¿hacéis entregas el mismo día?")
    assert response["answer"] == "RESPUESTA DEL MODELO"
    assert response["metadata"]["kb_contextualised"] is True
    assert response["metadata"]["kb_urgency_note"] is False
    assert handler_env.contextual_calls == ["¿hacéis entregas el mismo día?"]
