"""
Fase 5.3: BORRADORES de ficha y su aprobacion por email (DCT_Fase5_Fichas_Auditor_Plan_16122026.md, seccion 11)
================================================================================================================

Que resuelve
------------
Cuando una pagina de politica (envios, devoluciones) cambia en Shopify, su ficha aprobada deja de valer (otra huella)
y el chat deja de dar sus datos (5.1, "fallar cerrado"). Antes habia que reescribir la ficha a mano. Ahora:
  1. el RECONCILIADOR ve que la huella de la pagina ya no es la de la ficha aprobada;
  2. pide UN borrador al modelo (GPT-6 Luna) y lo ANCLA a la ficha aprobada (D6): un dato aprobado cuya linea sigue
     igual se conserva; solo lo que cambio sale del modelo. El borrador pasa C1-C5 contra la pagina nueva;
  3. guarda una PROPUESTA (o una fila 'fallida' si el borrador no paso las comprobaciones) y escribe en el log el
     evento policy_ficha_proposed con un ENLACE de un solo uso; una alerta basada en logs lo manda por email;
  4. una persona abre el enlace, ve que cambio y decide (policy_review_router): aprobar o rechazar.
Laboratorio 5.3a (11.5): 57 borradores, 0 datos falsos, 36/36 variantes exactas, 12/12 estables, 0,025 USD.

Garantias
---------
- Interruptor POLICY_DRAFTS_ENABLED (apagado si falta): apagado, este modulo no hace NADA (ni lee ni llama).
- Las fichas cambian SOLO al aprobar (seccion 7 del DCT): el reconciliador nunca toca la fila 'aprobada'.
- Una sola extraccion por version de pagina DESDE LA FICHA APROBADA ACTUAL: bloqueo consultivo de PostgreSQL por
  pagina (varias instancias pueden reconciliar a la vez; solo una llama al modelo) + Q_ALREADY + indice unico de
  0005 (una propuesta pendiente por version). R-68 (23/12/2026): las extracciones anteriores a la aprobacion actual
  NO cuentan; asi una pagina que vuelve a un texto que ya tuvo (quitar una linea y volver a ponerla) vuelve a
  tener propuesta. Antes se quedaba sin ella para siempre y el chat dejaba de dar sus datos.
- Tope diario de llamadas al modelo (POLICY_DRAFTS_DAILY_CAP, 20): un bucle inesperado no puede gastar sin limite.
- El token del enlace NUNCA se guarda: solo su sha256 (columna review_token_sha256). Caduca a las 72 h.
  Riesgo aceptado [Y 21/12]: el enlace viaja en el log policy_ficha_proposed (asi llega el email).
- NUNCA lanza excepciones hacia quien llama; el temporizador nunca muere por un error (lo registra y sigue).
- R-67 (23/12/2026, DCT seccion 12): una alerta basada en logs crea como maximo 2 incidentes NUEVOS por minuto, asi
  que 3 propuestas en el mismo minuto perdian un email (paquete 3 de 5.3: llegaron 2 de 3). Ahora cada aviso espera
  hasta que hayan pasado POLICY_DRAFTS_NOTICE_GAP_S (31) segundos desde el anterior, contando TODAS las instancias
  (hora en draft_meta.notified_at, reloj de PostgreSQL, bajo un bloqueo consultivo global de transaccion). La espera
  se hace sin ocupar ninguna conexion (el chat usa el mismo grupo de conexiones).
- Logs con token fijo (contadores en Cloud Logging) y sin el texto de las paginas ni la clave del modelo:
    policy_ficha_proposed id= page= lang= changes= anchor= notice_wait_s= link=   (propuesta nueva; lleva el enlace)
    policy_ficha_draft_rejected id= page= lang= errors=                (borrador que no paso C1-C5)
    policy_ficha_draft_skipped page= lang= reason=                     (no se pudo proponer: sin aprobada, tope...)
    policy_ficha_draft_error stage= page= lang= error=                 (fallo de base de datos, modelo, tiempo)
"""
import asyncio
import datetime as dt
import hashlib
import json
import logging
import os
import secrets
import time
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple

from src.api.core import policy_extractor as px
from src.api.core.policy_facts import content_sha256, verify_ficha

logger = logging.getLogger(__name__)

# ── Configuracion (variables de entorno) ─────────────────────────────────────────────────────────────────────────
SWITCH_ENV = "POLICY_DRAFTS_ENABLED"
INTERVAL_ENV = "POLICY_DRAFTS_INTERVAL_S"
MODEL_ENV = "POLICY_DRAFTS_LLM_MODEL"
CAP_ENV = "POLICY_DRAFTS_DAILY_CAP"
TIMEOUT_ENV = "POLICY_DRAFTS_LLM_TIMEOUT_S"
BASE_URL_ENV = "POLICY_REVIEW_BASE_URL"
STORE_ENV = "POLICY_FACTS_STORE"           # el mismo que usa policy_facts_store
DEFAULT_STORE = "ai-shoppings"
DEFAULT_MODEL = "openai/gpt-6-luna-20260922"   # DCT 11.1: id con fecha (el modelo no cambia solo)
DEFAULT_INTERVAL_S, MIN_INTERVAL_S = 300.0, 60.0
DEFAULT_CAP = 20
DEFAULT_TIMEOUT_S = 60.0
TOKEN_TTL = dt.timedelta(hours=72)
# R-67: distancia minima entre dos avisos policy_ficha_proposed (segundos). Con 31 s, en ningun minuto hay mas de 2.
NOTICE_GAP_ENV = "POLICY_DRAFTS_NOTICE_GAP_S"
DEFAULT_NOTICE_GAP_S = 31.0
NOTICE_MAX_ATTEMPTS = 20          # tras 20 esperas se avisa igualmente (mejor un aviso que ninguno)
LANGS = ("es", "en", "fr")
OPENROUTER_URL = "https://openrouter.ai/api/v1"
# Clave del bloqueo consultivo: un numero fijo por pagina e idioma (pg_try_advisory_lock admite bigint).
_LOCK_BASE = 530_000_000
# R-67: clave del bloqueo GLOBAL de los avisos (fuera del rango de las de pagina: _LOCK_BASE + [0, 2**24)).
_NOTICE_LOCK = 529_999_999


def enabled() -> bool:
    """Interruptor: solo 'true' (sin distinguir mayusculas) lo enciende."""
    return os.environ.get(SWITCH_ENV, "").strip().lower() == "true"


def _env_number(name: str, default: float, minimum: float) -> float:
    try:
        return max(minimum, float(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


def notice_gap_s() -> float:
    """R-67: segundos minimos entre dos avisos (31 por defecto; 0 = sin espera, para las pruebas)."""
    return _env_number(NOTICE_GAP_ENV, DEFAULT_NOTICE_GAP_S, 0.0)


def interval_s() -> float:
    return _env_number(INTERVAL_ENV, DEFAULT_INTERVAL_S, MIN_INTERVAL_S)


def daily_cap() -> int:
    return int(_env_number(CAP_ENV, DEFAULT_CAP, 0))


def model_name() -> str:
    return (os.environ.get(MODEL_ENV) or DEFAULT_MODEL).strip()


def store_name() -> str:
    return (os.environ.get(STORE_ENV) or DEFAULT_STORE).strip()


def review_base_url() -> Optional[str]:
    value = (os.environ.get(BASE_URL_ENV) or "").strip().rstrip("/")
    return value or None


def token_sha256(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _lock_key(page: str, lang: str) -> int:
    """Numero estable por (pagina, idioma) para el bloqueo consultivo (no depende de hash() de Python)."""
    digest = hashlib.sha256(f"{page}|{lang}".encode("utf-8")).digest()
    return _LOCK_BASE + int.from_bytes(digest[:3], "big")


# ── Consultas ────────────────────────────────────────────────────────────────────────────────────────────────────
Q_APPROVED = """
    SELECT id, version, ficha, source_content_sha256, COALESCE(approved_at, created_at) AS approved_since
    FROM policy_fichas
    WHERE store = $1 AND page = $2 AND lang = $3 AND status = 'aprobada'
"""
# Ya hubo una extraccion para ESTA version de la pagina DESDE que se aprobo la ficha actual (propuesta pendiente,
# fallida, rechazada...): no se repite. R-68: las de ANTES de esa aprobacion no cuentan ($5 = approved_since).
Q_ALREADY = """
    SELECT 1 FROM policy_fichas
    WHERE store = $1 AND page = $2 AND lang = $3 AND origin = 'extractor' AND source_content_sha256 = $4
      AND created_at > $5
"""
Q_CALLS_TODAY = """
    SELECT count(*) FROM policy_fichas
    WHERE store = $1 AND origin = 'extractor' AND created_at >= date_trunc('day', now())
"""
# Version anterior de la pagina = la de kb_content_versions con la huella de la ficha aprobada (misma funcion de
# huella que la sincronizacion). Se comprueba ademas el sha del texto devuelto (si no coincide, no hay ancla).
Q_OLD_TEXT = """
    SELECT v.content FROM kb_content_versions v JOIN kb_contents c ON c.id = v.kb_content_id
    WHERE c.sub_intent = $1 AND c.language = $2 AND v.content_hash = $3
    ORDER BY v.replaced_at DESC LIMIT 1
"""
Q_NEXT_VERSION = "SELECT COALESCE(MAX(version), 0) + 1 FROM policy_fichas WHERE store = $1 AND page = $2 AND lang = $3"
Q_SUPERSEDE_PENDING = """
    UPDATE policy_fichas SET status = 'sustituida', note = COALESCE(note || ' | ', '') || 'sustituida por ' || $4
    WHERE store = $1 AND page = $2 AND lang = $3 AND status = 'propuesta'
"""
# R-67: hora del ultimo aviso (de cualquier instancia) y la hora actual, las dos del reloj de PostgreSQL.
# clock_timestamp() (no now(): now() es la hora de inicio de la transaccion).
Q_LAST_NOTICE = """
    SELECT max((draft_meta->>'notified_at')::timestamptz) AS last, clock_timestamp() AS now FROM policy_fichas
    WHERE origin = 'extractor' AND draft_meta ? 'notified_at' AND created_at > now() - interval '1 day'
"""
Q_MARK_NOTICE = """
    UPDATE policy_fichas
    SET draft_meta = COALESCE(draft_meta, '{}'::jsonb) || jsonb_build_object('notified_at', clock_timestamp())
    WHERE id = $1
"""
Q_INSERT = """
    INSERT INTO policy_fichas (store, page, lang, version, status, origin, ficha, source_content_sha256,
                               draft_meta, checks, diff, origin_map, review_token_sha256, review_token_expires_at,
                               note)
    VALUES ($1, $2, $3, $4, $5, 'extractor', $6::jsonb, $7, $8::jsonb, $9::jsonb, $10::jsonb, $11::jsonb, $12, $13,
            $14)
    RETURNING id
"""


def _jsonb(value: Any) -> Optional[str]:
    return None if value is None else json.dumps(value, ensure_ascii=False)


def _parse_json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


# ── Llamada al modelo ────────────────────────────────────────────────────────────────────────────────────────────
ModelCall = Callable[[str, str, dict, str], Awaitable[Tuple[Optional[str], Dict[str, Any]]]]


async def openrouter_call(system: str, user: str, schema: dict, page: str) -> Tuple[Optional[str], Dict[str, Any]]:
    """
    UNA llamada a OpenRouter con salida estricta (DCT 10.6): json_schema strict + provider.require_parameters, SIN
    temperature ni reasoning, usage.include (coste). Devuelve (texto o None, meta). Nunca lanza excepciones.
    """
    meta: Dict[str, Any] = {"model": model_name()}
    started = time.perf_counter()
    try:
        from openai import AsyncOpenAI
        api_key = os.environ.get("OPENROUTER_API_KEY")
        if not api_key:
            meta["error"] = "sin_clave"
            return None, meta
        client = AsyncOpenAI(base_url=OPENROUTER_URL, api_key=api_key,
                             default_headers={"X-Title": "RetailRecommender-policy-drafts"})
        # asyncio.timeout (no wait_for): en Python 3.11 wait_for puede tragarse una cancelacion (leccion 7.145)
        async with asyncio.timeout(_env_number(TIMEOUT_ENV, DEFAULT_TIMEOUT_S, 5.0)):
            resp = await client.chat.completions.create(
                model=model_name(), max_tokens=8000,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format={"type": "json_schema",
                                 "json_schema": {"name": f"ficha_{page}", "strict": True, "schema": schema}},
                extra_body={"provider": {"require_parameters": True}, "usage": {"include": True}},
            )
        data = resp.model_dump()
        usage = data.get("usage") or {}
        meta.update({"ms": round((time.perf_counter() - started) * 1000), "provider": data.get("provider"),
                     "cost": usage.get("cost"), "prompt_tokens": usage.get("prompt_tokens"),
                     "completion_tokens": usage.get("completion_tokens"),
                     "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                     "finish_reason": (data.get("choices") or [{}])[0].get("finish_reason")})
        return resp.choices[0].message.content, meta
    except asyncio.CancelledError:
        raise
    except Exception as error:  # noqa: BLE001 -- red, 4xx/5xx, tiempo: sin borrador; se reintenta en otro ciclo
        meta.update({"ms": round((time.perf_counter() - started) * 1000), "error": type(error).__name__})
        return None, meta


# ── Reconciliacion ───────────────────────────────────────────────────────────────────────────────────────────────
PageText = Callable[[str, str], Awaitable[Tuple[Optional[str], Optional[str]]]]   # (texto, titulo)


async def reconcile_page(pool: Any, page_text: PageText, call: ModelCall, page: str, lang: str,
                         store: Optional[str] = None) -> str:
    """
    Reconcilia UNA pagina e idioma. Devuelve que paso (para pruebas y logs): 'al_dia', 'ya_tratada', 'sin_texto',
    'sin_aprobada', 'tope', 'bloqueada', 'sin_respuesta', 'propuesta', 'fallida', 'otra_instancia', 'error'.
    """
    store = store or store_name()
    notices: list = []        # R-67: avisos pendientes; se escriben con la conexion ya devuelta
    try:
        text, title = await page_text(page, lang)
        if not text:
            return "sin_texto"
        new_sha = content_sha256(text)
        async with pool.acquire() as conn:
            approved = await conn.fetchrow(Q_APPROVED, store, page, lang)
            if approved is None:
                logger.info("policy_ficha_draft_skipped page=%s lang=%s reason=sin_aprobada", page, lang)
                return "sin_aprobada"
            if approved["source_content_sha256"] == new_sha:
                return "al_dia"                      # lo normal: la pagina no cambio
            if await conn.fetchval(Q_ALREADY, store, page, lang, new_sha, approved["approved_since"]):
                return "ya_tratada"
            # Bloqueo consultivo de SESION en esta conexion: solo una instancia llama al modelo por pagina.
            if not await conn.fetchval("SELECT pg_try_advisory_lock($1)", _lock_key(page, lang)):
                return "bloqueada"
            try:
                # Se vuelve a mirar con el bloqueo puesto (otra instancia pudo terminar justo antes)
                if await conn.fetchval(Q_ALREADY, store, page, lang, new_sha, approved["approved_since"]):
                    return "ya_tratada"
                if await conn.fetchval(Q_CALLS_TODAY, store) >= daily_cap():
                    logger.warning("policy_ficha_draft_skipped page=%s lang=%s reason=tope_diario", page, lang)
                    return "tope"
                outcome = await _draft_and_store(conn, call, store, page, lang, text, title, new_sha,
                                                 approved, notices)
            finally:
                await conn.fetchval("SELECT pg_advisory_unlock($1)", _lock_key(page, lang))
        # R-67: la conexion y el bloqueo de la pagina ya estan sueltos; el aviso puede esperar sin ocupar nada
        for notice in notices:
            await _announce(pool, notice)
        return outcome
    except asyncio.CancelledError:
        raise
    except Exception as error:  # noqa: BLE001
        logger.warning("policy_ficha_draft_error stage=reconcile page=%s lang=%s error=%s", page, lang,
                       type(error).__name__)
        return "error"


async def _draft_and_store(conn: Any, call: ModelCall, store: str, page: str, lang: str, text: str,
                           title: Optional[str], new_sha: str, approved: Any,
                           notices: Optional[list] = None) -> str:
    """
    Pide el borrador, lo ancla, lo comprueba y guarda la fila (propuesta o fallida).
    R-67: el aviso de una propuesta NO se escribe aqui (esta conexion tiene puesto el bloqueo de la pagina): se anade
    a `notices` y reconcile_page() lo escribe con _announce() despues de soltar la conexion. Sin lista (uso directo),
    se escribe al momento como antes.
    """
    approved_ficha = _parse_json(approved["ficha"])
    approved_core = {k: approved_ficha.get(k) for k in px.FIELD_SPECS[page]}
    # Version anterior de la pagina (el ancla). Solo vale si su sha es el de la ficha aprobada.
    old_text = await conn.fetchval(Q_OLD_TEXT, page, lang, approved["source_content_sha256"])
    anchored = bool(old_text) and content_sha256(old_text) == approved["source_content_sha256"]

    raw, meta = await call(px.system_prompt(page), px.user_prompt(lang, text), px.build_json_schema(page), page)
    if raw is None:
        # Sin respuesta (red, tiempo, error del proveedor): NO se guarda nada, se reintenta en el siguiente ciclo
        # (el tope diario cuenta filas, asi que estos reintentos estan limitados por el intervalo, no por el tope).
        logger.warning("policy_ficha_draft_error stage=model page=%s lang=%s error=%s", page, lang,
                       meta.get("error"))
        return "sin_respuesta"
    try:
        model_core = json.loads(raw)
    except ValueError:
        model_core = None
    if anchored:
        result = px.build_draft(page, approved_core, old_text, text, model_core)
        origin = (px.anchor_draft(page, approved_core, old_text, text, model_core)[1]
                  if isinstance(model_core, dict) else {})
    else:
        result = px.check_extraction(page, model_core, text) if isinstance(model_core, dict) else \
            px.CheckResult(False, ["C1 la respuesta no es un objeto JSON"])
        origin = {}
    meta.update({"prompt_sha256": px.PROMPT_SHA256, "anchor": "pagina_anterior" if anchored else "sin_ancla"})
    checks = {"ok": result.ok, "errors": result.errors, "warnings": result.warnings, "facts": result.facts}
    handle = approved_ficha.get("page_handle")
    page_title = title or approved_ficha.get("page_title")
    extraction = f"borrador {model_name()} prompt {px.PROMPT_SHA256[:12]} ({meta['anchor']})"

    version = await conn.fetchval(Q_NEXT_VERSION, store, page, lang)
    if result.ok:
        ficha = px.build_ficha(page, lang, store, result.core, text, page_title, handle, extraction)
        diff = px.diff_fichas(approved_ficha, ficha, page)
        token = secrets.token_urlsafe(32)
        expires = dt.datetime.now(dt.timezone.utc) + TOKEN_TTL
        try:
            async with conn.transaction():
                await conn.execute(Q_SUPERSEDE_PENDING, store, page, lang, f"v{version}")
                row_id = await conn.fetchval(Q_INSERT, store, page, lang, version, "propuesta", _jsonb(ficha),
                                             new_sha, _jsonb(meta), _jsonb(checks), _jsonb(diff), _jsonb(origin),
                                             token_sha256(token), expires, None)
        except Exception as error:  # noqa: BLE001 -- p. ej. UniqueViolation: otra instancia ya la guardo
            if "Unique" in type(error).__name__:
                return "otra_instancia"
            raise
        notice = {"id": row_id, "page": page, "lang": lang, "changes": len(diff), "anchor": meta["anchor"],
                  "link": _review_link(row_id, token)}
        if notices is None:
            _log_proposed(notice, 0.0)
        else:
            notices.append(notice)
        return "propuesta"
    # Borrador que no paso las comprobaciones: se guarda como 'fallida' (con sus errores) para no repetirlo
    try:
        row_id = await conn.fetchval(Q_INSERT, store, page, lang, version, "fallida",
                                     _jsonb({"respuesta": model_core if isinstance(model_core, dict) else raw}),
                                     new_sha, _jsonb(meta), _jsonb(checks), None, None, None, None,
                                     "borrador rechazado por las comprobaciones")
    except Exception as error:  # noqa: BLE001
        if "Unique" in type(error).__name__:
            return "otra_instancia"
        raise
    logger.warning("policy_ficha_draft_rejected id=%s page=%s lang=%s errors=%d", row_id, page, lang,
                   len(result.errors))
    return "fallida"


def _log_proposed(notice: Dict[str, Any], waited_s: float) -> None:
    """El aviso que lee la alerta de email (extractores page, lang, changes y link: no cambiar sus nombres)."""
    logger.warning("policy_ficha_proposed id=%s page=%s lang=%s changes=%d anchor=%s notice_wait_s=%d link=%s",
                   notice["id"], notice["page"], notice["lang"], notice["changes"], notice["anchor"],
                   int(round(waited_s)), notice["link"])


async def _announce(pool: Any, notice: Dict[str, Any]) -> float:
    """
    R-67: escribe el aviso de una propuesta cuando hayan pasado notice_gap_s() segundos desde el ULTIMO aviso de
    cualquier instancia. Devuelve los segundos esperados.

    Cada intento: transaccion corta con pg_advisory_xact_lock (global; se suelta al terminar la transaccion) ->
    lee la hora del ultimo aviso y la hora actual (reloj de PostgreSQL, el mismo para todas las instancias) ->
    si ya paso la distancia, marca draft_meta.notified_at y escribe el aviso; si no, termina la transaccion
    (soltando conexion y bloqueo) y espera lo que falta. Asi dos instancias nunca avisan a menos de la distancia
    y ninguna conexion queda ocupada mientras se espera.

    Nunca lanza (salvo la cancelacion): ante un error de base de datos escribe el aviso igualmente (mejor un aviso
    que ninguno) y lo registra; tras NOTICE_MAX_ATTEMPTS esperas, tambien.
    """
    gap = notice_gap_s()
    waited = 0.0
    for _attempt in range(NOTICE_MAX_ATTEMPTS):
        remaining = 0.0
        try:
            async with pool.acquire() as conn:
                async with conn.transaction():
                    await conn.execute("SELECT pg_advisory_xact_lock($1)", _NOTICE_LOCK)
                    row = await conn.fetchrow(Q_LAST_NOTICE)
                    since = (row["now"] - row["last"]).total_seconds() if row and row["last"] else None
                    if gap <= 0 or since is None or since >= gap:
                        await conn.execute(Q_MARK_NOTICE, notice["id"])
                        _log_proposed(notice, waited)
                        return waited
                    remaining = gap - since
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 -- nunca se pierde el aviso por un fallo de base de datos
            logger.warning("policy_ficha_draft_error stage=notice page=%s lang=%s error=%s", notice["page"],
                           notice["lang"], type(error).__name__)
            _log_proposed(notice, waited)
            return waited
        await asyncio.sleep(remaining)
        waited += remaining
    logger.warning("policy_ficha_draft_error stage=notice page=%s lang=%s error=demasiadas_esperas",
                   notice["page"], notice["lang"])
    _log_proposed(notice, waited)
    return waited


def _review_link(row_id: Any, token: str) -> str:
    """Enlace de la pagina de revision. Sin POLICY_REVIEW_BASE_URL, ruta relativa (el email la mostrara asi)."""
    base = review_base_url() or ""
    return f"{base}/policy-fichas/review/{row_id}?t={token}"


async def reconcile_all(pool: Any, page_text: PageText, call: ModelCall = openrouter_call,
                        store: Optional[str] = None) -> Dict[Tuple[str, str], str]:
    """Reconcilia las 6 paginas e idiomas. Nunca lanza excepciones (salvo la cancelacion)."""
    results = {}
    for page in px.PAGES:
        for lang in LANGS:
            results[(page, lang)] = await reconcile_page(pool, page_text, call, page, lang, store)
    return results


_STATE: Dict[str, Any] = {"loop": None}


def _raise_if_cancel_requested() -> None:
    """Igual que en policy_facts_store: termina si alguien pidio cancelar y la CancelledError se perdio."""
    task = asyncio.current_task()
    cancelling = getattr(task, "cancelling", None)
    if cancelling is not None and cancelling() > 0:
        raise asyncio.CancelledError()


async def _loop(pool_resolver: Callable[[], Any], page_text: PageText) -> None:
    """Temporizador: espera un intervalo (la sincronizacion de paginas arranca a la vez) y reconcilia; repite."""
    while True:
        await asyncio.sleep(interval_s())
        try:
            pool = pool_resolver()
            if pool is not None:
                await reconcile_all(pool, page_text)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001
            logger.warning("policy_ficha_draft_error stage=loop page=- lang=- error=%s", type(error).__name__)
        _raise_if_cancel_requested()


def ensure_loop(pool_resolver: Callable[[], Any], page_text: PageText) -> Optional["asyncio.Task"]:
    """Arranca el temporizador si el interruptor esta encendido y no hay uno vivo. NUNCA lanza excepciones."""
    try:
        if not enabled():
            return None
        task = _STATE.get("loop")
        if task is not None and not task.done():
            return task
        _STATE["loop"] = asyncio.get_running_loop().create_task(_loop(pool_resolver, page_text))
        return _STATE["loop"]
    except Exception as error:  # noqa: BLE001
        logger.warning("policy_ficha_draft_error stage=start page=- lang=- error=%s", type(error).__name__)
        return None


def reset_state() -> None:
    """Solo para pruebas: cancela el temporizador."""
    task = _STATE.get("loop")
    if task is not None and not task.done():
        task.cancel()
    _STATE["loop"] = None


# ── Revision y decision (las usa policy_review_router) ───────────────────────────────────────────────────────────
Q_REVIEW_ROW = """
    SELECT id, store, page, lang, version, status, origin, ficha, source_content_sha256, diff, origin_map, checks,
           draft_meta, review_token_sha256, review_token_expires_at, decided_at, decided_by, created_at
    FROM policy_fichas WHERE id = $1
"""
Q_PAGE_TEXT_BY_SHA = """
    SELECT content FROM (
        SELECT c.content AS content, c.content_hash AS h FROM kb_contents c
        WHERE c.sub_intent = $1 AND c.language = $2
        UNION ALL
        SELECT v.content, v.content_hash FROM kb_content_versions v JOIN kb_contents c ON c.id = v.kb_content_id
        WHERE c.sub_intent = $1 AND c.language = $2
    ) t WHERE h = $3 LIMIT 1
"""


def _token_ok(row: Any, token: Optional[str]) -> Optional[str]:
    """None si el token vale para esta fila; si no, el motivo (texto para la persona)."""
    import hmac
    if not token or not row["review_token_sha256"]:
        return "enlace no válido"
    if not hmac.compare_digest(row["review_token_sha256"], token_sha256(token)):
        return "enlace no válido"
    if row["decided_at"] is not None:
        return "esta propuesta ya se decidió"
    expires = row["review_token_expires_at"]
    if expires is None or expires <= dt.datetime.now(dt.timezone.utc):
        return "el enlace caducó"
    return None


def _uuid(value: str) -> Optional[str]:
    import uuid
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError):
        return None


async def load_review(pool: Any, row_id: str, token: Optional[str]) -> Tuple[int, Dict[str, Any]]:
    """
    Datos para la pagina de revision. Devuelve (codigo HTTP, datos). Un GET nunca cambia nada.
    datos: {"error": motivo} o {"row", "approved", "old_lines", "new_lines"} (lineas de la pagina para mostrar
    que cambio).
    """
    rid = _uuid(row_id)
    if rid is None:
        return 404, {"error": "propuesta no encontrada"}
    async with pool.acquire() as conn:
        row = await conn.fetchrow(Q_REVIEW_ROW, rid)
        if row is None or row["origin"] != "extractor":
            return 404, {"error": "propuesta no encontrada"}
        reason = _token_ok(row, token)
        if reason and reason != "esta propuesta ya se decidió":
            return 403, {"error": reason}
        approved = await conn.fetchrow(Q_APPROVED, row["store"], row["page"], row["lang"])
        new_text = await conn.fetchval(Q_PAGE_TEXT_BY_SHA, row["page"], row["lang"], row["source_content_sha256"])
        old_text = None
        if approved is not None:
            old_text = await conn.fetchval(Q_PAGE_TEXT_BY_SHA, row["page"], row["lang"],
                                           approved["source_content_sha256"])
    return 200, {"row": row, "approved": approved, "decided": reason == "esta propuesta ya se decidió",
                 "old_lines": px._bare_lines(old_text) if old_text else None,
                 "new_lines": px._bare_lines(new_text) if new_text else None}


async def decide(pool: Any, row_id: str, token: Optional[str], action: str, page_text: PageText,
                 decided_by: str = "email") -> Tuple[int, str]:
    """
    Aprueba o rechaza una propuesta. Devuelve (codigo HTTP, mensaje para la persona).
    Aprobar exige, con la fila bloqueada (FOR UPDATE): token valido y sin usar, estado 'propuesta', que la pagina
    que sirve AHORA la base de conocimiento tenga la huella de la propuesta y que verify_ficha no encuentre nada.
    En una transaccion: la aprobada anterior pasa a 'sustituida' y la propuesta a 'aprobada'. Las instancias la
    cargan en su siguiente refresco (<= 5 min, 5.1).
    """
    if action not in ("aprobar", "rechazar"):
        return 400, "acción no válida"
    rid = _uuid(row_id)
    if rid is None:
        return 404, "propuesta no encontrada"
    current_text = None
    if action == "aprobar":
        # Fuera de la transaccion: la pagina de hoy (la misma que usa la guarda del chat)
        row_peek = None
        async with pool.acquire() as conn:
            row_peek = await conn.fetchrow("SELECT page, lang FROM policy_fichas WHERE id = $1", rid)
        if row_peek is None:
            return 404, "propuesta no encontrada"
        current_text, _title = await page_text(row_peek["page"], row_peek["lang"])
    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(Q_REVIEW_ROW + " FOR UPDATE", rid)
            if row is None or row["origin"] != "extractor":
                return 404, "propuesta no encontrada"
            reason = _token_ok(row, token)
            if reason:
                return 403, reason
            if row["status"] != "propuesta":
                return 409, f"esta propuesta ya no está pendiente (estado: {row['status']})"
            now = dt.datetime.now(dt.timezone.utc)
            if action == "rechazar":
                await conn.execute("""
                    UPDATE policy_fichas SET status = 'rechazada', decided_at = $2, decided_by = $3,
                           review_token_expires_at = $2
                    WHERE id = $1""", rid, now, decided_by)
                logger.warning("policy_ficha_decided id=%s page=%s lang=%s decision=rechazada", rid, row["page"],
                               row["lang"])
                return 200, "Propuesta rechazada. La ficha aprobada no cambia; el chat sigue sin dar datos de esta página hasta que haya una ficha válida."
            ficha = _parse_json(row["ficha"])
            if not current_text or content_sha256(current_text) != row["source_content_sha256"]:
                return 409, "La página volvió a cambiar desde esta propuesta: no se aprueba. Llegará otra propuesta."
            if verify_ficha(ficha, current_text):
                return 409, "La ficha no pasa la comprobación contra la página actual: no se aprueba."
            await conn.execute("""
                UPDATE policy_fichas SET status = 'sustituida', note = COALESCE(note || ' | ', '') || $4
                WHERE store = $1 AND page = $2 AND lang = $3 AND status = 'aprobada'""",
                               row["store"], row["page"], row["lang"], f"sustituida por v{row['version']}")
            await conn.execute("""
                UPDATE policy_fichas SET status = 'aprobada', approved_at = $2, approved_by = $3, decided_at = $2,
                       decided_by = $3, review_token_expires_at = $2
                WHERE id = $1""", rid, now, decided_by)
    logger.warning("policy_ficha_decided id=%s page=%s lang=%s decision=aprobada", rid, row["page"], row["lang"])
    return 200, "Propuesta aprobada. El chat usará la ficha nueva en menos de 5 minutos."


# ── Texto de la pagina AHORA (el de la base de conocimiento, sin cache ni caida a otro idioma) ───────────────────
Q_CURRENT_PAGE = """
    SELECT content, title FROM kb_contents
    WHERE sub_intent = $1 AND language = $2 AND COALESCE(category, 'general') = 'general'
"""


def db_page_text(pool_resolver: Callable[[], Any]) -> PageText:
    """
    Funcion (pagina, idioma) -> (texto, titulo) que lee kb_contents directamente. Es el mismo texto que sirve la
    base de conocimiento (KBAnswer.answer = kb_contents.content [V, kb_models.kb_content_to_answer]) pero sin la
    cache ni la caida al espanol: un borrador en ingles nunca se escribe con el texto en espanol.
    """
    async def _read(page: str, lang: str) -> Tuple[Optional[str], Optional[str]]:
        pool = pool_resolver()
        if pool is None:
            return None, None
        async with pool.acquire() as conn:
            row = await conn.fetchrow(Q_CURRENT_PAGE, page, lang)
        return (row["content"], row["title"]) if row else (None, None)
    return _read
