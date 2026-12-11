# src/api/core/llm_intent_router.py
"""
Capa de rescate del enrutado de intencion con un LLM (R-32 M4, 27/11/2026)
=========================================================================

Problema que resuelve
---------------------
Cuando el detector hibrido (reglas + sklearn + MiniLM) concluye que un mensaje es
INFORMATIVO pero no sabe de que tema (sub_intent = "unknown"), el chat responde con
el menu generico de ayuda. Muchos de esos mensajes tenian una pagina que los
responde ("¿cubre la garantia una cremallera rota?") o eran compras ("ideas de
regalo para mi padre, menos de 40"). Medido el 27/11 (DCT_Fidelidad_Reformulacion_KB_
23112026.md, 7.21-7.27): de 369 consultas de prueba, 79 acaban hoy en el menu.

Que hace
--------
SOLO para los mensajes que hoy acabarian en el menu de ayuda (disparador "T1"):
1. Pregunta a un LLM pequeno (gpt-4.1-mini por defecto en env-vars.yaml) que pagina
   de ayuda responde el mensaje, con una lista cerrada de 13 etiquetas.
2. Si responde un tema -> el mensaje va a esa pagina de la base de conocimiento.
   Si responde "product_search" -> el mensaje va a la busqueda de productos.
   Si responde "none", una etiqueta desconocida, tarda demasiado o falla ->
   se mantiene el menu de ayuda (el comportamiento de antes; nunca peor que hoy).

Por que solo T1 (y no "el LLM decide siempre")
----------------------------------------------
Se midieron cinco formas de usar el LLM con tres versiones del prompt. Las que
dejan decidir al LLM casi todo acertaban mas (97 %), pero en un conjunto de
validacion nunca usado para ajustar perdian compras que hoy van bien ("un bikini
que me llegue antes del sabado" -> envios). T1 no puede empeorar nada: solo actua
donde hoy se entrega el menu. Criterio y resultados: DCT, 7.26 y 7.27.

R-38 (02/12/2026): disparador T5p, configurable
-----------------------------------------------
INTENT_ROUTER_TRIGGER elige CUANDO se consulta al LLM (el prompt, el modelo, el limite
de tiempo y el corte automatico son los mismos):
  t1  (valor por defecto del codigo) solo lo que acabaria en el menu de ayuda.
  t5p (valor de env-vars.yaml desde R-38) el LLM revisa TODO lo que hoy iria a una
      pagina de ayuda o al saludo, salvo lo que deciden las reglas con confianza alta
      (>= 0,8: patrones seguros, saludo puro de R-36, manchas de R-37). Lo que hoy va
      a PRODUCTOS no se toca nunca ("p" = productos protegidos).
Por que T5p: medido en un conjunto independiente escrito por otros modelos (Perplexity
y Gemini, 240 consultas) con un criterio fijado antes de medir: 204/205 -> 222/223
aciertos, 0 consultas perdidas frente a T1. La variante sin proteger productos (T5)
perdia 19-22 compras ("camisas que no se arruguen" -> materiales). DCT, 7.41-7.45.
Coste: el LLM pasa de ~24 % a ~56 % de los mensajes (~0,9 s y ~0,0002 USD cada uno).
Vuelta atras sin desplegar codigo: INTENT_ROUTER_TRIGGER=t1.

El prompt
---------
Es EXACTAMENTE el prompt "v3" medido en el laboratorio (sha256 8691b753...). La
prueba unitaria compara el hash: cambiar una coma del prompt sin volver a medir
hace fallar las pruebas. Para cambiarlo: medir en el laboratorio, actualizar el
hash esperado de la prueba y documentarlo en el DCT.

Garantias de diseno
-------------------
- NUNCA lanza excepciones hacia el handler: cualquier fallo -> se mantiene el menu.
- Limite de tiempo propio (INTENT_ROUTER_TIMEOUT_S, 3 s por defecto; p95 medido
  1,2 s): un LLM lento no puede bloquear la respuesta mas que eso.
- Interruptor INTENT_ROUTER_ENABLED (apagado por defecto en el codigo; encendido en
  env-vars.yaml): se puede desactivar sin reconstruir la imagen.
- Corte automatico (circuit breaker, 28/11/2026): tras INTENT_ROUTER_BREAKER_FAILURES
  fallos SEGUIDOS (tiempo agotado o error; 3 por defecto) deja de llamar al LLM durante
  INTENT_ROUTER_BREAKER_COOLDOWN_S segundos (60 por defecto): esos mensajes reciben el
  menu al instante en vez de esperar 3 s cada uno. Pasado ese tiempo deja pasar UNA
  llamada de prueba: si responde, se cierra el corte; si falla, se vuelve a abrir.
  "none" o una etiqueta no valida NO cuentan como fallo (el LLM respondio).
  El estado es por instancia de Cloud Run (memoria del proceso), sin Redis: cada
  instancia descubre la caida por su cuenta con como mucho 3 esperas.
- Cada decision se cuenta en recommender_llm_route_total{use="intent_router"} y se
  registra en el log con un token fijo (`intent_llm_router`) para poder contarla.
- La clave de OpenRouter la lee UnifiedLLMClient de OPENROUTER_API_KEY (secreto);
  este modulo nunca la toca ni la escribe en logs.
"""

import asyncio
import hashlib
import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Optional

from src.api.core.intent_types import IntentDetectionResult, IntentType
from src.api.core.llm_routes import (
    ROUTE_ROUTER_BREAKER_OPEN,
    ROUTE_ROUTER_FAILED,
    ROUTE_ROUTER_NO_LABEL,
    ROUTE_ROUTER_PRODUCT_SEARCH,
    ROUTE_ROUTER_TOPIC,
    USE_INTENT_ROUTER,
    record_llm_route,
)

logger = logging.getLogger(__name__)

# ─── Prompt v3 (laboratorio, 27/11/2026) ────────────────────────────────────────
# Una linea por pagina de ayuda de la tienda: resume el CONTENIDO de la pagina, no las
# preguntas de prueba. El orden importa (forma parte del prompt y de su hash).
# Las 11 primeras etiquetas son valores de InformationalSubIntent (paginas de la base
# de conocimiento); "product_search" y "none" son las dos salidas que no son paginas.
ROUTER_TOPICS = {
    "policy_return": "Returns and refunds: how to return a product, the 30-day return window, prepaid return label, refund processing time, refund to the original payment method.",
    "policy_shipping": "Shipping: destinations, delivery times and prices (standard, express, priority), free-shipping threshold, shipping contact.",
    "policy_payment": "Payment: accepted cards, PayPal, Apple Pay, Google Pay, bank transfer, interest-free installments, currencies, billing.",
    "policy_warranty": "Warranty and defects: what the quality warranty covers (manufacturing defects, faulty seams or materials), coverage period by product type, how to claim for an item that broke or arrived defective.",
    "policy_privacy": "Privacy and personal data: which personal data the store collects, how it is used and protected, cookies, data rights.",
    "product_material": "Materials and fabrics: characteristics of natural, synthetic and sustainable materials, blends, certifications, which fabric suits which use.",
    "product_sizing": "Size guide: how to measure, size charts and size conversions for clothing and shoes, fit advice.",
    "product_care": "Product care: washing, drying, ironing, storing and removing stains, by material and for shoes.",
    "product_availability": "Stock policy: when sold-out items or sizes are restocked, back-in-stock alerts, how stock is updated. Not for asking whether the store has a kind of product in some size or color (that is product_search).",
    "account_orders": "Orders: tracking an order and its status, processing times, what to do if an order is late or has a problem, time limits to modify or cancel an order.",
    "account_modifications": "Changing or cancelling an order: time limits, how to request a change (size, address, items) or a cancellation, refunds for cancellations.",
    "product_search": "The customer wants to find, browse or buy products, including 'do you have X (in size/color Y)?', outfit or styling advice ('what goes with X?', 'what should I wear to...?'), gift ideas, and product requests with conditions such as size, color, price, occasion or fast delivery. Not a question about a store policy.",
    "none": "None of the above (greetings, unrelated messages).",
}

# Etiquetas que NO son paginas de la base de conocimiento
LABEL_PRODUCT_SEARCH = "product_search"
LABEL_NONE = "none"
LABEL_INVALID = "invalid"   # respuesta que no es ninguna etiqueta (no la produce el modelo: la pone parse_router_label)

# Temas de pagina = todas las etiquetas menos las dos que no son paginas
ROUTER_KB_TOPICS = frozenset(label for label in ROUTER_TOPICS if label not in (LABEL_PRODUCT_SEARCH, LABEL_NONE))

# Misma plantilla que el laboratorio (r32_m4_llm.py, build_prompt): cabecera + "- etiqueta: definicion"
ROUTER_SYSTEM_PROMPT = (
    "You route messages from customers of an online fashion store to the help page that answers them.\n"
    "Messages can be in any language. Reply with exactly one label from this list and nothing else:\n"
    + "\n".join(f"- {label}: {description}" for label, description in ROUTER_TOPICS.items())
)
ROUTER_PROMPT_SHA256 = hashlib.sha256(ROUTER_SYSTEM_PROMPT.encode("utf-8")).hexdigest()

# Limite de tiempo por defecto (segundos). p50 medido 0,86 s y p95 1,2 s (27/11, 2 x 840 llamadas).
DEFAULT_TIMEOUT_S = 3.0

# ─── Disparador (R-38) ──────────────────────────────────────────────────────────
TRIGGER_T1 = "t1"     # solo el menu de ayuda (R-32 M4)
TRIGGER_T5P = "t5p"   # todo menos productos y reglas seguras (R-38)
VALID_TRIGGERS = (TRIGGER_T1, TRIGGER_T5P)
DEFAULT_TRIGGER = TRIGGER_T1   # el codigo, sin configuracion, se comporta como antes de R-38

# Confianza a partir de la cual una decision de las REGLAS se considera segura y no se
# consulta al LLM con T5p. Es el mismo 0,8 con el que el detector hibrido deja de
# consultar a sklearn/MiniLM (hybrid_detector.py): por encima, la regla ya manda hoy.
SAFE_RULE_CONFIDENCE = 0.8

# Metodos del detector que son "reglas". "" aparece cuando el detector hibrido falla y el
# handler cae al detector de reglas solo (mcp_conversation_handler, bloque ML): tambien
# son reglas.
RULE_METHODS = ("rule_based", "")

# R-47 (06/12/2026): temas cuya decision de reglas NUNCA es segura con T5p, aunque la confianza llegue a 0,8.
# El detector de reglas suma palabras clave: "¿tienen vestidos midi en talla XL?" ("talla" + "XL" + "tienen") da
# product_sizing con 1,00, no se consultaba al enrutador y la pagina de tallas respondia "Si, tenemos vestidos midi
# en talla XL" sin mirar el stock. Con el enrutador, esa pregunta va a productos (donde R-40 contesta con el stock
# real) y las preguntas de tallas de verdad siguen en la pagina de tallas (13/13 en las mediciones grabadas, DCT 7.88).
# Solo se aplica con el interruptor INTENT_ROUTER_CHECK_SIZING_RULES encendido (apagado por defecto en el codigo).
ALWAYS_CHECK_RULE_TOPICS = frozenset({"product_sizing"})

# R-54 (07/12/2026): preguntas post-compra que el detector manda a la busqueda de productos.
# "quiero devolver el vestido verde que compre", "je voudrais annuler ma commande du jean": el detector
# no encuentra reglas, cae en su valor por defecto (TRANSACTIONAL 0,50) y el cliente recibe una lista de
# productos. T5p nunca consultaba al enrutador en esa ruta (regla 2 de should_route_with_llm).
# Diseno ASIMETRICO: en la ruta de productos se consulta al enrutador solo si la decision del detector es
# dudosa, y solo se cambia de ruta si el enrutador elige una de estas paginas post-compra. Cualquier otra
# respuesta (product_search, otra pagina, none, fallo) deja la busqueda de productos como hoy: asi las
# compras con condicion ("un vestido que pueda devolver", "camisas que no se arruguen") no se pierden.
# Medicion sobre 984 mensajes grabados (DCT 7.101): obedecer siempre al enrutador ganaba 36 y perdia 33;
# el diseno asimetrico gana 15 y pierde 3 (de ideal a aceptable, sin datos falsos).
# Si alguien amplia esta lista, test_r54 obliga a medirlo y documentarlo.
POST_PURCHASE_TOPICS = frozenset({"account_orders", "account_modifications", "policy_warranty", "policy_return"})

# Confianza por debajo de la cual una decision de la ruta de productos se considera dudosa (R-54).
# No es un numero arbitrario: en los 984 mensajes, 91 de las 152 consultas tienen exactamente 0,50, el valor
# por defecto de las reglas cuando ninguna coincide ("sin pruebas"); el resto son MiniLM/sklearn entre 0,50 y
# 0,60. Por encima de 0,60 subir el umbral solo sumaba consultas (0,70: +71 consultas, +3 ganancias, +1 perdida).
PRODUCT_ROUTE_CHECK_CONFIDENCE = 0.60

# R-54, pregunta de MOMENTO (09/12/2026, DCT 7.113-7.115). Sustituye a la comprobacion de compra binaria
# (shopping / not_shopping, v1 b8e96399..., v2 d7e12cd4...; nunca desplegada).
# Historia, en corto:
#   - 7.104-7.105: cuando el enrutador dice "devoluciones" en la ruta de productos, mezcla posventa ("need a refund on
#     the loafers pls") con compras con condicion ("busco un abrigo, pero solo si puedo devolverlo"). La diferencia no
#     es el tema sino si la persona busca productos AHORA.
#   - 7.108-7.110: las compras con cambio de talla ("can I swap sizes later?") salen por "cambios de pedido".
#   - 7.113: el enrutador v3 dice "cambios de pedido" en el 72 % de los cambios de algo YA RECIBIDO ("my ballet flats
#     pinch my toes, could i get the next size up instead?"). La pagina de cambios de pedido remite a devoluciones
#     (Shopify, 7.114), pero la respuesta directa es la de devoluciones.
# Una sola pregunta resuelve los tres casos: ¿en que MOMENTO esta la persona?
#   shopping         -> aun no ha comprado: se queda en productos (R-41 anade el parrafo de devoluciones/cambios)
#   order_change     -> pedido hecho que aun no ha llegado: "Cancelaciones y Modificaciones de Pedidos"
#   return_exchange  -> ya tiene el articulo, o pregunta general de devoluciones/cambios: "¿Como devolver un producto?"
# Se pregunta solo cuando el enrutador dice devoluciones o cambios de pedido (no garantia ni "donde esta mi pedido").
# R-58 (09/12/2026): la misma pregunta se hace tambien en la ruta de PAGINA DE AYUDA (interruptor propio
# INTENT_ROUTER_MOMENT_KB_ROUTE); alli "shopping" lleva a productos. Ver apply_kb_moment y
# DCT_Pregunta_Momento_Ambas_Rutas_09122026.md.
# Es UNA llamada, como la binaria: no suma latencia respecto a ella.
MOMENT_CHECK_TOPICS = frozenset({"policy_return", "account_modifications"})
LABEL_MOMENT_SHOPPING = "shopping"
LABEL_MOMENT_ORDER = "order_change"
LABEL_MOMENT_RETURN = "return_exchange"
MOMENT_LABELS = (LABEL_MOMENT_SHOPPING, LABEL_MOMENT_ORDER, LABEL_MOMENT_RETURN)
# Pagina a la que lleva cada momento posventa (shopping no cambia de ruta)
MOMENT_TO_TOPIC = {LABEL_MOMENT_ORDER: "account_modifications", LABEL_MOMENT_RETURN: "policy_return"}

# Prompt propio, separado del enrutador (cambiarlo no toca el prompt v3 ni su hash). El mensaje va delimitado en el
# turno del usuario, como en R-41, para que no se lea como instrucciones. Sin ejemplos de los conjuntos de prueba:
# describe el MOMENTO (antes de comprar / pedido sin llegar / ya lo tiene), no palabras clave, porque "cambiar" se dice
# igual en los tres.
# v2 (09/12, DCT 7.116): el v1 (59fd5c66...) definia shopping como "has not bought yet" y mandaba a productos 20
# preguntas generales de politica ("what's your return policy?", "can i return sale items?"): tampoco han comprado.
# Ahora shopping exige buscar o querer comprar algo concreto, y las preguntas generales de politica van a
# return_exchange de forma explicita.
# v3 (09/12, DCT_Pregunta_Momento_Ambas_Rutas_09122026.md 17-18): la v2 (09943715...) leia como return_exchange las
# compras MUY cortas que solo nombran un producto y preguntan si se puede devolver (20 de 139 respuestas de compras en
# la validacion r58, criterio B1-c 68,3 % < 70 %). Dos cambios, sin palabras clave ni ejemplos de los conjuntos:
#   - shopping incluye explicitamente "solo un producto concreto + ¿se puede devolver/cambiar/reembolsar?" cuando nada
#     muestra que ya lo pidio, lo recibio o lo tiene;
#   - return_exchange dice que señales muestran que ya lo tiene (le llego, lo recibio, lo probo, lo llevo, o describe como le
#     queda DE VERDAD, como se ve en persona o como es al tacto) y que la pregunta general de politica NO nombra un
#     producto concreto. "Lo compre/lo pedi" solo no basta: tambien es order_change (pedido sin llegar).
MOMENT_CHECK_PROMPT = (
    "You read ONE message that a customer wrote in the chat of an online fashion store. The message is in Spanish, "
    "English or French and is usually informal (typos, abbreviations, no accents). It is about returns, refunds, "
    "exchanges, or changing or cancelling an order.\n\n"
    "Decide at which moment the customer is:\n"
    "- shopping: the customer is looking for products or wants to see or buy something now (they name or describe "
    "what they want), and asks about returns, exchanges or changing the size or colour as a condition before "
    "buying. This includes very short messages that only name a specific product and ask whether it can be "
    "returned, exchanged or refunded, when nothing in the message shows that they already ordered, received or "
    "have it.\n"
    "- order_change: the customer already placed an order that has not arrived yet and wants to change it (size, "
    "colour, address, items) or cancel it; or asks a general question about changing or cancelling an order after "
    "paying.\n"
    "- return_exchange: the customer already has the item and wants to return it, exchange it for another size, "
    "colour or model, or get a refund. They show they have it when they say it arrived or was delivered, or that "
    "they received, tried on or wore it, or when they describe how it actually fits them, how it looks in person or how it feels to the touch. "
    "Also a general question about the return, exchange or refund policy (time limits, costs, labels, excluded or "
    "sale items) that does not name a specific product.\n\n"
    "Reply with exactly one label: shopping, order_change or return_exchange."
)
MOMENT_PROMPT_SHA256 = hashlib.sha256(MOMENT_CHECK_PROMPT.encode("utf-8")).hexdigest()

# ---- R-51 envios (10/12/2026, DCT_Pregunta_Compra_Envios_10122026.md) ----
# El enrutador manda a la pagina de envios busquedas de producto con condicion de envio ("hi do u sell silk scarves
# with free shipping?", "botas marrones con envio gratis y devolucion gratis"): la clienta recibe la pagina entera sin
# ver el producto. La pregunta de momento (R-54/R-58) no sirve tal cual: habla de devoluciones y manda las preguntas
# generales de politica a return_exchange (una pregunta general de envios acabaria en la pagina de devoluciones).
# Por eso hay una pregunta PROPIA, solo para cuando el enrutador dice envios en la ruta de pagina de ayuda, y SOLO
# "shopping" cambia la ruta (a productos, donde R-41 anade coste, plazo o destino de envio). "order", "policy",
# invalid, fallo o corte abierto -> la pagina de envios, como hoy. Interruptor propio, apagado por defecto:
# INTENT_ROUTER_SHIPPING_SHOPPING.
SHIPPING_CHECK_TOPICS = frozenset({"policy_shipping"})
LABEL_SHIPPING_SHOPPING = "shopping"
LABEL_SHIPPING_ORDER = "order"
LABEL_SHIPPING_POLICY = "policy"
SHIPPING_LABELS = (LABEL_SHIPPING_SHOPPING, LABEL_SHIPPING_ORDER, LABEL_SHIPPING_POLICY)

# Prompt propio, separado del enrutador y de la pregunta de momento (cambiarlo no toca sus hashes). Mismo estilo:
# describe lo que hace la clienta, sin palabras clave ni ejemplos de los conjuntos de prueba. El mensaje va
# delimitado en el turno del usuario (moment_user_message).
SHIPPING_CHECK_PROMPT = (
    "You read ONE message that a customer wrote in the chat of an online fashion store. The message is in Spanish, "
    "English or French and is usually informal (typos, abbreviations, no accents). It mentions shipping or "
    "delivery.\n\n"
    "Decide what the customer is doing:\n"
    "- shopping: the customer is looking for products or wants to see or buy something now. They name or describe "
    "what they want (a kind of clothing, shoes, bag or accessory, maybe with a colour, material, size or style) and "
    "ask about shipping or delivery (cost, free shipping, delivery time or date, destination or method) as a "
    "condition before buying. This includes very short messages that only name a kind of product and a shipping "
    "condition.\n"
    "- order: the customer already placed an order and asks about it: where it is, when it will arrive, a delay, "
    "tracking, a missing or damaged parcel, or changing its delivery address or method.\n"
    "- policy: a general question about shipping or delivery (costs, free-shipping threshold, delivery times, "
    "destinations, carriers or methods) that does not name or describe a product they want to buy.\n\n"
    "Reply with exactly one label: shopping, order or policy."
)
SHIPPING_PROMPT_SHA256 = hashlib.sha256(SHIPPING_CHECK_PROMPT.encode("utf-8")).hexdigest()

# Resultados de check_purchase_moment que NO son una etiqueta del modelo
MOMENT_FAILED = "failed"              # tiempo agotado o error
MOMENT_BREAKER_OPEN = "breaker_open"  # corte abierto: no se llama

# Ruta que el handler daria HOY al mensaje (antes de la capa LLM). Mismos nombres que el
# laboratorio (r32_enrutado.py, ruta_del_handler) salvo el prefijo del tema.
ROUTE_NOW_KB = "kb"               # una pagina de ayuda (o el menu, si el tema es "unknown")
ROUTE_NOW_GREETING = "greeting"   # la plantilla de saludo
ROUTE_NOW_PRODUCTS = "products"   # la busqueda de productos

# Cliente reutilizado entre peticiones (mismo patron que kb_contextualizer: un singleton
# conserva el pool TCP/TLS y evita pagar la conexion en cada mensaje).
_router_client = None

# ─── Corte automatico (circuit breaker) ─────────────────────────────────────────
# Tres estados, como en el patron clasico:
#   cerrado     -> se llama al LLM normalmente; se cuentan los fallos seguidos.
#   abierto     -> no se llama al LLM hasta _breaker_open_until (respuesta: el menu).
#   semiabierto -> paso el tiempo de espera: UNA llamada de prueba decide si se cierra
#                  (respondio) o se vuelve a abrir (fallo). Mientras esa prueba esta en
#                  curso, el resto de mensajes no llaman (evita una avalancha de esperas).
# Todo ocurre en el bucle de asyncio de un proceso (un solo hilo): no hacen falta locks.
DEFAULT_BREAKER_FAILURES = 3        # fallos seguidos que abren el corte
DEFAULT_BREAKER_COOLDOWN_S = 60.0   # segundos sin llamar al LLM una vez abierto

_breaker_consecutive_failures = 0   # fallos seguidos desde la ultima respuesta del LLM
_breaker_open_until = 0.0           # instante (reloj monotono) hasta el que no se llama; 0 = cerrado
_breaker_trial_in_flight = False    # hay una llamada de prueba (semiabierto) en curso


@dataclass(frozen=True)
class RouterDecision:
    """Lo que decidio la capa de rescate para un mensaje."""
    label: str           # etiqueta normalizada (tema, product_search, none, invalid) o "" si no hubo respuesta
    route: str           # camino de la metrica: ROUTE_ROUTER_* (topic, product_search, no_label, failed)
    elapsed_ms: float    # tiempo de la llamada al LLM (0 si no se llamo)
    model: str = ""      # modelo que respondio (para el log)
    error: str = ""      # tipo de error si fallo (nunca el mensaje completo: puede llevar datos)


def is_router_enabled() -> bool:
    """Interruptor INTENT_ROUTER_ENABLED, leido en cada llamada (sin caches: leccion del 21/03/2026)."""
    return os.environ.get("INTENT_ROUTER_ENABLED", "false").strip().lower() in ("true", "1", "yes")


def check_sizing_rules_enabled() -> bool:
    """
    Interruptor INTENT_ROUTER_CHECK_SIZING_RULES (R-47), leido en cada llamada como INTENT_ROUTER_ENABLED.
    Encendido: las decisiones de reglas de ALWAYS_CHECK_RULE_TOPICS se consultan al enrutador aunque sean "seguras".
    Apagado (valor por defecto en el codigo): comportamiento anterior a R-47.
    """
    return os.environ.get("INTENT_ROUTER_CHECK_SIZING_RULES", "false").strip().lower() in ("true", "1", "yes")


def check_post_purchase_enabled() -> bool:
    """
    Interruptor INTENT_ROUTER_CHECK_POST_PURCHASE (R-54), leido en cada llamada como los demas.
    Encendido: en la ruta de productos, las decisiones dudosas se consultan al enrutador y pasan a una pagina
    post-compra si el enrutador la elige. Apagado (valor por defecto en el codigo): comportamiento anterior.
    """
    return os.environ.get("INTENT_ROUTER_CHECK_POST_PURCHASE", "false").strip().lower() in ("true", "1", "yes")


def check_kb_moment_enabled() -> bool:
    """
    Interruptor INTENT_ROUTER_MOMENT_KB_ROUTE (R-58, 09/12/2026), leido en cada llamada como los demas.
    Encendido: en la ruta de pagina de ayuda (T5p), cuando el enrutador dice devoluciones o cambios de pedido, la
    pregunta de momento decide (ver apply_kb_moment). Apagado (valor por defecto en el codigo): la etiqueta del
    enrutador se aplica tal cual, como antes. Es independiente de INTENT_ROUTER_CHECK_POST_PURCHASE (R-54, ruta de
    productos) para poder volver atras de cada rama por separado.
    """
    return os.environ.get("INTENT_ROUTER_MOMENT_KB_ROUTE", "false").strip().lower() in ("true", "1", "yes")


def check_shipping_shopping_enabled() -> bool:
    """
    Interruptor INTENT_ROUTER_SHIPPING_SHOPPING (R-51 envios, 10/12/2026), leido en cada llamada como los demas.
    Encendido: en la ruta de pagina de ayuda (T5p), cuando el enrutador dice envios, una pregunta corta decide si es
    una compra con condicion de envio (-> productos) o no (-> la pagina de envios, como hoy). Apagado (valor por
    defecto en el codigo): la etiqueta del enrutador se aplica tal cual. Independiente de R-54 y R-58.
    """
    return os.environ.get("INTENT_ROUTER_SHIPPING_SHOPPING", "false").strip().lower() in ("true", "1", "yes")


def _router_timeout_s() -> float:
    """INTENT_ROUTER_TIMEOUT_S (segundos). Un valor no numerico o <= 0 usa el valor por defecto."""
    raw = (os.environ.get("INTENT_ROUTER_TIMEOUT_S") or "").strip()
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TIMEOUT_S
    return value if value > 0 else DEFAULT_TIMEOUT_S


def router_trigger() -> str:
    """
    INTENT_ROUTER_TRIGGER (t1 | t5p), leido en cada llamada como el interruptor.

    Un valor desconocido o vacio usa t1 (el comportamiento conservador), para que un
    error de escritura en la configuracion nunca amplie lo que decide el LLM.
    """
    value = (os.environ.get("INTENT_ROUTER_TRIGGER") or "").strip().lower()
    return value if value in VALID_TRIGGERS else DEFAULT_TRIGGER


def _env_number(name: str, default: float, minimum: float) -> float:
    """Lee un numero de la variable `name`; no numerico o menor que `minimum` -> `default`."""
    raw = (os.environ.get(name) or "").strip()
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value >= minimum else default


def _breaker_failure_limit() -> int:
    """INTENT_ROUTER_BREAKER_FAILURES: fallos seguidos que abren el corte (entero >= 1; 3 por defecto)."""
    return int(_env_number("INTENT_ROUTER_BREAKER_FAILURES", DEFAULT_BREAKER_FAILURES, 1))


def _breaker_cooldown_s() -> float:
    """INTENT_ROUTER_BREAKER_COOLDOWN_S: segundos con el corte abierto (> 0; 60 por defecto)."""
    return _env_number("INTENT_ROUTER_BREAKER_COOLDOWN_S", DEFAULT_BREAKER_COOLDOWN_S, 0.001)


def _now() -> float:
    """Reloj monotono (no salta con cambios de hora). Funcion aparte para que las pruebas lo controlen."""
    return time.monotonic()


def reset_breaker() -> None:
    """Vuelve al estado cerrado (pruebas y arranque)."""
    global _breaker_consecutive_failures, _breaker_open_until, _breaker_trial_in_flight
    _breaker_consecutive_failures = 0
    _breaker_open_until = 0.0
    _breaker_trial_in_flight = False


def _breaker_allows_call() -> bool:
    """
    ¿Se puede llamar al LLM ahora? Marca la llamada de prueba si toca (semiabierto).

    - Cerrado (_breaker_open_until == 0): si.
    - Abierto y aun dentro del tiempo de espera: no.
    - Tiempo de espera cumplido: si, pero solo UNA (la de prueba); las demas, no,
      hasta que esa prueba termine.
    """
    global _breaker_trial_in_flight
    if _breaker_open_until == 0.0:
        return True
    if _now() < _breaker_open_until or _breaker_trial_in_flight:
        return False
    _breaker_trial_in_flight = True
    logger.info("intent_llm_router_breaker state=half_open (llamada de prueba)")
    return True


def _breaker_record(success: bool) -> None:
    """
    Registra el resultado de una llamada real al LLM.

    success=True  -> el LLM respondio (cualquier etiqueta): se cierra el corte y el contador vuelve a 0.
    success=False -> tiempo agotado o error: +1 fallo seguido; al llegar al limite (o si fallo la
                     llamada de prueba) se abre el corte durante el tiempo de espera.
    """
    global _breaker_consecutive_failures, _breaker_open_until, _breaker_trial_in_flight
    was_trial = _breaker_trial_in_flight
    _breaker_trial_in_flight = False
    if success:
        if _breaker_open_until != 0.0:
            logger.info("intent_llm_router_breaker state=closed (el LLM vuelve a responder)")
        _breaker_consecutive_failures = 0
        _breaker_open_until = 0.0
        return
    _breaker_consecutive_failures += 1
    if was_trial or _breaker_consecutive_failures >= _breaker_failure_limit():
        cooldown = _breaker_cooldown_s()
        _breaker_open_until = _now() + cooldown
        # WARNING: es un estado degradado que alguien debe poder ver (y contar) en Cloud Logging
        logger.warning(
            "intent_llm_router_breaker state=open failures=%d cooldown_s=%.0f trial=%s",
            _breaker_consecutive_failures, cooldown, was_trial,
        )


def parse_router_label(text: Optional[str]) -> str:
    """
    Normaliza la respuesta del modelo a una etiqueta conocida, o "invalid".

    Identica a parse_label del laboratorio (r32_m4_llm.py), para que produccion lea
    las respuestas igual que se midieron:
      1. Quita espacios, comillas, acentos graves y puntos de los extremos; minusculas.
      2. Si es exactamente una etiqueta -> esa etiqueta.
      3. Si una (y solo una) etiqueta aparece como palabra suelta ("label: policy_return")
         -> esa etiqueta. Si aparecen varias o ninguna -> "invalid".
    """
    normalized = (text or "").strip().strip("`'\".").lower()
    if normalized in ROUTER_TOPICS:
        return normalized
    found = [label for label in ROUTER_TOPICS if re.search(rf"\b{re.escape(label)}\b", normalized)]
    return found[0] if len(found) == 1 else LABEL_INVALID


def parse_moment_label(text: Optional[str]) -> str:
    """
    R-54: normaliza la respuesta de la pregunta de momento a "shopping", "order_change", "return_exchange" o "invalid".
    Misma regla que parse_router_label: coincidencia exacta o UNA sola etiqueta como palabra completa.
    """
    normalized = (text or "").strip().strip("`'\".").lower()
    if normalized in MOMENT_LABELS:
        return normalized
    found = [label for label in MOMENT_LABELS if re.search(rf"\b{re.escape(label)}\b", normalized)]
    return found[0] if len(found) == 1 else LABEL_INVALID


def moment_user_message(query: str) -> str:
    """El mensaje de la clienta, delimitado (igual que policy_classifier_prompt.user_message de R-41)."""
    return f'Customer message:\n"""\n{query}\n"""'


async def check_purchase_moment(query: str) -> str:
    """
    R-54: ¿en que momento esta la persona? Devuelve "shopping", "order_change", "return_exchange", "invalid",
    "failed" o "breaker_open". NUNCA lanza excepciones.

    Usa el mismo cliente (modelo, max_tokens 12, temperatura 0), el mismo limite de tiempo y el mismo corte que el
    enrutador: si OpenRouter falla, los dos dejan de llamar a la vez. Solo cuenta para el corte el tiempo agotado y
    los errores. El texto del cliente no va al log (solo su longitud).
    """
    start = time.perf_counter()
    if not _breaker_allows_call():
        logger.info("intent_llm_router_moment result=%s ms=0 error=- query_chars=%d",
                    MOMENT_BREAKER_OPEN, len(query or ""))
        return MOMENT_BREAKER_OPEN
    error_name = "-"
    try:
        client = _get_router_client()
        response = await asyncio.wait_for(
            client.complete(MOMENT_CHECK_PROMPT, moment_user_message(query)),
            timeout=_router_timeout_s(),
        )
        result = parse_moment_label(response.content)
    except Exception as error:  # noqa: BLE001 -- nunca rompe la respuesta
        result, error_name = MOMENT_FAILED, type(error).__name__
    _breaker_record(success=result != MOMENT_FAILED)
    logger.info("intent_llm_router_moment result=%s ms=%.0f error=%s query_chars=%d",
                result, (time.perf_counter() - start) * 1000, error_name, len(query or ""))
    return result


def parse_shipping_label(text: Optional[str]) -> str:
    """
    R-51 envios: normaliza la respuesta a "shopping", "order", "policy" o "invalid". Misma regla que
    parse_moment_label: coincidencia exacta o UNA sola etiqueta como palabra completa.
    """
    normalized = (text or "").strip().strip("`'\".").lower()
    if normalized in SHIPPING_LABELS:
        return normalized
    found = [label for label in SHIPPING_LABELS if re.search(rf"\b{re.escape(label)}\b", normalized)]
    return found[0] if len(found) == 1 else LABEL_INVALID


async def check_shipping_shopping(query: str) -> str:
    """
    R-51 envios: ¿es una compra con condicion de envio? Devuelve "shopping", "order", "policy", "invalid", "failed"
    o "breaker_open". NUNCA lanza excepciones.

    Copia del patron de check_purchase_moment: el mismo cliente (modelo, max_tokens 12, temperatura 0), el mismo
    limite de tiempo y el mismo corte (si OpenRouter falla, el enrutador y las dos preguntas dejan de llamar a la vez).
    Linea propia en el log (intent_llm_router_shipping_check), sin el texto del cliente (solo su longitud).
    """
    start = time.perf_counter()
    if not _breaker_allows_call():
        logger.info("intent_llm_router_shipping_check result=%s ms=0 error=- query_chars=%d",
                    MOMENT_BREAKER_OPEN, len(query or ""))
        return MOMENT_BREAKER_OPEN
    error_name = "-"
    try:
        client = _get_router_client()
        response = await asyncio.wait_for(
            client.complete(SHIPPING_CHECK_PROMPT, moment_user_message(query)),
            timeout=_router_timeout_s(),
        )
        result = parse_shipping_label(response.content)
    except Exception as error:  # noqa: BLE001 -- nunca rompe la respuesta
        result, error_name = MOMENT_FAILED, type(error).__name__
    _breaker_record(success=result != MOMENT_FAILED)
    logger.info("intent_llm_router_shipping_check result=%s ms=%.0f error=%s query_chars=%d",
                result, (time.perf_counter() - start) * 1000, error_name, len(query or ""))
    return result


def should_rescue(intent_result: Optional[IntentDetectionResult], effective_threshold: float) -> bool:
    """
    ¿Este resultado acabaria hoy en el menu de ayuda? (disparador T1)

    Es la misma condicion con la que el handler entrega el menu: intencion INFORMATIVA,
    tema "unknown" y confianza suficiente para entrar en la rama informativa. Con
    confianza por debajo del umbral el mensaje ya va a productos y no se toca.
    """
    if intent_result is None:
        return False
    return (
        intent_result.primary_intent == IntentType.INFORMATIONAL
        and intent_result.sub_intent == "unknown"
        and intent_result.confidence >= effective_threshold
    )


def current_route(intent_result: Optional[IntentDetectionResult], effective_threshold: float) -> str:
    """
    Ruta que el handler daria HOY al mensaje (ROUTE_NOW_*), sin la capa LLM.

    Copia de la decision de mcp_conversation_handler.py justo despues de esta capa:
      confianza >= umbral y INFORMATIONAL -> pagina de ayuda (o menu si el tema es "unknown")
      confianza >= umbral y GREETING      -> plantilla de saludo
      cualquier otro caso                 -> busqueda de productos
    (TRANSACTIONAL, y tambien INFORMATIONAL/GREETING por debajo del umbral, van a productos.)
    Es la misma funcion que usa el laboratorio (ruta_del_handler) para simular T5p.
    """
    if intent_result is None or intent_result.confidence < effective_threshold:
        return ROUTE_NOW_PRODUCTS
    if intent_result.primary_intent == IntentType.INFORMATIONAL:
        return ROUTE_NOW_KB
    if intent_result.primary_intent == IntentType.GREETING:
        return ROUTE_NOW_GREETING
    return ROUTE_NOW_PRODUCTS


def should_route_with_llm(intent_result: Optional[IntentDetectionResult], effective_threshold: float,
                          detected_method: str, trigger: str) -> bool:
    """
    ¿Se consulta al LLM para este mensaje?

    t1  -> solo si acabaria en el menu de ayuda (should_rescue).
    t5p -> (1) el menu de ayuda, siempre (asi T5p hace todo lo que hacia T1);
           (2) nunca lo que hoy va a productos (protege las compras: ver R-38, T5 perdia 19-22);
           (3) nunca una decision de las reglas con confianza >= 0,8 (patrones seguros,
               saludo puro de R-36, manchas de R-37);
               R-47: salvo la pagina de tallas con INTENT_ROUTER_CHECK_SIZING_RULES encendido;
           (4) el resto: paginas de ayuda decididas por sklearn/MiniLM o por reglas
               debiles, y saludos detectados por MiniLM ("bonjour je veux suivre ma commande").
    Diferencia con la simulacion de R-38: (1) y el saludo puro de reglas. En los 747
    mensajes medidos no cambian ningun resultado (0 menus con reglas >= 0,8; los 4 saludos
    puros de reglas recibian "none") [V, DCT 7.46]; ahorran una llamada en cada "hola".
    """
    if intent_result is None:
        return False
    if should_rescue(intent_result, effective_threshold):                       # (1)
        return True
    if trigger != TRIGGER_T5P:
        return False
    if current_route(intent_result, effective_threshold) == ROUTE_NOW_PRODUCTS:  # (2)
        return False
    if detected_method in RULE_METHODS and intent_result.confidence >= SAFE_RULE_CONFIDENCE:  # (3)
        # R-47: una decision de reglas de un tema de ALWAYS_CHECK_RULE_TOPICS (la pagina de tallas) no es segura:
        # se consulta al enrutador (con el interruptor encendido). El resto de reglas seguras no cambia.
        if not (check_sizing_rules_enabled() and intent_result.sub_intent in ALWAYS_CHECK_RULE_TOPICS):
            return False
    return True                                                                  # (4)


def should_check_product_route(intent_result: Optional[IntentDetectionResult], effective_threshold: float,
                               detected_method: str, trigger: str) -> bool:
    """
    R-54: ¿se consulta al enrutador un mensaje que HOY va a la busqueda de productos?

    Es una funcion aparte de should_route_with_llm a proposito: alli la regla (2) "nunca productos" sigue
    intacta (y sus pruebas de R-38), y lo que se haga con la respuesta tambien es distinto (solo paginas
    post-compra, ver apply_post_purchase_decision). Las dos funciones nunca son ciertas a la vez: esta exige
    la ruta de productos y should_route_with_llm la excluye.

    Se consulta solo si TODO se cumple:
      - interruptor INTENT_ROUTER_CHECK_POST_PURCHASE encendido y disparador t5p;
      - la ruta de hoy es productos (current_route);
      - no es una decision segura de las reglas (>= 0,8). Con el umbral de 0,60 ya no lo seria; se comprueba
        igualmente para que subir PRODUCT_ROUTE_CHECK_CONFIDENCE nunca toque las reglas seguras;
      - la confianza es < PRODUCT_ROUTE_CHECK_CONFIDENCE (el detector no tenia pruebas claras).
    """
    if intent_result is None:
        return False
    if trigger != TRIGGER_T5P or not check_post_purchase_enabled():
        return False
    if current_route(intent_result, effective_threshold) != ROUTE_NOW_PRODUCTS:
        return False
    if detected_method in RULE_METHODS and intent_result.confidence >= SAFE_RULE_CONFIDENCE:
        return False
    return intent_result.confidence < PRODUCT_ROUTE_CHECK_CONFIDENCE


def apply_post_purchase_decision(intent_result: IntentDetectionResult, decision: RouterDecision,
                                 effective_threshold: float) -> IntentDetectionResult:
    """
    R-54: aplica la respuesta del enrutador a un mensaje de la ruta de productos. ASIMETRICA:

    - Pagina post-compra (POST_PURCHASE_TOPICS) -> INFORMATIONAL con esa pagina.
      La confianza sube, si hace falta, hasta el umbral del handler (`effective_threshold`): el handler solo
      entra en la rama informativa con `confidence >= umbral`, y un mensaje de la ruta de productos puede
      estar por debajo (p. ej. INFORMATIONAL de reglas con 0,55 y umbral 0,70). Sin esto el cambio se
      ignoraria en silencio. En los 984 mensajes grabados no ocurre (las 152 consultas son TRANSACTIONAL con
      umbral 0,50 y confianza >= 0,50), pero el codigo no debe depender de eso. La confianza original queda
      en `reasoning`.
    - Cualquier otra respuesta (product_search, otra pagina, none, invalid, fallo, corte abierto) -> el MISMO
      objeto, sin cambios: la busqueda de productos de hoy. Nunca peor que sin R-54.
    Nunca modifica el objeto recibido (model_copy crea uno nuevo).
    """
    if decision.route == ROUTE_ROUTER_TOPIC and decision.label in POST_PURCHASE_TOPICS:
        return intent_result.model_copy(update={
            "primary_intent": IntentType.INFORMATIONAL,
            "sub_intent": decision.label,
            "confidence": max(intent_result.confidence, effective_threshold),
            "reasoning": (f"LLM router (R-54): post-purchase topic={decision.label}; "
                          f"antes: confidence={intent_result.confidence:.3f} {intent_result.reasoning}"),
        })
    return intent_result


def apply_kb_moment(decision: RouterDecision, moment: str) -> RouterDecision:
    """
    R-58: en la ruta de PAGINA DE AYUDA, convierte la respuesta de la pregunta de momento en la decision que se
    aplicara (con apply_router_decision, sin cambios). Solo se llama cuando el enrutador dijo devoluciones o cambios
    de pedido (MOMENT_CHECK_TOPICS).

      shopping        -> product_search: la busqueda de productos; R-41 anade el parrafo de devoluciones/cambios
                         (se lanza al empezar la ruta de productos, venga el mensaje de donde venga).
                         Ej.: "sudadera con capucha gris, devolucion gratuita??".
      order_change    -> la pagina account_modifications (pedido hecho que aun no ha llegado).
      return_exchange -> la pagina policy_return (ya lo tiene, o pregunta general de devoluciones/cambios).
      cualquier otra  -> la MISMA decision del enrutador (invalid, failed, breaker_open): como sin R-58.

    Diferencia con la ruta de productos (R-54): alli, sin respuesta valida, el mensaje se queda en productos; aqui se
    queda en la pagina que eligio el enrutador. En los dos casos, "como hoy". Medicion (DCT nuevo, 5.1): en 1 194
    respuestas grabadas de posventa en esta ruta, la pregunta nunca contesto "shopping".
    El elapsed_ms del enrutador se conserva (la pregunta de momento registra su propio tiempo en su log).
    """
    if moment == LABEL_MOMENT_SHOPPING:
        return RouterDecision(label=LABEL_PRODUCT_SEARCH, route=ROUTE_ROUTER_PRODUCT_SEARCH,
                              elapsed_ms=decision.elapsed_ms, model=decision.model)
    if moment in MOMENT_TO_TOPIC:
        return RouterDecision(label=MOMENT_TO_TOPIC[moment], route=ROUTE_ROUTER_TOPIC,
                              elapsed_ms=decision.elapsed_ms, model=decision.model)
    return decision


def apply_kb_shipping(decision: RouterDecision, answer: str) -> RouterDecision:
    """
    R-51 envios: en la ruta de PAGINA DE AYUDA, cuando el enrutador dijo envios (SHIPPING_CHECK_TOPICS).
      shopping       -> product_search: la busqueda de productos; R-41 anade coste, plazo o destino de envio.
                        Ej.: "hi do u sell silk scarves with free shipping?".
      cualquier otra -> la MISMA decision del enrutador (order, policy, invalid, failed, breaker_open): la pagina
                        de envios, como sin esta rama. "order" no se manda a otra pagina en este cambio.
    El elapsed_ms del enrutador se conserva (la pregunta registra su propio tiempo en su log).
    """
    if answer == LABEL_SHIPPING_SHOPPING:
        return RouterDecision(label=LABEL_PRODUCT_SEARCH, route=ROUTE_ROUTER_PRODUCT_SEARCH,
                              elapsed_ms=decision.elapsed_ms, model=decision.model)
    return decision


def apply_router_decision(intent_result: IntentDetectionResult, decision: RouterDecision) -> IntentDetectionResult:
    """
    Devuelve el resultado de intencion que el handler debe usar despues de la capa LLM.

    - Tema de pagina  -> INFORMATIONAL con ese sub_intent. La confianza no cambia: el
                         mensaje ya pasaba el umbral (iba a una pagina, al menu o al
                         saludo), asi que sigue entrando en la rama informativa, ahora con
                         la pagina que eligio el LLM. Con T5p el resultado puede venir de
                         un saludo (GREETING): por eso se fija tambien primary_intent.
    - product_search  -> TRANSACTIONAL / product_search (misma convencion que usa el
                         detector hibrido cuando el ML cambia la intencion a compra).
    - Cualquier otra cosa (none, invalid, fallo, corte abierto) -> el MISMO objeto, sin
                         cambios (la ruta de hoy: menu, pagina o saludo, como antes).
    Nunca modifica el objeto recibido (model_copy crea uno nuevo).
    """
    if decision.route == ROUTE_ROUTER_TOPIC and decision.label in ROUTER_KB_TOPICS:
        return intent_result.model_copy(update={
            "primary_intent": IntentType.INFORMATIONAL,
            "sub_intent": decision.label,
            "reasoning": f"LLM router (R-32 M4): topic={decision.label}; antes: {intent_result.reasoning}",
        })
    if decision.route == ROUTE_ROUTER_PRODUCT_SEARCH:
        return intent_result.model_copy(update={
            "primary_intent": IntentType.TRANSACTIONAL,
            "sub_intent": LABEL_PRODUCT_SEARCH,
            "reasoning": f"LLM router (R-32 M4): product_search; antes: {intent_result.reasoning}",
        })
    return intent_result


def _get_router_client():
    """Crea (una vez) el cliente OpenRouter con la configuracion propia de este uso."""
    global _router_client
    if _router_client is None:
        # Imports locales: este modulo se importa en el handler y no debe arrastrar
        # openai/anthropic si la capa esta apagada.
        from src.api.core.claude_config import get_intent_router_llm_config
        from src.api.core.llm_client import UnifiedLLMClient
        config = get_intent_router_llm_config()
        _router_client = UnifiedLLMClient(
            provider=config["provider"],
            model=config["model"],
            max_tokens=config["max_tokens"],
            temperature=config["temperature"],
        )
        logger.info(
            "intent_llm_router client created (use=%s model=%s model_source=%s max_tokens=%d "
            "temperature=%.1f prompt_sha256=%s)",
            config["use"], config["model"], config["model_source"], config["max_tokens"],
            config["temperature"], ROUTER_PROMPT_SHA256[:12],
        )
    return _router_client


async def classify_unknown_route(query: str, trigger: str = TRIGGER_T1, before: str = "kb:unknown") -> RouterDecision:
    """
    Pregunta al LLM que pagina responde `query`. NUNCA lanza excepciones.

    Devuelve un RouterDecision y cuenta la decision en la metrica. El texto del
    cliente no se escribe en el log (solo su longitud): puede contener datos personales.
    `trigger` y `before` (la ruta de hoy, p. ej. "kb:policy_return" o "greeting") solo van
    al log, AL FINAL de la linea: los filtros de las metricas de la alerta buscan
    "intent_llm_router route=failed" y "...breaker state=open" y no cambian (R-38).
    """
    start = time.perf_counter()
    if not _breaker_allows_call():
        # Corte abierto: sin llamada (el menu al instante). Se cuenta y se registra igual
        # que el resto de decisiones para que el tiempo con el corte abierto sea visible.
        decision = RouterDecision(label="", route=ROUTE_ROUTER_BREAKER_OPEN, elapsed_ms=0.0)
        record_llm_route(USE_INTENT_ROUTER, decision.route)
        logger.info(
            "intent_llm_router route=%s label=- ms=0 model=- error=- query_chars=%d trigger=%s before=%s",
            decision.route, len(query or ""), trigger, before,
        )
        return decision
    try:
        client = _get_router_client()
        response = await asyncio.wait_for(
            client.complete(ROUTER_SYSTEM_PROMPT, query),
            timeout=_router_timeout_s(),
        )
        elapsed_ms = (time.perf_counter() - start) * 1000
        label = parse_router_label(response.content)
        if label in ROUTER_KB_TOPICS:
            route = ROUTE_ROUTER_TOPIC
        elif label == LABEL_PRODUCT_SEARCH:
            route = ROUTE_ROUTER_PRODUCT_SEARCH
        else:
            route = ROUTE_ROUTER_NO_LABEL   # none o invalid: se mantiene el menu
        decision = RouterDecision(label=label, route=route, elapsed_ms=elapsed_ms, model=response.model or "")
    except Exception as error:  # noqa: BLE001 -- la capa de rescate nunca rompe la respuesta
        elapsed_ms = (time.perf_counter() - start) * 1000
        # asyncio.TimeoutError no tiene mensaje: el tipo basta para distinguir tiempo agotado y error
        decision = RouterDecision(label="", route=ROUTE_ROUTER_FAILED, elapsed_ms=elapsed_ms,
                                  error=type(error).__name__)

    # El corte solo cuenta tiempo agotado y errores; "none"/"invalid" son respuestas del LLM
    _breaker_record(success=decision.route != ROUTE_ROUTER_FAILED)
    record_llm_route(USE_INTENT_ROUTER, decision.route)
    # Token fijo `intent_llm_router` para contar en Cloud Logging (como kb_unavailable_reply)
    logger.info(
        "intent_llm_router route=%s label=%s ms=%.0f model=%s error=%s query_chars=%d trigger=%s before=%s",
        decision.route, decision.label or "-", decision.elapsed_ms, decision.model or "-",
        decision.error or "-", len(query or ""), trigger, before,
    )
    return decision


def _route_label(intent_result: IntentDetectionResult, effective_threshold: float) -> str:
    """Ruta de hoy en texto para el log: "kb:<tema>", "greeting" o "products"."""
    route = current_route(intent_result, effective_threshold)
    return f"kb:{intent_result.sub_intent}" if route == ROUTE_NOW_KB else route


async def route_with_llm(intent_result: Optional[IntentDetectionResult], query: str,
                         effective_threshold: float, detected_method: str = "") -> Optional[IntentDetectionResult]:
    """
    Punto de entrada del handler (R-38). Si la capa esta encendida y el disparador
    (INTENT_ROUTER_TRIGGER) dice que este mensaje se consulta, pregunta al LLM y devuelve
    el resultado corregido. En cualquier otro caso devuelve `intent_result` tal cual, sin
    llamar al LLM. `detected_method` es el metodo del detector hibrido (rule_based,
    ml_fallback, miniml_semantic...) que el handler ya guarda en `_detected_method`.
    R-54: con INTENT_ROUTER_CHECK_POST_PURCHASE encendido, los mensajes dudosos de la ruta de
    productos tambien se consultan, pero solo pueden pasar a una pagina post-compra.
    R-58: con INTENT_ROUTER_MOMENT_KB_ROUTE encendido, en la ruta de pagina de ayuda la pregunta de momento
    decide cuando el enrutador dice devoluciones o cambios de pedido (apply_kb_moment).
    R-51 envios: con INTENT_ROUTER_SHIPPING_SHOPPING encendido, en la ruta de pagina de ayuda una pregunta propia
    decide cuando el enrutador dice envios: solo una compra con condicion de envio pasa a productos (apply_kb_shipping).
    """
    if not is_router_enabled():
        return intent_result
    trigger = router_trigger()
    if should_check_product_route(intent_result, effective_threshold, detected_method, trigger):
        # R-54: ruta de productos con decision dudosa. before="products" en el log de classify_unknown_route
        # identifica estas consultas (sin R-54, T5p nunca consulta la ruta de productos).
        decision = await classify_unknown_route(query, trigger=trigger, before=ROUTE_NOW_PRODUCTS)
        moment = "-"
        if decision.route == ROUTE_ROUTER_TOPIC and decision.label in MOMENT_CHECK_TOPICS:
            # "devoluciones" o "cambios de pedido": la pagina la decide el MOMENTO, no la etiqueta del enrutador (que
            # confunde "cambiar algo ya recibido" con "cambiar un pedido", 7.113). "shopping", "invalid", fallo o
            # corte abierto -> se queda en productos (como hoy); R-41 anade el parrafo si detecta la condicion.
            moment = await check_purchase_moment(query)
            if moment in MOMENT_TO_TOPIC:
                page = RouterDecision(label=MOMENT_TO_TOPIC[moment], route=ROUTE_ROUTER_TOPIC,
                                      elapsed_ms=decision.elapsed_ms)
                updated = apply_post_purchase_decision(intent_result, page, effective_threshold)
            else:
                updated = intent_result
        else:
            updated = apply_post_purchase_decision(intent_result, decision, effective_threshold)
        # Linea propia para contar en Cloud Logging cuantas consultas cambian de ruta (applied=yes) y a que pagina
        # (page=), y cuantas se quedan en productos (applied=no). label= es lo que dijo el enrutador y moment= lo que
        # dijo la pregunta de momento ("-" si no se hizo). Sin el texto del cliente.
        logger.info(
            "intent_llm_router_post_purchase applied=%s label=%s route=%s moment=%s page=%s confidence=%.3f method=%s",
            "yes" if updated is not intent_result else "no", decision.label or "-", decision.route, moment,
            updated.sub_intent if updated is not intent_result else "-", intent_result.confidence, detected_method or "-",
        )
        return updated
    if not should_route_with_llm(intent_result, effective_threshold, detected_method, trigger):
        return intent_result
    before = _route_label(intent_result, effective_threshold)
    decision = await classify_unknown_route(query, trigger=trigger, before=before)
    if check_kb_moment_enabled() and decision.route == ROUTE_ROUTER_TOPIC and decision.label in MOMENT_CHECK_TOPICS:
        # R-58: el enrutador mira el TEMA ("devoluciones", "cambios de pedido"), no el MOMENTO. Una compra con
        # condicion ("pantalon de pana marron, es gratis devolverlo?") acababa en la pagina de devoluciones o en la de
        # cambios de pedido sin ver el producto, y un cambio de algo ya recibido en cambios de pedido (R-56).
        # La misma pregunta de momento de R-54 decide; sin respuesta valida, la decision del enrutador (como hoy).
        moment = await check_purchase_moment(query)
        final = apply_kb_moment(decision, moment)
        # Linea propia para Cloud Logging (sin el texto del cliente): cuantas veces se pregunta, que contesta y a
        # donde va el mensaje (page=products = busqueda de productos).
        logger.info(
            "intent_llm_router_kb_moment label=%s moment=%s page=%s changed=%s before=%s",
            decision.label, moment, "products" if final.route == ROUTE_ROUTER_PRODUCT_SEARCH else final.label,
            "yes" if final.label != decision.label else "no", before,
        )
        decision = final
    elif (check_shipping_shopping_enabled() and decision.route == ROUTE_ROUTER_TOPIC
          and decision.label in SHIPPING_CHECK_TOPICS):
        # R-51 envios: el enrutador mira el TEMA ("envios"); una compra con condicion de envio acababa en la pagina
        # de envios sin ver el producto. Una pregunta propia decide; solo "shopping" cambia la ruta.
        answer = await check_shipping_shopping(query)
        final = apply_kb_shipping(decision, answer)
        # Linea propia para Cloud Logging (sin el texto del cliente), como intent_llm_router_kb_moment.
        logger.info(
            "intent_llm_router_kb_shipping label=%s answer=%s page=%s changed=%s before=%s",
            decision.label, answer, "products" if final.route == ROUTE_ROUTER_PRODUCT_SEARCH else final.label,
            "yes" if final.label != decision.label else "no", before,
        )
        decision = final
    return apply_router_decision(intent_result, decision)


async def rescue_if_unknown(intent_result: Optional[IntentDetectionResult], query: str,
                            effective_threshold: float) -> Optional[IntentDetectionResult]:
    """
    Disparador T1 explicito (R-32 M4): si el mensaje iba a acabar en el menu de ayuda y la
    capa esta encendida, pregunta al LLM. Se conserva para compatibilidad; el handler usa
    route_with_llm desde R-38.
    """
    if not should_rescue(intent_result, effective_threshold) or not is_router_enabled():
        return intent_result
    decision = await classify_unknown_route(query)
    return apply_router_decision(intent_result, decision)
