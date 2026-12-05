# prompt_clasificador_r41.py -- R-41 opcion 1 [Y 05/12], paso 2: clasificador LLM de condiciones de politica
# ==========================================================================================================
# Solo se consulta cuando el FILTRO AMPLIO (policy_condition.policy_filter_hit) se activa. Decide si el mensaje
# menciona un tema de politica y cual. Las definiciones de las etiquetas son las de las decisiones de Yasmani del
# 05/12 (criterios_r41.md y r41_revision_etiquetas.md): "fecha concreta en una compra = plazo de entrega" y destino
# del envio como cuarto tema.
#
# Version 3 (05/12, DESARROLLO). Historia:
#   v1 (8e7661a4): ejemplo "a dress for a wedding on Saturday" -> el LLM tomaba CUALQUIER boda como plazo (trafico).
#   v2 (f21b33e1): "una ocasion sin fecha no es plazo" -> corrigio el trafico pero se paso: perdio ocasiones CON fecha
#       ("un vestido para una boda el sabado", "bikini para mi viaje del 20 de diciembre", "para Nochebuena",
#       "para este fin de semana", "regalar en Navidad").
#   v3: la regla se formula como una PRUEBA (¿hay un dia, fecha o fiesta?) con pares de ejemplos que solo se
#       diferencian en la fecha; y "donde vive la clienta" sin pedir envio no es destino (ronda 1, P-22).
# Se mide en desarrollo (bateria, ronda 1, ronda 2, trafico) y se CONGELA antes de la ronda 3.

# Parametros: modelo openai/gpt-4.1-mini (el del enrutado R-32 M4, latencia medida ~0,9 s), temperatura 0,
# max_tokens 40 (la respuesta es un JSON de una linea).

import hashlib
import json
import re

MODEL = "openai/gpt-4.1-mini"
TEMPERATURE = 0
MAX_TOKENS = 40

# Etiquetas validas, en el orden fijo del detector (policy_condition._TOPIC_ORDER)
LABELS = ("shipping_cost", "delivery_time", "shipping_destination", "returns")

SYSTEM_PROMPT = """You read ONE message that a customer wrote in the chat of an online fashion store. The message is in Spanish, English or French and is usually informal (typos, abbreviations, no accents).

Decide which STORE-POLICY topics the message mentions, either as a condition for the products they want ("sneakers with free shipping") or as a question ("do you ship to Colombia?"). Use these labels:

- "shipping_cost": the price of shipping: free or cheap shipping, no delivery charge, not paying for shipping, how much shipping costs.
- "delivery_time": when the products will arrive: fast, express or urgent delivery; arriving by a day or a date, today, tomorrow, within some hours or days; complaints or questions about an order that has not arrived yet. ALSO when the customer needs the product for a specific DAY, DATE or HOLIDAY, because it must arrive before it. Test: does the message name a day, a date or a holiday (Saturday, tomorrow, this weekend, December 20, Christmas, Christmas Eve, New Year's Eve, Mother's Day)? If yes, it is delivery_time, also when there is an event:
    "a dress for a wedding on Saturday" -> delivery_time | "a dress for a wedding" -> no label
    "a bikini for my trip on December 20" -> delivery_time | "a bikini for my trip" -> no label
    "something elegant for dinner tomorrow" -> delivery_time | "something elegant for a dinner" -> no label
    "a bag to give for Christmas" -> delivery_time | "a Christmas sweater with reindeer" -> no label (style)
- "shipping_destination": the customer wants the products shipped or delivered to a place (a country, region or city): "do you ship to Colombia?", "sneakers with delivery to Peru", "I live in Lyon, do you ship there?". A place where the clothes will be worn, a trip, or where the customer lives WITHOUT asking to send the products there ("boots for a trip to Iceland", "summer dresses, I live in Madrid") is NOT a shipping destination.
- "returns": returning or sending back products, exchanging them, getting a refund, return conditions or costs.

Use NO label when the words only look like a policy topic:
- speed or quickness that is about the product or an activity, not the delivery ("sneakers for running fast", "a quick-dry swimsuit");
- "free" or "gratis" that is not about shipping ("a free gift with my purchase", "wrinkle-free shirts", "sugar-free");
- "return" or "devolver" in another sense ("a gift to return the favor", "a return to 90s style");
- seasons, months without a day, habits or times of day ("for when winter arrives", "clothes for summer", "for going out on Saturdays", "to wear in the morning");
- a holiday used as a style ("a Christmas sweater with reindeer");
- an event or occasion with NO day, date or holiday ("a dress for a wedding", "party shoes"); a place where the clothes will be worn, a trip, or where the customer lives (see above);
- changing the address, size or other details of an order already placed;
- product attributes, price, materials, care, sizes or stock ("under 50 euros", "is it in stock?", "will you restock it?").

Return ONLY a JSON object on one line, with the labels in any order and no other text:
{"topics": ["shipping_cost", "returns"]}
If no policy topic is mentioned: {"topics": []}"""

PROMPT_SHA256 = hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest()


def user_message(query: str) -> str:
    """El mensaje de la clienta, tal cual, delimitado (no se interpreta como instrucciones)."""
    return f'Customer message:\n"""\n{query}\n"""'


def parse_topics(text):
    """
    Devuelve una tupla de etiquetas validas en el orden de LABELS, o None si la respuesta no es un JSON valido con
    "topics" lista (None = fallo -> en produccion se usan las frases del detector).
    Las etiquetas desconocidas se descartan (no invalidan el resto).
    """
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    topics = data.get("topics") if isinstance(data, dict) else None
    if not isinstance(topics, list):
        return None
    found = {str(t).strip().lower() for t in topics}
    return tuple(t for t in LABELS if t in found)


if __name__ == "__main__":
    print("prompt_sha256", PROMPT_SHA256)
    assert parse_topics('{"topics": ["returns", "shipping_cost"]}') == ("shipping_cost", "returns")
    assert parse_topics('```json\n{"topics": []}\n```') == ()
    assert parse_topics('{"topics": ["foo"]}') == ()
    assert parse_topics("no") is None and parse_topics('{"x": 1}') is None
    print("ok")
