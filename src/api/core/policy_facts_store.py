"""
Fase 5.1: fichas de politica en PostgreSQL (tabla policy_fichas) -- LECTURA
============================================================================

Que resuelve
------------
Las FICHAS (los datos exactos de envios y devoluciones que escribe el chat: precios, plazos, zonas...) estaban solo
en un JSON dentro de la imagen (policy_facts_data/<tienda>.json); cambiarlas exigia un despliegue.
Decision [Y 16/12]: las fichas APROBADAS viven en la base de datos, con historial, y se usan sin desplegar.
Este modulo es la parte de LECTURA. Proponer y aprobar fichas: fases 5.2 y 5.3.

Diseno [Y 18/12]: "fallar cerrado" -- mejor menos detalle que un dato obsoleto
-------------------------------------------------------------------------------
1. COPIA EN MEMORIA. combined_policy_answer.load_policy_facts() es SINCRONA y esta en pleno camino de la respuesta:
   nunca consulta la base de datos. Devuelve la copia en memoria de las fichas aprobadas.
2. TEMPORIZADOR EN SEGUNDO PLANO. Una tarea asyncio por proceso relee las fichas aprobadas al arrancar y despues
   cada POLICY_FACTS_DB_REFRESH_S segundos (300 = 5 min), haya preguntas o no (el servicio factura por instancia:
   la CPU sigue disponible entre peticiones). Mismo ritmo que la sincronizacion de paginas con Shopify (5 min).
3. CADUCIDAD. Si pasan POLICY_FACTS_DB_MAX_AGE_S segundos (660 = 11 min) sin una lectura CORRECTA, la copia deja de
   usarse y no hay fichas: el chat responde sin datos de fichas (las notas de politica no salen y el parrafo de la
   ruta de productos se queda en "mas detalles en la pagina..."). 11 min = dos refrescos + 1 min: se tolera UN
   refresco fallido (un corte puntual); dos seguidos ya son una caida. La caducidad nunca es menor que el refresco
   + 60 s (si no, la copia caducaria antes de cada lectura y el chat perderia los datos con la base de datos sana).
4. SIN RESERVA EN EL JSON con el interruptor encendido: en cuanto se aprueba una ficha nueva, el JSON queda mas
   viejo que la base de datos y podria devolver justo el error corregido. El JSON se queda para la carga inicial
   (scripts/f51_cargar_fichas.py) y para volver atras apagando el interruptor.
5. La guarda de siempre no cambia: una ficha solo da datos si su sha256 coincide con el del texto de la pagina que
   sirve AHORA la base de conocimiento (combined_policy_answer / policy_facts.verify_ficha).

Garantias
---------
- Interruptor POLICY_FACTS_FROM_DB (apagado si falta): apagado = exactamente lo de antes (solo el JSON).
- NUNCA lanza excepciones hacia quien llama, y el temporizador nunca muere por un error (lo registra y sigue).
- Como mucho UN temporizador por proceso.
- Una fila solo se usa si es coherente (misma pagina, idioma, tienda y sha dentro de la ficha que en sus columnas,
  esquema 'policy_facts/1', sha de 64 caracteres). Las incoherentes se descartan una a una.
- Logs con token fijo y sin contenido de las fichas:
    policy_facts_db_loaded  rows= valid= store=      (lectura correcta)
    policy_facts_db_invalid page= lang= reason=      (fila descartada)
    policy_facts_db_error   stage= error=            (fallo de consulta, tiempo, pool, temporizador)
    policy_facts_db_expired age_s=                   (la copia caduco: sin fichas; una vez por caducidad)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Any, Callable, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

SWITCH_ENV = "POLICY_FACTS_FROM_DB"
REFRESH_ENV = "POLICY_FACTS_DB_REFRESH_S"
MAX_AGE_ENV = "POLICY_FACTS_DB_MAX_AGE_S"
TIMEOUT_ENV = "POLICY_FACTS_DB_TIMEOUT_S"
STORE_ENV = "POLICY_FACTS_STORE"
DEFAULT_STORE = "ai-shoppings"
SCHEMA = "policy_facts/1"

DEFAULT_REFRESH_S = 300.0      # 5 min [Y 18/12]
DEFAULT_MAX_AGE_S = 660.0      # 11 min = 2 refrescos + 60 s [Y 18/12]
MIN_REFRESH_S = 60.0
MAX_AGE_MARGIN_S = 60.0        # la caducidad nunca es menor que refresco + 60 s

# Consulta del servicio: SOLO las fichas aprobadas de la tienda (indice idx_policy_fichas_estado)
QUERY_APPROVED = (
    "SELECT page, lang, version, store, source_content_sha256, ficha "
    "FROM policy_fichas WHERE store = $1 AND status = 'aprobada'"
)

Key = Tuple[str, str]

# Estado del proceso (memoria, por instancia)
_STATE: Dict[str, Any] = {
    "snapshot": None,      # Dict[Key, dict] de la ultima lectura correcta, o None si nunca la hubo
    "loaded_at": None,     # time.monotonic() de esa lectura
    "versions": {},        # Key -> version (diagnostico)
    "loop": None,          # tarea del temporizador
    "last_error": None,    # nombre del ultimo error (diagnostico)
    "expired_logged": False,
}


def _env_float(name: str, default: float, minimum: float) -> float:
    """Variable numerica con minimo; si falta o no es un numero, el valor por defecto."""
    try:
        value = float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default
    return max(minimum, value)


def db_enabled() -> bool:
    """Interruptor POLICY_FACTS_FROM_DB: solo 'true' (sin distinguir mayusculas) lo enciende."""
    return os.environ.get(SWITCH_ENV, "").strip().lower() == "true"


def refresh_interval_s() -> float:
    return _env_float(REFRESH_ENV, DEFAULT_REFRESH_S, MIN_REFRESH_S)


def max_age_s() -> float:
    """Caducidad: nunca menor que el refresco + 60 s (ver punto 3 del diseno)."""
    return max(_env_float(MAX_AGE_ENV, DEFAULT_MAX_AGE_S, 0.0), refresh_interval_s() + MAX_AGE_MARGIN_S)


def query_timeout_s() -> float:
    return _env_float(TIMEOUT_ENV, 3.0, 0.5)


def store_name() -> str:
    return (os.environ.get(STORE_ENV) or DEFAULT_STORE).strip()


def reset_state() -> None:
    """Solo para pruebas: olvida la copia y cancela el temporizador."""
    loop_task = _STATE.get("loop")
    if loop_task is not None and not loop_task.done():
        loop_task.cancel()
    _STATE.update({"snapshot": None, "loaded_at": None, "versions": {}, "loop": None, "last_error": None,
                   "expired_logged": False})


def _age_s() -> Optional[float]:
    loaded_at = _STATE.get("loaded_at")
    return None if loaded_at is None else time.monotonic() - loaded_at


def status() -> Dict[str, Any]:
    """Estado para diagnostico y pruebas (sin datos de las fichas)."""
    age = _age_s()
    loop_task = _STATE.get("loop")
    return {
        "enabled": db_enabled(),
        "loaded": _STATE.get("snapshot") is not None,
        "count": len(_STATE.get("snapshot") or {}),
        "age_s": None if age is None else round(age, 1),
        "expired": age is None or age > max_age_s(),
        "versions": {f"{p}:{l}": v for (p, l), v in (_STATE.get("versions") or {}).items()},
        "last_error": _STATE.get("last_error"),
        "loop_running": loop_task is not None and not loop_task.done(),
        "refresh_s": refresh_interval_s(),
        "max_age_s": max_age_s(),
    }


def _parse_ficha(raw: Any) -> Any:
    """asyncpg devuelve JSONB como texto si no hay codec; con codec, ya como dict."""
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    if isinstance(raw, str):
        return json.loads(raw)
    return raw


def _invalid_reason(row: Any, ficha: Any, store: str) -> Optional[str]:
    """Motivo por el que una fila NO se puede usar, o None si es coherente."""
    if not isinstance(ficha, dict):
        return "no_es_objeto"
    if ficha.get("schema") != SCHEMA:
        return "esquema"
    if ficha.get("page") != row["page"] or ficha.get("lang") != row["lang"]:
        return "pagina_o_idioma"
    if ficha.get("store") != store or row["store"] != store:
        return "tienda"
    sha = ficha.get("source_content_sha256")
    if not isinstance(sha, str) or len(sha) != 64 or sha != row["source_content_sha256"]:
        return "sha"
    return None


async def refresh(pool: Any, store: Optional[str] = None) -> Optional[int]:
    """
    Lee las fichas aprobadas y sustituye la copia. Devuelve cuantas filas validas quedaron, o None si la lectura
    fallo (la copia anterior se conserva y SIGUE ENVEJECIENDO: si no hay otra lectura correcta, caduca).
    NUNCA lanza excepciones (salvo la cancelacion de la tarea).
    """
    store = store or store_name()
    try:
        if pool is None:
            raise RuntimeError("sin_pool")
        async with pool.acquire() as conn:
            # asyncio.timeout y NO asyncio.wait_for: en Python 3.11 (el de produccion) wait_for puede TRAGARSE una
            # cancelacion que llega justo cuando la consulta termina (corregido en 3.12); la tarea seguiria viva.
            # Con timeout, al agotarse el tiempo se lanza TimeoutError (como antes) y la cancelacion se respeta.
            async with asyncio.timeout(query_timeout_s()):
                rows = await conn.fetch(QUERY_APPROVED, store)
    except asyncio.CancelledError:
        raise
    except Exception as error:  # noqa: BLE001 -- base de datos caida, tiempo agotado, tabla inexistente...
        _STATE["last_error"] = type(error).__name__
        logger.warning("policy_facts_db_error stage=query error=%s", type(error).__name__)
        return None

    new_snapshot: Dict[Key, dict] = {}
    versions: Dict[Key, int] = {}
    for row in rows:
        try:
            ficha = _parse_ficha(row["ficha"])
            reason = _invalid_reason(row, ficha, store)
        except Exception as error:  # noqa: BLE001 -- JSON roto en una fila: se descarta solo esa
            reason = "json_" + type(error).__name__
        if reason:
            logger.warning("policy_facts_db_invalid page=%s lang=%s reason=%s", row["page"], row["lang"], reason)
            continue
        key = (row["page"], row["lang"])
        new_snapshot[key] = ficha
        versions[key] = int(row["version"])

    _STATE.update({"snapshot": new_snapshot, "loaded_at": time.monotonic(), "versions": versions,
                   "last_error": None, "expired_logged": False})
    logger.info("policy_facts_db_loaded rows=%d valid=%d store=%s", len(rows), len(new_snapshot), store)
    return len(new_snapshot)


def _raise_if_cancel_requested() -> None:
    """
    Guarda frente a cancelaciones perdidas: si alguien pidio cancelar esta tarea (Task.cancelling() > 0, Python
    3.11+) pero la CancelledError no llego (p. ej. la trago una libreria), termina aqui igualmente.
    Sin esto, una tarea cancelada podia seguir viva y quedarse en su espera de 5 min (bloqueaba el apagado).
    """
    task = asyncio.current_task()
    cancelling = getattr(task, "cancelling", None)
    if cancelling is not None and cancelling() > 0:
        raise asyncio.CancelledError()


async def _refresh_loop(pool_resolver: Callable[[], Any]) -> None:
    """Temporizador: lee al arrancar y despues cada refresh_interval_s(). Nunca muere por un error; SI por una
    cancelacion (apagado del servicio), aunque llegue en mitad de una lectura."""
    while True:
        try:
            await refresh(pool_resolver())
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 -- p. ej. el resolvedor del pool falla: se registra y se sigue
            _STATE["last_error"] = type(error).__name__
            logger.warning("policy_facts_db_error stage=loop error=%s", type(error).__name__)
        _raise_if_cancel_requested()
        await asyncio.sleep(refresh_interval_s())


def ensure_refresh_loop(pool_resolver: Callable[[], Any]) -> Optional["asyncio.Task"]:
    """
    Arranca el temporizador si el interruptor esta encendido y no hay uno vivo. Lo llama el arranque del servicio
    (main_unified_redis, junto a la sincronizacion de la base de conocimiento) y, como respaldo, load_policy_facts
    (por si el arranque no lo hizo). Sin bucle asyncio en marcha no hace nada. NUNCA lanza excepciones.
    Devuelve la tarea (nueva o existente) o None.
    """
    try:
        if not db_enabled():
            return None
        loop_task = _STATE.get("loop")
        if loop_task is not None and not loop_task.done():
            return loop_task
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            return None
        _STATE["loop"] = running.create_task(_refresh_loop(pool_resolver))
        return _STATE["loop"]
    except Exception as error:  # noqa: BLE001
        _STATE["last_error"] = type(error).__name__
        logger.warning("policy_facts_db_error stage=start error=%s", type(error).__name__)
        return None


def effective_facts() -> Dict[Key, dict]:
    """
    Fichas que se usan con el interruptor ENCENDIDO: la copia de la base de datos si tiene como mucho
    max_age_s() segundos; si caduco o nunca hubo una lectura correcta, NINGUNA ficha ({}: fallar cerrado).
    Nunca el JSON (punto 4 del diseno). No consulta nada.
    """
    snap = _STATE.get("snapshot")
    age = _age_s()
    if snap is None or age is None:
        return {}
    if age > max_age_s():
        if not _STATE.get("expired_logged"):
            _STATE["expired_logged"] = True
            logger.warning("policy_facts_db_expired age_s=%d", int(age))
        return {}
    return dict(snap)
