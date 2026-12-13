"""
R-63 (13/12/2026) -- pruebas unitarias de los cinco cambios del paquete. Sin red (salvo un servidor local falso).

  (a) Notas de politica (R-59 recogida en tienda, R-57 cambios), en el parrafo R-41 de productos y delante de la
      pagina de ayuda que sale tal cual. Interruptores POLICY_NOTE_PICKUP_ENABLED / POLICY_NOTE_EXCHANGES_ENABLED.
  (b) POST /api/v1/kb/sync exige X-API-Key (interruptor KB_SYNC_REQUIRE_API_KEY).
  (c) R-25: `content` vacio de OpenRouter = fallo; el razonamiento nunca sale como respuesta
      (interruptor LLM_REASONING_AS_CONTENT).
  (d) R-28: sin codigo (se quita PERPLEXITY_API_KEY de la revision al desplegar); aqui se comprueba que ningun
      modulo de src/ lee esa variable de entorno.
  (e) R-64: aviso `policy_ficha_stale`, una vez por instancia y pagina/idioma.

Leccion 7.123: el handler es el REAL (con una base de conocimiento falsa que sirve el texto REAL de las paginas), la
app de FastAPI es REAL (TestClient) y el cliente de OpenRouter es el REAL (SDK de OpenAI) contra un servidor local
que responde en el formato de OpenRouter.
"""
import asyncio
import json
import logging
import os
import re
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from src.api.core import combined_policy_answer as cpa
from src.api.core import policy_condition as pc
from src.api.core import policy_facts as pf
from src.api.core.intent_types import IntentDetectionResult, IntentType, KnowledgeBaseAnswer

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures", "r41_policy_pages")
FACTS_FILE = os.path.join(os.path.dirname(cpa.__file__), "policy_facts_data", "ai-shoppings.json")
LANGS = ("es", "en", "fr")

# Frases LITERALES (si alguien cambia una plantilla, esta prueba lo dice)
PICKUP = {"es": "La política no indica recogida en tienda ni en puntos de recogida.",
          "en": "The policy does not indicate in-store pickup or pickup points.",
          "fr": "La politique n'indique pas de retrait en magasin ni en point relais."}
EXCHANGES = {"es": "La política no menciona cambios de talla o de producto.",
             "en": "The policy does not mention size or product exchanges.",
             "fr": "La politique ne mentionne pas d'échange de taille ou de produit."}
URGENCY_ES = ("La política no indica entregas en 24 horas, el mismo día ni al día siguiente: "
              "el envío más rápido es el prioritario, de 1-2 días hábiles.")


def page_text(page, lang):
    """Texto de la pagina tal como lo sirve la base de conocimiento (LF)."""
    with open(os.path.join(FIXTURES, f"{page}_{lang}.md"), encoding="utf-8", newline="") as handle:
        return handle.read().replace("\r\n", "\n")


def ficha(page, lang):
    with open(FACTS_FILE, encoding="utf-8") as handle:
        data = json.load(handle)
    return next(f for f in data["fichas"] if f["page"] == page and f["lang"] == lang)


@pytest.fixture
def notes_on(monkeypatch):
    """Las dos notas nuevas encendidas (como en env-vars.yaml) y el aviso R-64 vacio."""
    monkeypatch.setenv("POLICY_NOTE_PICKUP_ENABLED", "true")
    monkeypatch.setenv("POLICY_NOTE_EXCHANGES_ENABLED", "true")
    monkeypatch.delenv("POLICY_FACTS_FILE", raising=False)
    cpa._STALE_REPORTED.clear()
    yield
    cpa._STALE_REPORTED.clear()


# ============================================================================
# (a) 1. Detector de recogida
# ============================================================================

class TestPickupDetector:
    @pytest.mark.parametrize("query", [
        # sondas del diagnostico (P1-P6) y de la validacion r51f (R-59)
        "quiero esas sandalias de cuero, ¿puedo recogerlas en tienda?",
        "this straw hat, click and collect available?",
        "le sac seau en cuir, retrait en point relais possible ?",
        "¿tenéis recogida en tienda?",
        "do you have pickup points or parcel lockers?",
        "on peut retirer une commande en magasin ?",
        "bolso rafia trenzado recogida en tienda", "canvas tote bag click and collect",
        # variantes
        "¿puedo retirar mi pedido en una sucursal?", "can I pick it up in store?", "store pickup?",
        "click & collect?", "pick them up from a pickup point?", "¿hay puntos de recogida?",
        "retrait en magasin possible ?", "do you have in store pickup?",
    ])
    def test_pickup(self, query):
        assert pc.has_pickup_reference(query) is True

    @pytest.mark.parametrize("query", [
        "¿puedo devolverlo en tienda?", "retour en point relais ?", "can I return it in store?",
        "help me pick up a dress for the party", "pick up some shoes", "pick it up for me please",
        "vestido para recoger a mi hija del colegio", "un moño para recoger el pelo",
        "la tienda tiene vestidos rojos?", "¿envían a mi tienda favorita?", "¿cuánto tarda el envío?", "", None,
    ])
    def test_not_pickup(self, query):
        assert pc.has_pickup_reference(query) is False

    def test_exchange_pattern_is_the_r41_one(self):
        # Los dos caminos deben decidir igual: el patron de la pagina es el mismo que el del parrafo R-41
        assert pc._EXCHANGE_PATTERN.pattern == pf._ASKS["exchanges"]

    @pytest.mark.parametrize("query,expected", [
        ("me llegó el jersey y me queda grande, ¿lo puedo cambiar por una M?", True),
        ("got my jeans yesterday, too tight, can I exchange them for a bigger size?", True),
        ("j'ai reçu la robe, je peux l'échanger contre une autre couleur ?", True),
        ("¿cuántos días tengo para devolverlo?", False),
    ])
    def test_exchange_detector(self, query, expected):
        assert pc.has_exchange_reference(query) is expected

    def test_switches_off_when_missing(self, monkeypatch):
        monkeypatch.delenv("POLICY_NOTE_PICKUP_ENABLED", raising=False)
        monkeypatch.delenv("POLICY_NOTE_EXCHANGES_ENABLED", raising=False)
        assert pc.policy_note_enabled("PICKUP") is False and pc.policy_note_enabled("EXCHANGES") is False
        monkeypatch.setenv("POLICY_NOTE_PICKUP_ENABLED", " TRUE ")
        assert pc.policy_note_enabled("pickup") is True


# ============================================================================
# (a) 2. Ficha y plantillas
# ============================================================================

_PAGE_MUST_NOT_SAY_PICKUP = re.compile(
    r"recog\w*|retir\w*|retiro|pick ?up|collect\w*|retrait|magasin|relais|tienda|store|boutique|locker|sucursal")


class TestFicha:
    @pytest.mark.parametrize("lang", LANGS)
    def test_pickup_field_is_null(self, lang):
        f = ficha("policy_shipping", lang)
        assert "in_store_pickup" in f and f["in_store_pickup"] is None

    @pytest.mark.parametrize("lang", LANGS)
    def test_the_real_shipping_page_does_not_mention_pickup(self, lang):
        assert _PAGE_MUST_NOT_SAY_PICKUP.search(pf._norm(page_text("policy_shipping", lang))) is None

    @pytest.mark.parametrize("lang", LANGS)
    def test_exchanges_field_is_null_and_the_page_does_not_say_it(self, lang):
        f = ficha("policy_return", lang)
        assert "exchanges" in f and f["exchanges"] is None
        assert re.search(pf._ASKS["exchanges"], pf._norm(page_text("policy_return", lang))) is None

    def test_the_six_fichas_still_verify(self):
        with open(FACTS_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        for f in data["fichas"]:
            assert pf.verify_ficha(f, page_text(f["page"], f["lang"])) == [], (f["page"], f["lang"])

    @pytest.mark.parametrize("lang", LANGS)
    def test_templates(self, lang):
        assert pf.build_absent_note(pf.TEXTS[lang], ficha("policy_shipping", lang), "in_store_pickup",
                                    "no_pickup") == PICKUP[lang]
        assert pf.build_absent_note(pf.TEXTS[lang], ficha("policy_return", lang), "exchanges",
                                    "no_exchanges") == EXCHANGES[lang]

    def test_absent_note_guards(self):
        t = pf.TEXTS["es"]
        assert pf.build_absent_note(t, {}, "in_store_pickup", "no_pickup") is None                  # ficha vacia
        assert pf.build_absent_note(t, {"x": 1}, "in_store_pickup", "no_pickup") is None            # campo ausente
        assert pf.build_absent_note(t, {"in_store_pickup": {"value": "si", "evidence": "si"}},
                                    "in_store_pickup", "no_pickup") is None                          # con valor
        assert pf.build_absent_note(t, {"in_store_pickup": None}, "in_store_pickup", "nada") is None # sin plantilla
        assert pf.build_absent_note(None, {"in_store_pickup": None}, "in_store_pickup", "no_pickup") is None


# ============================================================================
# (a) 3. Parrafo R-41 (ruta de productos), flujo completo con clasificador falso
# ============================================================================

class FakeKBPages:
    async def get_answer(self, sub_intent, language="es", category=None):
        page = sub_intent.value if hasattr(sub_intent, "value") else str(sub_intent)
        return SimpleNamespace(answer=page_text(page, language))


class FakeKBChanged(FakeKBPages):
    async def get_answer(self, sub_intent, language="es", category=None):
        answer = await super().get_answer(sub_intent, language, category)
        return SimpleNamespace(answer=answer.answer + "\nCambio en Shopify")


def _task(topics):
    async def done():
        return cpa.PolicyClassification(tuple(topics), cpa.ORIGIN_LLM, 5.0)
    return asyncio.ensure_future(done())


def finish(topics, query, lang, kb=None):
    async def go():
        return await cpa.finish_policy_answer(_task(topics), query, lang, kb or FakeKBPages())
    return asyncio.run(go())


class TestParagraphPickup:
    def test_p1_no_classifier_topic_gets_the_note(self, notes_on):
        # P1: el clasificador no da temas; antes: ningun parrafo
        answer = finish([], "quiero esas sandalias de cuero, ¿puedo recogerlas en tienda?", "es")
        assert answer.paragraph == (PICKUP["es"] + " Más detalles en la página «¿Cómo funcionan los envíos?» "
                                    "de la tienda.")
        assert answer.metadata["pickup"] is True and answer.metadata["pickup_note"] is True
        assert answer.metadata["topics"] == []                    # solo lo del clasificador

    def test_p3_destination_plus_pickup(self, notes_on):
        answer = finish(["shipping_destination"], "le sac seau en cuir, retrait en point relais possible ?", "fr")
        assert "Zones de livraison" in answer.paragraph or "zones" in answer.paragraph.lower()
        assert answer.paragraph.count(PICKUP["fr"]) == 1
        assert answer.paragraph.index(PICKUP["fr"]) > 0          # despues de las zonas

    def test_switch_off_is_as_before(self, notes_on, monkeypatch):
        monkeypatch.setenv("POLICY_NOTE_PICKUP_ENABLED", "false")
        answer = finish([], "¿puedo recogerlas en tienda?", "es")
        assert answer.paragraph == "" and answer.metadata["pickup"] is False

    def test_no_pickup_question_is_as_before(self, notes_on):
        answer = finish(["delivery_time"], "tacones negros para el viernes", "es")
        assert PICKUP["es"] not in answer.paragraph and answer.metadata["pickup_note"] is False

    def test_return_in_store_question_keeps_the_r41_sentence(self, notes_on):
        answer = finish(["returns"], "¿puedo devolverlo en tienda?", "es")
        assert PICKUP["es"] not in answer.paragraph
        assert "La política no menciona devoluciones en tienda ni en puntos de recogida." in answer.paragraph

    def test_pickup_only_with_changed_page_adds_nothing(self, notes_on, caplog):
        with caplog.at_level(logging.WARNING, logger=cpa.logger.name):
            answer = finish([], "¿puedo recogerlas en tienda?", "es", kb=FakeKBChanged())
        assert answer.paragraph == "" and answer.metadata["applied"] is False
        # R-64: aviso de ficha desactualizada en la ruta de productos
        assert "policy_ficha_stale page=policy_shipping lang=es path=productos" in caplog.text

    def test_pickup_only_with_ficha_without_field_adds_nothing(self, notes_on, monkeypatch, tmp_path):
        with open(FACTS_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        for f in data["fichas"]:
            f.pop("in_store_pickup", None)
        path = tmp_path / "facts.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        monkeypatch.setenv("POLICY_FACTS_FILE", str(path))
        answer = finish([], "¿puedo recogerlas en tienda?", "es")
        assert answer.paragraph == ""

    def test_urgency_and_pickup_together(self, notes_on):
        answer = finish(["delivery_time"], "¿me llega mañana o puedo recogerlo en tienda?", "es")
        assert URGENCY_ES in answer.paragraph and PICKUP["es"] in answer.paragraph
        assert answer.paragraph.index(URGENCY_ES) < answer.paragraph.index(PICKUP["es"])

    def test_exchanges_in_products_unchanged(self, notes_on):
        # C1/C4: la frase ya salia desde R-41; R-63 no la duplica
        answer = finish(["returns"], "busco una blusa de seda, ¿si no me queda puedo cambiarla por otra talla?", "es")
        assert answer.paragraph.count(EXCHANGES["es"]) == 1


# ============================================================================
# (a) 4. Notas delante de la pagina tal cual
# ============================================================================

class TestKbPageNotes:
    @pytest.mark.parametrize("lang,query", [
        ("fr", "on peut retirer une commande en magasin ?"),          # P6
        ("es", "¿tenéis recogida en tienda?"),
        ("en", "do you have pickup points or parcel lockers?"),
    ])
    def test_pickup_on_shipping_page(self, notes_on, lang, query):
        notes = cpa.kb_page_policy_notes(query, lang, "policy_shipping", page_text("policy_shipping", lang))
        assert notes == [("pickup", PICKUP[lang])]

    @pytest.mark.parametrize("lang,query", [
        ("es", "me llegó el jersey y me queda grande, ¿lo puedo cambiar por una M?"),             # C2
        ("en", "got my jeans yesterday, too tight, can I exchange them for a bigger size?"),      # C3
        ("fr", "j'ai reçu la robe, je peux l'échanger contre une autre couleur ?"),
    ])
    def test_exchanges_on_return_page(self, notes_on, lang, query):
        notes = cpa.kb_page_policy_notes(query, lang, "policy_return", page_text("policy_return", lang))
        assert notes == [("exchanges", EXCHANGES[lang])]

    def test_urgency_then_pickup(self, notes_on):
        notes = cpa.kb_page_policy_notes("si pido hoy, ¿me llega mañana o lo recojo en tienda?", "es",
                                         "policy_shipping", page_text("policy_shipping", "es"))
        assert [name for name, _ in notes] == ["urgency", "pickup"]

    def test_switches_off(self, notes_on, monkeypatch):
        monkeypatch.setenv("POLICY_NOTE_PICKUP_ENABLED", "false")
        monkeypatch.setenv("POLICY_NOTE_EXCHANGES_ENABLED", "false")
        assert cpa.kb_page_policy_notes("¿tenéis recogida en tienda?", "es", "policy_shipping",
                                        page_text("policy_shipping", "es")) == []
        assert cpa.kb_page_policy_notes("¿lo puedo cambiar por una M?", "es", "policy_return",
                                        page_text("policy_return", "es")) == []
        # la urgencia (R-60, sin interruptor) sigue
        assert cpa.kb_page_policy_notes("¿me llega mañana?", "es", "policy_shipping",
                                        page_text("policy_shipping", "es")) == [("urgency", URGENCY_ES)]

    def test_no_question_no_note(self, notes_on):
        assert cpa.kb_page_policy_notes("¿cuánto cuesta el envío?", "es", "policy_shipping",
                                        page_text("policy_shipping", "es")) == []
        assert cpa.kb_page_policy_notes("¿cuántos días tengo para devolverlo?", "es", "policy_return",
                                        page_text("policy_return", "es")) == []

    def test_other_pages_and_languages(self, notes_on):
        assert cpa.kb_page_policy_notes("¿tenéis recogida en tienda?", "es", "product_availability", "x") == []
        assert cpa.kb_page_policy_notes("Abholung im Laden?", "de", "policy_shipping",
                                        page_text("policy_shipping", "es")) == []
        assert cpa.kb_page_policy_notes("¿tenéis recogida en tienda?", "es", "policy_shipping", "") == []

    def test_enum_page_works(self, notes_on):
        from src.api.core.intent_types import InformationalSubIntent
        notes = cpa.kb_page_policy_notes("¿tenéis recogida en tienda?", "es", InformationalSubIntent("policy_shipping"),
                                         page_text("policy_shipping", "es"))
        assert notes == [("pickup", PICKUP["es"])]

    def test_changed_page_gives_nothing_and_reports_once(self, notes_on, caplog):
        changed = page_text("policy_shipping", "es") + "\nRecogida en tienda disponible"
        with caplog.at_level(logging.WARNING, logger=cpa.logger.name):
            assert cpa.kb_page_policy_notes("¿tenéis recogida en tienda?", "es", "policy_shipping", changed) == []
            assert cpa.kb_page_policy_notes("¿cuánto cuesta?", "es", "policy_shipping", changed) == []
        assert caplog.text.count("policy_ficha_stale page=policy_shipping lang=es path=pagina") == 1

    def test_never_raises(self, notes_on, monkeypatch):
        def boom():
            raise RuntimeError("x")
        monkeypatch.setattr(cpa, "load_policy_facts", boom)
        assert cpa.kb_page_policy_notes("¿tenéis recogida en tienda?", "es", "policy_shipping",
                                        page_text("policy_shipping", "es")) == []

    def test_logs_have_no_customer_text(self, notes_on, caplog):
        with caplog.at_level(logging.INFO, logger=cpa.logger.name):
            cpa.kb_page_policy_notes("¿tenéis recogida en tienda?", "es", "policy_shipping",
                                     page_text("policy_shipping", "es"))
        assert "kb_policy_note name=pickup page=policy_shipping applied=1 reason=ok lang=es" in caplog.text
        assert "tenéis" not in caplog.text

    def test_urgency_wrapper_unchanged(self, notes_on):
        # R-60: kb_page_urgency_note devuelve SOLO la urgencia, aunque la pregunta tambien pida recogida
        assert cpa.kb_page_urgency_note("¿me llega mañana o lo recojo en tienda?", "es", "policy_shipping",
                                        page_text("policy_shipping", "es")) == URGENCY_ES


class TestStaleReport:
    def test_once_per_page_and_language(self, notes_on, caplog):
        with caplog.at_level(logging.WARNING, logger=cpa.logger.name):
            for _ in range(3):
                cpa.report_stale_ficha("policy_return", "fr", "pagina")
            cpa.report_stale_ficha("policy_return", "en", "productos")
        assert caplog.text.count("policy_ficha_stale page=policy_return lang=fr") == 1
        assert caplog.text.count("policy_ficha_stale page=policy_return lang=en path=productos") == 1

    def test_current_page_reports_nothing(self, notes_on, caplog):
        with caplog.at_level(logging.WARNING, logger=cpa.logger.name):
            finish(["delivery_time"], "¿cuánto tarda?", "es")
            cpa.kb_page_policy_notes("¿tenéis recogida en tienda?", "es", "policy_shipping",
                                     page_text("policy_shipping", "es"))
        assert "policy_ficha_stale" not in caplog.text


# ============================================================================
# (a) 5. Handler REAL de extremo a extremo (KB falsa con el texto REAL de las paginas)
# ============================================================================

class FakeKBRealPages:
    def __init__(self, overrides=None):
        self.overrides = overrides or {}

    async def get_answer(self, sub_intent, language="es", category=None):
        text = self.overrides.get((sub_intent.value, language), page_text(sub_intent.value, language))
        return KnowledgeBaseAnswer(answer=text, sub_intent=sub_intent)


@pytest.fixture
def handler_env(monkeypatch, notes_on):
    """Handler real con intencion fija (0,95), enrutador apagado y la KB falsa de arriba (como R-60)."""
    monkeypatch.setenv("ENABLE_INTENT_DETECTION", "true")
    monkeypatch.setenv("ML_INTENT_ENABLED", "false")
    monkeypatch.setenv("INTENT_ROUTER_ENABLED", "false")
    import src.api.core.intent_detection as intent_detection
    env = SimpleNamespace(sub="policy_shipping", specific=False)

    def detect(query):
        return IntentDetectionResult(primary_intent=IntentType.INFORMATIONAL, sub_intent=env.sub, confidence=0.95,
                                     reasoning="test", matched_patterns=[])
    monkeypatch.setattr(intent_detection, "detect_intent", detect)
    import src.api.mcp.conversation_state_manager as csm

    async def _no_state_manager():
        raise RuntimeError("test: sin gestor de estado")
    monkeypatch.setattr(csm, "get_conversation_state_manager", _no_state_manager)
    import src.api.core.kb_contextualizer as kbc
    monkeypatch.setattr(kbc, "has_specific_entities", lambda **kwargs: env.specific)

    async def fake_contextual(**kwargs):
        return "RESPUESTA DEL MODELO"
    monkeypatch.setattr(kbc, "generate_contextual_answer", fake_contextual)
    import src.api as api_package

    def install(kb):
        state = types.SimpleNamespace(knowledge_base_v2=kb, knowledge_base=kb)
        fake_main = types.SimpleNamespace(app=types.SimpleNamespace(state=state), knowledge_base_v2=kb,
                                          knowledge_base=kb)
        monkeypatch.setitem(sys.modules, "src.api.main_unified_redis", fake_main)
        monkeypatch.setattr(api_package, "main_unified_redis", fake_main, raising=False)
    env.install = install
    install(FakeKBRealPages())
    return env


async def _ask(query, language="es"):
    from src.api.core.mcp_conversation_handler import get_mcp_conversation_recommendations
    return await get_mcp_conversation_recommendations(
        validated_user_id="test_user", validated_product_id=None, conversation_query=query,
        market_id="US", session_id="test_session_r63", language=language,
    )


async def test_handler_p6_pickup_note_then_page(handler_env):
    response = await _ask("on peut retirer une commande en magasin ?", "fr")
    assert response["answer"] == f"{PICKUP['fr']}\n\n{page_text('policy_shipping', 'fr')}"
    assert response["metadata"]["kb_policy_notes"] == ["pickup"]
    assert response["metadata"]["kb_urgency_note"] is False


@pytest.mark.parametrize("lang,query", [
    ("es", "me llegó el jersey y me queda grande, ¿lo puedo cambiar por una M?"),
    ("en", "got my jeans yesterday, too tight, can I exchange them for a bigger size?"),
])
async def test_handler_c2_c3_exchange_note_then_page(handler_env, lang, query):
    handler_env.sub = "policy_return"
    response = await _ask(query, lang)
    assert response["answer"] == f"{EXCHANGES[lang]}\n\n{page_text('policy_return', lang)}"
    assert response["metadata"]["kb_policy_notes"] == ["exchanges"]


async def test_handler_urgency_and_pickup(handler_env):
    response = await _ask("si pido hoy, ¿me llega mañana o lo recojo en tienda?")
    assert response["answer"] == f"{URGENCY_ES} {PICKUP['es']}\n\n{page_text('policy_shipping', 'es')}"
    assert response["metadata"]["kb_policy_notes"] == ["urgency", "pickup"]
    assert response["metadata"]["kb_urgency_note"] is True


async def test_handler_r60_urgency_alone_unchanged(handler_env):
    response = await _ask("si pido hoy, ¿me llega mañana?")
    assert response["answer"] == f"{URGENCY_ES}\n\n{page_text('policy_shipping', 'es')}"
    assert response["metadata"]["kb_policy_notes"] == ["urgency"] and response["metadata"]["kb_urgency_note"] is True


async def test_handler_switches_off_is_exactly_the_page(handler_env, monkeypatch):
    monkeypatch.setenv("POLICY_NOTE_PICKUP_ENABLED", "false")
    response = await _ask("on peut retirer une commande en magasin ?", "fr")
    assert response["answer"] == page_text("policy_shipping", "fr")
    assert response["metadata"]["kb_policy_notes"] == []


async def test_handler_no_note_question_is_exactly_the_page(handler_env):
    response = await _ask("cuanto cuesta el envio estandar a peninsula")
    assert response["answer"] == page_text("policy_shipping", "es")
    assert response["metadata"]["kb_policy_notes"] == [] and response["metadata"]["kb_urgency_note"] is False


async def test_handler_model_path_untouched(handler_env):
    handler_env.specific = True
    response = await _ask("¿tenéis recogida en tienda?")
    assert response["answer"] == "RESPUESTA DEL MODELO"
    assert response["metadata"]["kb_policy_notes"] == []


# ============================================================================
# (b) POST /api/v1/kb/sync con clave (app de FastAPI real)
# ============================================================================

class FakeSyncService:
    def __init__(self):
        self.calls = 0

    async def sync_all_pages(self):
        from datetime import datetime
        self.calls += 1
        return SimpleNamespace(total_pages=2, successful=2, failed=0, skipped=0, duration_seconds=0.1,
                               sync_started_at=datetime(2026, 12, 13), sync_completed_at=datetime(2026, 12, 13),
                               errors=[], details=[])


@pytest.fixture
def sync_app(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import src.api.security_auth as security_auth
    from src.api.routers import kb_router
    monkeypatch.setattr(security_auth, "API_KEY", "clave-de-prueba-123")
    app = FastAPI()
    app.include_router(kb_router.router, prefix="/api/v1")
    app.state.kb_sync_service = FakeSyncService()
    return SimpleNamespace(client=TestClient(app), service=app.state.kb_sync_service)


class TestKbSyncAuth:
    def test_without_key_403_and_no_sync(self, sync_app, monkeypatch):
        monkeypatch.delenv("KB_SYNC_REQUIRE_API_KEY", raising=False)      # protegido si falta
        response = sync_app.client.post("/api/v1/kb/sync")
        assert response.status_code == 403 and sync_app.service.calls == 0

    def test_wrong_key_403(self, sync_app, monkeypatch):
        monkeypatch.setenv("KB_SYNC_REQUIRE_API_KEY", "true")
        response = sync_app.client.post("/api/v1/kb/sync", headers={"X-API-Key": "otra"})
        assert response.status_code == 403 and sync_app.service.calls == 0

    def test_good_key_200(self, sync_app, monkeypatch):
        monkeypatch.setenv("KB_SYNC_REQUIRE_API_KEY", "true")
        response = sync_app.client.post("/api/v1/kb/sync", headers={"X-API-Key": "clave-de-prueba-123"})
        assert response.status_code == 200 and response.json()["status"] == "success"
        assert sync_app.service.calls == 1

    def test_switch_false_is_as_before(self, sync_app, monkeypatch):
        monkeypatch.setenv("KB_SYNC_REQUIRE_API_KEY", "false")
        response = sync_app.client.post("/api/v1/kb/sync")
        assert response.status_code == 200 and sync_app.service.calls == 1

    def test_reads_stay_open(self, sync_app, monkeypatch):
        monkeypatch.setenv("KB_SYNC_REQUIRE_API_KEY", "true")
        response = sync_app.client.get("/api/v1/kb/sub-intents")
        assert response.status_code != 403


# ============================================================================
# (c) R-25: cliente REAL de OpenRouter (SDK de OpenAI) contra un servidor local con el formato de OpenRouter
# ============================================================================

class _FakeOpenRouter(BaseHTTPRequestHandler):
    reply = {}

    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        message = {"role": "assistant", **_FakeOpenRouter.reply}
        body = json.dumps({"id": "x", "object": "chat.completion", "created": 0, "model": "fake/model",
                           "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                           "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def openrouter(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), _FakeOpenRouter)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("OPENROUTER_API_KEY", "clave-falsa")
    from openai import AsyncOpenAI
    from src.api.core.llm_client import UnifiedLLMClient
    client = UnifiedLLMClient("openrouter", "fake/model", 50, 0.0)
    client._client = AsyncOpenAI(base_url=f"http://127.0.0.1:{server.server_port}/v1", api_key="clave-falsa")
    yield client
    server.shutdown()


class TestReasoningIsNotAnAnswer:
    def test_normal_content(self, openrouter, monkeypatch):
        monkeypatch.delenv("LLM_REASONING_AS_CONTENT", raising=False)
        _FakeOpenRouter.reply = {"content": "Respuesta normal"}
        assert asyncio.run(openrouter.complete("s", "u")).content == "Respuesta normal"

    def test_empty_content_with_reasoning_is_a_failure(self, openrouter, monkeypatch, caplog):
        monkeypatch.delenv("LLM_REASONING_AS_CONTENT", raising=False)
        _FakeOpenRouter.reply = {"content": None, "reasoning": "Pensando: la clienta quiere..."}
        with caplog.at_level(logging.WARNING):
            with pytest.raises(ValueError):
                asyncio.run(openrouter.complete("s", "u"))
        assert "llm_empty_content model=fake/model has_reasoning=1" in caplog.text
        assert "Pensando" not in caplog.text

    def test_empty_string_content_is_a_failure(self, openrouter, monkeypatch):
        monkeypatch.setenv("LLM_REASONING_AS_CONTENT", "false")
        _FakeOpenRouter.reply = {"content": "", "reasoning": "x"}
        with pytest.raises(ValueError):
            asyncio.run(openrouter.complete("s", "u"))

    def test_switch_true_is_as_before(self, openrouter, monkeypatch):
        monkeypatch.setenv("LLM_REASONING_AS_CONTENT", "true")
        _FakeOpenRouter.reply = {"content": None, "reasoning": "Pensando..."}
        assert asyncio.run(openrouter.complete("s", "u")).content == "Pensando..."

    def test_all_empty_still_fails(self, openrouter, monkeypatch):
        monkeypatch.setenv("LLM_REASONING_AS_CONTENT", "true")
        _FakeOpenRouter.reply = {"content": None}
        with pytest.raises(ValueError):
            asyncio.run(openrouter.complete("s", "u"))


# ============================================================================
# (d) R-28: nadie lee PERPLEXITY_API_KEY del entorno
# ============================================================================

def test_no_module_reads_the_perplexity_env_var():
    src_root = os.path.join(os.path.dirname(__file__), "..", "..", "src")
    readers = []
    for folder, _dirs, files in os.walk(src_root):
        for name in files:
            # Fuera: copias de seguridad (src/api/0_backups, "*backup*") y codigo antiguo (0_legacy). Ninguna se
            # importa (comprobado el 13/12: 0 imports de 0_backups; el contenedor arranca
            # src.api.main_unified_redis:app). Las copias de 0_backups SI leen la variable: son historicas.
            if (name.endswith(".py") and "backup" not in name and "0_legacy" not in folder
                    and "0_backups" not in folder):
                with open(os.path.join(folder, name), encoding="utf-8", errors="ignore") as handle:
                    text = handle.read()
                if re.search(r"""(getenv|environ(\.get)?|env=)\s*[\[(]?\s*["']PERPLEXITY_API_KEY""", text):
                    readers.append(name)
    assert readers == []
