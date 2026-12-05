"""
R-40 v2 (04/12/2026): la FRASE DE STOCK la escribe el codigo, no el LLM
=====================================================================

Por que (DCT 7.55-7.57)
-----------------------
En la Fase A, con el stock correcto en el prompt, gpt-4o-mini afirmo cosas falsas en el 5-7 % de las
respuestas (leyo "quedan pocas" como agotada, extendio "agotado" a otros productos, dio por disponible una
talla inexistente). El criterio de aceptacion es 0 afirmaciones falsas. Decision de Yasmani (03/12): "es
preferible que suene menos natural a dar respuestas falsas, porque esto puede significar perdidas para la
tienda real". Este modulo escribe la frase de disponibilidad; el LLM escribe la recomendacion y no habla de stock.

Dos piezas, ambas PURAS (sin red, sin estado; se prueban con tests unitarios):

1. `resolve_products`: ¿de que producto habla la clienta? (cascada aprobada 03-04/12, DCT 7.57)
     1. producto en contexto (boton "Hablar sobre este producto" o pagina del producto)  -> ese, seguro
     2. productos mostrados (este turno + ultimos 3 turnos): nombre de modelo y color de la pregunta frente a
        los titulos
          - 1 a 3 coincidencias                                   -> frase de esos productos
          - mas de 3 y la pregunta apunta a UNO ("el rojo")       -> sugerencia del boton
          - mas de 3 y la pregunta es de categoria                -> categoria
          - 0 coincidencias con un nombre o una referencia concreta -> sugerencia del boton
          - un nombre que no esta en ningun titulo mostrado ("el midi Emma negro", "el Kika rosado", "el Emma")
            -> sugerencia del boton, aunque el color coincida con algun producto (R-40.1, DCT 7.62-7.63)
     3. sin producto concreto: pregunta de categoria ("vestidos rojos en M") -> la talla en lo que se muestra
        ahora; referencia concreta que no se encuentra ("el abrigo beige", "lo tienen en M") -> sugerencia
        del boton (D1, propuesta de Yasmani 04/12)

2. `build_stock_sentence`: la frase, en es/en/fr, con la politica de Yasmani (02/12):
   sin cifras de unidades; "disponible" (4+), "quedan pocas" (1-3), "agotada" (0).

Garantia: cada afirmacion sale de una entrada del inventario recibido. Si un producto no tiene datos, la frase
dice que no se puede confirmar. Nunca se afirma nada de un producto que no esta en la lista.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

# ─── Parametros ──────────────────────────────────────────────────────────────────
MAX_NAMED = 3              # [Y 03/12] varios candidatos: la frase cubre hasta 3
FEW_UNITS_THRESHOLD = 3    # [Y 02/12] 1-3 unidades -> "quedan pocas"
MAX_LISTED = 4             # nombres listados en una frase de categoria ("A, B, C, D y 2 mas")
SUPPORTED_LANGS = ("es", "en", "fr")   # [Y 04/12, D4] los idiomas del detector

# ─── Vocabulario (todo normalizado: minusculas, sin tildes) ─────────────────────
def _canon_map(groups: Dict[str, str]) -> Dict[str, str]:
    """{"rojo": "rojo roja red rouge"} -> {"rojo": "rojo", "roja": "rojo", "red": "rojo", ...}"""
    out: Dict[str, str] = {}
    for canon, words in groups.items():
        for w in words.split():
            out[w] = canon
    return out

# Colores: la palabra de la pregunta se traduce a la familia del titulo (los titulos estan en espanol).
COLORS = _canon_map({
    "rojo": "rojo roja rojos rojas red reds rouge rouges",
    "negro": "negro negra negros negras black noir noire noirs noires",
    "azul": "azul azules blue bleu bleue bleus bleues marino navy",
    "verde": "verde verdes green vert verte verts vertes",
    "rosado": "rosado rosada rosados rosadas rosa rosas pink rose roses",
    "fucsia": "fucsia fucsias fuchsia fushia",
    "magenta": "magenta",
    "burdeo": "burdeo burdeos burgundy bordeaux",
    "dorado": "dorado dorada dorados doradas gold golden dore doree dores dorees",
    "plateado": "plateado plateada plateados plateadas silver argent argente argentee",
    "beige": "beige beiges",
    "nude": "nude",
    "champagne": "champagne champan",
    "blanco": "blanco blanca blancos blancas white blanc blanche blancs blanches",
    "amarillo": "amarillo amarilla amarillos amarillas yellow jaune jaunes mostaza mustard moutarde",
    "morado": "morado morada morados moradas lila lilas violeta violetas purple violet violette violettes lilac",
    "naranjo": "naranjo naranja naranjos naranjas orange oranges",
    "celeste": "celeste celestes",
    "terracota": "terracota terracotta",
    "taupe": "taupe",
})

# Categorias: filtro DURO (si la pregunta dice "abrigo", el producto tiene que ser un abrigo).
CATEGORIES = _canon_map({
    "vestido": "vestido vestidos dress dresses robe robes",
    "zapato": "zapato zapatos zapatilla zapatillas tacon tacones shoe shoes heel heels chaussure chaussures escarpin escarpins",
    "blusa": "blusa blusas blouse blouses top tops",
    "falda": "falda faldas skirt skirts jupe jupes",
    "aros": "aro aros arete aretes earring earrings boucle boucles",
    "peludo": "peludo peludos chaqueta chaquetas jacket jackets veste vestes fourrure fur",
    "tapado": "tapado tapados kimono kimonos",
    "bolso": "bolso bolsos cartera carteras bag bags sac sacs",
    "cinturon": "cinturon cinturones belt belts ceinture ceintures",
    "enterito": "enterito enteritos jumpsuit jumpsuits combinaison combinaisons",
    "abrigo": "abrigo abrigos coat coats manteau manteaux",
    "pantalon": "pantalon pantalones pants trousers pantalons",
})
# Formas en SINGULAR (para detectar "el vestido ...", "the ... dress", "la robe ...")
SINGULAR_CATEGORY_WORDS = set(
    "vestido dress robe zapato zapatilla tacon shoe heel chaussure escarpin blusa blouse top falda skirt jupe "
    "aro arete earring boucle peludo chaqueta jacket veste fourrure tapado kimono bolso cartera bag sac cinturon "
    "belt ceinture enterito jumpsuit combinaison abrigo coat manteau pantalon modelo model modele".split()
)

# Estilo: filtro BLANDO (se aplica solo si deja al menos un candidato; el titulo no siempre lo dice bien).
STYLES = _canon_map({
    "mini": "mini", "midi": "midi", "maxi": "maxi",
    "largo": "largo larga largos largas long longue longs longues",
    "corto": "corto corta cortos cortas short court courte courts courtes",
})

# Palabras que nunca son nombre de modelo aunque esten en un titulo.
GENERIC = set("""
fiesta fiestas party soiree soirees noche evening gala coctel cocktail
de del la las el los lo un una unos unas al en con para por que q y o a e u le les me te se mi mis tu tus su sus
este esta estos estas ese esa esos esas aquel aquella the an of in on for with and or to is it its this that these
those one ones do does you your have has any some what which who un une des du et ou est il elle ce cette ces
cet vous avez pour avec dans sur quel quelle quels quelles reste ai as moi toi
tienen tiene tienes tengo hay quedan queda quedar quedaria busco buscando buscar quiero queria necesito venden
vende traen trae llegan llega viene vienen esta estan estara sera puedo puede pueden saber
disponible disponibles disponibilidad stock existencias agotado agotada agotados agotadas
talla tallas talle talles numero numeros numeracion size sizes taille tailles pointure pointures
available availability left sold out instock still avez-vous existe existen
tambien todavia aun ahora hoy mismo misma otro otra otros otras ya entonces porfa favor hola gracias
also too yet now today same other another please hi thanks aussi encore maintenant aujourd hui meme autre
autres svp merci bonjour
tono tonos tone tones ton tons color colores colour colours couleur couleurs
""".split())   # R-40.1: adverbios y cortesia (es/en/fr). Sin ellos, "¿el rojo tambien en M?" pareceria un nombre

# Adjetivos frecuentes: no cuentan como "nombre desconocido" junto a una categoria ("vestido elegante").
COMMON_ADJECTIVES = set("""
elegante elegantes bonito bonita bonitos bonitas lindo linda lindos lindas sencillo sencilla basico basica
barato barata caro cara nuevo nueva especial casual formal sexy comodo comoda ajustado ajustada suelto suelta
clasico clasica moderno moderna brillante brillantes estampado estampada liso lisa plisado plisada
nice elegant cheap pretty beautiful new simple classic modern formal casual comfortable fitted loose shiny
printed plain pleated jolie joli jolis jolies elegantes simple classique moderne nouvelle nouveau confortable
ajustee imprime imprimee plisse plissee brillant brillante fausse faux vrai vraie
terciopelo velvet velours satin saten raso encaje lace dentelle lentejuelas sequins paillettes seda silk soie
gasa chiffon mousseline tul tulle lycra cuero leather cuir algodon cotton coton lino linen lin denim gamuza suede
daim brillos glitter strass pedreria
""".split())   # incluye materiales (es/en/fr): "velvet shoes" no nombra un modelo

# Tallas y numeros: nunca son nombre de modelo
_SIZE_TOKEN_RE = re.compile(r"^(xxs|xs|s|m|l|xl|xxl|[1-3]xl|\d{2}(,5)?|unica|unique)$")


def _norm(text: str) -> str:
    """Minusculas, sin tildes, apostrofos como espacio, solo letras/numeros/coma."""
    t = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower()
    t = t.replace("'", " ").replace("’", " ")
    return re.sub(r"[^a-z0-9,]+", " ", t).strip()


def _tokens(text: str) -> List[str]:
    return [w for w in _norm(text).replace(",", " , ").split() if w != ","]


@dataclass(frozen=True)
class Product:
    """Producto candidato: id de Shopify y titulo (tal cual en Shopify)."""
    pid: str
    title: str


@dataclass(frozen=True)
class Resolution:
    """Resultado de la identificacion."""
    kind: str                              # "contexto" | "nombrado" | "boton" | "categoria"
    products: Tuple[Product, ...] = field(default=())
    reason: str = ""                       # para el log: por que se decidio asi


def _title_features(title: str):
    toks = _tokens(title)
    return set(toks), {COLORS[t] for t in toks if t in COLORS}, {CATEGORIES[t] for t in toks if t in CATEGORIES}, \
        {STYLES[t] for t in toks if t in STYLES}


_SPECIFIC_PATTERNS = [
    # Pronombres que se refieren a un producto ya visto: "lo tienen en M", "is it available", "vous l'avez"
    re.compile(r"\b(lo|la)\s+(tienen|tienes|tiene|hay|venden|traen)\b"),
    re.compile(r"\b(it|this one|that one|the one)\b"),
    re.compile(r"\b(l|le|la)\s+avez\b"),
    re.compile(r"\b(celui|celle)\b"),
]
_DEFINITE = {"el", "la", "este", "esta", "ese", "esa", "the", "this", "that", "le", "l", "ce", "cet", "cette"}


def is_specific_reference(query: str, name_tokens: Iterable[str] = ()) -> bool:
    """
    ¿La pregunta apunta a UN producto concreto? (D1 [Y 04/12])
      "¿tienen EL vestido Kika en M?", "the red Kika DRESS", "la robe noire", "¿LO tienen en M?" -> True
      "¿tienen vestidos rojos en M?", "un vestido negro", "la talla M"                          -> False
    Regla: pronombre que se refiere a un producto, o articulo definido / demostrativo singular seguido (a 3
    palabras como mucho) de una categoria en singular o de un nombre de modelo / color de la pregunta
    (`name_tokens`: "el Kika", "el rojo"). "la talla" no cuenta: talla no es una categoria.
    """
    names = set(name_tokens or ())
    text = _norm(query)
    if any(p.search(text) for p in _SPECIFIC_PATTERNS):
        return True
    toks = text.split()
    for i, tok in enumerate(toks):
        if tok in _DEFINITE:
            for nxt in toks[i + 1:i + 4]:
                if nxt in SINGULAR_CATEGORY_WORDS or nxt in names:
                    return True
                if nxt in ("talla", "size", "taille", "pointure", "numero"):
                    break
    return False


_ARTICLES = {"el", "la", "the", "le", "l"}   # articulos definidos (sin demostrativos: "that looks", "esta disponible")


def _unknown_name_in_reference(query_tokens: List[str], title_vocab: set, specific: bool) -> bool:
    """
    ¿La clienta nombra un modelo que NO esta entre los productos mostrados?

    Una palabra "desconocida" (no esta en ningun titulo mostrado y no es generica, color, estilo, categoria,
    adjetivo comun, material ni talla) cuenta como nombre de modelo si aparece:
      1. pegada a una categoria, en cualquier pregunta: "vestido Olivia", "the Olivia dress", "zapato Palma"
         (la regla original de R-40)
      2. pegada a un estilo o a un color, SOLO si la pregunta apunta a un producto (`specific`):
         "el midi Emma negro" (sonda T1), "el Kika rosado" (sonda M1)                       (R-40.1)
         En una pregunta de categoria ("vestidos de fiesta en tonos verdes", "boucles d'oreilles dorees")
         una palabra junto a un color es una descripcion, no un nombre: por eso se exige `specific`.
      3. justo despues de un articulo definido (1-2 palabras, antes de "talla/size"): "¿tienen el Emma en S?"
                                                                                               (R-40.1)
    En esos casos la respuesta correcta es la sugerencia del boton: si se buscara por color o se respondiera
    con una frase de categoria, la frase hablaria de OTRO producto (DCT 7.62: "Alicia Lentejuelas Negro:
    agotado" ante "el midi Emma negro").
    """
    def unknown(w: str) -> bool:
        return (len(w) >= 3 and w not in title_vocab and w not in GENERIC and w not in COLORS and w not in STYLES
                and w not in CATEGORIES and w not in COMMON_ADJECTIVES and not _SIZE_TOKEN_RE.match(w))

    n = len(query_tokens)
    for i, tok in enumerate(query_tokens):
        neighbours = [query_tokens[j] for j in (i - 1, i + 1) if 0 <= j < n]
        # 1. junto a una categoria (cualquier pregunta)
        if tok in CATEGORIES and any(unknown(w) for w in neighbours):
            return True
        # 2. junto a un estilo o un color (solo si la pregunta apunta a un producto)
        if specific and (tok in STYLES or tok in COLORS) and any(unknown(w) for w in neighbours):
            return True
        # 3. despues de un articulo definido
        if tok in _ARTICLES:
            for nxt in query_tokens[i + 1:i + 3]:
                if nxt in ("talla", "size", "taille", "pointure", "numero"):
                    break
                if unknown(nxt):
                    return True
    return False


def resolve_products(
    query: str,
    context_product: Optional[Product],
    shown_now: Sequence[Product],
    shown_before: Sequence[Product] = (),
) -> Resolution:
    """
    ¿De que producto habla la clienta? Ver la cascada en la cabecera del modulo. Nunca lanza.

    Args:
        query: pregunta del cliente.
        context_product: producto del boton "Hablar sobre este producto" o de la pagina (o None).
        shown_now: productos mostrados en este turno (en orden).
        shown_before: productos de los ultimos 3 turnos, del mas reciente al mas antiguo.
    """
    try:
        if context_product is not None and context_product.pid:
            return Resolution("contexto", (context_product,), "producto en contexto")

        # Candidatos: este turno primero, despues los anteriores; sin repetidos
        candidates: List[Product] = []
        seen = set()
        for p in list(shown_now) + list(shown_before):
            if p.pid and p.pid not in seen:
                seen.add(p.pid)
                candidates.append(p)
        features = {p.pid: _title_features(p.title) for p in candidates}
        title_vocab = set().union(*(f[0] for f in features.values())) if features else set()

        q_tokens = _tokens(query)
        q_colors = {COLORS[t] for t in q_tokens if t in COLORS}
        q_categories = {CATEGORIES[t] for t in q_tokens if t in CATEGORIES}
        q_styles = {STYLES[t] for t in q_tokens if t in STYLES}
        # Nombre de modelo: palabra de la pregunta que esta en algun titulo y no es generica/color/categoria/estilo/talla
        model_tokens = {
            t for t in q_tokens
            if len(t) >= 3 and t in title_vocab and t not in GENERIC and t not in COLORS and t not in CATEGORIES
            and t not in STYLES and not _SIZE_TOKEN_RE.match(t)
        }
        # "el Kika", "el rojo": articulo + nombre de modelo o color tambien apunta a UN producto
        specific = is_specific_reference(query, model_tokens | {t for t in q_tokens if t in COLORS})

        # R-40.1: un nombre de modelo que no esta entre lo mostrado -> boton. Va ANTES del filtro por color:
        # si no, "el Kika rosado" (Kika no mostrado) elegia cualquier producto rosado mostrado.
        if not model_tokens and _unknown_name_in_reference(q_tokens, title_vocab, specific):
            return Resolution("boton", (), "nombre de modelo no encontrado entre lo mostrado")

        if model_tokens or (specific and q_colors):
            matches = [
                p for p in candidates
                if model_tokens <= features[p.pid][0]
                and q_colors <= features[p.pid][1]
                and q_categories <= features[p.pid][2]          # categoria: filtro duro
            ]
            if q_styles:                                         # estilo: filtro blando
                styled = [p for p in matches if q_styles <= features[p.pid][3]]
                matches = styled or matches
            if 1 <= len(matches) <= MAX_NAMED:
                return Resolution("nombrado", tuple(matches), f"{len(matches)} coincidencia(s)")
            if len(matches) > MAX_NAMED:
                return (Resolution("boton", (), f"{len(matches)} coincidencias, referencia concreta") if specific
                        else Resolution("categoria", (), f"{len(matches)} coincidencias, pregunta de categoria"))
            return Resolution("boton", (), "producto nombrado no encontrado entre lo mostrado")

        if specific:
            return Resolution("boton", (), "referencia concreta sin nombre ni color")
        return Resolution("categoria", (), "pregunta de categoria")
    except Exception:  # pragma: no cover - defensa: nunca romper la respuesta
        return Resolution("boton", (), "error al identificar")


# ─── La frase ────────────────────────────────────────────────────────────────────
TEXTS = {
    "es": {
        "avail": "la talla {s} está disponible", "few": "la talla {s} está disponible (quedan pocas)",
        "sold": "la talla {s} está agotada", "absent": "no tiene la talla {s}",
        "one_avail": "está disponible", "one_few": "está disponible (quedan pocas)", "one_sold": "está agotado",
        "avail_list": "Tallas disponibles: {l}.", "all_sold": "Está agotado en todas las tallas.",
        "sizes_line": "tallas disponibles: {l}", "sold_line": "agotadas: {l}",
        "few_mark": " (quedan pocas)", "few_all": " (quedan pocas en todas)", "few_in": " (quedan pocas en {l})",
        "cat_any_few": "quedan pocas en {l}", "cat_only_few": "De los productos que te muestro, quedan pocas en: {l}.",
        "no_data": "No puedo confirmar ahora la disponibilidad de {t}.",
        "cat_size": "En talla {s}, de los productos que te muestro: {parts}.",
        "cat_avail": "disponible en {l}", "cat_few": "quedan pocas en {l}",
        "cat_none": "Ninguno de los productos que te muestro tiene la talla {s} disponible.",
        "cat_any": "De los productos que te muestro, tienen stock: {l}.",
        "cat_any_none": "Ninguno de los productos que te muestro tiene stock ahora.",
        "cat_no_data": "No puedo confirmar la disponibilidad de {l}.",
        "button": "No he podido identificar ese producto entre los que te he mostrado. Si es uno de estos, pulsa "
                  "«Hablar sobre este producto» en su tarjeta y te digo su disponibilidad por talla.",
        "and": "y", "more": "{n} más", "one_size": "talla única", "semi": "; ",
        # R-40b, decision 1 [Y 05/12]: la talla habitual de la clienta (F-02) la escribe el codigo
        "your_avail": "Tu talla habitual, {s}, está disponible.",
        "your_few": "Tu talla habitual, {s}, está disponible (quedan pocas).",
        "your_sold": "Tu talla habitual, {s}, está agotada.",
        "your_absent": "Este producto no viene en tu talla habitual ({s}).",
    },
    "en": {
        "avail": "size {s} is available", "few": "size {s} is available (only a few left)",
        "sold": "size {s} is sold out", "absent": "it doesn't come in size {s}",
        "one_avail": "is available", "one_few": "is available (only a few left)", "one_sold": "is sold out",
        "avail_list": "Available sizes: {l}.", "all_sold": "It is sold out in all sizes.",
        "sizes_line": "available sizes: {l}", "sold_line": "sold out: {l}",
        "few_mark": " (only a few left)", "few_all": " (only a few left in each)", "few_in": " (only a few left in {l})",
        "cat_any_few": "only a few left in {l}", "cat_only_few": "Of the products I'm showing you, only a few left in: {l}.",
        "no_data": "I can't confirm the availability of {t} right now.",
        "cat_size": "In size {s}, of the products I'm showing you: {parts}.",
        "cat_avail": "available in {l}", "cat_few": "only a few left in {l}",
        "cat_none": "None of the products I'm showing you has size {s} available.",
        "cat_any": "Of the products I'm showing you, these are in stock: {l}.",
        "cat_any_none": "None of the products I'm showing you is in stock right now.",
        "cat_no_data": "I can't confirm the availability of {l}.",
        "button": "I couldn't identify that product among the ones I've shown you. If it's one of these, tap "
                  "“Chat about this item” on its card and I'll tell you its availability by size.",
        "and": "and", "more": "{n} more", "one_size": "one size", "semi": "; ",
        "your_avail": "Your usual size, {s}, is available.",
        "your_few": "Your usual size, {s}, is available (only a few left).",
        "your_sold": "Your usual size, {s}, is sold out.",
        "your_absent": "This product doesn't come in your usual size ({s}).",
    },
    "fr": {
        "avail": "la taille {s} est disponible", "few": "la taille {s} est disponible (il en reste peu)",
        "sold": "la taille {s} est épuisée", "absent": "n'existe pas en taille {s}",
        "one_avail": "est disponible", "one_few": "est disponible (il en reste peu)", "one_sold": "est épuisé",
        "avail_list": "Tailles disponibles : {l}.", "all_sold": "Épuisé dans toutes les tailles.",
        "sizes_line": "tailles disponibles : {l}", "sold_line": "épuisées : {l}",
        "few_mark": " (il en reste peu)", "few_all": " (il en reste peu dans chacune)", "few_in": " (il en reste peu en {l})",
        "cat_any_few": "il en reste peu pour {l}", "cat_only_few": "Parmi les produits que je vous montre, il en reste peu pour : {l}.",
        "no_data": "Je ne peux pas confirmer la disponibilité de {t} pour le moment.",
        "cat_size": "En taille {s}, parmi les produits que je vous montre : {parts}.",
        "cat_avail": "disponible pour {l}", "cat_few": "il en reste peu pour {l}",
        "cat_none": "Aucun des produits que je vous montre n'a la taille {s} disponible.",
        "cat_any": "Parmi les produits que je vous montre, ceux-ci sont en stock : {l}.",
        "cat_any_none": "Aucun des produits que je vous montre n'est en stock pour le moment.",
        "cat_no_data": "Je ne peux pas confirmer la disponibilité de {l}.",
        "button": "Je n'ai pas pu identifier ce produit parmi ceux que je vous ai montrés. Si c'est l'un d'eux, "
                  "appuyez sur « Parler de ce produit » sur sa fiche et je vous indiquerai sa disponibilité par taille.",
        "and": "et", "more": "{n} autres", "one_size": "taille unique", "semi": " ; ",
        "your_avail": "Votre taille habituelle, {s}, est disponible.",
        "your_few": "Votre taille habituelle, {s}, est disponible (il en reste peu).",
        "your_sold": "Votre taille habituelle, {s}, est épuisée.",
        "your_absent": "Ce produit n'existe pas dans votre taille habituelle ({s}).",
    },
}


def display_title(title: str) -> str:
    """Titulo legible: los que estan todo en mayusculas pasan a formato titulo."""
    t = " ".join(str(title or "").split())
    return t.title() if t and t.upper() == t else t


def _join(items: List[str], lang: str, limit: Optional[int] = None) -> str:
    """["A", "B", "C"] -> "A, B y C"; con limite: "A, B, C, D y 2 mas"."""
    tx = TEXTS[lang]
    if limit is not None and len(items) > limit:
        items = items[:limit] + [tx["more"].format(n=len(items) - limit)]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f" {tx['and']} " + items[-1]


def _is_one_size(inventory: Dict[str, int]) -> bool:
    return len(inventory) == 1 and _norm(next(iter(inventory))) in ("talla unica", "unica", "u", "one size")


def _size_qty(inventory: Dict[str, int], size: str) -> Optional[int]:
    """Unidades de la talla pedida. "S" encaja con "S/M". None = el producto no tiene esa talla."""
    want = str(size).upper().replace(".", ",")
    for key, qty in inventory.items():
        k = str(key).upper()
        if k == want or want in k.split("/"):
            return int(qty)
    return None


def _size_label(size: str, lang: str) -> str:
    return TEXTS[lang]["one_size"] if _norm(size) in ("talla unica", "unica") else str(size)


def _status_key(qty: Optional[int]) -> str:
    if qty is None:
        return "absent"
    if qty <= 0:
        return "sold"
    return "few" if qty <= FEW_UNITS_THRESHOLD else "avail"


def _product_sentence(product: Product, inventory: Optional[Dict[str, int]], sizes: Tuple[str, ...], lang: str) -> str:
    """Frase de UN producto (nombrado o en contexto)."""
    tx = TEXTS[lang]
    title = display_title(product.title)
    if not inventory:
        return tx["no_data"].format(t=title)
    in_stock = [(s, q) for s, q in inventory.items() if int(q) > 0]
    if _is_one_size(inventory):
        qty = int(next(iter(inventory.values())))
        return f"{title}: {tx['one_' + _status_key(qty)]}."
    # Marca de "quedan pocas" SIN ambiguedad (Fase A2, 04/12: "S, M y L (quedan pocas)" se lee como si las tres
    # tuvieran pocas, y solo la L tenia 3 unidades). Tres formas:
    #   una sola talla con stock:      "M (quedan pocas)"
    #   todas las tallas con pocas:    "XS, S y M (quedan pocas en todas)"
    #   algunas con pocas:             "S, M y L (quedan pocas en L)"
    few_sizes = [s for s, q in in_stock if int(q) <= FEW_UNITS_THRESHOLD]
    avail_txt = _join([s for s, _ in in_stock], lang)
    if few_sizes:
        if len(in_stock) == 1:
            avail_txt += tx["few_mark"]
        elif len(few_sizes) == len(in_stock):
            avail_txt += tx["few_all"]
        else:
            avail_txt += tx["few_in"].format(l=_join(few_sizes, lang))
    if sizes:
        clauses = [tx[_status_key(_size_qty(inventory, s))].format(s=s) for s in sizes]
        text = f"{title}: " + tx["semi"].join(clauses) + "."
        if any(_status_key(_size_qty(inventory, s)) in ("sold", "absent") for s in sizes):
            text += " " + (tx["avail_list"].format(l=avail_txt) if in_stock else tx["all_sold"])
        return text
    if not in_stock:
        return f"{title}: {tx['all_sold'][0].lower() + tx['all_sold'][1:]}"
    sold = [s for s, q in inventory.items() if int(q) <= 0]
    text = f"{title}: {tx['sizes_line'].format(l=avail_txt)}"
    if sold:
        text += tx["semi"] + tx["sold_line"].format(l=_join(sold, lang))
    return text + "."


def _filter_by_query(shown: Sequence[Product], query: str) -> List[Product]:
    """
    De los productos mostrados ahora, los que encajan con el color y la categoria de la pregunta
    ("tacones burdeo" -> los zapatos burdeo). Si ninguno encaja, todos (la busqueda los eligio para esa pregunta).
    """
    q_tokens = _tokens(query)
    q_colors = {COLORS[t] for t in q_tokens if t in COLORS}
    q_categories = {CATEGORIES[t] for t in q_tokens if t in CATEGORIES}
    if not q_colors and not q_categories:
        return list(shown)
    kept = []
    for p in shown:
        _, colors, categories, _ = _title_features(p.title)
        if q_colors <= colors and q_categories <= categories:
            kept.append(p)
    return kept or list(shown)


def _category_sentence(shown: Sequence[Product], stock: Dict[str, Dict[str, int]], sizes: Tuple[str, ...], lang: str) -> str:
    """Frase de categoria: la talla pedida (o el stock) en los productos que se muestran AHORA."""
    tx = TEXTS[lang]
    no_data = [display_title(p.title) for p in shown if not stock.get(p.pid)]
    with_data = [p for p in shown if stock.get(p.pid)]
    parts: List[str] = []
    if sizes:
        for size in sizes:
            avail = [display_title(p.title) for p in with_data if _status_key(_size_qty(stock[p.pid], size)) == "avail"]
            few = [display_title(p.title) for p in with_data if _status_key(_size_qty(stock[p.pid], size)) == "few"]
            if avail or few:
                segs = ([tx["cat_avail"].format(l=_join(avail, lang, MAX_LISTED))] if avail else []) + \
                       ([tx["cat_few"].format(l=_join(few, lang, MAX_LISTED))] if few else [])
                parts.append(tx["cat_size"].format(s=_size_label(size, lang), parts=tx["semi"].join(segs)))
            else:
                parts.append(tx["cat_none"].format(s=_size_label(size, lang)))
    else:
        # Dos grupos, como en la frase con talla: "tienen stock: A y B; quedan pocas en C" (sin marcas al final de
        # una lista, que se leen como si fueran de todos: hallazgo de la Fase A2, 04/12)
        names_avail, names_few = [], []
        for p in with_data:
            in_stock = [q for q in stock[p.pid].values() if int(q) > 0]
            if in_stock:
                (names_few if max(in_stock) <= FEW_UNITS_THRESHOLD else names_avail).append(display_title(p.title))
        if names_avail:
            text = tx["cat_any"].format(l=_join(names_avail, lang, MAX_LISTED))
            if names_few:
                text = text[:-1] + tx["semi"] + tx["cat_any_few"].format(l=_join(names_few, lang, MAX_LISTED)) + "."
            parts.append(text)
        elif names_few:
            parts.append(tx["cat_only_few"].format(l=_join(names_few, lang, MAX_LISTED)))
        else:
            parts.append(tx["cat_any_none"])
    if no_data:
        parts.append(tx["cat_no_data"].format(l=_join(no_data, lang, MAX_LISTED)))
    return " ".join(parts)


def build_stock_sentence(
    resolution: Resolution,
    shown_now: Sequence[Product],
    stock: Dict[str, Dict[str, int]],
    asked_sizes: Tuple[str, ...],
    language: str,
    query: str = "",
) -> str:
    """
    Frase de disponibilidad (es/en/fr). "" si el idioma no esta soportado (la respuesta sale como antes de R-40).

    Args:
        resolution: resultado de `resolve_products`.
        shown_now: productos mostrados en este turno (para la frase de categoria).
        stock: {product_id: {talla: unidades}}; un producto ausente o vacio = sin datos.
        asked_sizes: tallas de la pregunta (del detector), normalizadas ("M", "38", "37,5").
        language: idioma de la respuesta.
        query: pregunta (para quedarse, en la frase de categoria, con los productos de su color y categoria).
    """
    lang = (language or "").split("-")[0].lower()
    if lang not in SUPPORTED_LANGS:
        return ""
    if resolution.kind == "boton":
        return TEXTS[lang]["button"]
    if resolution.kind in ("contexto", "nombrado"):
        return " ".join(_product_sentence(p, stock.get(p.pid), asked_sizes, lang) for p in resolution.products)
    if not shown_now:
        return TEXTS[lang]["button"]
    return _category_sentence(_filter_by_query(shown_now, query), stock, asked_sizes, lang)


def customer_size_note(inventory: Optional[Dict[str, int]], size: Optional[str], language: str) -> str:
    """
    R-40b (decision 1 [Y 05/12]): la talla habitual de la clienta (F-02, `SizeProfile`), escrita por el codigo con
    la misma politica que la frase (disponible 4+, quedan pocas 1-3, agotada 0, sin cifras).

    Antes de R-40b, F-05 le pedia al LLM "La talla habitual de este cliente es M y ESTA disponible. Confirmalo".
    Con R-40b el LLM no habla de stock: esta nota sustituye a esa instruccion.

    Devuelve "" si no hay talla, no hay inventario, la talla es "talla unica" o el idioma no esta soportado.
    """
    if not size or not inventory or language not in TEXTS or _is_one_size(inventory):
        return ""
    return TEXTS[language]["your_" + _status_key(_size_qty(inventory, size))].format(s=size)


def prepend_stock_sentence(sentence: Optional[str], llm_text: Optional[str]) -> str:
    """
    Respuesta final = frase de stock + linea en blanco + texto del LLM (D2 [Y 04/12]: la frase va primero,
    es lo que el cliente pregunto). Sin frase: el texto del LLM sin tocar. Sin texto del LLM: solo la frase.
    """
    if not sentence:
        return llm_text if llm_text is not None else ""
    return f"{sentence}\n\n{llm_text}" if llm_text else sentence
