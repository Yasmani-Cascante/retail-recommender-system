"""
R-48 (13/12/2026) -- deteccion de idioma B': marcas exclusivas + modelo py3langid (copiado en el repo) + detector de
patrones anterior. Pruebas unitarias, sin red.

Problema (DCT_Deteccion_Idioma_13122026.md): "le sac seau en cuir, retrait en point relais possible ?" se respondia en
espanol porque el detector de patrones contaba "le" como espanol y decidia con una sola pista.

Lo que se comprueba:
  1. Los ficheros copiados de py3langid son los del wheel oficial 0.4.0 (sha256) y el modelo NO esta en una carpeta
     "data/" (la ignoraba .gitignore).
  2. Las preguntas que fallaban salen en frances; las que ya acertaban siguen igual (es/en, alemán, italiano).
  3. Capas: marcas exclusivas, modelo (umbrales 0,6 y 0,9), detector anterior si el modelo no esta seguro, None.
  4. Interruptor apagado (o sin la variable) = detector anterior, identico.
  5. Modelo que no se puede cargar: aviso una sola vez y detector anterior; nunca lanza excepciones.
  6. El router (detect_language_from_request) sigue con la jerarquia TEXTO > cabecera > por defecto.
  7. Rendimiento: una deteccion tarda menos de 5 ms (medido: unos 0,05 ms).
"""
import hashlib
import logging
import os
import time

import pytest

from src.api.utils import language_detection as ld

VENDOR = os.path.join(os.path.dirname(ld.__file__), "_vendor", "py3langid")
SUP = {"es", "en", "fr", "de", "it"}

# sha256 de los ficheros del wheel oficial py3langid-0.4.0-py3-none-any.whl (ver README_VENDOR.md)
WHEEL_SHA256 = {
    "__init__.py": "aa5e55604af5a54b69c5a0103ea52dc2c485ab833d91be455a17b7bb06b449a6",
    "langid.py": "87dd47f1253b2adc6f82ed96f53e385a80bbde4f3627741cc516e7d0dd4a55d5",
    "modelio.py": "598e46056edfb6507ebcdafbb5c64b57724c0543c19fa8a4de526d3d0513dbd6",
    "LICENSE": "1694ffed7731df5c6e3d95ad5aa2398bf64f9377636ead34a23f385dd3598a0c",
    "modelo/model.npz.xz": "f4f4a2c3465ca1f081541037f9cac23021d68151c2f709c55ae5eedfca522963",
}


@pytest.fixture
def model_on(monkeypatch):
    monkeypatch.setenv("LANG_DETECT_MODEL_ENABLED", "true")
    yield


# ============================================================================
# 1. Ficheros copiados
# ============================================================================

class TestVendoredFiles:
    @pytest.mark.parametrize("name,expected", sorted(WHEEL_SHA256.items()))
    def test_identical_to_the_official_wheel(self, name, expected):
        with open(os.path.join(VENDOR, name), "rb") as handle:
            assert hashlib.sha256(handle.read()).hexdigest() == expected

    def test_model_is_not_in_a_data_folder(self):
        # .gitignore (linea 40) ignora "data/": el modelo tiene que estar en otra carpeta para entrar en el commit
        assert os.sep + "data" + os.sep not in str(ld._MODEL_PATH)
        assert ld._MODEL_PATH.exists()

    def test_readme_and_license_present(self):
        assert os.path.exists(os.path.join(VENDOR, "README_VENDOR.md"))
        with open(os.path.join(VENDOR, "LICENSE"), encoding="utf-8") as handle:
            assert "BSD 3-Clause" in handle.read()

    def test_demo_server_not_copied(self):
        assert not os.path.exists(os.path.join(VENDOR, "server.py"))


# ============================================================================
# 2. Preguntas reales
# ============================================================================

class TestRealQuestions:
    @pytest.mark.parametrize("query,expected", [
        # las que fallaban (R-48, N2 de R-63) y otras del corpus que salian en espanol
        ("le sac seau en cuir, retrait en point relais possible ?", "fr"),
        ("la robe Antonieta rouge est disponible en S ?", "fr"),
        ("Où trouver le numéro de suivi de mon achat ?", "fr"),
        ("Quelle est la différence entre le coton bio et le coton classique ?", "fr"),
        ("comment éviter que mon jean déteigne au lavage ?", "fr"),
        ("le lin respire-t-il mieux que le coton ?", "fr"),
        # las que ya acertaban: siguen igual
        ("aceptan Paypal?", "es"),
        ("Lo tiene en stock?", "es"),
        ("¿de qué material es?", "es"),
        ("vestido negro, ¿me llega en 24h a Madrid?", "es"),
        ("quiero esas sandalias de cuero, ¿puedo recogerlas en tienda?", "es"),
        ("black sneakers, can I pick them up in store?", "en"),
        ("Do you accept Mercado Pago?", "en"),
        ("do you have next day delivery?", "en"),
        ("si je commande aujourd'hui, je suis livrée demain ?", "fr"),
        ("on peut retirer une commande en magasin ?", "fr"),
        # aleman e italiano (Suiza): se reconocen, nunca se fuerzan a es/en/fr
        ("Wie lange dauert der Versand in die Schweiz?", "de"),
        ("Haben Sie dieses Kleid in Größe M?", "de"),
        ("Quanto costa la spedizione in Svizzera?", "it"),
        ("Avete questo vestito nella taglia S?", "it"),
    ])
    def test_language(self, model_on, query, expected):
        assert ld.detect_language_from_text(query, SUP) == expected

    @pytest.mark.parametrize("query,expected", [("hola", "es"), ("hello", "en"), ("gracias", "es")])
    def test_greetings_known_by_the_previous_detector(self, model_on, query, expected):
        # El modelo no esta seguro con una sola palabra; el detector anterior (capa 3) si conoce estos saludos
        assert ld.detect_language_from_text(query, SUP) == expected

    @pytest.mark.parametrize("query", ["ok", "hi", "", None, "  ", "\U0001F44D\U0001F44D\U0001F44D", "M 38"])
    def test_no_language_is_undecided(self, model_on, query):
        # Sin idioma reconocible: None, y decide el cuerpo de la peticion / el navegador, como hasta ahora
        assert ld.detect_language_from_text(query, SUP) is None


# ============================================================================
# 3. Capas
# ============================================================================

class TestLayers:
    @pytest.mark.parametrize("query,expected", [
        ("¿talla M?", "es"), ("¡genial!", "es"), ("niña", "es"),
        ("est-ce dispo ?", "fr"), ("Puis-je payer en 3 fois ?", "fr"), ("Acceptez-vous Twint ?", "fr"),
        ("j'adore ce sac", "fr"), ("la fenêtre", "fr"), ("le lin respire-t-il ?", "fr"),
    ])
    # R-48b (13/12): "d'autres couleurs ?" sale de esta lista: d' l' c' ya no son marca exclusiva del frances
    # (el italiano las usa: "l'inverno", "c'e"); ahora lo decide el modelo (ver test_r48b_language_memory.py).
    def test_exclusive_marks_decide_alone(self, model_on, monkeypatch, query, expected):
        # Sin modelo: las marcas exclusivas deciden igual (no llegan al modelo)
        monkeypatch.setattr(ld, "_get_language_model", lambda: (_ for _ in ()).throw(AssertionError("no debe usarse")))
        assert ld._detect_language_model(query, SUP) == expected

    def test_both_marks_go_to_the_model(self, model_on):
        # "¿" (espanol) y "est-ce" (frances) a la vez: no deciden las marcas; decide el modelo
        assert ld.detect_language_from_text("¿est-ce que la robe est disponible?", SUP) == "fr"

    def test_marks_respect_the_supported_languages(self, model_on):
        # Si quien llama no acepta "fr", la marca francesa no puede devolver "fr"
        assert ld._detect_language_model("est-ce dispo ?", {"es", "en"}) in ("es", "en", None)

    def test_model_unsure_falls_back_to_the_previous_detector(self, model_on, monkeypatch):
        calls = []
        real = ld._detect_language_regex

        def spy(text, supported):
            calls.append(text)
            return real(text, supported)
        monkeypatch.setattr(ld, "_detect_language_regex", spy)
        assert ld.detect_language_from_text("aceptan Paypal?", SUP) == "es"
        assert calls == ["aceptan Paypal?"]

    def test_model_sure_does_not_call_the_previous_detector(self, model_on, monkeypatch):
        monkeypatch.setattr(ld, "_detect_language_regex", lambda *a: (_ for _ in ()).throw(AssertionError("no")))
        assert ld.detect_language_from_text("le sac seau en cuir, retrait en point relais possible ?", SUP) == "fr"

    def test_extra_languages_need_more_confidence(self, model_on):
        assert ld._MODEL_THRESHOLD_MAIN == 0.6 and ld._MODEL_THRESHOLD_EXTRA == 0.9

    def test_only_supported_languages_are_returned(self, model_on):
        # Sin de/it en la lista: una frase en aleman nunca devuelve "de"
        assert ld.detect_language_from_text("Wie lange dauert der Versand in die Schweiz?", {"es", "en", "fr"}) != "de"


# ============================================================================
# 4. Interruptor
# ============================================================================

SAMPLE = ["le sac seau en cuir, retrait en point relais possible ?", "aceptan Paypal?", "What sizes do you have?",
          "Est-il disponible dans d'autres tailles ?", "vestidos de fiesta", "Wie lange dauert der Versand?", "hola"]


class TestSwitch:
    @pytest.mark.parametrize("value", [None, "false", "", "no"])
    def test_off_is_the_previous_detector(self, monkeypatch, value):
        if value is None:
            monkeypatch.delenv("LANG_DETECT_MODEL_ENABLED", raising=False)
        else:
            monkeypatch.setenv("LANG_DETECT_MODEL_ENABLED", value)
        for query in SAMPLE:
            assert ld.detect_language_from_text(query, SUP) == ld._detect_language_regex(query, SUP)

    def test_off_keeps_the_old_mistake(self, monkeypatch):
        monkeypatch.setenv("LANG_DETECT_MODEL_ENABLED", "false")
        assert ld.detect_language_from_text("le sac seau en cuir, retrait en point relais possible ?", SUP) == "es"

    def test_on_accepts_spaces_and_case(self, monkeypatch):
        monkeypatch.setenv("LANG_DETECT_MODEL_ENABLED", " TRUE ")
        assert ld.language_model_enabled() is True


# ============================================================================
# 5. Modelo que no se puede cargar
# ============================================================================

class TestModelUnavailable:
    def test_missing_file_warns_once_and_uses_the_previous_detector(self, model_on, monkeypatch, caplog, tmp_path):
        monkeypatch.setattr(ld, "_MODEL_PATH", tmp_path / "no_existe.npz.xz")
        monkeypatch.setattr(ld, "_model_state", {"identifier": None, "failed": False})
        with caplog.at_level(logging.WARNING, logger=ld._lang_logger.name):
            for query in SAMPLE:
                assert ld.detect_language_from_text(query, SUP) == (
                    ld._detect_language_model(query, SUP))           # marcas + detector anterior
            assert ld.detect_language_from_text("aceptan Paypal?", SUP) == "es"
        assert caplog.text.count("lang_detect_model_unavailable") == 1
        assert "path_exists=False" in caplog.text

    def test_unexpected_error_never_raises(self, model_on, monkeypatch, caplog):
        def boom(*args):
            raise RuntimeError("x")
        monkeypatch.setattr(ld, "_detect_language_model", boom)
        with caplog.at_level(logging.WARNING, logger=ld._lang_logger.name):
            assert ld.detect_language_from_text("aceptan Paypal?", SUP) == "es"
        assert "lang_detect_model_error error=RuntimeError" in caplog.text

    def test_model_loads_once(self, model_on, monkeypatch):
        monkeypatch.setattr(ld, "_model_state", {"identifier": None, "failed": False})
        first = ld._get_language_model()
        assert first is not None and ld._get_language_model() is first


# ============================================================================
# 6. Router: jerarquia TEXTO > cabecera > por defecto (sin cambios)
# ============================================================================

class _Req:
    def __init__(self, accept_language=""):
        self.headers = {"Accept-Language": accept_language} if accept_language else {}


class TestRequestHierarchy:
    def test_text_beats_the_browser(self, model_on):
        # clienta en frances con el navegador en espanol (Suiza)
        assert ld.detect_language_from_request(_Req("es-CL,es;q=0.9"), SUP, "es",
                                               "le sac seau en cuir, retrait en point relais possible ?") == "fr"

    def test_no_language_uses_the_browser(self, model_on):
        assert ld.detect_language_from_request(_Req("fr-CH,fr;q=0.9"), SUP, "es", "\U0001F44D\U0001F44D\U0001F44D") == "fr"

    def test_default_when_nothing(self, model_on):
        assert ld.detect_language_from_request(_Req(""), SUP, "es", "ok") == "es"


# ============================================================================
# 7. Rendimiento
# ============================================================================

def test_detection_is_fast(model_on):
    ld._get_language_model()                     # la carga (unos 60 ms) no cuenta: es una vez por proceso
    start = time.perf_counter()
    for _ in range(200):
        ld.detect_language_from_text("le sac seau en cuir, retrait en point relais possible ?", SUP)
    assert (time.perf_counter() - start) / 200 < 0.005
