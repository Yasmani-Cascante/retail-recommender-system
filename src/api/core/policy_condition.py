"""
R-41 (respuestas combinadas: productos + un parrafo de la politica de la tienda): reglas de texto.

Que resuelve (DCT 7.70):
  "quiero unas zapatillas con envio gratis", "busco un vestido que pueda devolver si no me queda",
  "necesito una chaqueta que me llegue antes del sabado". La clienta pide productos Y una condicion que depende de
  la politica de la tienda (coste de envio, plazo de entrega, destino, devoluciones).

Papel de este modulo en el diseno final (DCT 7.73-7.83):
  - Quien DETECTA la condicion es el clasificador LLM (combined_policy_answer.classify_policy_topics, prompt v3
    congelado, sin filtro previo). Medido en un conjunto independiente nuevo (ronda 3): 98,4 % de las compras con
    condicion detectadas y 0 activaciones de mas.
  - Las FRASES de este modulo (detect_policy_conditions) son la RESERVA: solo deciden si el LLM falla o tarda. Son
    precisas (0 activaciones de mas en 45 compras sin condicion de la ronda 1) pero solo reconocen ~2/3 de las
    paráfrasis (67,5 %): nunca son peores que no tener nada.
  - has_date_reference(): si la pregunta nombra un dia, una fecha o una fiesta. Lo usa el parrafo para anadir "la
    politica no indica fechas de entrega concretas" (nunca se promete una fecha).
  - Interruptor COMBINED_POLICY_ANSWERS_ENABLED (apagado por defecto).
  El filtro de palabras sueltas de la opcion 1 (policy_filter_hit) NO esta aqui: la ronda 2 mostro que era el cuello
  de botella (DCT 7.77) y se quito [Y 05/12].

Alcance [Y 05/12]:
  - Direccion D1: se usa cuando la pregunta ya va a la ruta de productos.
  - Cuatro temas: coste de envio, plazo de entrega y destino (pagina policy_shipping) y devoluciones (pagina
    policy_return). "Fecha concreta = plazo" y el destino son decisiones de Yasmani (05/12).
  - Fuera: condiciones del PRODUCTO ("que no se arrugue", "por menos de 50 euros"): atributos o precio (R-50).

Funciones puras, sin red ni estado. Los patrones son EXACTAMENTE los medidos en el laboratorio (DCT 7.73).
"""
from __future__ import annotations

import os
import re
import unicodedata
from typing import Dict, List, NamedTuple, Tuple

# Tema -> pagina de la base de conocimiento que lo responde
TOPIC_SUB_INTENT: Dict[str, str] = {
    "shipping_cost": "policy_shipping",
    "delivery_time": "policy_shipping",
    "shipping_destination": "policy_shipping",   # [Y 05/12] "¿hacen envios de pantalones a Colombia?"
    "returns": "policy_return",
}
_TOPIC_ORDER = ("shipping_cost", "delivery_time", "shipping_destination", "returns")

_DAYS = r"(lunes|martes|miercoles|jueves|viernes|sabado|domingo|monday|tuesday|wednesday|thursday|friday|saturday|sunday|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)"

_MONTHS = (r"(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre|"
           r"january|february|march|april|may|june|july|august|september|october|november|december|"
           r"janvier|fevrier|mars|avril|mai|juin|juillet|aout|septembre|octobre|novembre|decembre)")
_HOLIDAYS = (r"(navidad|nochebuena|ano nuevo|san valentin|dia de la madre|dia del padre|"
             r"christmas|xmas|new year|valentine s day|valentines day|mother s day|father s day|"
             r"noel|nouvel an|saint valentin|fete des meres|fete des peres)")

# [Y 05/12] "Una fecha concreta en una compra es un plazo de entrega" (las estaciones no). En una tienda online la
# fecha de un evento ("para una boda el sabado", "para mi viaje del 20 de diciembre") es, en la practica, la fecha
# en que el producto tiene que haber llegado. Anadir los plazos de entrega en esos casos es informacion verdadera.
# Se cuentan: un dia de la semana en singular, manana/hoy, dia + mes, fiestas precedidas de para/antes/for/pour,
# "este fin de semana / this weekend / ce week-end" y "esta semana". No: estaciones, meses solos, dias en plural
# ("los sabados": habito), "un sueter de Navidad" (estilo), "por la manana" (momento del dia).
_DATE_PATTERNS = [
    r"(?<!los )(?<!les )(?<!todos los )\b" + _DAYS + r"\b(?! (y|o|and|or|et|ou) " + _DAYS + r"s?\b)",
    # "por la manana", "de esta manana", "this morning": momento del dia, no fecha
    r"(?<!la )(?<!esta )\b(manana|pasado manana|hoy|tomorrow|today|tonight|demain|aujourd hui|ce soir)\b",
    r"\b\d{1,2} (de )?" + _MONTHS + r"\b",
    r"\b" + _MONTHS + r" \d{1,2}(st|nd|rd|th)?\b",
    r"\bthe \d{1,2}(st|nd|rd|th)\b",
    r"\b(para|antes de|antes del|en|for|before|by|at|pour|avant)( el| la| the| le| l)? " + _HOLIDAYS + r"\b",
    r"\ba noel\b",   # fr "a Noel" (no se acepta "a" delante de las otras fiestas: "a christmas sweater")
    r"\b(este|esta|this|ce|cette|next|el proximo|la proxima|prochain|prochaine) (fin de semana|semana|weekend|week end|week|semaine)\b",
    r"\b(fin de semana|semana|weekend|week end|semaine) (que viene|prochain|prochaine)\b",
]

# [Y 05/12] Destino del envio: "¿hacen envios de pantalones a Colombia?", "do you ship boots to Canada?".
# Un verbo o sustantivo de envio y, a menos de 3 palabras, una preposicion de destino seguida de un lugar.
# Fuera: "a domicilio/a casa/home" (no es un destino que la politica limite) y "a tiempo" / cifras ("en 24h").
_DESTINATION_PATTERNS = [
    r"\b(envio|envios|envian|envias|enviais|envien|mandan|manden|mandas|despachan|despachen|despacho|despachos)\b"
    r"( \w+){0,3} (a|al|hasta|hacia|para) (?!domicilio\b|casa\b|tiempo\b|mi\b|tu\b|su\b|\d)(?!\w+(ar|er|ir)\b)\w+",
    # (?!...(ar|er|ir)) : "el envio para devolver algo" no es un destino (infinitivo)
    r"\b(ship|ships|shipping|deliver|delivers|delivery)\b( \w+){0,3} (to|into) "
    r"(?!me\b|my\b|your\b|you\b|home\b|return\b|send\b|pay\b|get\b|buy\b|be\b|have\b|make\b|\d)\w+",
    r"\b(livrez|livrer|livre|livree|livrees|livres|livraison|expediez|expedier|expedition|envoyez|envoi)\b"
    r"( \w+){0,3} (en|au|aux|vers|a) (?!domicile\b|temps\b|la maison\b|\d)\w+",
]

# Expresiones por tema (texto normalizado). Cada una es una FRASE que expresa la condicion.
_PATTERNS: Dict[str, List[str]] = {
    "shipping_cost": [
        # es
        r"\b(envio|envios|despacho|delivery)s? (gratis|gratuito|gratuitos|sin costo|sin cargo|incluido)\b",
        r"\bsin (costo|costos|gastos|cargo|cobro) de (envio|despacho)\b",
        r"\bgastos de envio (gratis|incluidos)\b",
        r"\bque no cobren? (el )?(envio|despacho)\b",
        # en
        r"\bfree (shipping|delivery|postage)\b",
        r"\bships? (for )?free\b",
        r"\bshipping (included|for free|is free)\b",
        r"\bno (shipping|delivery) (cost|costs|fee|fees|charge)\b",
        # fr
        r"\blivraison (gratuite|offerte|incluse|gratuit)\b",
        r"\bfrais de (port|livraison) (offerts|gratuits|inclus)\b",
        r"\bsans frais de (port|livraison)\b",
        r"\bport (gratuit|offert)\b",
    ],
    "delivery_time": [
        # es: "que me llegue antes del sabado", "que llegue rapido", "me llega manana?"
        # "(todavia) no me llega" es una queja de un pedido, no una condicion de compra (IND-G-33 de R-38)
        r"(?<!no )\bme (llegue|lleguen|llega|llegan|llegara|llegaran)\b",
        r"\b(llegue|lleguen|llega|llegan|llegara|llegaran) (antes|rapido|pronto|manana|hoy|a tiempo|en \d+|el " + _DAYS + r"|para (el|este|esta|manana|el " + _DAYS + r"))\b",
        r"\b(entrega|envio|despacho) (rapido|rapida|express|expres|urgente|inmediato|inmediata|en 24|al dia siguiente)\b",
        r"\b(entreguen|envien|despachen) (antes|rapido|hoy|manana)\b",
        # en: "a jacket that arrives before Saturday", "fast shipping", "delivered by Friday"
        r"\b(arrive|arrives|arriving|delivered|get here|gets here|be here) (before|by|in time|tomorrow|today|this week|fast|quickly|asap|within|next day)\b",
        r"\b(fast|quick|express|rush|expedited|next day|same day|overnight) (shipping|delivery)\b",
        r"\bship(s|ped)? (fast|quickly|today|tomorrow|asap)\b",
        # fr: "une veste qui arrive avant samedi", "un bikini livre avant samedi", "livraison rapide"
        r"\b(arrive|arrivent|livre|livree|livres|livrees) (avant|d ici|rapidement|vite|demain|aujourd hui|a temps|en \d+)\b",
        r"\blivraison (rapide|express|expresse|urgente|en 24|le lendemain)\b",
        r"\b(recevoir|recois|recu) (avant|rapidement|vite|demain)\b",
    ] + _DATE_PATTERNS,
    "shipping_destination": _DESTINATION_PATTERNS,
    "returns": [
        # es: "un vestido que pueda devolver", "que se pueda devolver si no me queda"
        r"\b(pueda|puedo|podre|podria|poder|se pueda|se puede|puedan) devolver(lo|la|los|las)?\b",
        r"\b(devolucion|devoluciones) (gratis|gratuita|gratuitas|facil|faciles|sin costo)\b",
        r"\bcon devolucion\b",
        # en: "a dress I can return if it doesn't fit", "free returns"
        r"\b(can|could) (return|send back)\b",
        r"\b(can|could) send (it|them) back\b",
        r"\breturnable\b",
        r"\b(free|easy) returns?\b",
        # fr: "une robe que je peux retourner", "que je puisse renvoyer"
        r"\b(peux|puisse|pourrai|pourrais|peut|puissent|pouvoir) (le |la |les |l )?(retourner|renvoyer|rendre)\b",
        r"\bretours? (gratuits?|offerts?|faciles?)\b",
    ],
}
_COMPILED: Dict[str, List[re.Pattern]] = {t: [re.compile(p) for p in ps] for t, ps in _PATTERNS.items()}


class PolicyConditions(NamedTuple):
    """Resultado del detector: temas encontrados (orden fijo) y paginas a consultar (sin repetir)."""
    topics: Tuple[str, ...]
    sub_intents: Tuple[str, ...]

    @property
    def found(self) -> bool:
        return bool(self.topics)


def _normalize(text: str) -> str:
    """Minusculas, sin acentos, apostrofos y signos como espacios, espacios simples ("d'ici" -> "d ici")."""
    t = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def detect_policy_conditions(query: str) -> PolicyConditions:
    """
    Temas de politica que la pregunta pone como condicion.

    >>> detect_policy_conditions("quiero unas zapatillas con envío gratis").sub_intents
    ('policy_shipping',)
    >>> detect_policy_conditions("busco un vestido q pueda devolver si no me queda").topics
    ('returns',)
    >>> detect_policy_conditions("ropa para el verano").found
    False
    """
    text = _normalize(query)
    topics = tuple(t for t in _TOPIC_ORDER if any(p.search(text) for p in _COMPILED[t]))
    sub_intents: List[str] = []
    for t in topics:
        if TOPIC_SUB_INTENT[t] not in sub_intents:
            sub_intents.append(TOPIC_SUB_INTENT[t])
    return PolicyConditions(topics, tuple(sub_intents))


def combined_answers_enabled() -> bool:
    """R-41: COMBINED_POLICY_ANSWERS_ENABLED (false por defecto). Interruptor propio, como R-40 y R-40b."""
    return os.environ.get("COMBINED_POLICY_ANSWERS_ENABLED", "false").strip().lower() == "true"


# Reglas de fecha compiladas aparte: un dia, una fecha o una fiesta en la pregunta (mismas expresiones que el tema
# delivery_time de las frases: "para el viernes", "antes del 20 de diciembre", "para Navidad", "este fin de semana").
_DATE_COMPILED: List[re.Pattern] = [re.compile(p) for p in _DATE_PATTERNS]


def has_date_reference(query: str) -> bool:
    """
    ¿Nombra la pregunta un dia, una fecha o una fiesta para la que se necesita el producto?

    El parrafo de politica la usa para anadir, cuando la clienta pone una fecha, que la politica no indica fechas de
    entrega concretas (DCT 7.75: el LLM prometia "llegara antes del viernes"; el codigo nunca promete).

    >>> has_date_reference("tacones negros para el viernes")
    True
    >>> has_date_reference("un vestido para una boda")
    False
    """
    text = _normalize(query or "")
    return any(p.search(text) for p in _DATE_COMPILED)


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# R-60 (frases deterministas para los plazos), 13/12/2026: ¿pide la clienta una entrega URGENTE?
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# Que resuelve (DCT seccion 27, diagnostico 2 en 00361-sln):
#   "vestido negro, ¿me llega en 24h a Madrid?"   -> el parrafo R-41 listaba los plazos sin decir nada de las 24 h
#   "si pido hoy, ¿me llega mañana?"               -> la pagina de envios salia tal cual, sin responder a "mañana"
# Con esta regla el codigo anade UNA frase hecha con la ficha (policy_facts.build_urgency_note):
#   "La politica no indica entregas en 24 horas, el mismo dia ni al dia siguiente: el envio mas rapido es el
#    prioritario, de 1-2 dias habiles."
# Decisiones [Y 13/12]: la frase va en los dos caminos (parrafo R-41 de productos y pagina de envios tal cual), texto
# completo, y cuando la pregunta pide hoy/manana sale SOLO esta frase (la de "fechas concretas" queda para fechas
# como "para el viernes" o "el 20 de diciembre").
#
# Que cuenta como urgente (texto normalizado: minusculas, sin tildes, signos como espacios):
#   - 24 horas: "24h", "24 h", "24hs", "24 horas", "24 hours", "24 heures", "en/in/within 24"
#   - mismo dia: "mismo dia", "same day" ("same-day" queda "same day"), "le jour meme", "meme jour"
#   - dia siguiente: "dia siguiente", "next day", "next business day", "overnight", "lendemain", "jour suivant"
#   - manana / tomorrow / demain
#   - hoy / today / tonight / aujourd'hui / ce soir
# Que NO cuenta (trampas medidas en las pruebas unitarias):
#   - "por la manana", "esta manana", "pasado manana", "the day after tomorrow", "apres-demain": no piden entrega
#     en un dia ("pasado manana" son dos dias: lo cubre la regla de fechas, que sigue anadiendo "no indica fechas")
#   - "hoy" como dia del PEDIDO: "si pido hoy, ¿me llega el viernes?" pregunta por el viernes, no por hoy
#   - "48h", "en 2 dias", "express": no son 24 h ni el mismo dia ni el siguiente
# Limite conocido: "if I order it today" (con pronombre en medio) cuenta como urgente; la frase sigue siendo verdad
# (solo dice lo que la politica no indica y el envio mas rapido de la pagina), solo sustituye a la de fechas.
_URGENCY_PATTERNS = [
    # 24 horas (cifra pegada o separada de la unidad)
    r"\b24 ?(h|hs|hr|hrs|hora|horas|hour|hours|heure|heures)\b",
    r"\b(en|in|within|under|sous|dans les) 24\b",
    # el mismo dia
    r"\b(mismo dia|same day|jour meme|meme jour)\b",
    # al dia siguiente
    r"\b(dia siguiente|next day|next business day|overnight|lendemain|jour suivant)\b",
    # manana / tomorrow / demain, salvo momento del dia o "pasado manana" / "day after tomorrow" / "apres demain"
    r"(?<!la )(?<!esta )(?<!pasado )\bmanana\b",
    r"(?<!after )\btomorrow\b",
    r"(?<!apres )\bdemain\b",
    # hoy / today / aujourd'hui, salvo el dia del pedido ("si pido hoy", "if I order today", "si je commande
    # aujourd'hui"). Cada lookbehind es de ancho fijo (requisito de re): uno por verbo.
    r"(?<!pido )(?<!pedir )(?<!pedido )(?<!compro )(?<!comprar )(?<!compra )"
    r"(?<!order )(?<!ordered )(?<!buy )(?<!purchase )"
    r"(?<!commande )(?<!commander )(?<!achete )(?<!acheter )"
    r"\b(hoy|today|tonight|aujourd hui|ce soir)\b",
]
_URGENCY_COMPILED: List[re.Pattern] = [re.compile(p) for p in _URGENCY_PATTERNS]


def has_urgency_reference(query: str) -> bool:
    """
    ¿Pide la pregunta una entrega en 24 horas, el mismo dia, al dia siguiente, manana u hoy?

    La usan el parrafo de politica (R-41, ruta de productos) y la pagina de envios tal cual (ruta de la base de
    conocimiento) para anadir la frase de urgencia de la ficha. Funcion pura: sin red ni estado.

    >>> has_urgency_reference("vestido negro, ¿me llega en 24h a Madrid?")
    True
    >>> has_urgency_reference("si pido hoy, ¿me llega mañana?")
    True
    >>> has_urgency_reference("si pido hoy, ¿me llega el viernes?")
    False
    >>> has_urgency_reference("¿cuánto tarda el envío?")
    False
    """
    text = _normalize(query or "")
    return any(p.search(text) for p in _URGENCY_COMPILED)


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# R-63 (a) "notas de politica", 13/12/2026: recogida en tienda (R-59) y cambios (R-57)
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# Mismo molde que la urgencia de R-60: un detector por nota (aqui), un campo null en la ficha ("la pagina no lo
# dice") y una plantilla es/en/fr (policy_facts). Las notas salen en los dos caminos sin modelo: el parrafo R-41 de
# productos y la pagina de ayuda tal cual.
# Interruptor por nota [Y 13/12: juntar con interruptores, sondas y criterios por cambio]. Apagado si la variable
# falta: la vuelta atras de una nota es POLICY_NOTE_<NOMBRE>_ENABLED: "false" y desplegar solo la configuracion.
# La urgencia de R-60 no tiene interruptor (ya validada en produccion, 00362-z9c) y no cambia.

def policy_note_enabled(name: str) -> bool:
    """POLICY_NOTE_<NAME>_ENABLED == "true" (false si falta). name: "PICKUP" | "EXCHANGES"."""
    return os.environ.get(f"POLICY_NOTE_{name.upper()}_ENABLED", "false").strip().lower() == "true"


# Recogida en tienda o en un punto de recogida (texto normalizado: minusculas, sin tildes, signos como espacios).
# Cuenta: "¿puedo recogerlas en tienda?", "recogida en tienda", "retiro en sucursal", "punto de recogida",
#         "click and collect", "pick up in store", "store pickup", "pickup points", "parcel lockers",
#         "retrait en magasin", "retirer une commande en magasin", "retrait en point relais", "point relais".
# No cuenta: "pick up a dress for the party" (escoger), "recoger el pelo", "la tienda tiene...", y cualquier
#            pregunta de DEVOLUCION ("¿puedo devolverlo en tienda?", "retour en point relais"): eso lo cubre la
#            frase de devoluciones en tienda de R-41 (no_in_store), que es otra cosa.
_PICKUP_PLACES = r"(tienda|tiendas|local|sucursal|punto|puntos|magasin|boutique|store|shop|point|points|location)"
_PICKUP_PATTERNS = [
    # es: verbo de recoger/retirar/buscar + hasta 4 palabras + "en (la|una|el|un)? <lugar>"
    r"\b(recog\w*|recoj\w*|retir\w*|retiro|buscarl\w*)\b(\s+\w+){0,4}?\s+en\s+((la|una|el|un|alguna|algun)\s+)?"
    + _PICKUP_PLACES + r"\b",
    r"\b(recogida|retiro)\s+en\s+((la|una)\s+)?(tienda|sucursal|local|punto)\b",
    r"\bpuntos?\s+de\s+(recogida|retiro)\b",
    # en
    r"\bclick\s+(and\s+|n\s+|y\s+|et\s+)?collect\b",
    r"\b(pick\s?up|pickup|collect)\b(\s+\w+){0,4}?\s+(in|at|from)\s+((the|a|your|one|any)\s+)?" + _PICKUP_PLACES + r"\b",
    # "pick it up in store", "pick my order up at the shop" (verbo partido por 1-3 palabras)
    r"\bpick\s+(\w+\s+){1,3}up\s+(in|at|from)\s+((the|a|your|one|any)\s+)?" + _PICKUP_PLACES + r"\b",
    r"\b(in\s+store|store|curbside)\s+(pick\s?up|pickup|collection)\b",
    r"\b(pick\s?up|pickup|collection)\s+(points?|locations?|lockers?)\b",
    r"\bparcel\s+lockers?\b",
    # fr
    r"\b(retrait|retir\w*)\b(\s+\w+){0,4}?\s+(en|au|dans)\s+((un|le|une|la)\s+)?(magasin|boutique|point)\b",
    r"\bpoints?\s+(relais|retrait)\b",
]
_PICKUP_COMPILED: List[re.Pattern] = [re.compile(p) for p in _PICKUP_PATTERNS]
# Palabras de devolucion: con ellas la pregunta es de devolver (en tienda), no de recoger
_RETURN_WORDS = re.compile(r"\b(devol\w*|devuelv\w*|return\w*|retour\w*|retourn\w*|renvo\w*|rembours\w*|"
                           r"reembols\w*|refund\w*|send (it|them) back)\b")


def has_pickup_reference(query: str) -> bool:
    """
    ¿Pregunta la clienta por recoger el pedido en tienda o en un punto de recogida? Funcion pura.

    >>> has_pickup_reference("quiero esas sandalias de cuero, ¿puedo recogerlas en tienda?")
    True
    >>> has_pickup_reference("le sac seau en cuir, retrait en point relais possible ?")
    True
    >>> has_pickup_reference("¿puedo devolverlo en tienda?")
    False
    >>> has_pickup_reference("help me pick up a dress for the party")
    False
    """
    text = _normalize(query or "")
    if _RETURN_WORDS.search(text):
        return False
    return any(p.search(text) for p in _PICKUP_COMPILED)


# Cambios de talla o de producto: el MISMO patron que usa el parrafo R-41 desde el 05/12 (policy_facts._ASKS
# ["exchanges"]); la prueba unitaria comprueba que son iguales, para que los dos caminos digan lo mismo.
_EXCHANGE_PATTERN = re.compile(r"\b(cambi\w*|exchang\w*|echang\w*|swap\w*)\b")


def has_exchange_reference(query: str) -> bool:
    """
    ¿Habla la pregunta de cambiar (talla, color, producto)? Funcion pura.

    >>> has_exchange_reference("me llegó el jersey y me queda grande, ¿lo puedo cambiar por una M?")
    True
    >>> has_exchange_reference("¿cuántos días tengo para devolverlo?")
    False
    """
    return bool(_EXCHANGE_PATTERN.search(_normalize(query or "")))
