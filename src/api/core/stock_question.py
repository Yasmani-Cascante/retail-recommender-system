"""
R-40 (02/12/2026): ¿la consulta del cliente pregunta por TALLAS o DISPONIBILIDAD?
==============================================================================

Para que sirve
--------------
La rama de productos del chat solo responde con el stock real por talla cuando el
cliente lo pregunta ("¿tienen el vestido Kika rojo en M?", "what sizes do you have for
the black heels?", "il vous reste des escarpins en 38 ?"). En el resto de consultas no
cambia nada: ni latencia, ni prompt, ni coste. Este modulo decide, de forma
DETERMINISTA y sin red, si la consulta es una de esas, y extrae las tallas que menciona.

Por que reglas y no un modelo
-----------------------------
- Coste y latencia cero: se ejecuta en cada respuesta de productos.
- Si falla, el resultado es el comportamiento de antes de R-40 (respuesta sin stock), no
  una respuesta incorrecta. Un falso positivo solo anade al prompt un bloque con datos
  reales: el redactor tiene instruccion de usarlo solo si se pregunto.
- Medido en el prototipo (DCT 7.52): 40/42 en el grupo "¿tienen X en talla/color Y?" del
  conjunto independiente de R-38. Los dos fallos ("talles", rioplatense, y un "hay ...?"
  sin talla) se tratan aqui: "talles" se anade; "hay X?" sin talla NO es pregunta de stock.

Alcance
-------
Solo se usa en la rama de PRODUCTOS (despues del enrutado). Las preguntas sobre la guia de
tallas o las devoluciones por talla tambien activarian alguna regla, pero esas consultas van
a su pagina de ayuda y nunca llegan aqui.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Tuple

# ─── Interruptor ─────────────────────────────────────────────────────────────────

def stock_answers_enabled() -> bool:
    """PRODUCT_STOCK_ANSWERS_ENABLED (false por defecto en el codigo; true en env-vars.yaml)."""
    return os.environ.get("PRODUCT_STOCK_ANSWERS_ENABLED", "false").strip().lower() == "true"


def context_stock_sentence_enabled() -> bool:
    """
    R-40b: CONTEXT_STOCK_SENTENCE_ENABLED (false por defecto en el codigo; true en env-vars.yaml).

    Interruptor PROPIO de R-40b (F-05, disponibilidad del producto en contexto, usa la frase de stock de R-40),
    separado del de R-40, para poder apagar uno sin tocar el otro: R-40.1 y R-40b van en el mismo despliegue
    [Y 05/12] y cada uno conserva su vuelta atras sin cambiar de imagen.
    """
    return os.environ.get("CONTEXT_STOCK_SENTENCE_ENABLED", "false").strip().lower() == "true"


# ─── Vocabulario de tallas ───────────────────────────────────────────────────────
# Tallas de letra y numericas del catalogo de moda (ropa 34-46, calzado 35-42). "2XL" y "3XL"
# aparecen en el catalogo demo (Teresa, Pascuala). Las palabras se traducen a la talla de letra.
_SIZE_WORDS = {
    "small": "S", "medium": "M", "large": "L",          # en
    "chica": "S", "pequena": "S", "pequeña": "S", "mediana": "M",   # es ("grande" no: "talla grande" = tallas grandes)
}
_LETTER_SIZES = r"xxs|xs|s|m|l|xl|xxl|2xl|3xl"
# Un numero 34-46 NO es una talla si va seguido de dinero, tiempo o porcentaje. Tienda chilena:
# "zapatillas en 40 lucas", "un vestido en 35 mil", "vestidos en 40.000", "llega en 38 horas",
# "descuento del 40%". Comprobado [V 02/12]: sin esta exclusion, los cinco se leian como tallas.
_NOT_A_SIZE_AFTER_NUMBER = (
    r"(?!\s*(?:mil\b|lucas?\b|k\b|usd\b|clp\b|pesos?\b|d[oó]lares?\b|euros?\b|€|\$|%|"
    r"horas?\b|hrs?\b|min\b|minutos?\b|minutes?\b|hours?\b|d[ií]as?\b|days?\b|a[nñ]os?\b|years?\b)"
    r"|[.,]\d)"
)
# Medias tallas de calzado ("36,5" o "36.5"): el catalogo las guarda con coma ("36,5").
_NUMERIC_SIZES = rf"(?:3[4-9]|4[0-6])(?:[.,]5(?!\d))?(?!\d){_NOT_A_SIZE_AFTER_NUMBER}"
_SIZE_WORD_ALT = "|".join(sorted(_SIZE_WORDS, key=len, reverse=True))
_ANY_SIZE = rf"(?:{_LETTER_SIZES}|{_NUMERIC_SIZES}|{_SIZE_WORD_ALT})"

# Palabra de CONTEXTO que precede a una talla. Sin contexto no se extrae una talla de una sola
# letra: evita "I'm" -> M o "men's" -> S (falsos positivos del prototipo).
_SIZE_CONTEXT = (
    r"(?:tallas?|talles?|n[uú]mero|size|tailles?|pointure|en|in|del|de la|la|el|en la|en el|in a|in size|en talla)"
)

# ─── Reglas de "pregunta de stock" ───────────────────────────────────────────────
_STOCK_PATTERNS = [
    # Tallas explicitas
    r"\btall(?:a|as|e|es)\b",            # talla, tallas, talle (AR), talles (AR)
    r"\bn[uú]mero\b", r"\bnumeraci[oó]n\b",
    r"\bsizes?\b",
    r"\btailles?\b", r"\bpointures?\b",
    # Talla pedida con preposicion: "en M", "en 38", "in XL", "in a small", "del 38"
    rf"\b(?:en|in|del)\s+(?:la\s+|el\s+|a\s+|size\s+)?(?:{_LETTER_SIZES}|{_NUMERIC_SIZES}|{_SIZE_WORD_ALT})\b",
    # Disponibilidad
    r"\bdisponib\w*", r"\bdispo\b", r"\bavailab\w*",
    r"\bin stock\b", r"\ben stock\b", r"\bstock\b", r"\bexistencias?\b",
    r"\bsold out\b", r"\bagotad\w*", r"\bépuis\w*", r"\brupture\b",
    r"\bleft\b",                          # "any left in M?"
    r"\bil (?:vous |en )?reste\b",        # fr: "il vous reste des escarpins en 38 ?"
    # "quedan" = "tienen todavia"; pero "me queda bien" = ajuste (NO es stock)
    r"(?<!\bme )(?<!\bte )(?<!\bnos )\bquedan?\b(?!\s+(?:bien|mal|grande|chic[oa]|ajustad\w*|apretad\w*|suelt\w*))",
]
_STOCK_RE = re.compile("|".join(_STOCK_PATTERNS), re.IGNORECASE)

# Extraccion de tallas: una talla precedida de su contexto, o una talla de varias letras
# inequivoca por si sola (XS, XL, 2XL...).
_SIZE_WITH_CONTEXT_RE = re.compile(
    rf"\b{_SIZE_CONTEXT}\s+({_ANY_SIZE})(?![\w/])", re.IGNORECASE
)
_STANDALONE_MULTI_LETTER_RE = re.compile(r"(?<![\w/])(xxs|xs|xl|xxl|2xl|3xl)(?![\w/])", re.IGNORECASE)


@dataclass(frozen=True)
class StockQuestion:
    """Resultado del detector."""
    asks: bool                                  # ¿pregunta por tallas o disponibilidad?
    sizes: Tuple[str, ...] = field(default=())  # tallas mencionadas, normalizadas ("M", "38", "XL")


def _normalize_size(raw: str) -> str:
    low = raw.strip().lower().replace(".", ",")   # "36.5" -> "36,5", formato del catalogo
    return _SIZE_WORDS.get(low, low.upper())


def detect_stock_question(query: str) -> StockQuestion:
    """
    ¿Pregunta `query` por tallas o disponibilidad? Nunca lanza excepciones.

    Ejemplos:
      "¿tienen el vestido Kika rojo en M?"           -> asks=True,  sizes=("M",)
      "q talles tienen del vestido negro?"            -> asks=True,  sizes=()
      "do you have black heels in size 38?"           -> asks=True,  sizes=("38",)
      "busco un vestido que pueda devolver si no me queda" -> asks=False
      "vestidos rojos para una boda"                  -> asks=False
    """
    try:
        text = query or ""
        if not _STOCK_RE.search(text):
            return StockQuestion(asks=False)
        found = []
        for match in _SIZE_WITH_CONTEXT_RE.finditer(text):
            found.append(_normalize_size(match.group(1)))
        for match in _STANDALONE_MULTI_LETTER_RE.finditer(text):
            found.append(_normalize_size(match.group(1)))
        # Orden de aparicion, sin repetidos
        sizes = tuple(dict.fromkeys(found))
        return StockQuestion(asks=True, sizes=sizes)
    except Exception:  # pragma: no cover - defensa: el detector nunca debe romper la respuesta
        return StockQuestion(asks=False)


def skip_response_cache(query: str) -> bool:
    """
    R-40 v2 (04/12/2026): ¿debe esta pregunta saltarse la cache de respuestas personalizadas?

    Si (con el interruptor encendido) cuando es una pregunta de stock. La clave de esa cache no es la
    pregunta literal sino una "intencion" gruesa (DiversityAwareCache._extract_semantic_intent: toda
    pregunta con "vestido" da la misma); en el turno 1 de una sesion nueva, dos preguntas de stock sobre
    productos distintos compartirian clave y la segunda recibiria la frase de stock de la primera (DCT 7.58).
    """
    return stock_answers_enabled() and detect_stock_question(query).asks
