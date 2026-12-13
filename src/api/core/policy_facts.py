# policy_facts.py -- R-41 (respuestas combinadas: productos + un parrafo de la politica de la tienda), opcion 2
# ==============================================================================================================
# "LLM para leer, codigo para escribir" [Y 05/12]: la respuesta de politica la escribe el CODIGO con:
#   1. una FICHA de politica por tienda, pagina e idioma (datos estructurados; cada dato con la cita literal de la
#      pagina que lo respalda; null = "la pagina no lo dice");
#   2. PLANTILLAS por idioma, iguales para todas las tiendas;
#   3. una GUARDIA: la ficha guarda el sha256 del contenido de la pagina con el que se hizo; si la pagina actual de la
#      base de conocimiento (kb_contents.content_hash) es otra, NO se escribe ningun dato, solo el cierre que nombra
#      la pagina. Nunca se dice un dato viejo.
#
# Ningun LLM interviene aqui. Hoy la ficha de la tienda demo se ha escrito a mano y se verifica con verify_ficha();
# mas adelante la extraera un LLM cuando cambie la pagina y pasara la MISMA verificacion antes de activarse.
#
# Version de laboratorio (05/12/2026). Sin dependencias fuera de la libreria estandar.

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

# Orden fijo: primero la pagina de envios, despues la de devoluciones (como policy_condition._TOPIC_ORDER)
TOPIC_PAGE = {"shipping_cost": "policy_shipping", "delivery_time": "policy_shipping",
              "shipping_destination": "policy_shipping", "returns": "policy_return",
              "pickup": "policy_shipping"}
PAGE_ORDER = ("policy_shipping", "policy_return")
# R-63 (a): "pickup" no lo da el clasificador; lo anade el codigo con has_pickup_reference (combined_policy_answer)
SHIPPING_TOPIC_ORDER = ("shipping_cost", "delivery_time", "shipping_destination", "pickup")


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# 1. Verificacion de la ficha contra la pagina (la misma para la ficha manual y para la futura extraccion con LLM)
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def content_sha256(text: str) -> str:
    """Igual que ShopifyKBSyncService._compute_content_hash: sha256 del texto en UTF-8."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _plain(text: str) -> str:
    """Texto comparable: sin marcas de markdown (**, #, -), espacios colapsados. Mantiene tildes y mayusculas."""
    text = text.replace("**", "")
    text = re.sub(r"[ \t]+", " ", text)
    return text


def _facts(node, path=""):
    """Recorre la ficha y devuelve (ruta, valor, cita) de cada hoja {"value": ..., "evidence": ...}."""
    if isinstance(node, dict):
        if set(node) == {"value", "evidence"}:
            yield path, node["value"], node["evidence"]
            return
        for k, v in node.items():
            yield from _facts(v, f"{path}.{k}" if path else k)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _facts(v, f"{path}[{i}]")


def verify_ficha(ficha: dict, page_text: str) -> List[str]:
    """
    Lista de problemas (vacia = la ficha es valida para ESTA pagina):
      - el sha256 de la pagina no es el de la ficha;
      - una cita no aparece literalmente en la pagina;
      - un valor (texto o numero) no aparece dentro de su cita (sin distinguir mayusculas).
    Es una comprobacion MECANICA: no decide si la ficha esta completa, solo que nada de lo que dice es inventado.
    """
    problems = []
    if ficha.get("source_content_sha256") != content_sha256(page_text):
        problems.append("la pagina no es la de la ficha (sha256 distinto)")
    plain_page = _plain(page_text)
    for path, value, evidence in _facts(ficha):
        if _plain(evidence) not in plain_page:
            problems.append(f"{path}: la cita no esta en la pagina: {evidence!r}")
        # mayusculas/minusculas no cambian el dato ("standard" en "Standard shipping"); los numeros, si
        if not isinstance(value, bool) and str(value).casefold() not in evidence.casefold():
            problems.append(f"{path}: el valor {value!r} no esta en su cita")
    return problems


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# 2. Plantillas por idioma (iguales para todas las tiendas). {v} = valores de la ficha.
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

TEXTS = {
    "es": {
        "money": "${amount} {currency}",
        "and": "y",
        "free": "Envío gratis en compras mayores a {threshold}.",
        # R-62 [Y 12/12]: si la ficha dice a que modalidad aplica el envio gratis, se nombra ("Envio estandar gratis...")
        "free_method": "Envío {method} gratis en compras mayores a {threshold}.",
        "costs": "Costos de envío: {items}.",
        "cost_item": "{name} {money}",
        "times": "Plazos de entrega: {items}.",
        "time_item": "{name} {days} días hábiles",
        "zones": "Zonas de envío: {items}.",
        "zone_item": "{name} ({detail})",
        # [Y 05/12] version corta: plazo, etiqueta y reembolso (numero de orden, empaque y procesamiento quedan en
        # la pagina, que se nombra en el cierre)
        "returns": "Devoluciones: dentro de {days} días{label}; reembolso {refund}.",
        "returns_label": ", con la etiqueta de devolución prepagada",
        "no_dates": "La política no indica fechas de entrega concretas",
        "no_dates_eta": ": al enviarse tu pedido recibirás por correo la fecha estimada de entrega.",
        # R-60 [Y 13/12]: entrega urgente (24 h, mismo dia, dia siguiente, manana, hoy). {method}/{days} = el envio
        # mas rapido de la ficha. Solo dice lo que la politica NO indica y el plazo mas corto que SI indica.
        "urgency": ("La política no indica entregas en 24 horas, el mismo día ni al día siguiente: "
                    "el envío más rápido es el {method}, de {days} días hábiles."),
        "no_return_cost": "La política no indica si la devolución tiene costo.",
        "no_exchanges": "La política no menciona cambios de talla o de producto.",
        "no_in_store": "La política no menciona devoluciones en tienda ni en puntos de recogida.",
        # R-63 (a) [Y 13/12]: recogida en tienda o en punto de recogida (R-59). Campo de la ficha: in_store_pickup.
        "no_pickup": "La política no indica recogida en tienda ni en puntos de recogida.",
        "closing": "Más detalles en la página «{title}» de la tienda.",
        "closing_two": "Más detalles en las páginas «{t1}» y «{t2}» de la tienda.",
    },
    "en": {
        "money": "${amount} {currency}",
        "and": "and",
        "free": "Free shipping on orders over {threshold}.",
        "free_method": "Free {method} shipping on orders over {threshold}.",
        "costs": "Shipping costs: {items}.",
        "cost_item": "{name} {money}",
        "times": "Delivery times: {items}.",
        "time_item": "{name} {days} business days",
        "zones": "Shipping zones: {items}.",
        "zone_item": "{name} ({detail})",
        "returns": "Returns: within {days} days{label}; refund {refund}.",
        "returns_label": ", with the prepaid return label",
        "no_dates": "The policy does not give specific delivery dates",
        "no_dates_eta": ": once your order ships, you will receive the estimated delivery date by email.",
        "urgency": ("The policy does not indicate 24-hour, same-day or next-day delivery: "
                    "the fastest option is {method} shipping, {days} business days."),
        "no_return_cost": "The policy does not say whether returns have a cost.",
        "no_exchanges": "The policy does not mention size or product exchanges.",
        "no_in_store": "The policy does not mention returns in store or at drop-off points.",
        "no_pickup": "The policy does not indicate in-store pickup or pickup points.",
        "closing": "More details on the store's \"{title}\" page.",
        "closing_two": "More details on the store's \"{t1}\" and \"{t2}\" pages.",
    },
    "fr": {
        "money": "{amount} {currency}",
        "and": "et",
        "free": "Livraison gratuite pour les achats supérieurs à {threshold}.",
        "free_method": "Livraison {method} gratuite pour les achats supérieurs à {threshold}.",
        "costs": "Frais de livraison : {items}.",
        "cost_item": "{name} {money}",
        "times": "Délais de livraison : {items}.",
        "time_item": "{name} {days} jours ouvrables",
        "zones": "Zones de livraison : {items}.",
        "zone_item": "{name} ({detail})",
        "returns": "Retours : dans les {days} jours{label} ; remboursement {refund}.",
        "returns_label": ", avec l'étiquette de retour prépayée",
        "no_dates": "La politique n'indique pas de date de livraison précise",
        "no_dates_eta": " : une fois votre commande expédiée, vous recevrez par e-mail la date de livraison estimée.",
        "urgency": ("La politique n'indique pas de livraison en 24 heures, le jour même ni le lendemain : "
                    "la livraison la plus rapide est la livraison {method}, en {days} jours ouvrables."),
        "no_return_cost": "La politique n'indique pas si le retour est payant.",
        "no_exchanges": "La politique ne mentionne pas d'échange de taille ou de produit.",
        "no_in_store": "La politique ne mentionne pas de retour en magasin ni en point relais.",
        "no_pickup": "La politique n'indique pas de retrait en magasin ni en point relais.",
        "closing": "Plus de détails sur la page « {title} » de la boutique.",
        "closing_two": "Plus de détails sur les pages « {t1} » et « {t2} » de la boutique.",
    },
}

# "El reembolso se hace a tu metodo de pago original": la ficha guarda el texto de la pagina ("A tu metodo de pago
# original"); la plantilla lo usa en minuscula inicial porque va en mitad de la frase.
def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:] if text else text


# Palabras que piden algo que la pagina puede no decir (sobre el texto normalizado: minusculas, sin tildes)
_ASKS = {
    # coste de la DEVOLUCION: la palabra de coste a 3 palabras o menos de la de devolucion ("devolucion gratis",
    # "free returns", "retour gratuit", "returns at no cost"). "envio gratis y que lo pueda devolver" no lo pide.
    "return_cost": (r"\b(devol\w*|devuelv\w*|return\w*|retour\w*|retourn\w*|renvo\w*|send (it|them) back)\W+(\w+\W+){0,3}?"
                    r"(gratis|gratuit\w*|sin (costo|coste|cargo)|sans frais|free|no (extra )?cost|at no cost|costo|coste|"
                    r"cost|frais|payant\w*)\b"
                    r"|\b(gratis|gratuit\w*|free|sin costo|sans frais|cuanto cuesta|how much|combien)\W+(\w+\W+){0,3}?"
                    r"(devol\w*|devuelv\w*|return\w*|retour\w*|retourn\w*|renvo\w*)\b"),
    "exchanges": r"\b(cambi\w*|exchang\w*|echang\w*|swap\w*)\b",
    "in_store": r"\b(tienda|store|magasin|punto de recogida|point relais|parcel shop|drop[- ]off)\b",
}


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


def _join(items: List[str], and_word: str) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + f" {and_word} " + items[-1]


def _money(t: dict, ficha: dict, amount: str) -> str:
    return t["money"].format(amount=amount, currency=ficha["currency"]["value"])


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# 3. El parrafo
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass
class PolicyParagraph:
    text: str                                         # parrafo listo para anadir tras los productos ("" = nada)
    pages: List[str] = field(default_factory=list)    # paginas usadas
    data_written: Dict[str, bool] = field(default_factory=dict)   # por pagina: ¿se escribieron datos?
    reasons: Dict[str, str] = field(default_factory=dict)         # por pagina: por que no (para el log)


def build_policy_paragraph(topics, lang: str, query: str, fichas: Dict[str, dict],
                           current_hashes: Dict[str, Optional[str]], titles: Dict[str, Optional[str]],
                           has_date: bool = False, urgency: bool = False) -> PolicyParagraph:
    """
    topics         : temas detectados (shipping_cost, delivery_time, shipping_destination, returns)
    lang           : es | en | fr (otro idioma -> parrafo vacio, como R-40b con de/it)
    fichas         : pagina -> ficha de ESTA tienda en ESTE idioma (puede faltar)
    current_hashes : pagina -> kb_contents.content_hash actual de la pagina en este idioma (None = desconocido)
    titles         : pagina -> titulo de la pagina en este idioma (kb_contents.title)
    has_date       : la pregunta contiene una fecha o dia (policy_condition, reglas de fecha)
    urgency        : R-60, la pregunta pide 24 h, mismo dia, dia siguiente, manana u hoy
                     (policy_condition.has_urgency_reference). Con plazo de entrega y una ficha que lo permite, se
                     anade la frase de urgencia EN LUGAR de la de fechas [Y 13/12]; si la ficha no lo permite, queda
                     la de fechas como hasta ahora (nunca peor que antes).
    Reglas: sin ficha, o ficha de otra version de la pagina -> solo el cierre; sin titulo -> sin cierre.
    """
    t = TEXTS.get(lang)
    out = PolicyParagraph(text="")
    if not t or not topics:
        return out
    nq = _norm(query)
    parts: List[str] = []
    closing_titles: List[str] = []       # un solo cierre al final, aunque se usen las dos paginas
    for page in PAGE_ORDER:
        page_topics = [tp for tp in topics if TOPIC_PAGE.get(tp) == page]
        if not page_topics:
            continue
        out.pages.append(page)
        ficha = fichas.get(page)
        current = current_hashes.get(page)
        if ficha is None:
            out.data_written[page], out.reasons[page] = False, "sin_ficha"
        elif current is None or ficha.get("source_content_sha256") != current:
            out.data_written[page], out.reasons[page] = False, "pagina_cambiada"
        else:
            out.data_written[page] = True
            parts.extend(_shipping_sentences(t, ficha, page_topics, has_date, urgency) if page == "policy_shipping"
                         else _return_sentences(t, ficha, nq))
        if titles.get(page):
            closing_titles.append(titles[page])
    if len(closing_titles) == 1:
        parts.append(t["closing"].format(title=closing_titles[0]))
    elif len(closing_titles) == 2:
        parts.append(t["closing_two"].format(t1=closing_titles[0], t2=closing_titles[1]))
    out.text = " ".join(parts)
    return out


def _shipping_sentences(t: dict, f: dict, page_topics: List[str], has_date: bool,
                        urgency: bool = False) -> List[str]:
    s = []
    for topic in SHIPPING_TOPIC_ORDER:
        if topic not in page_topics:
            continue
        if topic == "shipping_cost":
            if f.get("free_shipping_min_order"):
                threshold = _money(t, f, f["free_shipping_min_order"]["value"])
                # R-62: "free_shipping_method" (opcional) = la modalidad a la que la pagina aplica el envio gratis, con
                # su cita. Con el dato, la frase la nombra; sin el (otra tienda, o una pagina que no lo dice), queda
                # la frase de antes, que no nombra ninguna modalidad. Nunca se deduce la modalidad: sale de la ficha.
                method = f.get("free_shipping_method")
                if method:
                    s.append(t["free_method"].format(method=method["value"], threshold=threshold))
                else:
                    s.append(t["free"].format(threshold=threshold))
            items = [t["cost_item"].format(name=m["name"]["value"], money=_money(t, f, m["cost"]["value"]))
                     for m in f.get("methods", []) if m.get("cost")]
            if items:
                s.append(t["costs"].format(items=_join(items, t["and"])))
        elif topic == "delivery_time":
            items = [t["time_item"].format(name=m["name"]["value"], days=m["business_days"]["value"])
                     for m in f.get("methods", []) if m.get("business_days")]
            if items:
                s.append(t["times"].format(items=_join(items, t["and"])))
            # R-60: con urgencia y ficha que lo permite, SOLO la frase de urgencia [Y 13/12]. Si no hay frase
            # (ficha sin revisar, pagina que si habla de 24 h, plazos ilegibles), se sigue la regla de fechas de R-41.
            note = build_urgency_note(t, f) if urgency else None
            if note:
                s.append(note)
            elif has_date:
                eta = f.get("tracking_email_with_estimated_date", {}) or {}
                s.append(t["no_dates"] + (t["no_dates_eta"] if eta.get("value") else "."))
        elif topic == "shipping_destination":
            items = [t["zone_item"].format(name=z["name"]["value"], detail=z["detail"]["value"])
                     for z in f.get("zones", [])]
            if items:
                s.append(t["zones"].format(items=_join(items, t["and"])))
        elif topic == "pickup":
            # R-63 (a): solo la nota "no indica recogida", y solo si la ficha lo permite (campo presente y null)
            note = build_absent_note(t, f, "in_store_pickup", "no_pickup")
            if note:
                s.append(note)
    return s


def _return_sentences(t: dict, f: dict, nq: str) -> List[str]:
    s = []
    if f.get("return_window_days"):
        s.append(t["returns"].format(
            days=f["return_window_days"]["value"],
            label=t["returns_label"] if (f.get("prepaid_return_label") or {}).get("value") else "",
            refund=_lower_first(f["refund_to"]["value"])))
    # "la politica no indica": solo si la clienta lo pide Y la ficha no tiene el dato (null)
    if f.get("return_cost") is None and re.search(_ASKS["return_cost"], nq):
        s.append(t["no_return_cost"])
    if f.get("exchanges") is None and re.search(_ASKS["exchanges"], nq):
        s.append(t["no_exchanges"])
    if f.get("in_store_or_dropoff_returns") is None and re.search(_ASKS["in_store"], nq):
        s.append(t["no_in_store"])
    return s


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# 4. R-60 (frases deterministas para los plazos), 13/12/2026: la frase de urgencia
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# "La politica no indica entregas en 24 horas, el mismo dia ni al dia siguiente: el envio mas rapido es el
#  prioritario, de 1-2 dias habiles."
# Dos mitades, cada una con su garantia:
#   1. "no indica ...": la ficha tiene el campo same_or_next_day_delivery a null = alguien leyo la pagina y esta NO
#      habla de 24 h, mismo dia ni dia siguiente (la prueba unitaria lo comprueba sobre el texto real). Si el campo
#      falta (ficha de otra tienda sin revisar) o tiene un valor (la pagina si lo dice), no hay frase.
#   2. "el envio mas rapido es ...": el metodo con el plazo mas corto de la ficha (cada plazo con su cita literal,
#      verify_ficha). Si dos metodos empatan, o un plazo no se puede leer, o el mas rapido es "0" o "1" dia (la
#      pagina estaria prometiendo el dia siguiente), no hay frase.
# Sin frase, quien llama sigue como antes de R-60 (regla de fechas en R-41; pagina tal cual en la ruta KB).

# Plazo "5-7", "1-2", "3" (dias habiles). Tambien acepta guion largo y espacios ("1 – 2").
_DAYS_RANGE = re.compile(r"^\s*(\d+)\s*(?:[-\u2013]\s*(\d+))?\s*$")


def _days_bounds(days: str) -> Optional[Tuple[int, int]]:
    """'1-2' -> (1, 2); '3' -> (3, 3); cualquier otra cosa -> None (no se adivina)."""
    m = _DAYS_RANGE.match(str(days or ""))
    if not m:
        return None
    low = int(m.group(1))
    high = int(m.group(2)) if m.group(2) else low
    return (low, high) if low <= high else None


def fastest_method(f: dict) -> Optional[Tuple[str, str]]:
    """
    (nombre, plazo) del metodo de envio mas rapido de la ficha, ordenando por (minimo, maximo) de dias.
    None si no hay metodos con plazo legible o si los dos primeros empatan (no se puede nombrar uno solo).
    """
    ranked = []
    for m in f.get("methods", []) or []:
        name = (m.get("name") or {}).get("value")
        days = (m.get("business_days") or {}).get("value")
        bounds = _days_bounds(days) if days is not None else None
        if not name or bounds is None:
            if days is not None:
                return None          # un plazo ilegible: no se compara a ciegas
            continue
        ranked.append((bounds, name, str(days)))
    if not ranked:
        return None
    ranked.sort(key=lambda item: item[0])
    if len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
        return None
    return ranked[0][1], ranked[0][2]


def build_urgency_note(t: dict, f: dict) -> Optional[str]:
    """Frase de urgencia con la plantilla del idioma `t` y la ficha `f`; None si alguna garantia falla."""
    if not t or "urgency" not in t or not f:
        return None
    if "same_or_next_day_delivery" not in f or f["same_or_next_day_delivery"] is not None:
        return None
    fastest = fastest_method(f)
    if fastest is None:
        return None
    name, days = fastest
    low, high = _days_bounds(days)
    if low < 1 or high < 2:
        return None              # "0 dias" o "1 dia": la pagina ya indica entrega al dia siguiente
    return t["urgency"].format(method=name, days=days)


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# 5. R-63 (a) notas de politica: "la politica no indica X" cuando la ficha dice que la pagina no lo dice
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def build_absent_note(t: dict, f: dict, field_name: str, template_key: str) -> Optional[str]:
    """
    Frase "la politica no indica/menciona X" si y solo si la ficha tiene el campo `field_name` PRESENTE y a null
    (= alguien leyo la pagina y no lo dice; la prueba unitaria lo comprueba sobre el texto real). Campo ausente
    (ficha de otra tienda sin revisar) o con valor (la pagina si lo dice): None. Sin plantilla: None.
    """
    if not t or template_key not in t or not f:
        return None
    if field_name not in f or f[field_name] is not None:
        return None
    return t[template_key]
