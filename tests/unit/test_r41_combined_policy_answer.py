"""
R-41 (respuestas combinadas: productos + un parrafo de la politica de la tienda) -- pruebas unitarias.

Cubren las cuatro piezas, sin red:
  1. policy_classifier_prompt: el prompt v3 congelado (hash) y su analizador.
  2. policy_condition: frases de reserva y reglas de fecha.
  3. policy_facts + ficha de la tienda demo: la ficha verifica contra el texto REAL de las 6 paginas (fixture
     tests/fixtures/r41_policy_pages, copiado de produccion el 05/12) y el parrafo nunca dice nada que no este en
     la pagina.
  4. combined_policy_answer: clasificador con un cliente LLM falso (temas, JSON no valido, tiempo agotado, corte
     automatico), interruptor, idioma, guardia por hash con una base de conocimiento falsa.
Diseno y mediciones: DCT_Fidelidad_Reformulacion_KB_23112026.md, 7.70-7.84.
"""
import asyncio
import json
import os
import re
from types import SimpleNamespace

import pytest

from src.api.core import combined_policy_answer as cpa
from src.api.core import policy_classifier_prompt as prompt_v3
from src.api.core import policy_facts as pf
from src.api.core.policy_condition import detect_policy_conditions, has_date_reference

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures", "r41_policy_pages")
FACTS_FILE = os.path.join(os.path.dirname(cpa.__file__), "policy_facts_data", "ai-shoppings.json")


def page_text(page, lang):
    """Texto de la pagina tal como lo sirve la base de conocimiento (LF: git puede convertir a CRLF en Windows)."""
    with open(os.path.join(FIXTURES, f"{page}_{lang}.md"), encoding="utf-8", newline="") as handle:
        return handle.read().replace("\r\n", "\n")


def run(coro):
    """Ejecuta una corrutina en un bucle nuevo (cada prueba es independiente)."""
    return asyncio.run(coro)


class FakeKB:
    """Base de conocimiento falsa: get_answer async que devuelve el texto de la pagina (o el que se le indique)."""

    def __init__(self, overrides=None):
        self.overrides = overrides or {}
        self.calls = []

    async def get_answer(self, sub_intent, language="es", category=None):
        page = sub_intent.value if hasattr(sub_intent, "value") else str(sub_intent)
        self.calls.append((page, language))
        text = self.overrides.get((page, language), page_text(page, language))
        return SimpleNamespace(answer=text) if text is not None else None


class FakeClient:
    """Cliente LLM falso: devuelve `content`, o lanza `error`, o tarda `delay` segundos."""

    def __init__(self, content='{"topics": []}', error=None, delay=0.0):
        self.content, self.error, self.delay = content, error, delay
        self.calls = []

    async def complete(self, system, user):
        self.calls.append((system, user))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return SimpleNamespace(content=self.content, model="openai/gpt-4.1-mini")


@pytest.fixture(autouse=True)
def clean_state(monkeypatch):
    """Estado limpio en cada prueba: corte cerrado, interruptor encendido, sin variables de ajuste."""
    cpa.reset_breaker()
    cpa._load_facts.cache_clear()
    monkeypatch.setenv("COMBINED_POLICY_ANSWERS_ENABLED", "true")
    for name in ("POLICY_CLASSIFIER_TIMEOUT_S", "POLICY_CLASSIFIER_BREAKER_FAILURES",
                 "POLICY_CLASSIFIER_BREAKER_COOLDOWN_S", "POLICY_FACTS_FILE"):
        monkeypatch.delenv(name, raising=False)
    routes = []
    monkeypatch.setattr(cpa, "record_llm_route", lambda use, route: routes.append((use, route)))
    yield routes
    cpa.reset_breaker()


def use_client(monkeypatch, client):
    monkeypatch.setattr(cpa, "_get_classifier_client", lambda: client)
    return client


# ── 1. Prompt congelado ────────────────────────────────────────────────────────────────────────────────────────────

class TestPromptV3:
    def test_prompt_is_the_frozen_one(self):
        # Congelado el 05/12 antes de la ronda 3 (DCT 7.80). Cambiarlo invalida la medicion (98,4 %, 0/60).
        assert prompt_v3.PROMPT_SHA256 == "5d93951e1788e6331eac3a939af1ebec3eaad12661fa9049f8bcc0ea58b0900e"
        assert prompt_v3.MODEL == "openai/gpt-4.1-mini" and prompt_v3.TEMPERATURE == 0 and prompt_v3.MAX_TOKENS == 40

    def test_user_message_wraps_the_query(self):
        assert prompt_v3.user_message("botas") == 'Customer message:\n"""\nbotas\n"""'

    def test_parse_topics(self):
        assert prompt_v3.parse_topics('{"topics": ["returns", "shipping_cost"]}') == ("shipping_cost", "returns")
        assert prompt_v3.parse_topics('```json\n{"topics": []}\n```') == ()
        assert prompt_v3.parse_topics("no") is None


# ── 2. Frases de reserva y fechas ─────────────────────────────────────────────────────────────────────────────────

class TestPolicyCondition:
    def test_phrases_detect_and_ignore_traps(self):
        assert detect_policy_conditions("zapatillas con envío gratis").topics == ("shipping_cost",)
        assert detect_policy_conditions("un bolso para devolver el favor").topics == ()

    @pytest.mark.parametrize("query,expected", [
        ("tacones negros para el viernes", True),
        ("bikini para mi viaje del 20 de diciembre", True),
        ("un bolso para regalar en Navidad", True),
        ("un vestido para una boda", False),
        ("ropa para el verano", False),
    ])
    def test_has_date_reference(self, query, expected):
        assert has_date_reference(query) is expected


# ── 3. Ficha + plantillas ─────────────────────────────────────────────────────────────────────────────────────────

def facts_by_lang(lang):
    data = json.load(open(FACTS_FILE, encoding="utf-8"))
    fichas = {f["page"]: f for f in data["fichas"] if f["lang"] == lang}
    hashes = {page: pf.content_sha256(page_text(page, lang)) for page in fichas}
    titles = {page: f["page_title"] for page, f in fichas.items()}
    return fichas, hashes, titles


class TestPolicyFacts:
    def test_the_six_fichas_verify_against_the_real_pages(self):
        data = json.load(open(FACTS_FILE, encoding="utf-8"))
        assert len(data["fichas"]) == 6
        for ficha in data["fichas"]:
            assert pf.verify_ficha(ficha, page_text(ficha["page"], ficha["lang"])) == [], (ficha["page"], ficha["lang"])

    def test_a_changed_page_does_not_verify(self):
        data = json.load(open(FACTS_FILE, encoding="utf-8"))
        ficha = data["fichas"][0]
        assert pf.verify_ficha(ficha, page_text(ficha["page"], ficha["lang"]) + "\nEnvío gratis desde $40 USD")

    def test_every_number_in_the_paragraph_is_in_the_pages(self):
        for lang in ("es", "en", "fr"):
            fichas, hashes, titles = facts_by_lang(lang)
            p = pf.build_policy_paragraph(list(pf.TOPIC_PAGE), lang, "gratis cambio tienda", fichas, hashes, titles,
                                          has_date=True)
            pages = page_text("policy_shipping", lang) + page_text("policy_return", lang)
            for number in re.findall(r"\d+(?:[.,]\d+)?", p.text):
                assert number in pages, (lang, number)

    def test_free_returns_question_never_says_free(self):
        for lang, query in (("es", "tacones con devolución gratis"), ("en", "heels with free returns"),
                            ("fr", "escarpins avec retour gratuit")):
            fichas, hashes, titles = facts_by_lang(lang)
            p = pf.build_policy_paragraph(["returns"], lang, query, fichas, hashes, titles)
            assert pf.TEXTS[lang]["no_return_cost"] in p.text
            assert not any(w in p.text.lower() for w in ("gratis", " free", "gratuit"))

    def test_shop_titles_in_the_closing(self):
        fichas, hashes, titles = facts_by_lang("fr")
        p = pf.build_policy_paragraph(["returns"], "fr", "retour", fichas, hashes, titles)
        assert p.text.endswith("Plus de détails sur la page « Comment retourner un produit ? » de la boutique.")


# ── 4. Clasificador y parrafo ─────────────────────────────────────────────────────────────────────────────────────

class TestClassifier:
    def test_llm_topics(self, monkeypatch, clean_state):
        client = use_client(monkeypatch, FakeClient('{"topics": ["delivery_time"]}'))
        result = run(cpa.classify_policy_topics("tacones para el viernes"))
        assert result.topics == ("delivery_time",) and result.origin == cpa.ORIGIN_LLM
        # Mismo prompt y mismo mensaje que en la medicion
        assert client.calls == [(prompt_v3.SYSTEM_PROMPT, prompt_v3.user_message("tacones para el viernes"))]
        assert clean_state == [("policy_classifier", "topics")]

    def test_no_topic(self, monkeypatch, clean_state):
        use_client(monkeypatch, FakeClient('{"topics": []}'))
        assert run(cpa.classify_policy_topics("vestido rojo")).topics == ()
        assert clean_state == [("policy_classifier", "no_topic")]

    def test_invalid_json_falls_back_to_phrases(self, monkeypatch, clean_state):
        use_client(monkeypatch, FakeClient("sure!"))
        result = run(cpa.classify_policy_topics("zapatillas con envío gratis"))
        assert result.origin == cpa.ORIGIN_PHRASES_FAILED and result.error == "invalid_json"
        assert result.topics == ("shipping_cost",)
        assert clean_state == [("policy_classifier", "failed")]

    def test_timeout_falls_back_to_phrases(self, monkeypatch):
        monkeypatch.setenv("POLICY_CLASSIFIER_TIMEOUT_S", "0.5")
        use_client(monkeypatch, FakeClient('{"topics": []}', delay=1.0))
        result = run(cpa.classify_policy_topics("falda con devolución gratis"))
        assert result.origin == cpa.ORIGIN_PHRASES_FAILED and result.error == "TimeoutError"
        assert result.topics == ("returns",)

    def test_breaker_opens_after_three_failures_and_recovers(self, monkeypatch, clean_state):
        client = use_client(monkeypatch, FakeClient(error=RuntimeError("down")))
        for _ in range(3):
            run(cpa.classify_policy_topics("botas"))
        assert len(client.calls) == 3
        result = run(cpa.classify_policy_topics("botas con envío gratis"))
        assert result.origin == cpa.ORIGIN_PHRASES_BREAKER and result.topics == ("shipping_cost",)
        assert len(client.calls) == 3                          # corte abierto: sin llamada
        assert clean_state[-1] == ("policy_classifier", "breaker_open")
        # Pasado el enfriamiento, una llamada de prueba que responde cierra el corte
        monkeypatch.setattr(cpa, "_breaker_open_until", 1.0)   # ya en el pasado (reloj monotono)
        client.error, client.content = None, '{"topics": []}'
        assert run(cpa.classify_policy_topics("botas")).origin == cpa.ORIGIN_LLM
        assert cpa._breaker_open_until == 0.0


class TestStartAndFinish:
    def test_switch_off_or_unsupported_language_starts_nothing(self, monkeypatch):
        async def scenario():
            monkeypatch.setenv("COMBINED_POLICY_ANSWERS_ENABLED", "false")
            assert cpa.start_policy_classification("botas con envío gratis", "es") is None
            monkeypatch.setenv("COMBINED_POLICY_ANSWERS_ENABLED", "true")
            assert cpa.start_policy_classification("Stiefel kostenloser Versand", "de") is None
            assert cpa.start_policy_classification("   ", "es") is None
            assert await cpa.finish_policy_answer(None, "x", "es") is None
        run(scenario())

    def test_full_flow_with_data(self, monkeypatch):
        use_client(monkeypatch, FakeClient('{"topics": ["delivery_time", "returns"]}'))
        kb = FakeKB()

        async def scenario():
            task = cpa.start_policy_classification("tacones para el viernes que pueda devolver", "es")
            return await cpa.finish_policy_answer(task, "tacones para el viernes que pueda devolver", "es", kb_obj=kb)
        answer = run(scenario())
        assert answer.paragraph.startswith("Plazos de entrega: estándar 5-7 días hábiles")
        assert "La política no indica fechas de entrega concretas" in answer.paragraph   # hay una fecha
        assert "Devoluciones: dentro de 30 días" in answer.paragraph
        assert "viernes" not in answer.paragraph                                          # nunca promete la fecha
        assert answer.paragraph.endswith("«¿Cómo funcionan los envíos?» y «¿Cómo devolver un producto?» de la tienda.")
        assert answer.metadata["applied"] and answer.metadata["data_written"] == {"policy_shipping": True, "policy_return": True}
        assert sorted(kb.calls) == [("policy_return", "es"), ("policy_shipping", "es")]

    def test_changed_page_only_closing(self, monkeypatch):
        use_client(monkeypatch, FakeClient('{"topics": ["shipping_cost"]}'))
        kb = FakeKB({("policy_shipping", "en"): page_text("policy_shipping", "en") + "\nFree shipping over $40 USD"})

        async def scenario():
            task = cpa.start_policy_classification("sneakers with free shipping", "en")
            return await cpa.finish_policy_answer(task, "sneakers with free shipping", "en", kb_obj=kb)
        answer = run(scenario())
        assert answer.paragraph == "More details on the store's \"How do shipments work?\" page."
        assert answer.metadata["reasons"] == {"policy_shipping": "pagina_cambiada"}

    def test_kb_fell_back_to_spanish_only_closing(self, monkeypatch):
        # Si la KB no tiene la pagina en frances y sirve la espanola, el hash no es el de la ficha francesa
        use_client(monkeypatch, FakeClient('{"topics": ["returns"]}'))
        kb = FakeKB({("policy_return", "fr"): page_text("policy_return", "es")})

        async def scenario():
            task = cpa.start_policy_classification("robe remboursable", "fr")
            return await cpa.finish_policy_answer(task, "robe remboursable", "fr", kb_obj=kb)
        answer = run(scenario())
        assert answer.paragraph == "Plus de détails sur la page « Comment retourner un produit ? » de la boutique."

    def test_no_topic_no_paragraph(self, monkeypatch):
        use_client(monkeypatch, FakeClient('{"topics": []}'))

        async def scenario():
            task = cpa.start_policy_classification("un vestido para una boda", "es")
            return await cpa.finish_policy_answer(task, "un vestido para una boda", "es", kb_obj=FakeKB())
        answer = run(scenario())
        assert answer.paragraph == ""
        assert answer.metadata["topics"] == [] and answer.metadata["origin"] == "llm"
        assert answer.metadata["applied"] is False

    def test_missing_facts_file_means_nothing(self, monkeypatch):
        monkeypatch.setenv("POLICY_FACTS_FILE", "/no/existe.json")
        use_client(monkeypatch, FakeClient('{"topics": ["returns"]}'))

        async def scenario():
            task = cpa.start_policy_classification("falda que pueda devolver", "es")
            return await cpa.finish_policy_answer(task, "falda que pueda devolver", "es", kb_obj=FakeKB())
        answer = run(scenario())
        assert answer.paragraph == "" and answer.metadata["reasons"] == {"policy_return": "sin_ficha"}

    def test_append(self):
        assert cpa.append_policy_paragraph("Te muestro estas botas.", "Envío gratis...") == "Te muestro estas botas.\n\nEnvío gratis..."
        assert cpa.append_policy_paragraph("Texto", "") == "Texto"
        assert cpa.append_policy_paragraph(None, "P") == "P"


# ── 5. R-62: el envio gratis nombra la modalidad (DCT "Lo que la politica no dice", secciones 18-19) ─────────────────
# Decision [Y 12/12/2026]: el envio gratis aplica solo al envio estandar. Las paginas de Shopify dicen ahora
# "Envio estandar GRATIS en compras mayores a $50 USD (los envios express y prioritario mantienen su precio)" y la ficha
# guarda la modalidad en "free_shipping_method" con esa cita.
FREE_SENTENCE = {
    "es": "Envío estándar gratis en compras mayores a $50 USD.",
    "en": "Free standard shipping on orders over $50 USD.",
    "fr": "Livraison standard gratuite pour les achats supérieurs à 50 USD.",
}
OLD_FREE_SENTENCE = {   # la frase de antes, que no nombraba ninguna modalidad
    "es": "Envío gratis en compras mayores a $50 USD.",
    "en": "Free shipping on orders over $50 USD.",
    "fr": "Livraison gratuite pour les achats supérieurs à 50 USD.",
}


# Linea del envio gratis en el markdown de la pagina de envios (texto que sirve la base de conocimiento), antes y despues
OLD_PAGE_LINE = {
    "es": "- **Envío GRATIS** en compras mayores a $50 USD",
    "en": "- **FREE shipping** on orders over $50 USD",
    "fr": "- **Livraison GRATUITE** pour les achats supérieurs à 50 USD",
}
NEW_PAGE_LINE = {
    "es": "- **Envío estándar GRATIS** en compras mayores a $50 USD (los envíos express y prioritario mantienen su precio)",
    "en": "- **FREE standard shipping** on orders over $50 USD (express and priority shipping keep their price)",
    "fr": "- **Livraison standard GRATUITE** pour les achats supérieurs à 50 USD (les livraisons express et prioritaire gardent leur prix)",
}


class TestR62FreeShippingMethod:
    @pytest.mark.parametrize("lang", ["es", "en", "fr"])
    def test_cost_paragraph_names_standard(self, lang):
        """Con la pagina y la ficha nuevas, la frase dice 'estandar' y nunca la frase ambigua de antes."""
        fichas, hashes, titles = facts_by_lang(lang)
        p = pf.build_policy_paragraph(["shipping_cost"], lang, "envio", fichas, hashes, titles)
        assert p.data_written["policy_shipping"] is True
        assert p.text.startswith(FREE_SENTENCE[lang]), p.text
        assert OLD_FREE_SENTENCE[lang] not in p.text

    @pytest.mark.parametrize("lang", ["es", "en", "fr"])
    def test_method_is_quoted_from_the_page(self, lang):
        """La modalidad sale de una cita literal de la pagina (verify_ficha ya lo exige; aqui se comprueba el campo)."""
        fichas, _, _ = facts_by_lang(lang)
        method = fichas["policy_shipping"]["free_shipping_method"]
        assert method["value"].casefold() in method["evidence"].casefold()
        assert pf._plain(method["evidence"]) in pf._plain(page_text("policy_shipping", lang))

    @pytest.mark.parametrize("lang", ["es", "en", "fr"])
    def test_ficha_without_method_keeps_the_old_sentence(self, lang):
        """Otra tienda (o una pagina que no lo dice): sin el campo, la frase de siempre; nada se deduce."""
        fichas, hashes, titles = facts_by_lang(lang)
        ficha = dict(fichas["policy_shipping"])
        del ficha["free_shipping_method"]
        p = pf.build_policy_paragraph(["shipping_cost"], lang, "envio", {**fichas, "policy_shipping": ficha}, hashes, titles)
        assert p.text.startswith(OLD_FREE_SENTENCE[lang]), p.text

    @pytest.mark.parametrize("lang", ["es", "en", "fr"])
    def test_old_page_text_gives_no_data(self, lang):
        """Transicion: si la base de conocimiento aun sirve la pagina de ANTES de R-62, la ficha nueva no escribe datos
        (guardia por hash) y la respuesta solo nombra la pagina. La pagina de antes se reconstruye con la linea exacta."""
        fichas, _, titles = facts_by_lang(lang)
        old_text = page_text("policy_shipping", lang).replace(NEW_PAGE_LINE[lang], OLD_PAGE_LINE[lang])
        assert old_text.count(OLD_PAGE_LINE[lang]) == 1
        p = pf.build_policy_paragraph(["shipping_cost"], lang, "envio", fichas,
                                      {"policy_shipping": pf.content_sha256(old_text)}, titles)
        assert p.data_written["policy_shipping"] is False
        assert p.reasons["policy_shipping"] == "pagina_cambiada"
        assert "50" not in p.text
