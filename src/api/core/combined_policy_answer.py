"""
R-41 (respuestas combinadas: productos + un parrafo de la politica de la tienda)
=================================================================================

Que resuelve
------------
"quiero unas zapatillas con envio gratis", "un vestido que pueda devolver si no me queda", "una chaqueta que me
llegue antes del sabado". La pregunta va a la ruta de productos y hoy la clienta ve productos sin nada sobre la
condicion que puso. Con este modulo, DESPUES de los productos se anade un parrafo con lo que dice la politica de la
tienda sobre esa condicion (y "la politica no indica ..." cuando no lo dice).

Diseno (DCT 7.70-7.83; decisiones de Yasmani del 05/12)
-------------------------------------------------------
1. DETECTAR (este modulo): un LLM pequeno (gpt-4.1-mini, temperatura 0, prompt v3 congelado en
   policy_classifier_prompt.py) lee CADA mensaje de la ruta de productos y devuelve los temas de politica
   (shipping_cost, delivery_time, shipping_destination, returns). Se lanza al empezar la ruta de productos y corre en
   PARALELO con la busqueda y el redactor; se espera al final.
   Medido en un conjunto independiente (ronda 3): 98,4 % de compras con condicion detectadas, 0 activaciones de
   mas en 60 compras sin condicion, 0 fallos; p50 ~1 s.
2. RESERVA: si el LLM falla, tarda o el corte automatico esta abierto, deciden las frases de policy_condition.py
   (precisas, pero solo ~2/3 de las paráfrasis). Nunca peor que no tener nada.
3. ESCRIBIR: el CODIGO, nunca un LLM ("LLM para leer, codigo para escribir"). La reformulacion con LLM afirmaba
   "devolucion gratis" o "llegara antes del viernes" (Fase A, DCT 7.75). policy_facts.build_policy_paragraph junta
   plantillas por idioma con la FICHA de politica de la tienda (policy_facts_data/<tienda>.json).
4. GUARDIA: la ficha guarda el sha256 del texto de cada pagina con el que se escribio. Aqui se compara con el texto que
   sirve AHORA la base de conocimiento (cache Redis, <1 ms). Si la tienda cambio la pagina, no se escribe ningun
   dato: solo el cierre que nombra la pagina. Nunca un dato viejo.

Garantias
---------
- Interruptor COMBINED_POLICY_ANSWERS_ENABLED (apagado por defecto): con el apagado no se lanza nada y la respuesta
  no cambia.
- NUNCA lanza excepciones hacia el handler: cualquier fallo -> sin parrafo y una linea de log.
- El parrafo se anade en el HANDLER, despues de la cache de respuestas: lo cacheado nunca lo contiene (la clave de
  esa cache es una intencion gruesa: "vestido con envio gratis" y "vestido rojo" la comparten).
- Corte automatico: tras POLICY_CLASSIFIER_BREAKER_FAILURES fallos seguidos (3) no se llama al LLM durante
  POLICY_CLASSIFIER_BREAKER_COOLDOWN_S (60 s); deciden las frases. Estado por instancia (memoria), como R-32 M4.
- El texto de la clienta no se escribe en el log (solo su longitud).
- Cada decision se cuenta en recommender_llm_route_total{use="policy_classifier"}.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from src.api.core import policy_classifier_prompt as prompt_v3
from src.api.core.llm_routes import (
    ROUTE_POLICY_NO_TOPIC,
    ROUTE_POLICY_TOPICS,
    ROUTE_ROUTER_BREAKER_OPEN,
    ROUTE_ROUTER_FAILED,
    USE_POLICY_CLASSIFIER,
    record_llm_route,
)
from src.api.core.policy_condition import (
    TOPIC_SUB_INTENT,
    combined_answers_enabled,
    detect_policy_conditions,
    has_date_reference,
    has_urgency_reference,
    has_pickup_reference,
    has_exchange_reference,
    policy_note_enabled,
)
from src.api.core.policy_facts import (TEXTS, build_policy_paragraph, build_urgency_note, build_absent_note,
                                       content_sha256)

logger = logging.getLogger(__name__)

# Idiomas con plantillas (policy_facts.TEXTS). de/it u otros: sin parrafo (como R-40b).
SUPPORTED_LANGUAGES: Tuple[str, ...] = ("es", "en", "fr")

# Origen de los temas (log, metadatos y sondas)
ORIGIN_LLM = "llm"                     # respondio el clasificador
ORIGIN_PHRASES_FAILED = "frases_fallo"   # el LLM fallo (error, tiempo agotado o respuesta no valida)
ORIGIN_PHRASES_BREAKER = "frases_corte"  # corte automatico abierto: no se llamo al LLM
ORIGIN_PHRASES_WAIT = "frases_espera"    # el handler no pudo esperar mas a la tarea

# Ficha por defecto: la de la tienda demo, junto a este modulo (la imagen copia todo src/)
_DEFAULT_FACTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "policy_facts_data", "ai-shoppings.json")


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# Configuracion por variables de entorno (se leen en cada llamada: cambiar una variable no exige reconstruir)
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _env_number(name: str, default: float, minimum: float) -> float:
    """Numero de una variable de entorno; si falta o no es valido, el valor por defecto. Nunca menor que minimum."""
    try:
        return max(minimum, float(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


def classifier_timeout_s() -> float:
    """Tiempo maximo de la llamada al clasificador (POLICY_CLASSIFIER_TIMEOUT_S, 3 s; p95 medido ~1,4 s)."""
    return _env_number("POLICY_CLASSIFIER_TIMEOUT_S", 3.0, 0.5)


def _breaker_failure_limit() -> int:
    return int(_env_number("POLICY_CLASSIFIER_BREAKER_FAILURES", 3, 1))


def _breaker_cooldown_s() -> float:
    return _env_number("POLICY_CLASSIFIER_BREAKER_COOLDOWN_S", 60.0, 1.0)


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# Corte automatico (mismo esquema que llm_intent_router: cerrado / abierto / semiabierto con UNA llamada de prueba)
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

_breaker_consecutive_failures = 0
_breaker_open_until = 0.0          # reloj monotono; 0 = cerrado
_breaker_trial_in_flight = False


def reset_breaker() -> None:
    """Vuelve al estado inicial (pruebas)."""
    global _breaker_consecutive_failures, _breaker_open_until, _breaker_trial_in_flight
    _breaker_consecutive_failures = 0
    _breaker_open_until = 0.0
    _breaker_trial_in_flight = False


def _breaker_allows_call() -> bool:
    """Cerrado: si. Abierto: no hasta que pase el enfriamiento; entonces UNA llamada de prueba (semiabierto)."""
    global _breaker_trial_in_flight
    if _breaker_open_until == 0.0:
        return True
    if time.monotonic() < _breaker_open_until or _breaker_trial_in_flight:
        return False
    _breaker_trial_in_flight = True
    logger.info("policy_classifier_breaker state=half_open (llamada de prueba)")
    return True


def _breaker_record(success: bool) -> None:
    """Un exito cierra el corte; N fallos seguidos (o el fallo de la llamada de prueba) lo abren."""
    global _breaker_consecutive_failures, _breaker_open_until, _breaker_trial_in_flight
    was_trial = _breaker_trial_in_flight
    _breaker_trial_in_flight = False
    if success:
        if _breaker_open_until != 0.0:
            logger.info("policy_classifier_breaker state=closed (el LLM vuelve a responder)")
        _breaker_consecutive_failures = 0
        _breaker_open_until = 0.0
        return
    _breaker_consecutive_failures += 1
    if was_trial or _breaker_consecutive_failures >= _breaker_failure_limit():
        cooldown = _breaker_cooldown_s()
        _breaker_open_until = time.monotonic() + cooldown
        logger.warning("policy_classifier_breaker state=open failures=%d cooldown_s=%.0f trial=%s",
                       _breaker_consecutive_failures, cooldown, was_trial)


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# 1. Clasificador
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class PolicyClassification:
    topics: Tuple[str, ...]      # temas en el orden fijo de prompt_v3.LABELS ("" -> sin condicion)
    origin: str                  # ORIGIN_*
    elapsed_ms: float = 0.0
    error: str = ""              # tipo de error ("TimeoutError", "invalid_json"...) o ""
    model: str = ""


_classifier_client = None


def _get_classifier_client():
    """Crea (una vez) el cliente OpenRouter con la configuracion de este uso (claude_config)."""
    global _classifier_client
    if _classifier_client is None:
        # Imports locales: el modulo se importa en el handler y no debe arrastrar openai si el interruptor esta apagado
        from src.api.core.claude_config import get_policy_classifier_llm_config
        from src.api.core.llm_client import UnifiedLLMClient
        config = get_policy_classifier_llm_config()
        _classifier_client = UnifiedLLMClient(
            provider=config["provider"], model=config["model"],
            max_tokens=config["max_tokens"], temperature=config["temperature"],
        )
        # El modelo medido es prompt_v3.MODEL; si la variable apunta a otro, se avisa (la medicion no aplica)
        log = logger.info if config["model"] == prompt_v3.MODEL else logger.warning
        log("policy_classifier client created (model=%s model_source=%s measured_model=%s max_tokens=%d "
            "temperature=%.1f prompt_sha256=%s)", config["model"], config["model_source"], prompt_v3.MODEL,
            config["max_tokens"], config["temperature"], prompt_v3.PROMPT_SHA256[:12])
    return _classifier_client


def _phrases(query: str, origin: str, elapsed_ms: float, error: str = "") -> PolicyClassification:
    """Reserva: los temas de las frases de policy_condition (precisas, cobertura parcial)."""
    return PolicyClassification(topics=tuple(detect_policy_conditions(query).topics), origin=origin,
                                elapsed_ms=elapsed_ms, error=error)


async def classify_policy_topics(query: str) -> PolicyClassification:
    """
    Temas de politica que pone la clienta en `query`. NUNCA lanza excepciones.
    LLM con el prompt v3 congelado; si falla o el corte esta abierto, las frases.
    """
    start = time.perf_counter()
    if not _breaker_allows_call():
        result = _phrases(query, ORIGIN_PHRASES_BREAKER, 0.0)
        record_llm_route(USE_POLICY_CLASSIFIER, ROUTE_ROUTER_BREAKER_OPEN)
    else:
        try:
            client = _get_classifier_client()
            response = await asyncio.wait_for(
                client.complete(prompt_v3.SYSTEM_PROMPT, prompt_v3.user_message(query)),
                timeout=classifier_timeout_s(),
            )
            elapsed_ms = (time.perf_counter() - start) * 1000
            topics = prompt_v3.parse_topics(response.content)
            if topics is None:
                # El LLM respondio algo que no es el JSON pedido: cuenta como fallo (en la medicion: 0 de 3004)
                result = _phrases(query, ORIGIN_PHRASES_FAILED, elapsed_ms, error="invalid_json")
            else:
                result = PolicyClassification(topics=topics, origin=ORIGIN_LLM, elapsed_ms=elapsed_ms,
                                              model=getattr(response, "model", "") or "")
        except Exception as error:  # noqa: BLE001 -- el clasificador nunca rompe la respuesta
            elapsed_ms = (time.perf_counter() - start) * 1000
            result = _phrases(query, ORIGIN_PHRASES_FAILED, elapsed_ms, error=type(error).__name__)
        _breaker_record(success=result.origin == ORIGIN_LLM)
        if result.origin == ORIGIN_LLM:
            record_llm_route(USE_POLICY_CLASSIFIER, ROUTE_POLICY_TOPICS if result.topics else ROUTE_POLICY_NO_TOPIC)
        else:
            record_llm_route(USE_POLICY_CLASSIFIER, ROUTE_ROUTER_FAILED)
    # Token fijo `policy_classifier` para contar en Cloud Logging. Sin el texto de la clienta.
    logger.info("policy_classifier origin=%s topics=%s ms=%.0f model=%s error=%s query_chars=%d",
                result.origin, ",".join(result.topics) or "-", result.elapsed_ms, result.model or "-",
                result.error or "-", len(query or ""))
    return result


def start_policy_classification(query: str, language: Optional[str]) -> Optional["asyncio.Task"]:
    """
    Punto de entrada 1 del handler (al empezar la ruta de productos). Lanza el clasificador en una tarea que corre
    en paralelo. None si el interruptor esta apagado, el idioma no tiene plantillas o no hay texto.
    """
    try:
        if not combined_answers_enabled():
            return None
        if (language or "").lower() not in SUPPORTED_LANGUAGES or not (query or "").strip():
            return None
        return asyncio.create_task(classify_policy_topics(query))
    except Exception as error:  # noqa: BLE001
        logger.warning("policy_answer_error stage=start error=%s", type(error).__name__)
        return None


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# 2. Ficha de la tienda y paginas actuales
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

@lru_cache(maxsize=4)
def _load_facts(path: str) -> Dict[Tuple[str, str], dict]:
    """(pagina, idioma) -> ficha. Se lee una vez por proceso (el fichero va en la imagen)."""
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    return {(f["page"], f["lang"]): f for f in data.get("fichas", [])}


def _policy_facts_from_db() -> bool:
    """Interruptor de la Fase 5.1 (POLICY_FACTS_FROM_DB). Nunca lanza excepciones."""
    try:
        from src.api.core import policy_facts_store
        return policy_facts_store.db_enabled()
    except Exception:  # noqa: BLE001
        return False


def _policy_facts_db_pool():
    """Pool asyncpg de la base de conocimiento (el mismo que usa la KB), o None si no hay KB."""
    kb = resolve_knowledge_base()
    return getattr(kb, "db", None) if kb is not None else None


def load_policy_facts() -> Dict[Tuple[str, str], dict]:
    """
    Fichas de la tienda.

    - POLICY_FACTS_FROM_DB apagado (o ausente): el JSON de la imagen, exactamente como antes. Sin fichero o
      ilegible: {} (solo cierres: ninguno).
    - Encendido (Fase 5.1, [Y 16/12] y [Y 18/12]): SOLO las fichas aprobadas de la tabla policy_fichas, desde la
      copia en memoria de policy_facts_store (nunca se consulta la base de datos aqui). Si la copia caduco o aun no
      hay ninguna: {} -> la respuesta sale sin datos de fichas (fallar cerrado). El JSON NO es reserva en este modo.
      Como respaldo, si el temporizador de refresco no esta vivo, se arranca aqui.
    """
    try:
        from src.api.core import policy_facts_store
        if policy_facts_store.db_enabled():
            policy_facts_store.ensure_refresh_loop(_policy_facts_db_pool)
            return policy_facts_store.effective_facts()
    except Exception as error:  # noqa: BLE001 -- nunca rompe la respuesta; con el interruptor encendido: sin fichas
        logger.warning("policy_answer_error stage=facts_db error=%s", type(error).__name__)
        return {}
    path = os.environ.get("POLICY_FACTS_FILE") or _DEFAULT_FACTS_FILE
    try:
        return _load_facts(path)
    except Exception as error:  # noqa: BLE001
        logger.warning("policy_answer_error stage=facts error=%s", type(error).__name__)
        return {}


def resolve_knowledge_base():
    """La base de conocimiento v2, como la resuelve el handler (app.state y, si no, los alias del modulo)."""
    try:
        from src.api import main_unified_redis
        kb = None
        app = getattr(main_unified_redis, "app", None)
        if app is not None and getattr(app, "state", None) is not None:
            kb = getattr(app.state, "knowledge_base_v2", None) or getattr(app.state, "knowledge_base", None)
        if not kb:
            kb = getattr(main_unified_redis, "knowledge_base_v2", None) or getattr(main_unified_redis, "knowledge_base", None)
        return kb
    except Exception:  # noqa: BLE001
        return None


async def current_page_info(kb_obj, page: str, language: str) -> Tuple[Optional[str], Optional[str]]:
    """
    (sha256, titulo) del texto de la pagina que la base de conocimiento sirve AHORA en `language` (cache Redis
    <1 ms). El sha es el del mismo texto con el que se escribio la ficha. Si la KB cae al espanol por falta del
    idioma, el hash no coincide con la ficha del idioma pedido y no se escriben datos (solo el cierre).
    (None, None) si no hay respuesta.
    """
    if kb_obj is None:
        return None, None
    try:
        from src.api.core.intent_types import InformationalSubIntent
        maybe = kb_obj.get_answer(sub_intent=InformationalSubIntent(page), language=language, category=None)
        answer = await maybe if (asyncio.iscoroutine(maybe) or inspect.isawaitable(maybe)) else maybe
        text = getattr(answer, "answer", None)
        title = getattr(answer, "title", None)
        return (content_sha256(text) if text else None), (title if isinstance(title, str) and title else None)
    except Exception as error:  # noqa: BLE001
        logger.warning("policy_answer_error stage=kb page=%s lang=%s error=%s", page, language, type(error).__name__)
        return None, None


async def current_page_hash(kb_obj, page: str, language: str) -> Optional[str]:
    """sha256 del texto actual de la pagina (ver current_page_info). Se mantiene para los llamadores existentes."""
    sha, _title = await current_page_info(kb_obj, page, language)
    return sha


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# 3. El parrafo
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class PolicyAnswer:
    paragraph: str                                    # "" = nada que anadir
    metadata: Dict[str, Any] = field(default_factory=dict)


async def finish_policy_answer(task: Optional["asyncio.Task"], query: str, language: Optional[str],
                               kb_obj=None) -> Optional[PolicyAnswer]:
    """
    Punto de entrada 2 del handler (al final, con la respuesta ya decidida). NUNCA lanza excepciones.
    Espera al clasificador (lo que le quede de su tiempo maximo), y si hay temas escribe el parrafo.
    None si no se lanzo la tarea (interruptor apagado o idioma sin plantillas).
    """
    if task is None:
        return None
    lang = (language or "").lower()
    try:
        # 1. Los temas. La tarea tiene su propio tiempo maximo; aqui solo un margen por si algo se queda colgado.
        try:
            classification = await asyncio.wait_for(task, timeout=classifier_timeout_s() + 0.5)
        except Exception as error:  # noqa: BLE001 -- tiempo agotado o tarea cancelada: deciden las frases
            task.cancel()
            classification = _phrases(query, ORIGIN_PHRASES_WAIT, 0.0, error=type(error).__name__)

        metadata: Dict[str, Any] = {
            "topics": list(classification.topics), "origin": classification.origin,
            "classifier_ms": round(classification.elapsed_ms), "applied": False,
        }
        # R-63 (a) [Y 13/12]: la recogida en tienda (R-59) no es un tema del clasificador ("¿puedo recogerlas en
        # tienda?" daba 0 temas y ningun parrafo). La anade el CODIGO con su detector, con su propio interruptor
        # POLICY_NOTE_PICKUP_ENABLED. `topics` de los metadatos sigue siendo SOLO lo del clasificador.
        pickup = policy_note_enabled("PICKUP") and has_pickup_reference(query)
        metadata["pickup"] = pickup
        topics = list(classification.topics) + (["pickup"] if pickup else [])
        if not topics:
            return PolicyAnswer(paragraph="", metadata=metadata)

        # 2. Ficha, pagina actual y titulo de cada pagina implicada
        facts = load_policy_facts()
        pages: List[str] = []
        for topic in topics:
            page = TOPIC_SUB_INTENT.get(topic) or ("policy_shipping" if topic == "pickup" else None)
            if page and page not in pages:
                pages.append(page)
        kb = kb_obj if kb_obj is not None else resolve_knowledge_base()
        fichas, hashes, titles = {}, {}, {}
        # Fase 5.1 [Y 18/12]: con las fichas en la base de datos (POLICY_FACTS_FROM_DB) puede faltar la ficha a
        # proposito (copia caducada: fallar cerrado). Sin ficha no se escriben datos, pero el cierre "Mas detalles
        # en la pagina ..." debe seguir saliendo: el titulo se toma de la pagina que sirve la base de conocimiento.
        # Con el interruptor apagado, exactamente como antes (titulo solo desde la ficha).
        title_from_kb = _policy_facts_from_db()
        for page in pages:
            ficha = facts.get((page, lang))
            if ficha is not None:
                fichas[page] = ficha
                titles[page] = ficha.get("page_title")
            hashes[page], kb_title = await current_page_info(kb, page, lang)
            if title_from_kb and not titles.get(page) and kb_title:
                titles[page] = kb_title

        # 3. El parrafo (codigo: plantillas + ficha; "la politica no indica ..." cuando la ficha no tiene el dato)
        # R-60: con urgencia (24 h, mismo dia, dia siguiente, manana, hoy) la frase de urgencia sustituye a la de
        # fechas si la ficha lo permite; urgency_note dice si salio (para las sondas y los metadatos).
        urgency = has_urgency_reference(query)
        result = build_policy_paragraph(topics, lang, query, fichas, hashes, titles,
                                        has_date=has_date_reference(query), urgency=urgency)
        urgency_text = build_urgency_note(TEXTS.get(lang), fichas.get("policy_shipping")) if urgency else None
        pickup_text = (build_absent_note(TEXTS.get(lang), fichas.get("policy_shipping"), "in_store_pickup",
                                         "no_pickup") if pickup else None)
        pickup_note = bool(pickup_text) and pickup_text in result.text
        # R-63 (a): si la recogida era el UNICO tema y la nota no salio (ficha sin el campo, pagina cambiada), no
        # se anade nada: un parrafo con solo "Mas detalles en la pagina..." no responde y antes no salia.
        if pickup and not classification.topics and not pickup_note:
            result.text = ""
        # R-64 [Y 13/12]: aviso de ficha desactualizada (pagina cambiada en Shopify, ficha sin regenerar)
        for page, reason in result.reasons.items():
            if reason == "pagina_cambiada" and hashes.get(page) is not None:
                report_stale_ficha(page, lang, "productos")
        metadata.update({
            "applied": bool(result.text), "pages": result.pages, "data_written": result.data_written,
            "reasons": result.reasons, "chars": len(result.text),
            "urgency": urgency,
            "urgency_note": bool(urgency_text) and urgency_text in result.text,
            "pickup_note": pickup_note,
        })
        # Token fijo `policy_answer` para contar en Cloud Logging (como product_stock_answer de R-40)
        logger.info("policy_answer topics=%s origin=%s pages=%s data=%s reasons=%s chars=%d",
                    ",".join(topics), classification.origin, ",".join(result.pages),
                    ",".join(f"{p}:{int(v)}" for p, v in result.data_written.items()) or "-",
                    ",".join(f"{p}:{r}" for p, r in result.reasons.items()) or "-", len(result.text))
        return PolicyAnswer(paragraph=result.text, metadata=metadata)
    except Exception as error:  # noqa: BLE001 -- nunca rompe la respuesta
        logger.warning("policy_answer_error stage=finish error=%s", type(error).__name__)
        return None


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# R-64 [Y 13/12/2026]: aviso de ficha desactualizada
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# Si la pagina cambia en Shopify, el sha256 ya no coincide con el de la ficha: el codigo deja de escribir datos de
# esa pagina (nunca dice algo viejo), pero en la ruta de productos el parrafo se queda en "Mas detalles en la
# pagina...". Hasta R-64 nadie se enteraba. Ahora: un WARNING con token fijo `policy_ficha_stale` (pagina, idioma,
# camino), UNA vez por instancia y pagina/idioma, para una alerta de Cloud Monitoring. Sin texto de la clienta.
_STALE_REPORTED: set = set()


def report_stale_ficha(page: str, lang: str, path: str) -> None:
    """Escribe policy_ficha_stale una vez por (pagina, idioma) en esta instancia. Nunca lanza excepciones."""
    try:
        key = (page, lang)
        if key in _STALE_REPORTED:
            return
        _STALE_REPORTED.add(key)
        logger.warning("policy_ficha_stale page=%s lang=%s path=%s", page, lang, path)
    except Exception:  # noqa: BLE001
        pass


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# R-60 + R-63 (a): notas de politica delante de la pagina de ayuda que sale TAL CUAL
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# Tabla de notas por pagina, en el orden en que salen. Cada nota: (nombre, detector, interruptor o None, frase).
# La frase la escribe policy_facts con la ficha; None = la ficha no la permite.
#   urgency   (R-60): sin interruptor (validada en 00362-z9c)  -> "La politica no indica entregas en 24 horas..."
#   pickup    (R-59): POLICY_NOTE_PICKUP_ENABLED                -> "La politica no indica recogida en tienda..."
#   exchanges (R-57): POLICY_NOTE_EXCHANGES_ENABLED             -> "La politica no menciona cambios de talla o de
#                     producto." (en productos ya sale desde R-41; aqui se anade a la pagina de devoluciones)
_PAGE_NOTES = {
    "policy_shipping": (
        ("urgency", has_urgency_reference, None, lambda t, f: build_urgency_note(t, f)),
        ("pickup", has_pickup_reference, "PICKUP",
         lambda t, f: build_absent_note(t, f, "in_store_pickup", "no_pickup")),
    ),
    "policy_return": (
        ("exchanges", has_exchange_reference, "EXCHANGES",
         lambda t, f: build_absent_note(t, f, "exchanges", "no_exchanges")),
    ),
}


def kb_page_policy_notes(query: str, language: Optional[str], page: Optional[str],
                         page_text: Optional[str]) -> List[Tuple[str, str]]:
    """
    Notas [(nombre, frase), ...] para poner DELANTE de la pagina que sale tal cual. [] = nada. NUNCA lanza.

    Garantias (las de R-60, para todas las notas):
      - solo paginas con notas (envios, devoluciones) e idiomas con plantillas (es, en, fr);
      - guardia por hash: el texto que se va a mostrar es EXACTAMENTE la pagina de la ficha (si no: ninguna nota,
        y aviso R-64);
      - cada nota: su detector, su interruptor (si tiene) y su frase escrita con la ficha.
    No usa el interruptor COMBINED_POLICY_ANSWERS_ENABLED: es otra ruta (la de ayuda, sin productos).
    """
    try:
        lang = (language or "").lower()
        # sub_intent puede llegar como enum (str, Enum): su hash no es el del texto, asi que se usa .value
        page = getattr(page, "value", page)
        notes_for_page = _PAGE_NOTES.get(page or "")
        if not notes_for_page or lang not in SUPPORTED_LANGUAGES or not page_text:
            return []
        wanted = [(name, build) for name, detector, switch, build in notes_for_page
                  if (switch is None or policy_note_enabled(switch)) and detector(query)]
        ficha = load_policy_facts().get((page, lang))
        stale = ficha is not None and ficha.get("source_content_sha256") != content_sha256(page_text)
        if stale:
            report_stale_ficha(page, lang, "pagina")
        out: List[Tuple[str, str]] = []
        for name, build in wanted:
            if ficha is None or stale:
                reason, note = ("sin_ficha" if ficha is None else "pagina_cambiada"), ""
            else:
                note = build(TEXTS.get(lang), ficha) or ""
                reason = "ok" if note else "ficha"
            # Tokens fijos para contar en Cloud Logging (sin el texto de la clienta). kb_urgency_note: el de R-60.
            if name == "urgency":
                logger.info("kb_urgency_note applied=%d reason=%s lang=%s", int(bool(note)), reason, lang)
            logger.info("kb_policy_note name=%s page=%s applied=%d reason=%s lang=%s",
                        name, page, int(bool(note)), reason, lang)
            if note:
                out.append((name, note))
        return out
    except Exception as error:  # noqa: BLE001 -- nunca rompe la respuesta
        logger.warning("policy_answer_error stage=kb_notes error=%s", type(error).__name__)
        return []


def kb_page_urgency_note(query: str, language: Optional[str], page: Optional[str], page_text: Optional[str]) -> str:
    """
    R-60 [Y 13/12]: solo la frase de urgencia de kb_page_policy_notes ("" = nada). Se conserva con el mismo
    comportamiento que en 00362-z9c (las pruebas de R-60 la siguen usando). NUNCA lanza excepciones.
    """
    try:
        if getattr(page, "value", page) != "policy_shipping" or not has_urgency_reference(query):
            return ""
        return dict(kb_page_policy_notes(query, language, page, page_text)).get("urgency", "")
    except Exception as error:  # noqa: BLE001
        logger.warning("policy_answer_error stage=kb_urgency error=%s", type(error).__name__)
        return ""


def append_policy_paragraph(text: Optional[str], paragraph: Optional[str]) -> str:
    """Respuesta final = texto de hoy + linea en blanco + parrafo de politica (va DESPUES de los productos)."""
    if not paragraph:
        return text if text is not None else ""
    return f"{text}\n\n{paragraph}" if text else paragraph
