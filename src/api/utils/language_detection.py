"""Language detection utilities for multi-language support."""

import re
from typing import Optional
from fastapi import Request


# ═══════════════════════════════════════════════════════════════
# TEXT-BASED LANGUAGE DETECTION
# ═══════════════════════════════════════════════════════════════
# Compiled once at module level for performance.
#
# Strategy: score-based detection.
# Each pattern match adds weight to a language bucket.
# The language with the highest score wins -- minimum threshold 2.
# If no language clears the threshold, returns None (undetermined).
#
# Why this matters:
# The Accept-Language header reflects the BROWSER language setting,
# not the language the user is actually typing in. A Swiss user with
# a German browser (de-CH) can write in Spanish; a US user (en-US)
# can write in Spanish too. Text-content detection is the only
# reliable signal for the actual query language.

# Spanish indicators -- ordered from strongest (unique to ES) to weakest (shared).
_ES_PATTERNS = [
    # Inverted punctuation -- exclusively Spanish
    re.compile(r"[\u00bf\u00a1]"),
    # Words with Spanish-only characters (tildes + n-tilde)
    re.compile(r"\b(qu\u00e9|c\u00f3mo|cu\u00e1l|cu\u00e1les|d\u00f3nde|cu\u00e1ndo|por qu\u00e9)\b", re.IGNORECASE),
    re.compile(r"\b(tambi\u00e9n|adem\u00e1s|est\u00e1|podr\u00eda|ser\u00eda)\b", re.IGNORECASE),
    re.compile(r"\b(p\u00e1gina|env\u00edo|tel\u00e9fono|n\u00famero|categor\u00eda)\b", re.IGNORECASE),
    # Very frequent Spanish function words unlikely in English
    re.compile(r"\b(es|son|est\u00e1n|tiene|tienen|hay|puedo|puedes|puede)\b", re.IGNORECASE),
    re.compile(r"\b(quiero|busco|necesito|tengo|hola|gracias|por\s+favor)\b", re.IGNORECASE),
    re.compile(r"\b(los|las|del|una|esto|ese|esa|ellos|ellas|nosotros)\b", re.IGNORECASE),
    re.compile(r"\b(que|como|cuando|donde|porque|para|desde|hasta|sobre)\b", re.IGNORECASE),
    # Common retail-domain Spanish words (plurals added: vestidos?, camisas?, etc.)
    re.compile(r"\b(talla|tallas|precio|env[i\u00ed]o|devolucion|pago|tienda|ropa|vestidos?|camisas?|pantalones?|faldas?)\b", re.IGNORECASE),
    # Spanish imperative+pronoun verbs — exclusive to ES ('recomiendame', 'muestrame')
    re.compile(r"\b(recomien[dh]a?me|muestrame|d\u00e9jame|cu\u00e9ntame|ayudame|a\u00fcdame|busqueme)\b", re.IGNORECASE),
    # Spanish adjectives for clothing — exclusive to ES in this context
    re.compile(r"\b(cortos?|largos?|medios?|midi|elegantes?|casuales?|similares?)\b", re.IGNORECASE),
    # FIX (19/04/2026 — BUG-LANG-KB): Short Spanish queries were scoring 0 or 1 (<threshold 2)
    # causing fallback to Accept-Language header (often 'en' for Swiss/international users).
    # Examples that failed:
    #   'aceptan Paypal?' → ES=0, EN=0 → None → Accept-Language='en' → English KB response
    #   'Lo tiene en stock?' → ES=1 (tiene), EN=0 → None (below threshold 2) → English response
    # Fix: add action verbs (3P plural) typical of short Spanish e-commerce queries,
    # and the pronoun 'lo' which is unambiguous in Spanish but absent in English.
    re.compile(r"\b(aceptan?|acepta|tienen|toman|cobran|pagan|mandan|hacen|ofrecen|venden|env\u00edan)\b", re.IGNORECASE),
    re.compile(r"\b(lo|le)\b", re.IGNORECASE),   # 'lo tiene', 'le pregunto' — extremely rare in English
    re.compile(r"\b(stock|disponible|disponibles|agotado|agotada)\b", re.IGNORECASE),  # retail terms ES/EN shared but context resolves
]

# English indicators -- unique English words and patterns.
_EN_PATTERNS = [
    # Very high-frequency English function words absent in Spanish
    re.compile(r"\b(what|how|where|when|why|who|which|whose)\b", re.IGNORECASE),
    re.compile(r"\b(is|are|was|were|have|has|had|will|would|could|should|does|do|did|it|its)\b", re.IGNORECASE),
    re.compile(r"\b(the|this|that|these|those|with|from|for|about|into|through)\b", re.IGNORECASE),
    re.compile(r"\b(looking|searching|need|want|show|find|help|please|thanks|hello|hi)\b", re.IGNORECASE),
    # Common retail-domain English words
    re.compile(r"\b(size|price|shipping|return|payment|store|dress|shirt|jacket|order)\b", re.IGNORECASE),
    re.compile(r"\b(can\s+I|do\s+you|I\s+want|I\s+need)\b", re.IGNORECASE),
    # FIX (15/06/2026 — EN override for CH market): short EN retail queries like
    # "It's available?" and "Is it in stock?" had EN=0 because 'available' and
    # 'stock' were missing from EN patterns. Without these, the router fell back
    # to the body language ('fr'), making LFM respond in French for EN queries.
    re.compile(r"\b(available|availability|in\s+stock|out\s+of\s+stock)\b", re.IGNORECASE),
]

# French indicators — mercado CH (fr-CH).
# Objetivo: detectar FR incluso cuando el body POST dice 'es'/'en'
# porque validate_language ignoraba FR anteriormente.
# Patrones discriminantes: contracciones con apostrofe (d', l', j'),
# inversion interrogativa (est-il, est-elle), preposiciones exclusivas FR,
# y acentos tipicos del frances (ê, û, ô, œ) ausentes en espanol.
_FR_PATTERNS = [
    # Inversion interrogativa — construccion exclusivamente francesa
    re.compile(r"\best-(il|elle|ce|on)\b", re.IGNORECASE),
    # Contracciones frances + vocal — 'd\'autres', 'l\'article', 'qu\'il'
    re.compile(r"\b(d'|l'|j'|n'|qu'|s'|m'|t'|c')[aeiouéèêëàâùûôœhæ]", re.IGNORECASE),
    # Preposiciones/conjunciones exclusivas del frances (no compartidas con ES)
    re.compile(r"\b(dans|chez|après|avant|depuis|pendant|donc|alors|aussi)\b", re.IGNORECASE),
    # Acentos tipicos del frances ausentes en espanol (ê û ô œ æ)
    re.compile(r"[êûôœæÊÛÔŒÆ]"),
    # Pronombres sujeto franceses no presentes en espanol con este uso
    re.compile(r"\b(je|tu|nous|vous|ils|elles)\b", re.IGNORECASE),
    # Determinantes y palabras comunes exclusivas del frances
    re.compile(r"\b(autres?|notre|votre|leur|leurs|encore|toujours|jamais)\b", re.IGNORECASE),
    # Terminos retail comunes en FR
    re.compile(r"\b(livraison|retour|paiement|boutique|commande|produit|taille)\b", re.IGNORECASE),
]

# Minimum number of pattern matches required to declare a language.
# A single accidental match (e.g. "para" in a product name) should not
# trigger language switching -- require at least 2 signals.
_MIN_SCORE_THRESHOLD = 2


def _detect_language_regex(
    text: str,
    supported_languages: set = {"es", "en", "fr", "de", "it"},
) -> Optional[str]:
    """
    R-48 (13/12/2026): detector ANTERIOR (patrones por idioma). Sin cambios: es el que se usa si el interruptor
    LANG_DETECT_MODEL_ENABLED esta apagado o si el modelo no se puede cargar. Docstring original:

    Detect language from the actual text content of a query.

    This is the PRIMARY language signal -- it reflects what the user is
    actually typing, not what language their browser is configured in.

    Algorithm:
      1. Score the text against Spanish and English pattern sets.
      2. Each compiled regex that matches adds 1 point to that language.
      3. The language with score >= _MIN_SCORE_THRESHOLD and the highest
         score wins.
      4. In case of a tie, returns None (undetermined).
      5. If neither language reaches the threshold, returns None.

    Args:
        text: The user query string.
        supported_languages: Languages to check.

    Returns:
        'es', 'en', or None if the language cannot be determined.

    Examples:
        >>> detect_language_from_text("Cual es la politica de devoluciones?")
        'es'
        >>> detect_language_from_text("What sizes do you have?")
        'en'
        >>> detect_language_from_text("ok")
        None  # Too short to determine
        >>> detect_language_from_text("aceptan Mastercard")
        'es'  # 'aceptan' matches Spanish function word pattern
    """
    if not text or len(text.strip()) < 3:
        return None

    # Idiomas soportados actualmente: ES (mercados CL/MX/España), EN (internacional),
    # FR/DE/IT (mercado CH). DE e IT añadidos como extensión futura;
    # patrones activos solo para ES, EN y FR en esta versión.
    scores: dict = {"es": 0, "en": 0, "fr": 0}

    if "es" in supported_languages:
        for pattern in _ES_PATTERNS:
            if pattern.search(text):
                scores["es"] += 1

    if "en" in supported_languages:
        for pattern in _EN_PATTERNS:
            if pattern.search(text):
                scores["en"] += 1

    if "fr" in supported_languages:
        for pattern in _FR_PATTERNS:
            if pattern.search(text):
                scores["fr"] += 1

    # FIX (19/04/2026 — BUG-LANG-KB): Asymmetric threshold.
    # Old logic: require score >= 2 for BOTH languages (strict symmetric threshold).
    # Problem: short queries like 'aceptan Paypal?' score ES=1, EN=0 -> None -> falls
    # to Accept-Language header (often 'en' for Swiss users) -> wrong language.
    #
    # New logic:
    #   - If score_winner >= 2: high confidence, return winner (strict mode)
    #   - If score_winner >= 1 AND loser == 0: no competing signal, return winner (lax mode)
    #   - If score_winner == 1 AND loser >= 1: tied/ambiguous, return None
    #   - If both == 0: undetermined, return None
    # This correctly handles 'aceptan Paypal?' (ES=1, EN=0) -> 'es'
    # and 'Lo tiene en stock?' (ES=2, EN=0) -> 'es'.
    # Risk of false positives: low -- the 'lo/le' pattern and action verbs are
    # unambiguous in the e-commerce domain; a single EN-only signal still wins.
    best_lang = None
    best_score = 0

    for lang, score in scores.items():
        if score > best_score:
            best_score = score
            best_lang = lang
        elif score == best_score and best_lang is not None:
            best_lang = None  # tie -- cannot determine

    if best_lang is None or best_score == 0:
        return None

    # Check competing language score (highest among non-winners)
    other_score = max(v for k, v in scores.items() if k != best_lang)

    if best_score >= 2:
        # High confidence: winner clear (handles tied case above)
        return best_lang
    elif best_score == 1 and other_score == 0:
        # Low confidence but uncontested: accept
        return best_lang
    else:
        # best_score == 1 and other_score >= 1: ambiguous
        return None


# ═══════════════════════════════════════════════════════════════
# R-48 (13/12/2026): DETECCION B' = MARCAS EXCLUSIVAS + MODELO py3langid
# ═══════════════════════════════════════════════════════════════
# Problema medido (DCT_Deteccion_Idioma_13122026.md, 3405 preguntas de todas las sondas):
#   el detector de patrones decide con UNA pista ("modo laxo": 1 punto contra 0) y su lista espanola tiene palabras
#   que tambien son francesas ("le", "que", "disponible"). "le sac seau en cuir, retrait en point relais possible ?"
#   -> es=1 ("le"), fr=0 -> espanol. Con el navegador en otro idioma fallaba el 30 % del frances, el 7,5 % del
#   espanol y el 5 % del ingles.
# Diseno B' [Y 13/12]:
#   1. Marcas EXCLUSIVAS de un idioma (no existen en los otros): deciden solas.
#        espanol: ¿ ¡ n con tilde
#        frances: inversion ("est-ce", "est-il", "Acceptez-vous", "Puis-je", "respire-t-il"), contracciones con
#                 apostrofo (j' qu' n' s' m' t' + vocal), y e/u/o con circunflejo y "oe" ligada
#                 R-48b (13/12): c' d' l' YA NO son marca: el italiano tambien las usa ("c'e", "d'oro",
#                 "per l'inverno") y la validacion independiente encontro 4 mensajes italianos forzados a frances.
#                 Esas frases las decide el modelo (paso 2); en el corpus de 3405 no cambia ninguna respuesta.
#      Si aparecen marcas de los dos idiomas, no deciden y se pasa al paso 2.
#   2. Modelo py3langid (copiado en src/api/utils/_vendor/py3langid, ver su README_VENDOR.md) sobre los idiomas que
#      acepta quien llama (de los cinco es/en/fr/de/it):
#        es/en/fr: decide si su probabilidad es >= 0,6;
#        de/it   : decide solo si es >= 0,9 (sin contenidos en de/it todavia: mejor no forzar).
#   3. Si el modelo no esta seguro: el detector de patrones ANTERIOR (_detect_language_regex), que acierta frases
#      cortas como "aceptan Paypal?" (el arreglo de abril para quien escribe en espanol con el navegador en ingles).
#      Si tampoco decide: None, y quien llama usa el idioma del cuerpo de la peticion o del navegador, como hasta ahora.
# Resultado en el corpus (peor caso, navegador en otro idioma): es 0,3 %, en 0,3 %, fr 0,4 % (antes 7,5 / 5,0 / 30 %);
# 0 de 14 preguntas en aleman o italiano empeoran. Umbrales elegidos sobre ese corpus: se validan con un conjunto
# independiente (como r61w).
# Interruptor LANG_DETECT_MODEL_ENABLED ("true" para usarlo; apagado si falta). Si el modelo no se puede cargar:
# aviso `lang_detect_model_unavailable` (una vez) y se usa el detector de patrones. NUNCA lanza excepciones.

import logging as _logging
import os as _os
import threading as _threading
from pathlib import Path as _Path

_lang_logger = _logging.getLogger(__name__)

# Paso 1: marcas exclusivas
_ES_EXCLUSIVE = re.compile(r"[\u00bf\u00a1\u00f1\u00d1]")          # ¿ ¡ ñ Ñ
_FR_EXCLUSIVE = re.compile(
    r"\best-(ce|il|elle|on)\b"                                     # est-ce, est-il...
    r"|\b(j|qu|n|s|m|t)'[aeiouy\u00e9\u00e8\u00ea\u00e0\u00e2\u00ee\u00f4\u00fb\u0153h]"  # j'ai, qu'il, n'est (R-48b: sin c' d' l')
    r"|[\u00ea\u00fb\u00f4\u0153\u00ca\u00db\u00d4\u0152]"       # e u o con circunflejo, oe ligada
    r"|\b\w+-(je|tu|nous|vous|ils|elles|on)\b"                     # Puis-je, Acceptez-vous
    r"|\b\w+-t-(il|elle|on)\b",                                    # respire-t-il
    re.IGNORECASE,
)

# Paso 2: modelo
_MODEL_LANGUAGES = ("es", "en", "fr", "de", "it")
_MODEL_THRESHOLD_MAIN = 0.6       # es / en / fr
_MODEL_THRESHOLD_EXTRA = 0.9      # de / it
_MODEL_PATH = _Path(__file__).resolve().parent / "_vendor" / "py3langid" / "modelo" / "model.npz.xz"

_model_lock = _threading.Lock()
_model_state = {"identifier": None, "failed": False}


def language_model_enabled() -> bool:
    """LANG_DETECT_MODEL_ENABLED == "true" (apagado si falta)."""
    return _os.environ.get("LANG_DETECT_MODEL_ENABLED", "false").strip().lower() == "true"


def _get_language_model():
    """
    Carga el modelo UNA vez por proceso (unos 60 ms y unos 109 MB de memoria, medido el 13/12/2026).
    Devuelve None si no se pudo cargar (y lo avisa una sola vez); nunca lanza excepciones.
    """
    if _model_state["identifier"] is not None or _model_state["failed"]:
        return _model_state["identifier"]
    with _model_lock:
        if _model_state["identifier"] is None and not _model_state["failed"]:
            try:
                from src.api.utils._vendor.py3langid.langid import LanguageIdentifier
                identifier = LanguageIdentifier.from_modelpath(str(_MODEL_PATH), norm_probs=True)
                identifier.set_languages(list(_MODEL_LANGUAGES))
                _model_state["identifier"] = identifier
            except Exception as error:  # noqa: BLE001 -- sin modelo se usa el detector de patrones
                _model_state["failed"] = True
                _lang_logger.warning(
                    "lang_detect_model_unavailable error=%s path_exists=%s",
                    type(error).__name__, _MODEL_PATH.exists(),
                )
    return _model_state["identifier"]


def _detect_language_model(text: str, supported_languages: set) -> Optional[str]:
    """Pasos 1, 2 y 3 de B'. None = no se puede decidir con seguridad (decide el body / el navegador)."""
    fr_mark = bool(_FR_EXCLUSIVE.search(text))
    es_mark = bool(_ES_EXCLUSIVE.search(text))
    if fr_mark and not es_mark and "fr" in supported_languages:
        return "fr"
    if es_mark and not fr_mark and "es" in supported_languages:
        return "es"
    identifier = _get_language_model()
    if identifier is None:
        return _detect_language_regex(text, supported_languages)
    # Probabilidades del modelo SOLO entre los idiomas que acepta quien llama (renormalizadas)
    ranked = [(lang, prob) for lang, prob in identifier.rank(text) if lang in supported_languages]
    total = sum(prob for _lang, prob in ranked)
    if ranked and total > 0:
        lang, prob = max(ranked, key=lambda item: item[1])
        threshold = _MODEL_THRESHOLD_MAIN if lang in ("es", "en", "fr") else _MODEL_THRESHOLD_EXTRA
        if prob / total >= threshold:
            return lang
    # Paso 3: el modelo no esta seguro -> detector de patrones anterior (o None)
    return _detect_language_regex(text, supported_languages)


def detect_language_from_text(
    text: str,
    supported_languages: set = {"es", "en", "fr", "de", "it"},
) -> Optional[str]:
    """
    Detect language from the actual text content of a query (PRIMARY signal: lo que la clienta escribe, no el
    idioma de su navegador). Devuelve el codigo del idioma, o None si no se puede decidir con seguridad.

    R-48 (13/12/2026): con LANG_DETECT_MODEL_ENABLED=true decide B' (marcas exclusivas + modelo py3langid); si no,
    el detector de patrones anterior (_detect_language_regex), sin cambios.

    Examples (con el interruptor encendido):
        >>> detect_language_from_text("le sac seau en cuir, retrait en point relais possible ?")
        'fr'      # antes: 'es' ("le" contaba como espanol)
        >>> detect_language_from_text("aceptan Paypal?")
        'es'      # el modelo no esta seguro; decide el detector de patrones ("aceptan")
        >>> detect_language_from_text("hola")
        None      # un saludo solo: decide el navegador
    """
    if not text or len(text.strip()) < 3:
        return None
    if not language_model_enabled():
        return _detect_language_regex(text, supported_languages)
    try:
        return _detect_language_model(text, set(supported_languages or ()))
    except Exception as error:  # noqa: BLE001 -- nunca rompe la peticion
        _lang_logger.warning("lang_detect_model_error error=%s", type(error).__name__)
        return _detect_language_regex(text, supported_languages)


# ═══════════════════════════════════════════════════════════════
# R-48b (13/12/2026): MEMORIA DE IDIOMA DE LA CONVERSACION
# ═══════════════════════════════════════════════════════════════
# Problema medido (validacion independiente de B', 652 mensajes): 32 de los 41 errores del peor caso son mensajes
# cortos que no dicen su idioma ("baskets blanches 41", "silver necklaces", "disponible en S ?"). B' no se arriesga
# (bien), y entonces decide el navegador; si el navegador esta en otro idioma, la respuesta sale en ese otro idioma.
# Ningun detector puede acertar con solo esas palabras: "disponible en S ?" se escribe igual en espanol y en frances.
# Pero en una conversacion real el mensaje corto casi nunca llega solo: viene despues de otro mas largo de la misma
# clienta. La sesion ya guarda sus preguntas anteriores (MCPConversationContext.turns[].user_query).
# Regla [Y 13/12]: si el mensaje actual NO dice su idioma, se usa el del ultimo mensaje de la conversacion que SI lo
# dijo (del mas reciente al mas antiguo, como mucho _HISTORY_MAX_TURNS); si ninguno lo dice, el navegador, como hoy.
# Ejemplo:
#   turno 1: "Bonjour, je cherche des baskets blanches en cuir pour l'ete"   -> fr (lo dice el texto)
#   turno 2: "baskets blanches 41"  (navegador en espanol)                  -> antes es; ahora fr (memoria)
# Solo se usan los mensajes de la clienta (no las respuestas del chat, que salen en el idioma que se decidio).
# Interruptor LANG_DETECT_HISTORY_ENABLED ("true" para usarlo; apagado si falta). NUNCA lanza excepciones.

_HISTORY_MAX_TURNS = 6


def language_history_enabled() -> bool:
    """LANG_DETECT_HISTORY_ENABLED == "true" (apagado si falta)."""
    return _os.environ.get("LANG_DETECT_HISTORY_ENABLED", "false").strip().lower() == "true"


def _turn_user_query(turn) -> Optional[str]:
    """La pregunta de la clienta en un turno guardado, sea objeto ConversationTurn o dict (formas compatibles)."""
    if isinstance(turn, dict):
        value = turn.get("user_query") or turn.get("query")
    else:
        value = getattr(turn, "user_query", None)
    return value if isinstance(value, str) else None


def language_from_conversation_turns(
    turns,
    supported_languages: set = {"es", "en", "fr", "de", "it"},
    max_turns: int = _HISTORY_MAX_TURNS,
) -> Optional[str]:
    """
    Idioma del ultimo mensaje de la clienta (en los turnos ANTERIORES de la sesion) que dice su idioma; None si
    ninguno lo dice, si no hay turnos o si algo falla. Usa detect_language_from_text, asi que respeta el
    interruptor de B' (LANG_DETECT_MODEL_ENABLED). El interruptor de la memoria lo comprueba quien llama.

        >>> language_from_conversation_turns([{"user_query": "Bonjour, je cherche des baskets en cuir"}])
        'fr'
        >>> language_from_conversation_turns([])
        None
    """
    try:
        recent = list(turns or [])[-max_turns:]
        for turn in reversed(recent):                        # del mas reciente al mas antiguo
            query = _turn_user_query(turn)
            if not query:
                continue
            lang = detect_language_from_text(query, supported_languages)
            if lang is not None:
                return lang
        return None
    except Exception as error:  # noqa: BLE001 -- nunca rompe la peticion
        _lang_logger.warning("lang_history_error error=%s", type(error).__name__)
        return None


# ═══════════════════════════════════════════════════════════════
# R-48c (13/12/2026): MENSAJE CORTO SIN MARCA -> IDIOMA DE LA CONVERSACION
# ═══════════════════════════════════════════════════════════════
# Problema medido (validacion R-48b, ronda 2, 270 conversaciones): con la memoria encendida quedaban 10 errores
# (9 en frances), IGUALES con el navegador bien o mal: los decidia el TEXTO del mensaje corto, y mal, asi que la
# memoria (que solo entra si el texto no decide) no llegaba a actuar:
#   - el modelo, "seguro" y equivocado: "dispo en M ?" -> es (0,90), "Code promo cumulable ?" -> es (0,62),
#     "tee-shirt blanc S" -> en (0,68);
#   - el detector anterior (paso 3), con una sola palabra: "stock ?", "robe midi", "Disponible en S ?" -> es.
# Regla [Y 13/12]: en mitad de una conversacion, un mensaje de 1 a _SHORT_MAX_WORDS palabras SIN marca exclusiva
# (¿ ¡ ñ, inversion francesa, j'/qu'/n'...) toma el idioma de la conversacion ANTES que el que diga su texto.
# Las 54 conversaciones con cambio de idioma de la ronda 2 cambian con frases de 6 o mas palabras.
# Coste conocido: quien cambia de idioma con un mensaje corto y sin marca ("aceptan Paypal?" tras mensajes en
# ingles) recibe la respuesta en el idioma de la conversacion; se mide como informativo en la ronda 3.
# Sin mensajes anteriores (primer mensaje) no cambia nada: decide el texto, como antes.
# Interruptor propio LANG_DETECT_HISTORY_SHORT_ENABLED (apagado si falta); solo actua si la memoria
# (LANG_DETECT_HISTORY_ENABLED) tambien esta encendida.

_SHORT_MAX_WORDS = 4
_WORD_RE = re.compile(r"[^\W_]+")          # palabras = tramos de letras o cifras ("dispo en M ?" -> 3)


def language_history_short_enabled() -> bool:
    """LANG_DETECT_HISTORY_SHORT_ENABLED == "true" (apagado si falta)."""
    return _os.environ.get("LANG_DETECT_HISTORY_SHORT_ENABLED", "false").strip().lower() == "true"


def is_short_unmarked_message(text) -> bool:
    """
    True si el mensaje tiene de 1 a _SHORT_MAX_WORDS palabras y NINGUNA marca exclusiva de idioma.

        >>> is_short_unmarked_message("dispo en M ?")
        True
        >>> is_short_unmarked_message("¿tienen en M?")     # marca espanola: decide el texto
        False
        >>> is_short_unmarked_message("Je cherche des baskets blanches en cuir")
        False
    """
    try:
        if not isinstance(text, str):
            return False
        words = _WORD_RE.findall(text)
        if not words or len(words) > _SHORT_MAX_WORDS:
            return False
        return not (_ES_EXCLUSIVE.search(text) or _FR_EXCLUSIVE.search(text))
    except Exception:  # noqa: BLE001 -- nunca rompe la peticion
        return False


# ═══════════════════════════════════════════════════════════════
# EVENTO lang_decision (13/12/2026): SOLO OBSERVACION, no cambia ninguna respuesta
# ═══════════════════════════════════════════════════════════════
# Decision [Y 13/12]: R-48b activo y R-48c apagado. Entre R-48b, R-48c y "NAV" (mensaje corto sin marca -> idioma
# del navegador) decide un dato que los conjuntos de prueba no pueden dar: en el trafico REAL, con que frecuencia el
# idioma del navegador no coincide con el idioma en que escribe la clienta, y con que frecuencia se cambia de idioma
# con un mensaje corto. El router emite por cada mensaje un evento con lo que dijo cada senal (texto, cuerpo,
# cabecera, conversacion) y el idioma final; con esos eventos se recalcula que habria hecho cada opcion.
# NUNCA incluye el texto del mensaje (solo codigos de idioma, un booleano y un contador).
# Interruptor LANG_DECISION_LOG_ENABLED ("true" para emitirlo; apagado si falta).


def lang_decision_log_enabled() -> bool:
    """LANG_DECISION_LOG_ENABLED == "true" (apagado si falta)."""
    return _os.environ.get("LANG_DECISION_LOG_ENABLED", "false").strip().lower() == "true"


def detect_language_from_request(
    request: Request,
    supported_languages: set = {"es", "en", "fr", "de", "it"},
    default_language: str = "es",
    query_text: Optional[str] = None,
) -> str:
    """
    Detect user's preferred language with a three-tier priority system.

    Priority (highest to lowest):
      1. Text content of the query (detect_language_from_text) -- most reliable
         because it reflects what the user is actually writing.
      2. Accept-Language header -- reflects browser locale, not typing language;
         useful when the text is too short to determine.
      3. Default language ('es').

    Args:
        request: FastAPI Request object.
        supported_languages: Set of supported language codes.
        default_language: Fallback language when nothing else matches.
        query_text: The user's message text (optional). When provided,
                    text-based detection runs first as the primary signal.

    Returns:
        Language code (e.g., 'es', 'en').
    """
    # -- TIER 1: Text content (highest confidence) --
    if query_text:
        text_lang = detect_language_from_text(query_text, supported_languages)
        if text_lang is not None:
            return text_lang
        # Text inconclusive -- fall through to header

    # -- TIER 2: Accept-Language header --
    accept_language = request.headers.get("Accept-Language", "")

    if accept_language:
        # Parse format: "en-US,en;q=0.9,es;q=0.8,fr;q=0.7"
        languages_with_quality = []

        for lang_part in accept_language.split(","):
            parts = lang_part.split(";")
            lang_code = parts[0].split("-")[0].strip().lower()
            quality = 1.0
            if len(parts) > 1 and "q=" in parts[1]:
                try:
                    quality = float(parts[1].split("=")[1].strip())
                except (ValueError, IndexError):
                    quality = 1.0
            languages_with_quality.append((lang_code, quality))

        languages_with_quality.sort(key=lambda x: x[1], reverse=True)

        for lang_code, _ in languages_with_quality:
            if lang_code in supported_languages:
                return lang_code

    # -- TIER 3: Default --
    return default_language


def validate_language(
    language: str,
    supported_languages: set = {"es", "en", "fr", "de", "it"},
    default_language: str = "es",
) -> str:
    """
    Validate anim7 ffd normalize language code.

    Args:
        language: Language code to validate (e.g. 'en', 'EN', 'en-US').
        supported_languages: Set of accepted language codes.
        default_language: Fallback if the code is unsupported.

    Returns:
        Validated lowercase language code.
    """
    # Normalize: lowercase, strip whitespace, drop region suffix (en-US -> en)
    language_normalized = language.lower().strip().split("-")[0]

    if language_normalized in supported_languages:
        return language_normalized

    return default_language
