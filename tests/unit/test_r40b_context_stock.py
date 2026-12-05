"""
R-40b (05/12/2026): F-05 (disponibilidad del producto en contexto: pagina o boton "Hablar sobre este producto")
usa la frase de stock escrita por el codigo de R-40.

Que se prueba:
  1. Interruptor CONTEXT_STOCK_SENTENCE_ENABLED apagado: prompt y respuesta EXACTAMENTE como antes.
  2. Encendido, pregunta de disponibilidad con stock: la respuesta es SOLO la frase del codigo y no se llama al
     LLM (decision [Y 05/12] tras la Fase B, DCT 7.65: el LLM contradecia la frase).
  3. Decision 1 [Y 05/12]: la talla habitual (F-02) la escribe el codigo.
  4. Decision 2: el bloque de alerta con cifras tampoco entra en otros subtemas (envio, material...).
  5. Decision 3: aleman/italiano como hoy. Decision 4: agotado total = plantilla fija de siempre.
  6. Sin inventario: como hoy. Sin clientes de LLM disponibles: la frase sale igual.

El LLM se sustituye por un cliente que captura el prompt (mismo patron que test_r40_stock_answers.py).
"""
from types import SimpleNamespace

import pytest

from src.api.core import kb_contextualizer as kbc
from src.api.core.stock_sentence import customer_size_note

DOC = "Politica de disponibilidad: el stock de la tienda se actualiza en tiempo real."


class CapturingKBClient:
    """Sustituye al singleton GPT-4o-mini de la KB: guarda los prompts y devuelve un texto fijo."""

    def __init__(self, text="Te cuento que este vestido es ideal para una fiesta.", fail=False):
        self.text, self.fail, self.calls = text, fail, []

    async def complete(self, system_prompt, user_prompt):
        self.calls.append((system_prompt, user_prompt))
        if self.fail:
            raise RuntimeError("LLM caido")
        return SimpleNamespace(content=self.text, model="fake-gpt-4o-mini")


class FakeSizeProfile:
    """F-02: la clienta usa M en vestidos."""

    def __init__(self, size="M"):
        self.size = size

    def best_size_for_category(self, category):
        return self.size if category == "VESTIDOS" else None


def emma(inventory=None, alert="low"):
    """Producto en contexto como lo devuelve get_product_context_by_handle (campos que usa F-05)."""
    return {
        "id": "9978854408501", "handle": "midi-vestido-emma-negro", "title": "MIDI VESTIDO EMMA NEGRO",
        "product_type": "VESTIDOS MIDIS", "tags": [],
        "variant_inventory": dict(inventory if inventory is not None else {"XS": 8, "S": 7, "M": 6, "L": 5}),
        "stock_alert": alert,
    }


@pytest.fixture
def llm(monkeypatch):
    """Solo la ruta GPT-4o-mini activa, con el cliente que captura."""
    client = CapturingKBClient()
    monkeypatch.setenv("GPT4O_MINI_FALLBACK_ENABLED", "true")
    monkeypatch.setenv("LFM_KB_ENABLED", "false")
    monkeypatch.setenv("FORCE_GPT4O_MINI_FALLBACK", "false")
    monkeypatch.setattr(kbc, "_kb_gpt4o_mini_singleton", client)
    return client


async def ask(query, product_context, sub_intent="product_availability", language="es", size_profile=None):
    return await kbc.generate_contextual_answer(
        query=query, kb_document=DOC, sub_intent=sub_intent, language=language,
        anthropic_client=object(),            # no se usa: responde la ruta GPT-4o-mini
        size_profile=size_profile, product_context=product_context,
    )


# ─── 1. Interruptor apagado: como antes ────────────────────────────────────────────
class TestSwitchOff:
    @pytest.mark.asyncio
    async def test_prompt_and_answer_unchanged(self, llm, monkeypatch):
        monkeypatch.setenv("CONTEXT_STOCK_SENTENCE_ENABLED", "false")
        answer = await ask("¿Está disponible en otras tallas?", emma())
        assert answer == llm.text                                    # sin frase delante
        user_prompt = llm.calls[0][1]
        assert "STOCK LIMITADO" in user_prompt and "5 unidades" in user_prompt   # el bloque de F-05 de siempre

    @pytest.mark.asyncio
    async def test_core_with_switch_off_equals_public_entry(self, llm, monkeypatch):
        # El prompt de la entrada publica con el interruptor apagado es byte a byte el del nucleo sin R-40b
        monkeypatch.setenv("CONTEXT_STOCK_SENTENCE_ENABLED", "false")
        await ask("¿Está disponible?", emma(alert=None), size_profile=FakeSizeProfile())
        await kbc._generate_contextual_answer_core(
            query="¿Está disponible?", kb_document=DOC, sub_intent="product_availability", language="es",
            anthropic_client=object(), size_profile=FakeSizeProfile(), product_context=emma(alert=None),
        )
        assert llm.calls[0] == llm.calls[1]


# ─── 2-3. Encendido: frase del codigo, prompt sin cifras, talla habitual ───────────
class TestSwitchOn:
    @pytest.fixture(autouse=True)
    def on(self, monkeypatch):
        monkeypatch.setenv("CONTEXT_STOCK_SENTENCE_ENABLED", "true")

    @pytest.mark.asyncio
    async def test_only_the_sentence_and_no_llm_call(self, llm):
        answer = await ask("¿Está disponible en otras tallas?", emma())
        assert answer == "Midi Vestido Emma Negro: tallas disponibles: XS, S, M y L."
        assert llm.calls == []                                       # sin LLM: no puede contradecir la frase

    @pytest.mark.asyncio
    @pytest.mark.parametrize("query, lang, expected", [
        ("¿lo tienen en S?", "es", "Midi Vestido Emma Negro: la talla S está disponible."),
        ("do you have it in size L?", "en", "Midi Vestido Emma Negro: size L is available."),
        ("vous l'avez en XXL ?", "fr", "Midi Vestido Emma Negro: n'existe pas en taille XXL. "
                                       "Tailles disponibles : XS, S, M et L."),
    ])
    async def test_asked_size(self, llm, query, lang, expected):
        answer = await ask(query, emma(), language=lang)
        assert answer == expected

    @pytest.mark.asyncio
    async def test_customer_usual_size_written_by_code(self, llm):
        answer = await ask("¿Está disponible?", emma({"S": 0, "M": 2, "L": 6}, alert="critical"),
                           size_profile=FakeSizeProfile("M"))
        assert answer == ("Midi Vestido Emma Negro: tallas disponibles: M y L (quedan pocas en M); "
                          "agotadas: S. Tu talla habitual, M, está disponible (quedan pocas).")
        assert llm.calls == []                                       # ya no se le pide al LLM

    @pytest.mark.asyncio
    async def test_usual_size_not_added_when_the_customer_asks_a_size(self, llm):
        answer = await ask("¿lo tienen en L?", emma(), size_profile=FakeSizeProfile("M"))
        assert "habitual" not in answer

    @pytest.mark.asyncio
    async def test_sentence_even_without_llm_clients(self, monkeypatch):
        # Antes, sin cliente Anthropic se devolvia None (el documento generico). La frase no depende de ningun LLM.
        monkeypatch.setenv("GPT4O_MINI_FALLBACK_ENABLED", "false")
        answer = await kbc.generate_contextual_answer(
            query="¿lo tienen en M?", kb_document=DOC, sub_intent="product_availability", language="es",
            anthropic_client=None, product_context=emma())
        assert answer == "Midi Vestido Emma Negro: la talla M está disponible."

    @pytest.mark.asyncio
    async def test_route_metric_is_template(self, llm, monkeypatch):
        seen = []
        monkeypatch.setattr(kbc, "record_llm_route", lambda use, route: seen.append((use, route)))
        await ask("¿quedan?", emma())
        assert seen == [(kbc.USE_KB_REFORMULATION, kbc.ROUTE_TEMPLATE)]


# ─── 4-6. Lo que no cambia o se quita ──────────────────────────────────────────────
class TestScope:
    @pytest.fixture(autouse=True)
    def on(self, monkeypatch):
        monkeypatch.setenv("CONTEXT_STOCK_SENTENCE_ENABLED", "true")

    @pytest.mark.asyncio
    async def test_all_sold_out_keeps_the_fixed_template(self, llm):
        answer = await ask("¿Está disponible?", emma({"S": 0, "M": 0}, alert=None))
        assert answer.startswith("El MIDI VESTIDO EMMA NEGRO se encuentra agotado actualmente en todas las tallas")
        assert llm.calls == []                                       # sin LLM, como hoy

    @pytest.mark.asyncio
    async def test_no_inventory_keeps_todays_block(self, llm):
        answer = await ask("¿Está disponible?", emma({}, alert=None))
        assert answer == llm.text
        assert "No se pudo obtener el inventario en tiempo real" in llm.calls[0][1]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("lang", ["de", "it"])
    async def test_german_italian_as_today(self, llm, lang):
        answer = await ask("Ist es verfügbar?", emma(), language=lang)
        assert answer == llm.text
        assert "LOW STOCK" in llm.calls[0][1]                       # el bloque de hoy (en ingles para de/it)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("sub_intent", ["product_material", "product_sizing", "shipping_info"])
    async def test_alert_block_removed_from_other_sub_intents(self, llm, sub_intent):
        answer = await ask("¿cuánto tarda en llegar?", emma(), sub_intent=sub_intent)
        assert answer == llm.text                                    # sin frase de stock: no se pregunto
        assert "STOCK LIMITADO" not in llm.calls[0][1] and "unidades" not in llm.calls[0][1]

    @pytest.mark.asyncio
    async def test_alert_block_in_other_sub_intents_when_switch_off(self, llm, monkeypatch):
        monkeypatch.setenv("CONTEXT_STOCK_SENTENCE_ENABLED", "false")
        await ask("¿de qué material es?", emma(), sub_intent="product_material")
        assert "STOCK LIMITADO" in llm.calls[0][1]

    def test_sizing_question_is_not_answered_with_stock(self):
        # El detector de R-40 se activa con "¿que talla me recomiendas?"; en F-05 decide el subtema
        assert kbc._plan_context_stock_sentence("¿qué talla me recomiendas?", "product_sizing", "es", emma()) == ""


class TestCustomerSizeNote:
    @pytest.mark.parametrize("inv, size, lang, expected", [
        ({"S": 5, "M": 4}, "M", "es", "Tu talla habitual, M, está disponible."),
        ({"S": 5, "M": 1}, "M", "en", "Your usual size, M, is available (only a few left)."),
        ({"S": 5, "M": 0}, "M", "fr", "Votre taille habituelle, M, est épuisée."),
        ({"S": 5, "L": 2}, "M", "es", "Este producto no viene en tu talla habitual (M)."),
        ({"S/M": 4, "L/XL": 0}, "S", "es", "Tu talla habitual, S, está disponible."),   # S encaja con S/M
        ({"TALLA ÚNICA": 3}, "M", "es", ""),                                           # talla unica: nada
        ({"S": 5}, None, "es", ""),
        ({"S": 5}, "S", "de", ""),
    ])
    def test_note(self, inv, size, lang, expected):
        assert customer_size_note(inv, size, lang) == expected

    def test_helper_extracted_without_changes(self):
        # Mismo resultado que el calculo que habia dentro de _build_availability_context_block
        assert kbc._customer_size_for_product(FakeSizeProfile("M"), emma()) == "M"
        assert kbc._customer_size_for_product(FakeSizeProfile("M"), dict(emma(), product_type="ZAPATOS")) is None
        assert kbc._customer_size_for_product(None, emma()) is None
