"""
R-37 (30/11/2026): las preguntas de MANCHAS llegan a la pagina de cuidado
=========================================================================

Que protege este fichero
------------------------
1. Una consulta que nombra una mancha Y una accion de quitarla es CUIDADO (0,85), en
   es/en/fr, aunque lleve verbos que las reglas leen como compra ("how do I GET a stain
   out") o ninguna palabra clave de cuidado ("como SACO una MANCHA"). Antes iba a
   productos (en) o a tallas (es).
2. Las COMPRAS que mencionan manchas no se tocan: "pantalones antimanchas",
   "anti-taches", "stain-resistant", "stain proof"... ni las que no tienen accion de quitar.
3. La regla no se dispara con palabras sueltas que parecen verbos ("otra", "sac").

Solo capa de reglas (deterministica). La medicion completa con las tres capas y la capa
LLM esta en el DCT (DCT_Fidelidad_Reformulacion_KB_23112026.md, 7.37-7.39): 8 conjuntos,
423 -> 429 de 507 correctas, 0 perdidas.
"""

import pytest

from src.api.core.intent_detection import RuleBasedIntentDetector, _care_stain_result
from src.api.core.intent_types import IntentType


@pytest.fixture(scope="module")
def detector():
    return RuleBasedIntentDetector()


# Preguntas de manchas (de los conjuntos de R-32 y R-37). Con el codigo anterior: productos o tallas.
STAIN_QUESTIONS = [
    "hey, how do i get a grease stain out of trousers?",
    "buenas, como saco una mancha de grasa de un pantalon?",      # con saludo: R-36 + R-37
    "how do I get a red wine stain out of a white blouse?",
    "can I get grass stains out of jeans?",
    "what takes out yellow sweat stains from a shirt?",
    "¿cómo quito una mancha de vino tinto de una blusa blanca?",
    "se me manchó de café la camisa, ¿cómo lo saco?",
    "tengo una mancha de tinta en el pantalón, ¿se puede quitar?",
    "¿se pueden sacar las manchas de pasto de unos jeans?",
    "comment enlever une tache de vin rouge sur un chemisier blanc ?",
    "j'ai une tache d'encre sur mon pantalon, est-ce que ça part ?",
    "avec quoi enlever les auréoles jaunes de transpiration sur une chemise ?",
]

# Compras y frases que NO son "quitar una mancha"
NOT_STAIN_REMOVAL = [
    "¿tienen pantalones antimanchas?",
    "¿tienen pantalones anti-manchas fáciles de limpiar?",
    "do you have stain-resistant trousers?",
    "can I get stain-resistant trousers?",
    "can i take the stain-resistant jacket in M?",
    "I want a stain proof jacket I can take out hiking",
    "stain repellent jeans that are easy to clean",
    "vous avez des pantalons anti-taches ?",
    "un pantalon anti-taches facile à nettoyer",
    "¿tienen otra blusa sin manchas?",          # "otra" no es "quitar"
    "je cherche un sac sans taches",            # "sac" (bolso) no es "sacar"
    "can I get wrinkle-free shirts?",
    "how do I keep my jeans from fading in the wash?",   # cuidado, pero no de manchas: no es esta regla
]


class TestStainQuestionsAreCare:

    @pytest.mark.parametrize("query", STAIN_QUESTIONS)
    def test_stain_removal_is_product_care(self, detector, query):
        result = detector.detect(query)
        assert (result.primary_intent, result.sub_intent) == (IntentType.INFORMATIONAL, "product_care")
        assert result.confidence == 0.85    # >= 0,8: el detector hibrido no pasa a sklearn/MiniLM

    def test_get_out_is_no_longer_a_purchase(self, detector):
        # La causa en ingles: "get" encajaba con el patron de compra y la proteccion del hibrido lo mantenia.
        result = detector.detect("spilled red wine on my white shirt, how do i get the stain out")
        assert result.sub_intent == "product_care"


class TestPurchasesAreUntouched:

    @pytest.mark.parametrize("query", NOT_STAIN_REMOVAL)
    def test_rule_does_not_fire(self, query):
        assert _care_stain_result(query) is None

    @pytest.mark.parametrize("query", [
        "¿tienen pantalones antimanchas?",
        "do you have stain-resistant trousers?",
        "can I get stain-resistant trousers?",
        "vous avez des pantalons anti-taches ?",
    ])
    def test_stain_resistant_purchases_stay_transactional(self, detector, query):
        assert detector.detect(query).primary_intent == IntentType.TRANSACTIONAL

    def test_greeting_only_is_still_a_greeting(self, detector):
        # La regla de manchas va DESPUES del saludo (R-36): un saludo puro no cambia.
        assert detector.detect("hola!!").primary_intent == IntentType.GREETING
