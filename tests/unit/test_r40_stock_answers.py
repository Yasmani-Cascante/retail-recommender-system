"""
R-40 (02-04/12/2026): respuestas de productos con el stock real por talla, v2 "la frase la escribe el codigo"
============================================================================================================

Que protege este fichero (DCT 7.52-7.58)
----------------------------------------
1. EL DETECTOR (stock_question): reconoce preguntas de tallas o disponibilidad en es/en/fr, extrae las tallas
   sin ruido y no se activa en compras normales, ajuste ("si no me queda bien") ni dinero/tiempo ("40 lucas").
2. LA IDENTIFICACION (stock_sentence.resolve_products), cascada [Y 03-04/12]: producto en contexto (boton) ->
   productos mostrados (este turno + 3 anteriores; nombre de modelo, color; categoria dura, estilo blando) ->
   categoria; si apunta a un producto que no se encuentra, sugerencia del boton (D1).
3. LA FRASE (stock_sentence.build_stock_sentence) contra un ORACULO INDEPENDIENTE escrito en este fichero:
   cada talla de cada patron real del catalogo, tallas que el producto no tiene, talla unica, sin talla, en
   es/en/fr. Politica [Y 02/12]: 0 = agotada, 1-3 = quedan pocas, 4+ = disponible, y NINGUNA cifra de unidades.
4. LA CONSULTA (product_stock_answers): cache Redis primero, UNA consulta a Shopify, TTL corto, nunca lanza.
5. SHOPIFY (get_products_stock_by_ids): titulo + inventario, nodos nulos, errores -> {}, maximo 32 IDs.
6. EL MOTOR: el LLM no recibe stock (solo la nota "no hables de stock"); la frase se anota para anteponerla;
   con el interruptor apagado o sin pregunta de stock, nada cambia.

Sin red: Shopify, Redis y el modelo son falsos.
"""

import asyncio
import json
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.api.core import product_stock_answers as psa
from src.api.core.stock_question import (
    StockQuestion, detect_stock_question, skip_response_cache, stock_answers_enabled,
)
from src.api.core.stock_sentence import (
    TEXTS, Product, Resolution, build_stock_sentence, display_title, prepend_stock_sentence, resolve_products,
)


# ============================================================================
# 1. Detector
# ============================================================================

STOCK_QUESTIONS = [
    # (consulta, tallas esperadas)
    ("¿tienen el vestido Kika rojo en M?", ("M",)),
    ("q talles tienen del vestido negro?", ()),
    ("hola, les quedan zapatillas del 38?", ("38",)),
    ("tacones negros numero 39", ("39",)),
    ("¿el vestido Antonieta está disponible en talla S?", ("S",)),
    ("tienen tallas grandes?", ()),
    ("what sizes do you have for the black heels?", ()),
    ("do you have the Antonieta dress in a small?", ("S",)),
    ("any left in medium?", ("M",)),
    ("mens blue shirts in xl", ("XL",)),
    ("is the red midi dress sold out?", ()),
    ("I'm looking for black trousers in size 38, any available?", ("38",)),
    ("il vous reste la robe noire en 38 ?", ("38",)),
    ("quelles tailles avez-vous pour la robe rouge ?", ()),
    ("escarpins noirs pointure 39", ("39",)),
    ("la robe Kika est en rupture ?", ()),
    # Medias tallas de calzado: normalizadas al formato del catalogo ("36,5")
    ("talla 36,5", ("36,5",)),
    ("talla 36.5 disponible?", ("36,5",)),
    ("del 37,5 hay?", ("37,5",)),
]

NOT_STOCK_QUESTIONS = [
    "vestidos rojos para una boda",
    "busco un vestido q pueda devolver si no me queda bien",
    "quiero un vestido que me quede bien para una boda",
    "I'm looking for men's shoes",
    "show me summer dresses",
    "robes longues pour un mariage",
    "aros dorados para una fiesta",
    "",
    # Numeros 34-46 que son dinero, tiempo o porcentaje, no tallas (tienda chilena) [V 02/12]
    "zapatillas en 40 lucas",
    "un vestido en 35 mil",
    "vestidos en 40.000",
    "tacones en 40k",
    "llega en 38 horas?",
    "can it arrive in 40 minutes?",
    "descuento del 40%",
]


class TestDetector:

    @pytest.mark.parametrize("query, sizes", STOCK_QUESTIONS)
    def test_stock_questions(self, query, sizes):
        result = detect_stock_question(query)
        assert result.asks is True
        assert result.sizes == sizes

    @pytest.mark.parametrize("query", NOT_STOCK_QUESTIONS)
    def test_not_stock_questions(self, query):
        assert detect_stock_question(query) == StockQuestion(asks=False)

    def test_none_is_safe(self):
        assert detect_stock_question(None).asks is False

    @pytest.mark.parametrize("raw, expected", [(None, False), ("", False), ("false", False),
                                               ("true", True), ("TRUE", True), (" true ", True), ("1", False)])
    def test_switch(self, monkeypatch, raw, expected):
        if raw is None:
            monkeypatch.delenv("PRODUCT_STOCK_ANSWERS_ENABLED", raising=False)
        else:
            monkeypatch.setenv("PRODUCT_STOCK_ANSWERS_ENABLED", raw)
        assert stock_answers_enabled() is expected


# ============================================================================
# 2. Politica de cifras [Y 02/12]
# ============================================================================



# ============================================================================
# 2. Identificar el producto (cascada [Y 03-04/12], DCT 7.57)
# ============================================================================

KIKA_ROJO = Product("101", "MINI VESTIDO KIKA ROJO")
KIKA_ROSADO = Product("102", "MINI VESTIDO KIKA ROSADO")
KIKA_NEGRO = Product("103", "MINI VESTIDO KIKA NEGRO")
KIKA_AZUL = Product("104", "MINI VESTIDO KIKA AZUL MARINO")
EMMA_MIDI = Product("105", "MIDI VESTIDO EMMA NEGRO")
EMMA_CORTO = Product("106", "Vestido Corto de Fiesta Emma Negro")
ANTONIETA_ROJO = Product("107", "Vestido Largo de Fiesta Antonieta Rojo")
PELUDO = Product("108", "Peludo Manuela Negro")
MANUELA_NUDE = Product("109", "Vestido de Fiesta Largo Manuela Nude")
BILBAO = Product("110", "Zapato De Fiesta Terciopelo Bilbao Negro")
MALAGA = Product("111", "Zapato De Fiesta Terciopelo Málaga Negro")
GRANADA = Product("112", "Zapato De Fiesta Terciopelo Granada Taupe")
BURDEO_Z = Product("113", "Zapato De Fiesta Terciopelo Bilbao Burdeo")
AZUL_Z = Product("114", "Zapato De Fiesta Terciopelo Málaga Azul Piedra")
BLUSA = Product("115", "Blusa Ana María Halter Champagne")

KIKAS = [KIKA_ROJO, KIKA_ROSADO, KIKA_NEGRO, KIKA_AZUL]


class TestResolveProducts:

    @pytest.mark.parametrize("query, shown, expected_kind, expected_ids", [
        # 1-3 coincidencias por nombre de modelo + color (es/en/fr)
        ("¿tienen el vestido Kika rojo en M?", KIKAS, "nombrado", ["101"]),
        ("do you have the red Kika dress in M?", KIKAS, "nombrado", ["101"]),
        ("vous avez la robe Kika rouge en M ?", KIKAS, "nombrado", ["101"]),
        ("la mini robe Kika rose est en stock ?", KIKAS, "nombrado", ["102"]),
        ("the navy Kika dress in S?", KIKAS, "nombrado", ["104"]),
        # el estilo filtra en blando: "midi Emma negro" -> el midi, no el corto
        ("quedan del midi Emma negro en XS?", [EMMA_MIDI, EMMA_CORTO], "nombrado", ["105"]),
        ("¿el vestido Emma negro en S?", [EMMA_MIDI, EMMA_CORTO], "nombrado", ["105", "106"]),
        # la categoria filtra en duro: "peludo Manuela" no es el vestido Manuela
        ("qué tallas tiene el peludo Manuela negro?", [MANUELA_NUDE, PELUDO], "nombrado", ["108"]),
        ("the black Manuela jacket sizes?", [MANUELA_NUDE, PELUDO], "nombrado", ["108"]),
        # nombre de modelo de 2 palabras y con tilde
        ("la blusa Ana María champagne en talla L?", [BLUSA, PELUDO], "nombrado", ["115"]),
        ("el zapato Malaga negro numero 36?", [BILBAO, MALAGA, GRANADA], "nombrado", ["111"]),
        # varios candidatos (hasta 3): la frase los cubre a todos, no se adivina
        ("¿el Kika en M?", KIKAS[:3], "nombrado", ["101", "102", "103"]),
        # mas de 3 y referencia concreta -> sugerencia del boton
        ("¿el Kika en M?", KIKAS, "boton", []),
        # mas de 3 y pregunta de categoria -> categoria
        ("tienen zapatos de terciopelo en 39?", [AZUL_Z, BURDEO_Z, GRANADA, MALAGA, BILBAO], "categoria", []),
        # modelo mostrado pero en otro color -> no se encuentra -> boton
        ("¿tienen el vestido Antonieta negro en M?", [ANTONIETA_ROJO], "boton", []),
        # nombre que no esta entre lo mostrado, junto a una categoria -> boton (D1 [Y 04/12])
        ("¿tienen el vestido Olivia negro en S?", [EMMA_MIDI, KIKA_NEGRO], "boton", []),
        ("the black Olivia dress in S?", [EMMA_MIDI, KIKA_NEGRO], "boton", []),
        ("el zapato Palma negro en 38?", [BILBAO, MALAGA], "boton", []),
        # referencia concreta sin nombre: categoria que no hay, pronombre -> boton
        ("tienen el abrigo beige en M?", [PELUDO, BLUSA, MANUELA_NUDE], "boton", []),
        ("¿lo tienen en M?", KIKAS, "boton", []),
        ("is it available in S?", KIKAS, "boton", []),
        ("vous l'avez en 38 ?", [BILBAO], "boton", []),
        # referencia concreta con color y 1-3 coincidencias -> nombrado
        ("¿el rojo lo tienen en M?", KIKAS + [EMMA_MIDI], "nombrado", ["101"]),
        # preguntas de categoria (plural, indefinido, "la talla")
        ("¿tienen vestidos rojos en M?", KIKAS, "categoria", []),
        ("un vestido negro en la talla M?", KIKAS, "categoria", []),
        ("tacones burdeo talla 40", [BILBAO, BURDEO_Z, GRANADA], "categoria", []),
        ("aros dorados disponibles?", [BLUSA], "categoria", []),
        ("¿tienen vestidos elegantes en M?", KIKAS, "categoria", []),
        ("do you have velvet shoes in size 39?", [AZUL_Z, BURDEO_Z, GRANADA], "categoria", []),
        ("des chaussures en velours en 39 ?", [AZUL_Z, BURDEO_Z, GRANADA], "categoria", []),
    ])
    def test_cascade(self, query, shown, expected_kind, expected_ids):
        r = resolve_products(query, None, shown)
        assert r.kind == expected_kind, r.reason
        assert [p.pid for p in r.products] == expected_ids

    def test_context_product_wins(self):
        # Boton "Hablar sobre este producto": el producto es ese, diga lo que diga la pregunta
        r = resolve_products("¿lo tienen en M?", PELUDO, KIKAS)
        assert r.kind == "contexto" and r.products == (PELUDO,)

    def test_previous_turns_are_searched(self):
        # El Kika rosado se mostro hace un turno; ahora se ven zapatos
        r = resolve_products("¿el Kika rosado en M?", None, [BILBAO, MALAGA], [KIKA_ROSADO, KIKA_ROJO])
        assert r.kind == "nombrado" and r.products == (KIKA_ROSADO,)

    def test_current_turn_first_and_no_duplicates(self):
        r = resolve_products("¿el Kika rojo en M?", None, [KIKA_ROJO], [KIKA_ROJO, KIKA_ROSADO])
        assert r.products == (KIKA_ROJO,)

    def test_nothing_shown_and_no_reference_is_category(self):
        assert resolve_products("¿tienen vestidos en M?", None, []).kind == "categoria"


# ============================================================================
# 3. La frase: oraculo independiente sobre inventarios representativos
# ============================================================================

# Inventarios de los patrones reales del catalogo demo (DCT 7.50) y casos limite
INVENTORIES = {
    "A_todo": {"S": 8, "M": 7, "L": 6},
    "B_solo_M": {"S": 0, "M": 4, "L": 0},
    "C_pocas": {"S": 1, "M": 2, "L": 1},
    "D_solo_M_pocas": {"S": 0, "M": 3, "L": 0},
    "solo_L": {"S": 0, "M": 0, "L": 3, "XL": 0},
    "umbral": {"XS": 0, "S": 4, "M": 5, "L": 3, "XL": 0},
    "zapatos": {"36": 0, "37": 4, "38": 5, "39": 3, "40": 4, "41": 0},
    "media_talla": {"36": 2, "36,5": 0, "37": 5},
    "combinadas": {"S/M": 0, "L/XL": 2},
    "agotado": {"S": 0, "M": 0, "L": 0},
}
ONE_SIZE = {"unica_pocas": {"TALLA ÚNICA": 3}, "unica_una": {"TALLA ÚNICA": 1},
            "unica_hay": {"TALLA ÚNICA": 6}, "unica_agotada": {"TALLA ÚNICA": 0}}

# Oraculo: escrito aqui, a mano, a partir de la politica [Y 02/12]; NO usa el codigo del modulo.
ORACLE = {
    "es": {"avail": "la talla {s} está disponible", "few": "la talla {s} está disponible (quedan pocas)",
           "sold": "la talla {s} está agotada", "absent": "no tiene la talla {s}",
           "one": {"avail": "está disponible.", "few": "está disponible (quedan pocas).", "sold": "está agotado."}},
    "en": {"avail": "size {s} is available", "few": "size {s} is available (only a few left)",
           "sold": "size {s} is sold out", "absent": "it doesn't come in size {s}",
           "one": {"avail": "is available.", "few": "is available (only a few left).", "sold": "is sold out."}},
    "fr": {"avail": "la taille {s} est disponible", "few": "la taille {s} est disponible (il en reste peu)",
           "sold": "la taille {s} est épuisée", "absent": "n'existe pas en taille {s}",
           "one": {"avail": "est disponible.", "few": "est disponible (il en reste peu).", "sold": "est épuisé."}},
}


def oracle_status(qty):
    if qty is None:
        return "absent"
    if qty == 0:
        return "sold"
    return "few" if qty <= 3 else "avail"


def no_unit_counts(sentence, title, sizes):
    """Quita el titulo y las tallas: no debe quedar ninguna cifra (politica sin cifras [Y 02/12])."""
    rest = sentence.replace(display_title(title), "")
    for s in sorted(sizes, key=len, reverse=True):
        rest = rest.replace(s, "")
    return not any(ch.isdigit() for ch in rest)


def size_in(size, text):
    """¿Aparece la talla como talla completa? "36" no encaja en "36,5" ni en "S/M" encaja "S"."""
    return re.search(rf"(?<![\w/])(?<!\d,){re.escape(size)}(?![\w/])(?!,\d)", text) is not None


class TestSentenceOracle:

    @pytest.mark.parametrize("lang", ["es", "en", "fr"])
    @pytest.mark.parametrize("name", sorted(INVENTORIES))
    def test_every_size_of_every_pattern(self, lang, name):
        inv = INVENTORIES[name]
        product = Product("900", "MINI VESTIDO PRUEBA ROJO")
        res = Resolution("nombrado", (product,))
        for size in list(inv) + ["XXS", "44", "37,5"]:            # todas las tallas + tallas que no tiene
            qty = inv.get(size)
            if qty is None and "/" in "".join(inv):                 # "S" encaja en "S/M"
                qty = next((q for k, q in inv.items() if size in k.split("/")), None)
            sentence = build_stock_sentence(res, [product], {"900": inv}, (size,), lang)
            expected = oracle_status(qty)
            assert ORACLE[lang][expected].format(s=size) in sentence, (size, sentence)
            if expected == "avail":                                  # "disponible" no es "quedan pocas"
                assert ORACLE[lang]["few"].format(s=size) not in sentence
            assert no_unit_counts(sentence, product.title, list(inv) + [size]), sentence
            if expected in ("sold", "absent"):                       # se ofrecen las tallas que si hay
                in_stock = [s for s, q in inv.items() if q > 0]
                for s in in_stock:
                    assert s in sentence.split(":", 1)[1], sentence
                if not in_stock:
                    assert {"es": "agotado en todas", "en": "sold out in all", "fr": "toutes les tailles"}[lang] in sentence

    @pytest.mark.parametrize("lang", ["es", "en", "fr"])
    @pytest.mark.parametrize("name", sorted(ONE_SIZE))
    def test_one_size(self, lang, name):
        inv = ONE_SIZE[name]
        product = Product("901", "Aros Becca Dorado")
        qty = next(iter(inv.values()))
        for sizes in ((), ("M",)):
            sentence = build_stock_sentence(Resolution("nombrado", (product,)), [product], {"901": inv}, sizes, lang)
            assert sentence == f"Aros Becca Dorado: {ORACLE[lang]['one'][oracle_status(qty)]}"

    @pytest.mark.parametrize("lang", ["es", "en", "fr"])
    @pytest.mark.parametrize("name", sorted(INVENTORIES))
    def test_no_size_lists_exactly_the_sizes_in_stock(self, lang, name):
        inv = INVENTORIES[name]
        product = Product("902", "Vestido Prueba")
        sentence = build_stock_sentence(Resolution("nombrado", (product,)), [product], {"902": inv}, (), lang)
        in_stock = [s for s, q in inv.items() if q > 0]
        sold = [s for s, q in inv.items() if q == 0]
        if not in_stock:
            assert {"es": "agotado en todas", "en": "sold out in all", "fr": "toutes les tailles"}[lang] in sentence.lower()
            return
        avail_part, _, sold_part = sentence.partition({"es": "agotadas:", "en": "sold out:", "fr": "épuisées :"}[lang])
        for s in in_stock:
            assert size_in(s, avail_part), (s, sentence)
        for s in sold:
            assert size_in(s, sold_part), (s, sentence)
            assert not size_in(s, avail_part), (s, sentence)
        assert no_unit_counts(sentence, product.title, list(inv))

    @pytest.mark.parametrize("lang", ["es", "en", "fr"])
    @pytest.mark.parametrize("name", sorted(INVENTORIES))
    def test_few_marker_is_never_ambiguous(self, lang, name):
        # Fase A2 (04/12): "Tallas disponibles: S, M y L (quedan pocas)" se leia como si las tres tuvieran pocas
        # (Vestido Ada: S=4, M=5, L=3). La marca suelta solo vale con UNA talla con stock; si no, dice cuales.
        inv = INVENTORIES[name]
        product = Product("905", "Vestido Prueba")
        in_stock = [s for s, q in inv.items() if q > 0]
        few = [s for s, q in inv.items() if 0 < q <= 3]
        bare = {"es": " (quedan pocas)", "en": " (only a few left)", "fr": " (il en reste peu)"}[lang]
        explicit = {"es": " (quedan pocas en ", "en": " (only a few left in ", "fr": " (il en reste peu en "}[lang]
        for sizes in ((), ("XXS",)):     # sin talla y con una talla que no tiene (se listan las disponibles)
            s = build_stock_sentence(Resolution("nombrado", (product,)), [product], {"905": inv}, sizes, lang)
            if few and len(in_stock) > 1 and len(few) < len(in_stock):
                assert bare not in s and explicit in s, s
                marked = s.split(explicit, 1)[1].split(")", 1)[0]
                for f in few:
                    assert size_in(f, marked), (f, s)
                for a in set(in_stock) - set(few):
                    assert not size_in(a, marked), (a, s)
            elif few and len(in_stock) == 1:
                assert bare in s, s

    def test_all_few_said_once(self):
        product = Product("903", "Vestido Prueba")
        s = build_stock_sentence(Resolution("nombrado", (product,)), [product], {"903": {"S": 1, "M": 2, "L": 1}}, (), "es")
        assert s == "Vestido Prueba: tallas disponibles: S, M y L (quedan pocas en todas); agotadas: ." or \
            s == "Vestido Prueba: tallas disponibles: S, M y L (quedan pocas en todas)."

    def test_no_data_never_claims(self):
        for lang, phrase in (("es", "No puedo confirmar"), ("en", "I can't confirm"), ("fr", "Je ne peux pas confirmer")):
            s = build_stock_sentence(Resolution("nombrado", (KIKA_NEGRO,)), [KIKA_NEGRO], {}, ("S",), lang)
            assert s.startswith(phrase) and "Mini Vestido Kika Negro" in s

    def test_several_named_products(self):
        stock = {"101": {"S": 0, "M": 4, "L": 0}, "102": {"S": 0, "M": 3, "L": 0}}
        s = build_stock_sentence(Resolution("nombrado", (KIKA_ROJO, KIKA_ROSADO)), KIKAS, stock, ("M",), "es")
        assert s == ("Mini Vestido Kika Rojo: la talla M está disponible. "
                     "Mini Vestido Kika Rosado: la talla M está disponible (quedan pocas).")

    def test_titles(self):
        assert display_title("MINI VESTIDO KIKA ROJO") == "Mini Vestido Kika Rojo"
        assert display_title("Zapato De Fiesta Terciopelo Málaga Negro") == "Zapato De Fiesta Terciopelo Málaga Negro"


class TestCategorySentence:

    STOCK = {"101": {"S": 0, "M": 4, "L": 0}, "102": {"S": 0, "M": 3, "L": 0}, "103": {"S": 8, "M": 7, "L": 6},
             "104": {"S": 1, "M": 2, "L": 1}}

    def test_size_split_available_and_few(self):
        s = build_stock_sentence(Resolution("categoria"), KIKAS, self.STOCK, ("M",), "es", "vestidos cortos en M")
        assert s == ("En talla M, de los productos que te muestro: disponible en Mini Vestido Kika Rojo y Mini "
                     "Vestido Kika Negro; quedan pocas en Mini Vestido Kika Rosado y Mini Vestido Kika Azul Marino.")

    def test_filtered_by_query_color(self):
        s = build_stock_sentence(Resolution("categoria"), KIKAS, self.STOCK, ("M",), "es", "vestidos rojos en M")
        assert s == "En talla M, de los productos que te muestro: disponible en Mini Vestido Kika Rojo."

    def test_color_with_no_match_keeps_all(self):
        s = build_stock_sentence(Resolution("categoria"), KIKAS, self.STOCK, ("S",), "es", "vestidos verdes en S")
        assert "Mini Vestido Kika Negro" in s

    def test_nobody_has_the_size(self):
        for lang, phrase in (("es", "Ninguno de los productos que te muestro tiene la talla XL disponible."),
                             ("en", "None of the products I'm showing you has size XL available."),
                             ("fr", "Aucun des produits que je vous montre n'a la taille XL disponible.")):
            assert build_stock_sentence(Resolution("categoria"), KIKAS, self.STOCK, ("XL",), lang, "") == phrase

    def test_no_data_products_are_named_as_unconfirmed(self):
        stock = {"101": {"S": 0, "M": 0, "L": 0}}
        s = build_stock_sentence(Resolution("categoria"), KIKAS[:2], stock, ("M",), "es", "")
        assert s == ("Ninguno de los productos que te muestro tiene la talla M disponible. "
                     "No puedo confirmar la disponibilidad de Mini Vestido Kika Rosado.")

    def test_without_size(self):
        s = build_stock_sentence(Resolution("categoria"), KIKAS, self.STOCK, (), "es", "")
        assert s == ("De los productos que te muestro, tienen stock: Mini Vestido Kika Rojo y Mini Vestido Kika Negro; "
                     "quedan pocas en Mini Vestido Kika Rosado y Mini Vestido Kika Azul Marino.")

    def test_without_size_only_few(self):
        stock = {"102": {"M": 3}, "104": {"S": 1, "M": 2}}
        s = build_stock_sentence(Resolution("categoria"), [KIKA_ROSADO, KIKA_AZUL], stock, (), "es", "")
        assert s == "De los productos que te muestro, quedan pocas en: Mini Vestido Kika Rosado y Mini Vestido Kika Azul Marino."

    def test_list_is_capped(self):
        shown = [Product(str(200 + i), f"Vestido {i}") for i in range(7)]
        stock = {p.pid: {"M": 5} for p in shown}
        s = build_stock_sentence(Resolution("categoria"), shown, stock, ("M",), "es", "")
        assert s.endswith("Vestido 0, Vestido 1, Vestido 2, Vestido 3 y 3 más.")

    def test_french_typography(self):
        s = build_stock_sentence(Resolution("categoria"), KIKAS, self.STOCK, ("M",), "fr", "")
        assert " ; il en reste peu pour " in s


class TestButtonAndLanguages:

    def test_button_texts(self):
        assert "«Hablar sobre este producto»" in build_stock_sentence(Resolution("boton"), KIKAS, {}, ("M",), "es")
        assert "“Chat about this item”" in build_stock_sentence(Resolution("boton"), KIKAS, {}, ("M",), "en")
        assert "« Parler de ce produit »" in build_stock_sentence(Resolution("boton"), KIKAS, {}, ("M",), "fr")

    def test_button_labels_match_the_widget(self):
        # Textos del widget (ProductCard.tsx, 03/12): si cambian alli, hay que cambiar la sugerencia
        assert "Hablar sobre este producto" in TEXTS["es"]["button"]
        assert "Chat about this item" in TEXTS["en"]["button"]
        assert "Parler de ce produit" in TEXTS["fr"]["button"]

    @pytest.mark.parametrize("lang", ["de", "it", "", None, "pt-BR"])
    def test_unsupported_language_gives_no_sentence(self, lang):
        assert build_stock_sentence(Resolution("nombrado", (KIKA_ROJO,)), KIKAS, {"101": {"M": 4}}, ("M",), lang) == ""

    def test_language_with_region(self):
        assert build_stock_sentence(Resolution("nombrado", (KIKA_ROJO,)), KIKAS, {"101": {"M": 4}}, ("M",), "es-CL") != ""

    def test_prepend(self):
        assert prepend_stock_sentence("Frase.", "Texto del LLM") == "Frase.\n\nTexto del LLM"
        assert prepend_stock_sentence("", "Texto del LLM") == "Texto del LLM"
        assert prepend_stock_sentence(None, "Texto del LLM") == "Texto del LLM"
        assert prepend_stock_sentence("Frase.", "") == "Frase."


# ============================================================================
# 4. Consulta de stock (cache + Shopify)
# ============================================================================

class FakeRedis:
    def __init__(self, data=None, broken=False):
        self.data, self.broken, self.sets = dict(data or {}), broken, []

    async def get(self, key):
        if self.broken:
            raise RuntimeError("redis caido")
        return self.data.get(key)

    async def set(self, key, value, ttl=None):
        self.sets.append((key, json.loads(value), ttl))


class FakeShopify:
    """Responde como get_products_stock_by_ids desde un dict {pid: {"title", "inventory"}}."""
    def __init__(self, products=None, delay=0.0, error=None):
        self.products, self.delay, self.error, self.calls = products or {}, delay, error, []

    async def get_products_stock_by_ids(self, ids):
        self.calls.append(list(ids))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return {pid: p for pid, p in self.products.items() if pid in ids}


def entry(title, inventory):
    return {"title": title, "inventory": inventory}


class TestFetchStock:

    async def test_cache_first_then_one_shopify_call(self, monkeypatch):
        monkeypatch.setenv("PRODUCT_STOCK_CACHE_TTL_S", "120")
        redis = FakeRedis({"mcp:product:stock:v2:101": json.dumps(entry("Kika Rojo", {"M": 4}))})
        shop = FakeShopify({"102": entry("Kika Rosado", {"M": 3}), "103": entry("Kika Negro", {})})
        fetch = await psa.fetch_products_stock(["101", "102", "103"], shop, redis)
        assert shop.calls == [["102", "103"]]
        assert fetch.products["101"] == entry("Kika Rojo", {"M": 4})
        assert fetch.stock == {"101": {"M": 4}, "102": {"M": 3}}           # el 103 no tiene dato
        assert (fetch.requested, fetch.cache_hits, fetch.fetched, fetch.error) == (3, 1, 2, None)
        assert ("mcp:product:stock:v2:102", entry("Kika Rosado", {"M": 3}), 120) in redis.sets

    async def test_v1_cache_entries_are_ignored(self):
        # La cache de v1 guardaba solo el inventario (otro prefijo); una entrada mal formada se pide a Shopify
        redis = FakeRedis({"mcp:product:stock:v2:101": json.dumps({"M": 4})})
        shop = FakeShopify({"101": entry("Kika Rojo", {"M": 4})})
        fetch = await psa.fetch_products_stock(["101"], shop, redis)
        assert shop.calls == [["101"]] and fetch.cache_hits == 0

    async def test_broken_redis_falls_back_to_shopify(self):
        shop = FakeShopify({"101": entry("Kika Rojo", {"S": 2})})
        fetch = await psa.fetch_products_stock(["101"], shop, FakeRedis(broken=True))
        assert fetch.stock == {"101": {"S": 2}}

    async def test_timeout_never_raises(self):
        fetch = await psa.fetch_products_stock(["101"], FakeShopify(delay=0.5), None, timeout_s=0.05)
        assert fetch.error == "timeout" and fetch.products == {}

    async def test_shopify_error_never_raises(self):
        fetch = await psa.fetch_products_stock(["101"], FakeShopify(error=RuntimeError("500")), None)
        assert fetch.error == "RuntimeError" and fetch.products == {}

    async def test_limits_order_and_dedup(self):
        ids = ["101", "101", "x", None] + [str(300 + i) for i in range(40)]
        shop = FakeShopify()
        fetch = await psa.fetch_products_stock(ids, shop, None)
        assert fetch.requested == 32 and shop.calls[0][0] == "101" and len(shop.calls[0]) == 32

    async def test_nothing_to_fetch(self):
        shop = FakeShopify()
        fetch = await psa.fetch_products_stock([], shop, None)
        assert shop.calls == [] and fetch.requested == 0

    @pytest.mark.parametrize("raw, ttl", [(None, 120), ("60", 60), ("5", 10), ("abc", 120)])
    def test_cache_ttl(self, monkeypatch, raw, ttl):
        if raw is None:
            monkeypatch.delenv("PRODUCT_STOCK_CACHE_TTL_S", raising=False)
        else:
            monkeypatch.setenv("PRODUCT_STOCK_CACHE_TTL_S", raw)
        assert psa.stock_cache_ttl_s() == ttl

    def test_log_line_has_no_customer_text(self):
        f = psa.StockFetch(products={"1": entry("t", {"M": 1})}, requested=3, cache_hits=1, fetched=2, elapsed_ms=12.3)
        assert psa.stock_log_line(("M",), f, "nombrado", "1 coincidencia(s)", 1, 50) == (
            "product_stock_answer asked_sizes=M products=3 with_data=1 cache_hits=1 fetched=2 ms=12 error=- "
            "resolution=nombrado named=1 reason=1_coincidencia(s) sentence_chars=50")


# ============================================================================
# 5. Shopify: get_products_stock_by_ids
# ============================================================================

class FakeHttpxResponse:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self.payload


@pytest.fixture
def shopify(monkeypatch):
    from src.api.integrations import shopify_client as sc
    client = sc.ShopifyIntegration("https://tienda.myshopify.com", "token-de-prueba")
    holder = SimpleNamespace(response=None, error=None, posts=[])

    class _Client:
        async def post(self, url, json=None, headers=None):
            holder.posts.append((url, json))
            if holder.error:
                raise holder.error
            return holder.response

    monkeypatch.setattr(sc, "_get_shopify_httpx_client", lambda: _Client())
    return client, holder


class TestShopifyStockMethod:

    async def test_parses_titles_and_inventory(self, shopify):
        client, holder = shopify
        holder.response = FakeHttpxResponse({"data": {"nodes": [
            {"id": "gid://shopify/Product/101", "title": "MINI VESTIDO KIKA ROJO", "variants": {"nodes": [
                {"title": "S / ROJO", "inventoryQuantity": 0, "availableForSale": False},
                {"title": "M / ROJO", "inventoryQuantity": 3, "availableForSale": True}]}},
            None,
            {"id": "gid://shopify/Product/103", "title": "Aros", "variants": {"nodes": [
                {"title": "TALLA ÚNICA / ROJO", "inventoryQuantity": 1, "availableForSale": True}]}},
            {"id": "gid://shopify/Product/104", "title": "Sin inventario", "variants": {"nodes": []}},
        ]}})
        result = await client.get_products_stock_by_ids(["101", "102", "103", "104", "101", "no-num"])
        assert result == {"101": {"title": "MINI VESTIDO KIKA ROJO", "inventory": {"S": 0, "M": 3}},
                          "103": {"title": "Aros", "inventory": {"TALLA ÚNICA": 1}},
                          "104": {"title": "Sin inventario", "inventory": {}}}
        url, body = holder.posts[0]
        assert url == "https://tienda.myshopify.com/admin/api/2025-01/graphql.json"
        assert body["variables"]["ids"] == [f"gid://shopify/Product/{i}" for i in ("101", "102", "103", "104")]
        assert "title" in body["query"] and "variants(first: 12)" in body["query"]

    async def test_caps_at_32_ids(self, shopify):
        client, holder = shopify
        holder.response = FakeHttpxResponse({"data": {"nodes": []}})
        await client.get_products_stock_by_ids([str(100 + i) for i in range(50)])
        assert len(holder.posts[0][1]["variables"]["ids"]) == 32

    @pytest.mark.parametrize("payload, status, error", [
        ({"errors": [{"message": "Throttled"}]}, 200, None),
        ({}, 500, None),
        (None, 200, RuntimeError("SSL")),
    ])
    async def test_errors_return_empty(self, shopify, payload, status, error):
        client, holder = shopify
        holder.response = FakeHttpxResponse(payload, status) if payload is not None else None
        holder.error = error
        assert await client.get_products_stock_by_ids(["101"]) == {}

    async def test_no_ids_no_call(self, shopify):
        client, holder = shopify
        assert await client.get_products_stock_by_ids([]) == {}
        assert holder.posts == []


# ============================================================================
# 6. Motor: el LLM no recibe stock; la frase se anota para anteponerla
# ============================================================================

class CapturingLLMClient:
    """Sustituto del cliente del modelo: guarda el prompt que recibe."""
    def __init__(self, *args, **kwargs):
        self.prompts = []

    async def complete(self, system, user):
        self.prompts.append(user)
        return SimpleNamespace(content="texto del modelo", model="openai/gpt-4o-mini", input_tokens=10, output_tokens=5)


@pytest.fixture
def engine(monkeypatch):
    """Motor real (LFM apagado, modelo principal activo), sin red."""
    from src.api.mcp.engines import mcp_personalization_engine as em
    monkeypatch.setenv("LFM_MCP_ENABLED", "false")
    monkeypatch.setenv("GPT4O_MINI_FALLBACK_ENABLED", "true")
    monkeypatch.setenv("FORCE_GPT4O_MINI_FALLBACK", "false")
    monkeypatch.setenv("OPENROUTER_API_KEY", "clave-falsa-de-prueba")
    monkeypatch.setattr(em, "UnifiedLLMClient", CapturingLLMClient)
    cfg = MagicMock()
    cfg.get_model_config.return_value = SimpleNamespace(model_name="x", max_tokens=200, temperature=0.7)
    with patch.object(em, "get_claude_config_service", return_value=cfg):
        eng = em.MCPPersonalizationEngine(redis_service=None, anthropic_client=MagicMock(),
                                          conversation_manager=AsyncMock(), state_manager=AsyncMock())
    eng.redis = None
    eng._enrich_recommendations_lazy = AsyncMock()
    eng.shopify_client = FakeShopify({
        "101": entry("MINI VESTIDO KIKA ROJO", {"S": 0, "M": 4, "L": 0}),
        "102": entry("MINI VESTIDO KIKA ROSADO", {"S": 0, "M": 3, "L": 0}),
        "108": entry("Peludo Manuela Negro", {"S": 8, "M": 7}),
    })
    return eng


def real_turn(n, ids):
    """Turno real (ConversationTurn completo): con objetos incompletos el constructor del prompt falla y el motor
    usa el prompt de emergencia (hallazgo del 04/12 al generar la Fase A2)."""
    from src.api.mcp.conversation_state_manager import ConversationTurn
    return ConversationTurn(turn_number=n, timestamp=0.0, user_query="busqueda anterior", user_intent="product_search",
                            intent_confidence=0.9, intent_entities=[], ai_response="(respuesta anterior)",
                            recommendations_provided=list(ids), market_context={"market_id": "CL"}, processing_time_ms=0.0)


def context_for(engine, query, turns=(), product_context=None):
    mcp = SimpleNamespace(current_market_id="CL", current_product_context=product_context, current_query=query,
                          turns=list(turns), user_id="u", session_id="s", total_turns=len(turns), size_profile=None)
    return SimpleNamespace(mcp_context=mcp, market_config=engine.market_configs["CL"],
                           user_profile=None, personalization_profile=None)


def result_with(*recs):
    return {"recommendations": [{"id": pid, "title": title, "price": 30000, "category": "VESTIDOS CORTOS"}
                                for pid, title in recs]}


class TestEngineFlow:

    async def _run(self, engine, query, result, **ctx):
        text = await engine._generate_claude_personalized_response(context_for(engine, query, **ctx), result,
                                                                   detected_language="es")
        return text, result, engine._gpt4o_mini_client.prompts[-1]

    async def test_stock_question_writes_sentence_and_llm_gets_no_stock(self, engine, monkeypatch):
        monkeypatch.setenv("PRODUCT_STOCK_ANSWERS_ENABLED", "true")
        result = result_with(("101", "MINI VESTIDO KIKA ROJO"), ("102", "MINI VESTIDO KIKA ROSADO"))
        text, result, prompt = await self._run(engine, "¿tienen el vestido Kika rojo en M?", result)
        assert text == "texto del modelo"                         # el texto del LLM sale tal cual...
        assert result["_stock_sentence"] == "Mini Vestido Kika Rojo: la talla M está disponible."  # ...la frase aparte
        assert engine.shopify_client.calls == [["101", "102"]]   # una sola consulta
        assert "NO hables de stock" in prompt and "agotad" not in prompt and "quedan pocas" not in prompt
        assert prompt.endswith("Respuesta directa sin JSON:")
        assert result["_stock_answer"] == {"applied": True, "asked_sizes": ["M"], "resolution": "nombrado",
                                           "named": ["101"], "products": 2, "with_data": 2}
        engine._enrich_recommendations_lazy.assert_awaited()      # los precios se siguen pidiendo

    async def test_previous_turn_product_is_found(self, engine, monkeypatch):
        monkeypatch.setenv("PRODUCT_STOCK_ANSWERS_ENABLED", "true")
        turns = [real_turn(1, ["102", "101"])]
        result = result_with(("108", "Peludo Manuela Negro"))
        _, result, prompt = await self._run(engine, "¿el Kika rosado en M?", result, turns=turns)
        assert engine.shopify_client.calls == [["108", "102", "101"]]
        assert result["_stock_sentence"] == "Mini Vestido Kika Rosado: la talla M está disponible (quedan pocas)."
        # Con turnos reales el constructor del prompt funciona (no el prompt de emergencia) y lleva la nota
        assert "Recomienda de forma breve y personalizada" not in prompt and "NO hables de stock" in prompt

    async def test_button_product_alert_is_not_given_to_llm(self, engine, monkeypatch):
        # Produccion hoy (03/12): con producto en contexto con stock <= 5, el prompt del LLM lleva la alerta de
        # F-05 con cifras ("Solo quedan 4 unidades en talla M"). Con la frase de stock, no (DCT 7.58).
        monkeypatch.setenv("PRODUCT_STOCK_ANSWERS_ENABLED", "true")
        ctx = {"id": "101", "title": "MINI VESTIDO KIKA ROJO", "handle": "kika", "product_type": "VESTIDOS CORTOS",
               "variant_inventory": {"S": 0, "M": 4, "L": 0}, "stock_alert": "low"}
        _, result, prompt = await self._run(engine, "¿lo tienen en M?", result_with(("108", "Peludo Manuela Negro")),
                                            product_context=ctx)
        assert result["_stock_sentence"] == "Mini Vestido Kika Rojo: la talla M está disponible."
        assert "Solo quedan" not in prompt and "STOCK LIMITADO" not in prompt
        assert "NO hables del stock ni de la disponibilidad de este producto" in prompt
        # Sin pregunta de stock, el prompt sigue como en produccion (alerta incluida)
        _, _, prompt2 = await self._run(engine, "algo parecido para una boda", result_with(("108", "Peludo")),
                                        product_context=ctx)
        assert "Solo quedan 4 unidades" in prompt2 and "solo si el usuario lo pregunta explicitamente" in prompt2

    async def test_emergency_prompt_also_gets_the_note(self, engine, monkeypatch):
        monkeypatch.setenv("PRODUCT_STOCK_ANSWERS_ENABLED", "true")
        monkeypatch.setattr(engine, "_build_advanced_personalization_prompt",
                            MagicMock(side_effect=TypeError("'NoneType' object is not subscriptable")))
        _, result, prompt = await self._run(engine, "¿tienen el vestido Kika rojo en M?",
                                            result_with(("101", "MINI VESTIDO KIKA ROJO")))
        assert "Recomienda de forma breve y personalizada" in prompt and "NO hables de stock" in prompt
        assert result["_stock_sentence"]

    async def test_context_product_from_button(self, engine, monkeypatch):
        monkeypatch.setenv("PRODUCT_STOCK_ANSWERS_ENABLED", "true")
        result = result_with(("101", "MINI VESTIDO KIKA ROJO"))
        _, result, _ = await self._run(engine, "¿lo tienen en M?", result,
                                       product_context={"id": "108", "title": "Peludo Manuela Negro"})
        assert engine.shopify_client.calls == [["108", "101"]]
        assert result["_stock_sentence"] == "Peludo Manuela Negro: la talla M está disponible."
        assert result["_stock_answer"]["resolution"] == "contexto"

    async def test_unidentified_product_suggests_button(self, engine, monkeypatch):
        monkeypatch.setenv("PRODUCT_STOCK_ANSWERS_ENABLED", "true")
        result = result_with(("101", "MINI VESTIDO KIKA ROJO"))
        _, result, _ = await self._run(engine, "¿tienen el abrigo beige en M?", result)
        assert result["_stock_sentence"].startswith("No he podido identificar ese producto")

    async def test_switch_off_changes_nothing(self, engine, monkeypatch):
        monkeypatch.delenv("PRODUCT_STOCK_ANSWERS_ENABLED", raising=False)
        result = result_with(("101", "MINI VESTIDO KIKA ROJO"))
        _, result, prompt = await self._run(engine, "¿tienen el vestido Kika rojo en M?", result)
        assert engine.shopify_client.calls == [] and "NO hables de stock" not in prompt
        assert "_stock_sentence" not in result and "_stock_answer" not in result

    async def test_non_stock_question_changes_nothing(self, engine, monkeypatch):
        monkeypatch.setenv("PRODUCT_STOCK_ANSWERS_ENABLED", "true")
        result = result_with(("101", "MINI VESTIDO KIKA ROJO"))
        _, result, prompt = await self._run(engine, "vestidos rojos para una boda", result)
        assert engine.shopify_client.calls == [] and "NO hables de stock" not in prompt
        assert "_stock_sentence" not in result

    async def test_shopify_down_says_cannot_confirm(self, engine, monkeypatch):
        monkeypatch.setenv("PRODUCT_STOCK_ANSWERS_ENABLED", "true")
        engine.shopify_client = FakeShopify(error=RuntimeError("Shopify caido"))
        result = result_with(("101", "MINI VESTIDO KIKA ROJO"))
        text, result, _ = await self._run(engine, "¿tienen el vestido Kika rojo en M?", result)
        assert text == "texto del modelo"
        assert result["_stock_sentence"] == "No puedo confirmar ahora la disponibilidad de Mini Vestido Kika Rojo."

    async def test_unsupported_language_no_sentence(self, engine, monkeypatch):
        monkeypatch.setenv("PRODUCT_STOCK_ANSWERS_ENABLED", "true")
        result = result_with(("101", "MINI VESTIDO KIKA ROJO"))
        await engine._generate_claude_personalized_response(
            context_for(engine, "haben Sie das Kika rot in size M?"), result, detected_language="de")
        assert "_stock_sentence" not in result and result["_stock_answer"]["applied"] is False


# ============================================================================
# 7. Handler: las preguntas de stock no usan la cache de respuestas (DCT 7.58)
# ============================================================================

class TestResponseCacheSkip:

    @pytest.mark.parametrize("switch, query, expected", [
        ("true", "¿tienen el vestido Kika rojo en M?", True),
        ("true", "vestidos rojos para una boda", False),
        ("false", "¿tienen el vestido Kika rojo en M?", False),
    ])
    def test_decision(self, monkeypatch, switch, query, expected):
        monkeypatch.setenv("PRODUCT_STOCK_ANSWERS_ENABLED", switch)
        assert skip_response_cache(query) is expected

    def test_handler_guards_read_and_write(self):
        # El handler es una funcion de miles de lineas sin arnes de pruebas: se comprueba en el codigo que
        # la lectura y la escritura de la cache dependen de la decision.
        import inspect
        from src.api.core import mcp_conversation_handler as h
        src = inspect.getsource(h)
        assert "_r40_stock_question = skip_response_cache(conversation_query)" in src
        assert "cached_personalization = None if _r40_stock_question else await personalization_cache.get_cached_personalization(" in src
        write = src[src.index("if _r40_stock_question:"):][:400]
        assert "personalization cache skipped" in write and "else:" in write and "cache_personalization_response" in write


# ─── R-40.1: un nombre que no esta entre lo mostrado no se resuelve por el color (DCT 7.62-7.63) ──────────
class TestR401UnknownNameOutsideCategory:
    """
    Casos reales de produccion (sondas R-40 del 04/12, revision 00354-snc). Con el codigo de 60df8b6, las 4 frases
    hablaban de OTRO producto: el nombre ("Emma", "Kika") no estaba entre lo mostrado, pero iba junto a un estilo
    ("midi") o a un color ("rosado"), y la regla de nombre desconocido solo miraba las categorias. Estas pruebas
    fallan con ese codigo y pasan con R-40.1.
    """

    @staticmethod
    def _p(pid, title):
        return Product(pid, title)

    def test_t1_midi_emma_negro_no_shown(self):
        # Sonda T1, ronda 1: se mostraron estos 8; ninguno es el Emma negro
        shown = [self._p("1", "Calzón Bikini Reductor Alto con Mallas en los costados Beige"),
                 self._p("2", "Vestido Largo de Fiesta Lucía un Hombro Mocha"),
                 self._p("3", "Enterito Largo de Fiesta Inés Azul Oscuro"),
                 self._p("4", "VESTIDO CORTO GENESIS IVORY"),
                 self._p("5", "CLUTCH LEONOR PLATEADO"),
                 self._p("6", "CHOCKER DOBLE SARA DORADO"),
                 self._p("7", "Conjunto Top y Pantalón de Fiesta Alicia Lentejuelas Negro"),
                 self._p("8", "COLALESS ANASTASIA NEGRO")]
        r = resolve_products("¿qué tallas tiene el midi Emma negro?", None, shown)
        assert r.kind == "boton" and r.products == ()

    def test_m1_kika_rosado_from_memory_no_kika_shown(self):
        # Sonda M1, ronda 1, turno 2: ningun Kika entre lo mostrado (turno 2 + turno 1); si un "Hot Pink"
        now = [self._p("1", "Vestido Largo de Fiesta Emily Champagne"),
               self._p("2", "VESTIDO DE FIESTA LARGO JOSE UN HOMBRO HOT PINK")]
        before = [self._p("3", "Vestido Largo de Fiesta Lucía un Hombro Mocha"),
                  self._p("4", "MINI VESTIDO PÍA UN HOMBRO CORAL")]
        r = resolve_products("¿el Kika rosado lo tienen en M?", None, now, before)
        assert r.kind == "boton"

    @pytest.mark.parametrize("query", ["¿tienen el Emma en S?", "do you have the Emma in S?", "vous avez le Emma en S ?"])
    def test_bare_name_with_article_not_shown(self, query):
        shown = [self._p("1", "MINI VESTIDO KIKA NEGRO"), self._p("2", "Vestido Largo de Fiesta Maite Negro")]
        assert resolve_products(query, None, shown).kind == "boton"

    def test_same_questions_resolve_when_the_product_is_shown(self):
        # Gemelos positivos: con el producto entre lo mostrado, se identifica
        emma = self._p("9", "MIDI VESTIDO EMMA NEGRO")
        kika_ro = self._p("8", "MINI VESTIDO KIKA ROSADO")
        others = [self._p("1", "MINI VESTIDO KIKA NEGRO"), self._p("2", "Vestido Largo de Fiesta Maite Negro")]
        assert resolve_products("¿qué tallas tiene el midi Emma negro?", None, others + [emma]).products == (emma,)
        assert resolve_products("¿tienen el Emma en S?", None, [emma] + others).products == (emma,)
        assert resolve_products("¿el Kika rosado lo tienen en M?", None, others + [kika_ro]).products == (kika_ro,)

    @pytest.mark.parametrize("query, expected", [
        ("¿el rojo también lo tienen en M?", "nombrado"),           # adverbio: no es un nombre
        ("do you also have the red one in M?", "nombrado"),
        ("¿tienen vestidos rojo intenso en M?", "categoria"),        # pregunta de categoria: no se toca
        ("vestidos de fiesta en tonos verdes talla M", "categoria"),
        ("des boucles d'oreilles dorées disponibles ?", "categoria"),
    ])
    def test_rule_does_not_fire_on_descriptions(self, query, expected):
        shown = [self._p("1", "Vestido Largo de Fiesta Antonieta Rojo"), self._p("2", "Vestido Largo de Fiesta Maite Negro"),
                 self._p("3", "Vestido De Fiesta Midi Ileana Verde"), self._p("4", "Aros Becca Dorado")]
        assert resolve_products(query, None, shown).kind == expected
