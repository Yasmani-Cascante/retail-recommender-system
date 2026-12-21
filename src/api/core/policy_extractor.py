"""
policy_extractor -- Fase 5.2: extractor de fichas de politica v2 (parte SIN red: esquema, prompt, comprobaciones).

Que hace
--------
Una "ficha" es el resumen estructurado de una pagina de politica (envios, devoluciones) que usa el chat para escribir
sus frases con CODIGO. Cada dato es {"value": ..., "evidence": "<cita literal de la pagina>"}; lo que la pagina no
dice es null (y el chat lo usa para decir "la politica no lo indica"). Hasta ahora las fichas se escribian a mano.

Este modulo prepara lo necesario para que un LLM PROPONGA la ficha de una pagina y para que el CODIGO decida si la
propuesta es aceptable. Nunca aprueba nada (eso es 5.3, con una persona). Partes:
  1. FIELD_SPECS: los campos de cada pagina, su tipo (texto, numero, si/no, lista) - igual que las fichas actuales.
  2. build_json_schema(): el esquema JSON estricto que se envia al modelo (response_format json_schema strict).
  3. system_prompt(): las reglas (congeladas; su sha256 se guarda con cada extraccion).
  4. check_extraction(): comprobaciones C1-C5 por codigo (todas obligatorias) y avisos que no bloquean.
  5. build_ficha() / diff_fichas(): la ficha completa (con los metadatos que NO vienen del modelo) y la diferencia
     campo a campo frente a la aprobada.

Por que estas comprobaciones (DCT_Fase5_Fichas_Auditor_Plan_16122026.md, 10.1 y 10.3)
------------------------------------------------------------------------------------
El extractor v1 (06/12) devolvia valores sueltos sin cita y verify_ficha no los veia (solo mira hojas con forma
{value, evidence}); y aceptaba "5" cuando la cita dice "5-7". Por eso aqui:
  C1 forma estricta: cada dato es {value, evidence} o null; listas de objetos con esos datos; nada suelto ni extra.
  C2 cita literal dentro de UNA linea de la pagina (texto comparable igual que verify_ficha); para cifras, ademas,
     con contexto: la cita no puede ser solo el numero (una cita "5-7" sola podria venir de otra linea).
  C3 el valor esta dentro de su cita; un valor numerico debe ser un tramo numerico COMPLETO de la cita.
  C4 un si/no solo puede ser true (con su cita).
  C5 en listas (metodos, zonas), la cita de cada dato contiene el nombre de su metodo o zona (evita atribuir el plazo
     de un metodo a otro).
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from src.api.core.policy_facts import _plain, content_sha256

SCHEMA_VERSION = "policy_facts/1"
PAGES = ("policy_shipping", "policy_return")

# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# 1. Campos de cada pagina (los mismos que las fichas aprobadas; una prueba lo garantiza)
#    Tipos: "text" (texto libre), "number" (cifra o tramo: "5.99", "5-7", "5 à 7"), "bool" (solo true con cita),
#    ("list", {subcampo: tipo}, "name") = lista de objetos; el tercer elemento es el subcampo que da nombre al
#    elemento (C5: las citas de los demas subcampos deben contener ese nombre).
#    "required_item" = subcampos que no pueden ser null dentro de un elemento de la lista.
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
FIELD_SPECS: Dict[str, Dict[str, Any]] = {
    "policy_shipping": {
        "currency": ("text", "currency code or name written next to the prices (for example USD)"),
        "free_shipping_min_order": ("number", "order amount above which shipping is free, digits only"),
        "free_shipping_method": ("text", "which shipping method is free above that amount: ONLY its distinguishing "
                                         "word(s), as in the methods list (for example 'standard')"),
        "methods": (("list", {"name": "text", "business_days": "number", "cost": "number"}, "name"),
                    "one item per shipping method, in page order. name = ONLY the word(s) that distinguish the "
                    "method, as written, without the generic word for shipping (from 'Standard shipping' write "
                    "'standard'; from 'Envio express' write 'express'); business_days = delivery time in business "
                    "days (digits or range); cost = price (digits only)"),
        "zones": (("list", {"name": "text", "detail": "text"}, "name"),
                  "one item per destination zone, in page order: name = the zone as written, without the "
                  "parentheses; detail = the text inside the parentheses next to it, without the parentheses"),
        "tracking_email_with_estimated_date": ("bool", "true if the page says the customer receives an estimated "
                                                       "delivery date when the order ships (it can be one item of a "
                                                       "list of what the shipping email contains); evidence = the "
                                                       "line that names the estimated delivery date"),
        "same_or_next_day_delivery": ("bool", "true ONLY if the page offers same-day, next-day or 24-hour delivery"),
        "in_store_pickup": ("bool", "true ONLY if the page offers pickup in a store or pickup point"),
    },
    "policy_return": {
        "return_window_days": ("number", "number of days to start a return, digits only"),
        "requires_order_number": ("bool", "true if the order number is required"),
        "original_packaging": ("bool", "true if the original packaging is required"),
        "prepaid_return_label": ("bool", "true if a prepaid return label is used"),
        "refund_processing_business_days": ("number", "refund processing time in business days (digits or range, "
                                                      "complete as written)"),
        "refund_to": ("text", "where the refund goes, as written"),
        "return_cost": ("text", "who pays the return or how much it costs, as written"),
        "exchanges": ("bool", "true ONLY if the page offers exchanges for another size or product"),
        "in_store_or_dropoff_returns": ("bool", "true ONLY if the page offers returns in a store or drop-off point"),
    },
}
# Campos de la ficha que NO vienen del modelo (los pone build_ficha a partir de la KB y del contexto)
META_KEYS = ("schema", "store", "page", "lang", "source_content_sha256", "extraction", "page_title", "page_handle",
             "notes")


def _kind(spec) -> str:
    """Tipo simple de un campo: 'text' | 'number' | 'bool' | 'list'."""
    return "list" if isinstance(spec, tuple) else spec


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# 2. Esquema JSON estricto (OpenAI/OpenRouter strict: todas las propiedades requeridas, additionalProperties false;
#    "puede ser null" = anyOf con {"type": "null"}). Valores siempre texto, salvo los si/no (boolean).
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _fact_schema(kind: str) -> dict:
    """Esquema de UN dato {value, evidence} (sin el null)."""
    value_schema = {"type": "boolean"} if kind == "bool" else {"type": "string"}
    return {"type": "object", "properties": {"value": value_schema, "evidence": {"type": "string"}},
            "required": ["value", "evidence"], "additionalProperties": False}


def _nullable(schema: dict) -> dict:
    return {"anyOf": [schema, {"type": "null"}]}


def build_json_schema(page: str) -> dict:
    """Esquema estricto de la ficha de `page` (solo los campos que extrae el modelo)."""
    properties = {}
    for name, (spec, _desc) in FIELD_SPECS[page].items():
        if _kind(spec) == "list":
            _, subfields, name_field = spec
            item_props = {}
            for sub, sub_kind in subfields.items():
                fact = _fact_schema(sub_kind)
                # el nombre del elemento es obligatorio; los demas subcampos pueden ser null
                item_props[sub] = fact if sub == name_field else _nullable(fact)
            properties[name] = {"type": "array", "items": {
                "type": "object", "properties": item_props, "required": list(subfields),
                "additionalProperties": False}}
        else:
            properties[name] = _nullable(_fact_schema(spec))
    return {"type": "object", "properties": properties, "required": list(FIELD_SPECS[page]),
            "additionalProperties": False}


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# 3. Prompt CONGELADO (solo reglas y descripcion de campos; ningun dato de las paginas de la tienda)
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
_RULES = """You extract facts from ONE store policy page into JSON that follows the given schema. The page text is
the only source of truth.

Rules:
1. Every fact is {"value": ..., "evidence": "..."}.
   - "evidence" is copied EXACTLY from the page: a contiguous piece of ONE line, same words, accents, capitalization
     and numbers, character by character. Code compares it with the page and rejects the whole answer if a single
     word differs. Use the SHORTEST such piece that still contains the value and the words that say what it is
     about. Do not translate, paraphrase or join pieces of different lines. Leave out markdown symbols (**, #,
     list dashes or numbers at the start of a line). The evidence must include the words that say what the number or
     fact is about (for example "Express shipping: 2-3 business days", never just "2-3").
   - "value" must appear inside its own "evidence". Numbers and ranges are copied COMPLETE as written, without
     currency symbols or units ("5.99", "50", "5-7", "5 à 7"); never shorten a range to one of its ends.
   - Yes/no facts: value true, with the sentence that states it as evidence. If the page does not state it, null
     (never false).
2. If the page does not state a fact, the field is null (the whole field, not an object). Never infer, never use
   general knowledge, never assume what stores usually do.
3. Keep the language of the page in values and evidence; never mix in words from these instructions.
4. For list items (methods, zones), each fact's evidence must contain the item's name as written on the page."""


def system_prompt(page: str) -> str:
    """Prompt de sistema de `page`: reglas + descripcion de cada campo."""
    lines = [f"- {name}: {desc}" for name, (_spec, desc) in FIELD_SPECS[page].items()]
    return _RULES + "\n\nFields:\n" + "\n".join(lines)


def user_prompt(lang: str, page_text: str) -> str:
    return f'Policy page ({lang}):\n"""\n{page_text}\n"""'


PROMPT_SHA256 = hashlib.sha256(
    "\n".join(system_prompt(p) + json.dumps(build_json_schema(p), sort_keys=True) for p in PAGES).encode("utf-8")
).hexdigest()


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# 4. Comprobaciones por codigo
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# Tramo numerico: "5", "5.99", "12,99", "5-7", "5 – 7", "5 à 7", "5 a 7", "5 to 7". Se busca el tramo MAXIMO.
_NUM = r"\d+(?:[.,]\d+)?"
_SPAN = re.compile(rf"{_NUM}(?:\s*(?:-|–|à|a|to)\s*{_NUM})?")
_NUMERIC_VALUE = re.compile(rf"^\s*{_NUM}(?:\s*(?:-|–|à|a|to)\s*{_NUM})?\s*$")
_WORD = re.compile(r"[^\W\d_]{2,}", re.UNICODE)       # palabra de al menos 2 letras (cualquier idioma)


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _page_lines(page_text: str) -> List[str]:
    """Lineas comparables de la pagina: sin **, espacios colapsados (igual que verify_ficha usa _plain)."""
    return [_norm_ws(_plain(line)) for line in page_text.splitlines() if line.strip()]


@dataclass
class CheckResult:
    """Resultado de check_extraction: ok solo si no hay ningun error (los avisos no bloquean)."""
    ok: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    facts: int = 0            # datos con valor (no null)
    core: Optional[dict] = None  # la parte de la ficha que viene del modelo, si es valida


def _check_fact(path: str, fact: Any, kind: str, lines: List[str], errors: List[str],
                item_name: Optional[str] = None) -> bool:
    """
    Comprueba UN dato. Devuelve True si tiene valor (no null). Errores en `errors`.
    C1 forma, C2 cita en una linea + contexto, C3 valor en la cita (+ tramo completo), C4 si/no, C5 nombre del elemento.
    """
    if fact is None:
        return False
    # C1: forma exacta {value, evidence}
    if not isinstance(fact, dict) or set(fact) != {"value", "evidence"}:
        errors.append(f"C1 {path}: no es {{value, evidence}} ni null: {fact!r:.80}")
        return False
    value, evidence = fact["value"], fact["evidence"]
    if not isinstance(evidence, str) or not evidence.strip():
        errors.append(f"C1 {path}: cita vacia o no es texto")
        return False
    if kind == "bool":
        if not isinstance(value, bool):
            errors.append(f"C1 {path}: un si/no debe ser true o false: {value!r:.40}")
            return False
        # C4: solo true (si la pagina no lo dice, el campo es null; false no se acepta)
        if value is not True:
            errors.append(f"C4 {path}: un si/no solo puede ser true con cita (vino {value!r})")
            return False
    elif not isinstance(value, str) or not value.strip():
        errors.append(f"C1 {path}: el valor debe ser texto no vacio: {value!r:.40}")
        return False
    ev = _norm_ws(_plain(evidence))
    # C2: cita literal dentro de UNA linea de la pagina
    if not any(ev in line for line in lines):
        errors.append(f"C2 {path}: la cita no esta en una sola linea de la pagina: {evidence!r:.90}")
        return True
    if kind != "bool":
        val = _norm_ws(str(value))
        # C3: el valor esta dentro de su cita (sin distinguir mayusculas)
        if val.casefold() not in ev.casefold():
            errors.append(f"C3 {path}: el valor {value!r} no esta en su cita")
            return True
        # C3: un valor numerico es un tramo COMPLETO de la cita ("5" no vale si la cita dice "5-7")
        if kind == "number":
            if not _NUMERIC_VALUE.match(val):
                errors.append(f"C3 {path}: se esperaba una cifra o un tramo: {value!r}")
                return True
            spans = [_norm_ws(m.group(0)) for m in _SPAN.finditer(ev)]
            if val not in spans:
                errors.append(f"C3 {path}: {value!r} no es un tramo completo de la cita (tramos: {spans})")
                return True
        # C2 (contexto), solo para CIFRAS: la cita tiene al menos una palabra que no es parte del valor. Un "5-7"
        # suelto puede salir de cualquier linea (plazo de otro metodo, tiempo de reembolso); un texto como
        # "A tu metodo de pago original" o una moneda junto a su precio ("$50 USD") no tienen ese riesgo.
        rest = ev.casefold().replace(val.casefold(), " ", 1)
        if kind == "number" and not _WORD.search(rest):
            errors.append(f"C2 {path}: la cita no tiene contexto (es solo el valor): {evidence!r:.60}")
            return True
    # C5: en listas, la cita contiene el nombre del elemento
    if item_name is not None and item_name.casefold() not in ev.casefold():
        errors.append(f"C5 {path}: la cita no contiene el nombre del elemento {item_name!r}: {evidence!r:.70}")
    return True


def _numbers(text: str) -> List[str]:
    return [m.group(0) for m in re.finditer(_NUM, text)]


def check_extraction(page: str, data: Any, page_text: str) -> CheckResult:
    """
    Comprueba la salida del modelo (`data`, ya leida como JSON) contra la pagina. Devuelve CheckResult:
      ok=True solo si C1-C5 se cumplen en todos los datos y la forma general es la del esquema.
      warnings: lineas de la pagina con cifras que ningun dato cita (posible dato olvidado).
    """
    errors: List[str] = []
    if page not in FIELD_SPECS:
        return CheckResult(False, [f"pagina desconocida: {page}"])
    if not isinstance(data, dict):
        return CheckResult(False, ["C1 la respuesta no es un objeto JSON"])
    spec = FIELD_SPECS[page]
    missing = [k for k in spec if k not in data]
    extra = [k for k in data if k not in spec]
    if missing:
        errors.append(f"C1 faltan campos: {missing}")
    if extra:
        errors.append(f"C1 campos que no son del esquema: {extra}")
    lines = _page_lines(page_text)
    warnings: List[str] = []
    # D4 (DCT 10.7): un si/no con value false significa "la pagina dice que no", pero la ficha solo guarda lo que la
    # pagina afirma (null = "la pagina no lo indica"). En vez de rechazar toda la extraccion, el false se descarta
    # (pasa a null) con un aviso. Nunca se guarda un false.
    data = dict(data)
    for name, (field_spec, _desc) in spec.items():
        node = data.get(name)
        if field_spec == "bool" and isinstance(node, dict) and node.get("value") is False:
            warnings.append(f"{name}: false descartado (la ficha solo guarda lo que la pagina afirma)")
            data[name] = None
    facts = 0
    evidences: List[str] = []
    for name, (field_spec, _desc) in spec.items():
        if name not in data:
            continue
        node = data[name]
        if _kind(field_spec) == "list":
            _, subfields, name_field = field_spec
            if not isinstance(node, list):
                errors.append(f"C1 {name}: debe ser una lista (vino {type(node).__name__})")
                continue
            for i, item in enumerate(node):
                path = f"{name}[{i}]"
                if not isinstance(item, dict) or set(item) != set(subfields):
                    errors.append(f"C1 {path}: el elemento no tiene exactamente {sorted(subfields)}")
                    continue
                name_fact = item.get(name_field)
                if name_fact is None:
                    errors.append(f"C1 {path}.{name_field}: el nombre del elemento no puede ser null")
                    continue
                has = _check_fact(f"{path}.{name_field}", name_fact, subfields[name_field], lines, errors)
                facts += int(has)
                if has and isinstance(name_fact, dict):
                    evidences.append(str(name_fact.get("evidence", "")))
                item_name = name_fact.get("value") if isinstance(name_fact, dict) else None
                for sub, sub_kind in subfields.items():
                    if sub == name_field:
                        continue
                    sub_fact = item.get(sub)
                    has = _check_fact(f"{path}.{sub}", sub_fact, sub_kind, lines, errors,
                                      item_name=item_name if isinstance(item_name, str) else None)
                    facts += int(has)
                    if has and isinstance(sub_fact, dict):
                        evidences.append(str(sub_fact.get("evidence", "")))
        else:
            has = _check_fact(name, node, field_spec, lines, errors)
            facts += int(has)
            if has and isinstance(node, dict):
                evidences.append(str(node.get("evidence", "")))
    # Aviso: lineas con cifras que ninguna cita cubre (posible dato olvidado). No bloquea.
    cited = " | ".join(_norm_ws(_plain(e)) for e in evidences)
    for line in lines:
        # sin la marca de lista del principio ("2. ", "3) ", "- "): esa cifra no es un dato
        nums = _numbers(re.sub(r"^\s*(?:\d+[.)]|[-*•])\s+", "", line))
        if nums and not any(n in cited for n in nums) and "@" not in line:
            warnings.append(f"linea con cifras sin citar: {line[:90]!r}")
    ok = not errors
    core = canonicalize(page, {k: data[k] for k in spec}, page_text) if ok else None
    return CheckResult(ok, errors, warnings, facts, core)


# D1 (DCT 10.7): forma canonica de una ficha ya comprobada. Las citas validas pueden venir con o sin "**", con o sin
# la marca de lista ("- ", "3. ") y los nombres de metodo con o sin mayuscula: el dato es el mismo, pero la ficha
# cambiaria de una extraccion a otra y cada cambio seria una diferencia falsa (y un aviso de aprobacion de mas).
_LIST_MARK = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s+")
_LOWERCASE_NAMES = {("methods", "name"), ("free_shipping_method", None)}


def _canon_fact(fact: Any, lowercase: bool, lines: List[str]) -> Any:
    if not isinstance(fact, dict):
        return fact
    fragment = _norm_ws(_plain(fact["evidence"]))
    # D5 (DCT 10.8): la cita guardada es la LINEA ENTERA (texto comparable) que contiene el trozo citado. El modelo
    # puede citar trozos distintos de la misma linea en cada extraccion; la linea es siempre la misma. Si el trozo
    # esta en varias lineas se toma la primera (determinista). C2 ya garantizo que esta en alguna.
    line = next((candidate for candidate in lines if fragment in candidate), fragment)
    evidence = _LIST_MARK.sub("", line)
    value = fact["value"]
    if isinstance(value, str):
        value = _norm_ws(value)
        if lowercase:
            value = value.casefold()
    return {"value": value, "evidence": evidence}


def canonicalize(page: str, core: dict, page_text: str) -> dict:
    """
    Copia de `core` (ya comprobado) con: cada cita sustituida por la linea entera de la pagina que la contiene, en
    texto comparable (sin markdown, espacios colapsados, sin la marca de lista del principio), y nombres de metodo
    en minusculas, como en las fichas aprobadas. La cita canonica es una linea de la pagina, asi que verify_ficha la
    acepta y el valor sigue dentro de ella.
    """
    lines = _page_lines(page_text)
    out = {}
    for name, (field_spec, _desc) in FIELD_SPECS[page].items():
        node = core.get(name)
        if _kind(field_spec) == "list":
            out[name] = [{sub: _canon_fact(item.get(sub), (name, sub) in _LOWERCASE_NAMES, lines)
                          for sub in field_spec[1]}
                         for item in (node or [])]
        else:
            out[name] = _canon_fact(node, (name, None) in _LOWERCASE_NAMES, lines)
    return out


# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
# 5. Ficha completa y diferencia
# ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def build_ficha(page: str, lang: str, store: str, core: dict, page_text: str, page_title: Optional[str],
                page_handle: Optional[str], extraction: str) -> dict:
    """Ficha completa: metadatos (de la KB y del contexto, NUNCA del modelo) + los datos comprobados."""
    ficha = {"schema": SCHEMA_VERSION, "store": store, "page": page, "lang": lang,
             "source_content_sha256": content_sha256(page_text), "extraction": extraction}
    for name in FIELD_SPECS[page]:
        ficha[name] = copy.deepcopy(core[name])
    ficha["page_title"] = page_title
    ficha["page_handle"] = page_handle
    return ficha


def _item_key(item: Any, index: int) -> str:
    """Clave de un elemento de lista para comparar fichas: su nombre (sin mayusculas); si no tiene, su posicion."""
    name = (item or {}).get("name") if isinstance(item, dict) else None
    value = name.get("value") if isinstance(name, dict) else None
    return _norm_ws(str(value)).casefold() if value else f"#{index}"


def leaf_values(ficha: dict, page: str) -> Dict[str, Any]:
    """
    {ruta: valor} de los datos de la ficha (null incluido), para comparar fichas campo a campo. Los elementos de las
    listas se identifican por su NOMBRE (methods[express].cost), no por su posicion: quitar una zona no debe aparecer
    como "cambiaron todas las de despues" en la diferencia que ve quien aprueba.
    """
    out: Dict[str, Any] = {}
    for name, (spec, _d) in FIELD_SPECS[page].items():
        node = ficha.get(name)
        if _kind(spec) == "list":
            for i, item in enumerate(node or []):
                key = _item_key(item, i)
                for sub in spec[1]:
                    fact = (item or {}).get(sub)
                    out[f"{name}[{key}].{sub}"] = fact.get("value") if isinstance(fact, dict) else None
        else:
            out[name] = node.get("value") if isinstance(node, dict) else None
    return out


def diff_fichas(old: Optional[dict], new: dict, page: str) -> List[Dict[str, Any]]:
    """Cambios campo a campo de `old` (aprobada; puede no existir) a `new` (propuesta)."""
    a = leaf_values(old, page) if old else {}
    b = leaf_values(new, page)
    changes = []
    for path in sorted(set(a) | set(b)):
        if a.get(path) != b.get(path):
            changes.append({"path": path, "old": a.get(path), "new": b.get(path)})
    return changes


# ------------------------------------------------------------------------------------------------------------------
# D6 (DCT 11): BORRADOR anclado a la ficha aprobada. La pagina cambio (otra huella); la ficha aprobada se comprobo
# contra la version ANTERIOR. Un dato aprobado cuya linea sigue IGUAL en la pagina nueva se conserva tal cual (lo
# aprobo una persona y su linea no cambio); solo los datos de lineas nuevas o cambiadas salen del modelo. Asi el
# borrador cambia solo lo que cambio en la pagina, y la variacion del modelo en lo que no cambio (por ejemplo cuanto
# de "A tu metodo de pago original" toma) desaparece.
# El borrador final pasa SIEMPRE check_extraction contra la pagina nueva (C1-C5); si no, no hay propuesta.
# ------------------------------------------------------------------------------------------------------------------
def _bare_lines(page_text: str) -> List[str]:
    """Lineas comparables sin la marca de lista inicial (la forma canonica de D5)."""
    return [_LIST_MARK.sub("", line) for line in _page_lines(page_text)]


def _anchor_line(fact: Any, old_lines: List[str]) -> Optional[str]:
    """Linea de la pagina ANTERIOR que contiene la cita del dato aprobado (la primera), o None."""
    if not isinstance(fact, dict) or not isinstance(fact.get("evidence"), str):
        return None
    fragment = _LIST_MARK.sub("", _norm_ws(_plain(fact["evidence"])))
    return next((line for line in old_lines if fragment in line), None)


def _keep(fact: Any, old_lines: List[str], new_lines: set) -> Optional[dict]:
    """El dato aprobado con su linea como cita, si esa linea sigue igual en la pagina nueva; si no, None."""
    line = _anchor_line(fact, old_lines)
    if line is not None and line in new_lines:
        return {"value": fact["value"], "evidence": line}
    return None


def anchor_draft(page: str, approved_core: dict, old_text: str, new_text: str, model_core: dict) -> Tuple[dict, dict]:
    """
    Borrador = datos aprobados con linea sin cambios + datos del modelo para lo demas.
    Devuelve (borrador, origen) con origen {campo o campo[nombre].sub: "aprobado" | "modelo"} para la pagina de
    aprobacion. `model_core` es la respuesta del modelo (la parte de la ficha), SIN comprobar: lo que se usa de ella
    se comprueba despues, con el borrador entero.
    """
    old_lines = _bare_lines(old_text)
    new_lines = set(_bare_lines(new_text))
    draft: dict = {}
    origin: Dict[str, str] = {}
    for name, (spec, _d) in FIELD_SPECS[page].items():
        if _kind(spec) != "list":
            kept = _keep(approved_core.get(name), old_lines, new_lines)
            draft[name] = kept if kept is not None else (model_core or {}).get(name)
            origin[name] = "aprobado" if kept is not None else "modelo"
            continue
        subs = list(spec[1])
        model_items = [it for it in ((model_core or {}).get(name) or []) if isinstance(it, dict)]
        used = set()
        items = []
        # 1) elementos aprobados, en su orden: cada subdato se conserva si su linea sigue; si no, sale del elemento
        #    del modelo con el mismo nombre. Si no queda ningun dato con linea vigente y el modelo no lo trae, el
        #    elemento desaparece (por ejemplo, se quito la zona de la pagina).
        for idx, approved_item in enumerate(approved_core.get(name) or []):
            key = _item_key(approved_item, idx)
            match = next((j for j, it in enumerate(model_items)
                          if j not in used and _item_key(it, j) == key), None)
            new_item, any_kept = {}, False
            for sub in subs:
                kept = _keep((approved_item or {}).get(sub), old_lines, new_lines)
                if kept is not None:
                    new_item[sub], any_kept = kept, True
                    origin[f"{name}[{key}].{sub}"] = "aprobado"
                else:
                    new_item[sub] = model_items[match].get(sub) if match is not None else None
                    origin[f"{name}[{key}].{sub}"] = "modelo"
            if match is not None:
                used.add(match)
            if match is not None or (any_kept and new_item.get("name") is not None):
                items.append(new_item)
        # 2) elementos nuevos del modelo (sin pareja aprobada), al final
        for j, it in enumerate(model_items):
            if j not in used:
                items.append({sub: it.get(sub) for sub in subs})
                for sub in subs:
                    origin[f"{name}[{_item_key(it, j)}].{sub}"] = "modelo"
        draft[name] = items
    return draft, origin


def build_draft(page: str, approved_core: dict, old_text: str, new_text: str, model_core: Any) -> CheckResult:
    """Borrador anclado y comprobado contra la pagina nueva. ok=False -> no hay propuesta."""
    if not isinstance(model_core, dict):
        return CheckResult(False, ["C1 la respuesta no es un objeto JSON"])
    draft, _origin = anchor_draft(page, approved_core, old_text, new_text, model_core)
    return check_extraction(page, draft, new_text)

