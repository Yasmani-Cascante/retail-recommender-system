# -*- coding: utf-8 -*-
"""
R-61 (12/12/2026): reglas de respuesta para las paginas de politica en kb_contextualizer.

Que se comprueba (DCT "Lo que la politica no dice", secciones 20-25):
  1. El prompt de sistema que llega al modelo es EXACTAMENTE el validado. Se compara la huella
     (sha256, 16 primeros hex) con la que registro el banco de fidelidad en las ejecuciones de
     validacion del 12/12 (val_candidata_v2c, r61v_candidata_v2c, v4_candidata_v2c):
        es 4a1da2077ac901e3 · en 7704d8585b3edbc7 · fr 5e7a76c0c0113729
     Si cambia una sola letra del prompt, esta prueba falla: la validacion ya no aplicaria.
  2. Lo unico que cambia respecto a produccion es el texto anadido al final: quitando las reglas,
     la huella es la de la base de esas mismas ejecuciones
        es 21657f1bf747b3b4 · en 4b6c6866b3bffd3d · fr 40c7728ec828c17e
  3. Tallas (product_sizing) no cambia: misma huella que en las ejecuciones (base y candidata)
        es c4c6923e114d90d0 · en b9895c84658e21f1 · fr c013462f159bb2a1
  4. Con producto en contexto (Solucion B), la instruccion del producto se mantiene y las reglas
     siguen al final.
  5. El camino de Claude (respaldo) recibe el mismo prompt de sistema.

Sin red: UnifiedLLMClient se sustituye por un cliente que guarda los prompts recibidos.
"""
import hashlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

# Huellas registradas por run_kb_fidelity.py (record["system_prompt_sha256"] = sha256(texto)[:16])
VALIDATED_POLICY_FINGERPRINT = {"es": "4a1da2077ac901e3", "en": "7704d8585b3edbc7", "fr": "5e7a76c0c0113729"}
PRODUCTION_POLICY_FINGERPRINT = {"es": "21657f1bf747b3b4", "en": "4b6c6866b3bffd3d", "fr": "40c7728ec828c17e"}
SIZING_FINGERPRINT = {"es": "c4c6923e114d90d0", "en": "b9895c84658e21f1", "fr": "c013462f159bb2a1"}

# Paginas de politica (todo lo que no es tallas) que pasan por la misma rama del prompt
POLICY_SUB_INTENTS = ["policy_shipping", "policy_return", "policy_payment", "policy_warranty",
                      "account_orders", "product_availability", "product_care", "product_material"]


def fingerprint(text):
    """Misma huella que el banco de fidelidad: sha256 del texto en UTF-8, 16 primeros hex."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class PromptRecordingLLMClient:
    """Sustituto de UnifiedLLMClient: guarda el prompt de sistema y el de usuario; no hace red."""
    calls = []

    def __init__(self, provider, model, max_tokens, temperature, **_kwargs):
        self.model = model

    async def complete(self, system, user):
        PromptRecordingLLMClient.calls.append({"system": system, "user": user})
        return SimpleNamespace(content="respuesta del modelo", model=self.model, input_tokens=10, output_tokens=5)


@pytest.fixture
def kb_module(monkeypatch):
    """kb_contextualizer con el camino de produccion de hoy (env-vars.yaml) y sin red."""
    import src.api.core.kb_contextualizer as kbc
    monkeypatch.setenv("LFM_KB_ENABLED", "false")
    monkeypatch.setenv("GPT4O_MINI_FALLBACK_ENABLED", "true")
    monkeypatch.setenv("FORCE_GPT4O_MINI_FALLBACK", "false")
    monkeypatch.setattr(kbc, "_kb_gpt4o_mini_singleton", None)   # singleton nuevo en cada prueba
    monkeypatch.setattr(kbc, "UnifiedLLMClient", PromptRecordingLLMClient)
    PromptRecordingLLMClient.calls = []
    return kbc


def anthropic_stub():
    """Cliente Anthropic falso: sin el, el codigo devuelve el documento tal cual antes de llamar al modelo."""
    client = MagicMock()
    client.messages.create = AsyncMock(return_value=SimpleNamespace(content=[SimpleNamespace(text="claude")]))
    return client


async def system_prompt_for(kbc, sub_intent, language, product_context=None):
    """Llama a la funcion publica como el banco de validacion y devuelve el prompt de sistema enviado."""
    await kbc.generate_contextual_answer(
        query="¿Envían a Tenerife?",
        kb_document="## Envíos\n- España (península y Baleares)",
        sub_intent=sub_intent,
        language=language,
        anthropic_client=anthropic_stub(),
        product_context=product_context,
    )
    assert len(PromptRecordingLLMClient.calls) == 1, "se esperaba exactamente una llamada al modelo"
    return PromptRecordingLLMClient.calls[0]["system"]


class TestR61RulesText:

    def test_rules_are_the_three_validated_parts_in_order(self, kb_module):
        rules = kb_module.R61_POLICY_ANSWER_RULES
        assert rules == kb_module.R61_OPENING_RULE + kb_module.R61_NAMING_RULE + kb_module.R61_SCOPE_RULE
        # Cada parte empieza con un espacio: se pegan tras "...say so clearly and briefly."
        for part in (kb_module.R61_OPENING_RULE, kb_module.R61_NAMING_RULE, kb_module.R61_SCOPE_RULE):
            assert part.startswith(" ") and not part.endswith(" ")

    def test_rules_never_call_the_source_a_document_for_the_customer(self, kb_module):
        # La regla de nombre prohibe "the document"; la de apertura (heredada de v2) lo usa para el modelo.
        assert "never as 'the document' or 'the text'" in kb_module.R61_NAMING_RULE


class TestR61PolicyPromptIsTheValidatedOne:

    @pytest.mark.parametrize("language", ["es", "en", "fr"])
    async def test_fingerprint_equals_validation_runs(self, kb_module, language):
        system = await system_prompt_for(kb_module, "policy_shipping", language)
        assert fingerprint(system) == VALIDATED_POLICY_FINGERPRINT[language]

    @pytest.mark.parametrize("language", ["es", "en", "fr"])
    async def test_only_change_is_the_appended_rules(self, kb_module, language):
        system = await system_prompt_for(kb_module, "policy_shipping", language)
        assert system.endswith(kb_module.R61_POLICY_ANSWER_RULES)
        assert system.count(kb_module.R61_SCOPE_RULE) == 1
        before_rules = system[: -len(kb_module.R61_POLICY_ANSWER_RULES)]
        assert fingerprint(before_rules) == PRODUCTION_POLICY_FINGERPRINT[language]

    @pytest.mark.parametrize("sub_intent", POLICY_SUB_INTENTS)
    async def test_every_policy_page_gets_the_rules(self, kb_module, sub_intent):
        system = await system_prompt_for(kb_module, sub_intent, "es")
        assert fingerprint(system) == VALIDATED_POLICY_FINGERPRINT["es"]


class TestR61SizingUnchanged:

    @pytest.mark.parametrize("language", ["es", "en", "fr"])
    async def test_sizing_prompt_has_no_rules_and_same_fingerprint(self, kb_module, language):
        system = await system_prompt_for(kb_module, "product_sizing", language)
        assert kb_module.R61_SCOPE_RULE not in system
        assert kb_module.R61_OPENING_RULE not in system
        assert fingerprint(system) == SIZING_FINGERPRINT[language]


class TestR61WithProductInContext:

    async def test_product_mention_kept_and_rules_last(self, kb_module):
        system = await system_prompt_for(kb_module, "policy_shipping", "es",
                                         product_context={"title": "Abrigo de lana", "handle": "abrigo-lana"})
        assert "Abrigo de lana" in system
        assert system.endswith(kb_module.R61_POLICY_ANSWER_RULES)


class TestR61ClaudeFallbackGetsSamePrompt:

    async def test_claude_receives_the_validated_prompt(self, kb_module, monkeypatch):
        # El modelo principal falla -> respaldo de Claude con el MISMO prompt de sistema.
        class FailingClient(PromptRecordingLLMClient):
            async def complete(self, system, user):
                raise RuntimeError("fallo simulado")
        monkeypatch.setattr(kb_module, "UnifiedLLMClient", FailingClient)
        claude = anthropic_stub()
        await kb_module.generate_contextual_answer(
            query="¿Envían a Tenerife?", kb_document="## Envíos", sub_intent="policy_shipping",
            language="en", anthropic_client=claude)
        sent_system = claude.messages.create.call_args.kwargs["system"]
        assert fingerprint(sent_system) == VALIDATED_POLICY_FINGERPRINT["en"]
