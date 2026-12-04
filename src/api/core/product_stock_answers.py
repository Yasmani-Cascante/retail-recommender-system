"""
R-40 (02-04/12/2026): consulta del stock por talla para la frase de stock
=========================================================================

Historia
--------
- v1 (02/12): el stock de los productos mostrados se ponia en el prompt del redactor (gpt-4o-mini) y este
  redactaba la respuesta. Fase A (03/12, DCT 7.55): 5-7 % de afirmaciones falsas con el dato correcto delante.
- v2 (04/12, DCT 7.57): la frase de stock la escribe el CODIGO (`core/stock_sentence.py`); el LLM no recibe
  stock. Este modulo solo CONSULTA el dato: titulo y stock por talla de los productos que pueden ser objeto de
  la pregunta (los mostrados en este turno, los de los 3 turnos anteriores y el producto en contexto).

Que hace
--------
`fetch_products_stock`: para cada producto, primero la cache Redis (`mcp:product:stock:v2:{id}`, 120 s); los
que faltan, con UNA consulta GraphQL (`ShopifyIntegration.get_products_stock_by_ids`) con limite de tiempo.
Nunca lanza: ante cualquier fallo devuelve lo que tenga (o nada) y la frase dira "no puedo confirmarlo".

Garantias
---------
- El texto del cliente no se escribe en los logs.
- La cache de stock es corta (120 s) porque el stock cambia con cada compra.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

logger = logging.getLogger(__name__)

# ─── Parametros ──────────────────────────────────────────────────────────────────
MAX_PRODUCTS = 32                # 8 de este turno + 3 turnos x 8 (D3 [Y 04/12]); limite de coste GraphQL
DEFAULT_CACHE_TTL_S = 120        # el stock cambia con las compras: cache corta
DEFAULT_FETCH_TIMEOUT_S = 3.0    # consulta Shopify warm ~200-800 ms; 3 s de techo
CACHE_KEY_PREFIX = "mcp:product:stock:v2:"   # v2: guarda {"title", "inventory"} (v1 guardaba solo el inventario)


def stock_cache_ttl_s() -> int:
    """PRODUCT_STOCK_CACHE_TTL_S (por defecto 120 s; minimo 10 s)."""
    try:
        return max(10, int(os.environ.get("PRODUCT_STOCK_CACHE_TTL_S", DEFAULT_CACHE_TTL_S)))
    except (TypeError, ValueError):
        return DEFAULT_CACHE_TTL_S


@dataclass
class StockFetch:
    """Resultado de la consulta (para la frase y para el log)."""
    products: Dict[str, Dict[str, Any]] = field(default_factory=dict)  # pid -> {"title": str, "inventory": {talla: uds}}
    requested: int = 0          # productos pedidos (hasta MAX_PRODUCTS)
    cache_hits: int = 0         # servidos desde Redis
    fetched: int = 0            # pedidos a Shopify
    elapsed_ms: float = 0.0
    error: Optional[str] = None

    @property
    def stock(self) -> Dict[str, Dict[str, int]]:
        """{pid: inventario} solo de los productos CON dato (vacio = sin datos)."""
        return {pid: p["inventory"] for pid, p in self.products.items() if p.get("inventory")}


def unique_ids(product_ids: Iterable[Any]) -> List[str]:
    """IDs numericos de Shopify, en orden, sin repetir, hasta MAX_PRODUCTS."""
    ids: List[str] = []
    for pid in product_ids or []:
        pid = str(pid or "").strip()
        if pid.isdigit() and pid not in ids:
            ids.append(pid)
        if len(ids) >= MAX_PRODUCTS:
            break
    return ids


def _valid_entry(entry: Any) -> bool:
    return isinstance(entry, dict) and isinstance(entry.get("title"), str) and isinstance(entry.get("inventory"), dict)


async def fetch_products_stock(
    product_ids: Iterable[Any],
    shopify_client: Any,
    redis_client: Any = None,
    timeout_s: float = DEFAULT_FETCH_TIMEOUT_S,
) -> StockFetch:
    """
    Titulo y stock por talla de los productos indicados. NUNCA lanza.

    1. Redis `mcp:product:stock:v2:{id}` (JSON {"title", "inventory"}) para cada producto.
    2. Los que faltan: una consulta `get_products_stock_by_ids` con limite de tiempo.
    3. Lo obtenido de Shopify se guarda en Redis con TTL corto (PRODUCT_STOCK_CACHE_TTL_S).
    """
    started = time.perf_counter()
    result = StockFetch()
    try:
        ids = unique_ids(product_ids)
        result.requested = len(ids)
        if not ids:
            return result

        missing: List[str] = []
        for pid in ids:
            if redis_client is None:
                missing.append(pid)
                continue
            try:
                raw = await redis_client.get(f"{CACHE_KEY_PREFIX}{pid}")
                entry = json.loads(raw) if raw else None
                if _valid_entry(entry):
                    result.products[pid] = {"title": entry["title"],
                                            "inventory": {str(k): int(v) for k, v in entry["inventory"].items()}}
                    result.cache_hits += 1
                    continue
            except Exception:   # cache rota o Redis caido: se pide a Shopify
                pass
            missing.append(pid)

        if missing and shopify_client is not None and hasattr(shopify_client, "get_products_stock_by_ids"):
            result.fetched = len(missing)
            fetched = await asyncio.wait_for(
                shopify_client.get_products_stock_by_ids(missing), timeout=timeout_s
            )
            ttl = stock_cache_ttl_s()
            for pid, entry in (fetched or {}).items():
                if not _valid_entry(entry):
                    continue
                result.products[str(pid)] = entry
                if redis_client is not None:
                    try:
                        await redis_client.set(f"{CACHE_KEY_PREFIX}{pid}", json.dumps(entry), ttl=ttl)
                    except Exception:
                        pass
    except asyncio.TimeoutError:
        result.error = "timeout"
    except Exception as e:   # pragma: no cover - defensa
        result.error = type(e).__name__
    finally:
        result.elapsed_ms = (time.perf_counter() - started) * 1000
    return result


def stock_log_line(asked_sizes, fetch: StockFetch, resolution_kind: str, resolution_reason: str,
                   named: int, sentence_chars: int) -> str:
    """Linea de log de R-40 (sin texto del cliente)."""
    return (
        f"product_stock_answer asked_sizes={','.join(asked_sizes) or '-'} products={fetch.requested} "
        f"with_data={len(fetch.stock)} cache_hits={fetch.cache_hits} fetched={fetch.fetched} "
        f"ms={fetch.elapsed_ms:.0f} error={fetch.error or '-'} resolution={resolution_kind} "
        f"named={named} reason={resolution_reason.replace(' ', '_')} sentence_chars={sentence_chars}"
    )
