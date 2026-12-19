"""
Fase 5.1: fichas de politica en la base de datos (policy_facts_store + combined_policy_answer).

Diseno comprobado [Y 16/12, 18/12] (DCT_Fase5_Fichas_Auditor_Plan_16122026.md):
  - interruptor apagado = exactamente lo de antes (el mismo objeto del JSON; sin temporizador; cierre solo desde la
    ficha);
  - encendido: SOLO la copia de la base de datos (nunca el JSON), leida por un temporizador (al arrancar y cada
    5 min) que nunca muere; como mucho uno por proceso;
  - caducidad 11 min sin lectura correcta -> ninguna ficha (fallar cerrado); nunca menor que refresco + 60 s;
  - filas incoherentes descartadas una a una; fallos, lentitud o falta de pool: nunca una excepcion;
  - sin ficha, el cierre "Mas detalles en la pagina ..." toma el titulo de la base de conocimiento (solo encendido);
  - los logs no llevan contenido de las fichas.
El pool es FALSO (sin red): simula PostgreSQL con filas como las de asyncpg (acceso por clave).
Hermeticas [v3, 19/12, tras el bloqueo en Windows dentro de este fichero]:
  - el reloj del temporizador se cambia SOLO en el modulo policy_facts_store (un asyncio "envuelto"); nunca se
    sustituye asyncio.sleep del proceso, que usan otras librerias cargadas (se comprueba en cada prueba);
  - resolve_knowledge_base queda anulado: ninguna prueba importa la app (main_unified_redis, .env, Redis...);
  - cada prueba que arranca un temporizador real lo para y lo espera antes de terminar.
  [v4, 20/12] En Windows, con el entorno de pruebas completo del repo, las 2 pruebas que dejaban el temporizador en
  un sleep REAL de 300 s se bloqueaban al cancelarlo (asyncio y pytest-asyncio solos lo cancelan bien en ese mismo
  equipo: f51p_diag_asyncio). Ahora esperan en un asyncio.Event que nunca se abre (sin reloj) y comprueban con una
  espera acotada (wait_until) en vez de 10 ms fijos (el reloj del bucle en Windows va a saltos de ~15 ms).
"""
import asyncio
import contextlib
import copy
import json
import logging
from types import SimpleNamespace

import pytest

from src.api.core import combined_policy_answer as cpa
from src.api.core import policy_facts_store as store
from src.api.core.policy_facts import content_sha256

pytestmark = pytest.mark.unit

REAL_SLEEP = asyncio.sleep          # el de verdad: debe seguir siendolo al terminar cada prueba


class _AsyncioWithFakeSleep:
    """
    Sustituto de `asyncio` SOLO para el modulo policy_facts_store: todo es el asyncio real salvo sleep.
    Asi el temporizador usa un reloj falso sin tocar asyncio.sleep del proceso (otras librerias lo usan).
    """
    def __init__(self, fake_sleep):
        self._fake_sleep = fake_sleep

    @property
    def sleep(self):
        return self._fake_sleep

    def __getattr__(self, name):               # CancelledError, wait_for, get_running_loop, Task...
        return getattr(asyncio, name)


def patch_loop_sleep(monkeypatch, fake_sleep):
    monkeypatch.setattr(store, "asyncio", _AsyncioWithFakeSleep(fake_sleep))


def gate_sleep():
    """Sleep falso que espera para siempre (hasta que se cancela la tarea), sin temporizador de por medio."""
    gate = asyncio.Event()

    async def waiting_sleep(seconds):
        await gate.wait()
    return waiting_sleep


async def wait_until(condition, what):
    """Espera acotada a que se cumpla una condicion: primero cede el control sin reloj, despues en pasos de 10 ms
    (hasta ~3 s). No depende de la resolucion del reloj del bucle (en Windows, ~15 ms)."""
    for _ in range(200):
        if condition():
            return
        await REAL_SLEEP(0)
    for _ in range(300):
        if condition():
            return
        await REAL_SLEEP(0.01)
    assert condition(), f"no se cumplio a tiempo: {what}"


async def stop_loop():
    """Para y espera el temporizador real que haya arrancado la prueba (no queda ninguna tarea viva)."""
    task = store._STATE.get("loop")
    if isinstance(task, asyncio.Task) and not task.done():
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

FILE_FACTS = cpa._load_facts(cpa._DEFAULT_FACTS_FILE)      # las 6 fichas reales del JSON de la imagen


# ── Pool falso ──────────────────────────────────────────────────────────────────────────────────────────────────

class FakeConn:
    def __init__(self, pool):
        self.pool = pool

    async def fetch(self, query, store_arg):
        self.pool.calls.append((query, store_arg))
        if self.pool.delay:
            await asyncio.sleep(self.pool.delay)
        if self.pool.error:
            raise self.pool.error
        return list(self.pool.rows)


class FakeAcquire:
    def __init__(self, pool):
        self.pool = pool

    async def __aenter__(self):
        return FakeConn(self.pool)

    async def __aexit__(self, *exc):
        return False


class FakePool:
    def __init__(self, rows=None, error=None, delay=0.0, as_text=True):
        self.rows = rows if rows is not None else rows_from(FILE_FACTS, as_text=as_text)
        self.error = error
        self.delay = delay
        self.calls = []

    def acquire(self):
        return FakeAcquire(self)


def row_for(ficha, version=1, as_text=True, **override):
    """Fila como la devuelve asyncpg: JSONB como texto (sin codec) o como dict (con codec)."""
    row = {"page": ficha["page"], "lang": ficha["lang"], "version": version, "store": ficha["store"],
           "source_content_sha256": ficha["source_content_sha256"],
           "ficha": json.dumps(ficha, ensure_ascii=False) if as_text else ficha}
    row.update(override)
    return row


def rows_from(facts, as_text=True):
    return [row_for(f, as_text=as_text) for f in facts.values()]


def canon(facts):
    return {k: json.dumps(v, sort_keys=True, ensure_ascii=False) for k, v in facts.items()}


class Clock:
    """Reloj controlado para time.monotonic() del modulo."""
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    store.reset_state()
    for name in (store.SWITCH_ENV, store.REFRESH_ENV, store.MAX_AGE_ENV, store.TIMEOUT_ENV, store.STORE_ENV):
        monkeypatch.delenv(name, raising=False)
    # Ninguna prueba debe llegar a la base de conocimiento real (importaria la app entera: .env, Redis, red...)
    monkeypatch.setattr(cpa, "resolve_knowledge_base", lambda: None)
    yield
    store.reset_state()
    assert asyncio.sleep is REAL_SLEEP, "una prueba dejo asyncio.sleep sustituido en todo el proceso"


@pytest.fixture
def switch_on(monkeypatch):
    monkeypatch.setenv(store.SWITCH_ENV, "true")


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(store.time, "monotonic", c)
    return c


# ── Interruptor ─────────────────────────────────────────────────────────────────────────────────────────────────

class TestSwitch:
    @pytest.mark.parametrize("value,expected", [("true", True), ("TRUE", True), (" True ", True),
                                                ("1", False), ("yes", False), ("false", False), ("", False)])
    def test_values(self, monkeypatch, value, expected):
        monkeypatch.setenv(store.SWITCH_ENV, value)
        assert store.db_enabled() is expected

    def test_missing_is_off(self):
        assert store.db_enabled() is False

    async def test_off_returns_same_json_object_and_starts_nothing(self, monkeypatch):
        called = []
        monkeypatch.setattr(cpa, "_policy_facts_db_pool", lambda: called.append(1))
        # Lo de antes: el MISMO objeto que devuelve hoy la cache del JSON (las pruebas de R-41 vacian esa cache con
        # cache_clear(), asi que se compara con la cache vigente y no con FILE_FACTS, leido al importar)
        current = cpa._load_facts(cpa._DEFAULT_FACTS_FILE)
        assert cpa.load_policy_facts() is current and current == FILE_FACTS
        assert called == [] and store.status()["loop_running"] is False

    async def test_off_ignores_a_loaded_copy(self, monkeypatch, switch_on):
        changed = copy.deepcopy(FILE_FACTS[("policy_shipping", "es")])
        changed["page_title"] = "OTRO"
        await store.refresh(FakePool(rows=[row_for(changed)]))
        monkeypatch.setenv(store.SWITCH_ENV, "false")
        current = cpa._load_facts(cpa._DEFAULT_FACTS_FILE)      # cache vigente del JSON (ver la prueba anterior)
        assert cpa.load_policy_facts() is current and current == FILE_FACTS


# ── Valores [Y 18/12] ───────────────────────────────────────────────────────────────────────────────────────────

class TestValues:
    def test_defaults_are_5_and_11_minutes(self):
        assert store.refresh_interval_s() == 300.0
        assert store.max_age_s() == 660.0

    def test_refresh_has_a_floor_of_60_s(self, monkeypatch):
        monkeypatch.setenv(store.REFRESH_ENV, "5")
        assert store.refresh_interval_s() == 60.0
        monkeypatch.setenv(store.REFRESH_ENV, "abc")
        assert store.refresh_interval_s() == 300.0

    @pytest.mark.parametrize("refresh,max_age,expected", [("300", "300", 360.0), ("300", "100", 360.0),
                                                          ("120", "300", 300.0), ("300", "900", 900.0)])
    def test_max_age_never_below_refresh_plus_60(self, monkeypatch, refresh, max_age, expected):
        monkeypatch.setenv(store.REFRESH_ENV, refresh)
        monkeypatch.setenv(store.MAX_AGE_ENV, max_age)
        assert store.max_age_s() == expected


# ── Encendido: solo la base de datos, nunca el JSON ─────────────────────────────────────────────────────────────

class TestEffectiveFacts:
    async def test_before_any_read_there_are_no_facts(self, switch_on):
        assert store.effective_facts() == {}

    @pytest.mark.parametrize("as_text", [True, False])
    async def test_same_rows_as_json_give_identical_facts(self, switch_on, as_text):
        assert await store.refresh(FakePool(as_text=as_text)) == 6
        assert canon(store.effective_facts()) == canon(FILE_FACTS)
        assert store.status()["versions"]["policy_shipping:es"] == 1

    async def test_pages_missing_in_db_are_not_taken_from_json(self, switch_on):
        changed = copy.deepcopy(FILE_FACTS[("policy_return", "fr")])
        changed["page_title"] = "Titre nouveau"
        await store.refresh(FakePool(rows=[row_for(changed, version=2)]))
        facts = store.effective_facts()
        assert set(facts) == {("policy_return", "fr")}           # NO se completa con el JSON
        assert facts[("policy_return", "fr")]["page_title"] == "Titre nouveau"

    async def test_empty_table_means_no_facts(self, switch_on):
        assert await store.refresh(FakePool(rows=[])) == 0
        assert store.effective_facts() == {}

    async def test_store_name_is_passed_to_the_query(self, monkeypatch, switch_on):
        monkeypatch.setenv(store.STORE_ENV, "otra-tienda")
        pool = FakePool(rows=[])
        await store.refresh(pool)
        assert pool.calls[0][1] == "otra-tienda"
        assert "status = 'aprobada'" in pool.calls[0][0]


# ── Caducidad: fallar cerrado ───────────────────────────────────────────────────────────────────────────────────

class TestExpiry:
    async def test_copy_is_used_up_to_11_minutes_then_dropped(self, switch_on, clock, caplog):
        await store.refresh(FakePool())
        clock.t += 660                                            # justo 11 min
        assert len(store.effective_facts()) == 6
        clock.t += 1                                              # 11 min y 1 s sin lectura correcta
        with caplog.at_level(logging.WARNING):
            assert store.effective_facts() == {}
            assert store.effective_facts() == {}
        assert caplog.text.count("policy_facts_db_expired age_s=661") == 1     # una vez por caducidad
        assert store.status()["expired"] is True

    async def test_one_failed_refresh_is_tolerated(self, switch_on, clock):
        await store.refresh(FakePool())
        clock.t += 300
        assert await store.refresh(FakePool(error=ConnectionError("x"))) is None   # un refresco falla
        clock.t += 300
        assert len(store.effective_facts()) == 6                  # 10 min: todavia vale

    async def test_two_failed_refreshes_drop_the_copy(self, switch_on, clock):
        await store.refresh(FakePool())
        for _ in range(2):
            clock.t += 300
            await store.refresh(FakePool(error=ConnectionError("x")))
        clock.t += 61
        assert store.effective_facts() == {}                      # 11 min y 1 s: sin fichas

    async def test_a_good_read_after_expiry_brings_facts_back(self, switch_on, clock, caplog):
        await store.refresh(FakePool())
        clock.t += 700
        assert store.effective_facts() == {}
        await store.refresh(FakePool())
        assert len(store.effective_facts()) == 6
        clock.t += 700
        with caplog.at_level(logging.WARNING):
            store.effective_facts()
        assert "policy_facts_db_expired" in caplog.text           # se vuelve a avisar en la siguiente caducidad

    async def test_load_policy_facts_on_and_expired_gives_empty(self, monkeypatch, switch_on, clock):
        monkeypatch.setattr(cpa, "_policy_facts_db_pool", lambda: FakePool())
        await store.refresh(FakePool())
        clock.t += 661
        store._STATE["loop"] = asyncio.get_running_loop().create_future()    # temporizador "vivo"
        assert cpa.load_policy_facts() == {}


# ── Temporizador ────────────────────────────────────────────────────────────────────────────────────────────────

class TestRefreshLoop:
    async def test_loop_reads_at_start_and_then_every_interval(self, monkeypatch, switch_on):
        sleeps = []

        async def fake_sleep(seconds):
            sleeps.append(seconds)
            await REAL_SLEEP(0)                                   # cede el control como un sleep de verdad
            if len(sleeps) >= 3:
                raise asyncio.CancelledError()
        patch_loop_sleep(monkeypatch, fake_sleep)
        pool = FakePool()
        task = store.ensure_refresh_loop(lambda: pool)
        with pytest.raises(asyncio.CancelledError):
            await task
        assert len(pool.calls) == 3                               # al arrancar + 2 refrescos
        assert sleeps == [300.0, 300.0, 300.0]

    async def test_only_one_loop_per_process(self, monkeypatch, switch_on):
        patch_loop_sleep(monkeypatch, gate_sleep())               # tras leer, espera sin reloj hasta que se le pare
        pool = FakePool()
        first = store.ensure_refresh_loop(lambda: pool)
        second = store.ensure_refresh_loop(lambda: pool)
        assert first is second
        await wait_until(lambda: len(pool.calls) >= 1, "la primera lectura")
        assert len(pool.calls) == 1                               # una sola tarea: una sola lectura
        assert store.status()["loop_running"] is True
        await stop_loop()

    @pytest.mark.parametrize("steps", range(8))
    async def test_cancel_at_any_moment_of_a_read_ends_the_loop(self, switch_on, steps):
        # Regresion [20/12]: en Python 3.11 asyncio.wait_for se tragaba la cancelacion si llegaba justo cuando la
        # consulta terminaba; el temporizador seguia vivo en su espera REAL de 300 s (el apagado se bloqueaba, y en
        # Windows estas pruebas se colgaban). Se cancela en cada momento posible de la lectura: debe terminar siempre.
        pool = FakePool()
        task = store.ensure_refresh_loop(lambda: pool)
        for _ in range(steps):
            await REAL_SLEEP(0)
        task.cancel()
        done, _pending = await asyncio.wait({task}, timeout=3)
        assert task in done, f"el temporizador ignoro la cancelacion (pasos={steps})"
        assert task.cancelled()

    async def test_loop_survives_errors(self, monkeypatch, switch_on, caplog):
        sleeps = []

        async def fake_sleep(seconds):
            sleeps.append(seconds)
            await REAL_SLEEP(0)                                   # cede el control como un sleep de verdad
            if len(sleeps) >= 3:
                raise asyncio.CancelledError()
        patch_loop_sleep(monkeypatch, fake_sleep)
        results = iter([RuntimeError("resolver roto"), FakePool(error=ConnectionError("x")), FakePool()])

        def resolver():
            item = next(results)
            if isinstance(item, Exception):
                raise item
            return item
        with caplog.at_level(logging.WARNING):
            with pytest.raises(asyncio.CancelledError):
                await store.ensure_refresh_loop(resolver)
        assert "policy_facts_db_error stage=loop error=RuntimeError" in caplog.text
        assert "policy_facts_db_error stage=query error=ConnectionError" in caplog.text
        assert store.status()["count"] == 6                       # el tercer intento leyo bien

    def test_without_running_loop_does_nothing(self, switch_on):
        assert store.ensure_refresh_loop(lambda: FakePool()) is None
        assert cpa.load_policy_facts() == {}                      # encendido y sin copia: sin fichas, sin excepcion

    async def test_off_never_starts_a_loop(self):
        assert store.ensure_refresh_loop(lambda: FakePool()) is None

    async def test_load_policy_facts_starts_the_loop_as_backup(self, monkeypatch, switch_on):
        patch_loop_sleep(monkeypatch, gate_sleep())
        pool = FakePool()
        monkeypatch.setattr(cpa, "_policy_facts_db_pool", lambda: pool)
        assert cpa.load_policy_facts() == {}                      # todavia sin copia
        await wait_until(lambda: len(pool.calls) >= 1, "la lectura del temporizador de respaldo")
        assert len(cpa.load_policy_facts()) == 6                  # el temporizador ya leyo
        await stop_loop()


# ── Filas incoherentes ──────────────────────────────────────────────────────────────────────────────────────────

class TestInvalidRows:
    def _base(self):
        return copy.deepcopy(FILE_FACTS[("policy_shipping", "en")])

    @pytest.mark.parametrize("mutate,reason", [
        (lambda f, r: f.update(schema="policy_facts/2"), "esquema"),
        (lambda f, r: f.update(page="policy_return"), "pagina_o_idioma"),
        (lambda f, r: f.update(lang="fr"), "pagina_o_idioma"),
        (lambda f, r: f.update(store="otra"), "tienda"),
        (lambda f, r: r.update(source_content_sha256="b" * 64), "sha"),
        (lambda f, r: f.update(source_content_sha256="abc"), "sha"),
    ])
    async def test_incoherent_row_is_skipped_with_reason(self, switch_on, caplog, mutate, reason):
        good = row_for(FILE_FACTS[("policy_return", "es")])
        ficha = self._base()
        row = row_for(ficha)
        mutate(ficha, row)
        row["ficha"] = json.dumps(ficha)
        with caplog.at_level(logging.WARNING):
            assert await store.refresh(FakePool(rows=[row, good])) == 1
        assert f"policy_facts_db_invalid page=policy_shipping lang=en reason={reason}" in caplog.text
        assert set(store.effective_facts()) == {("policy_return", "es")}

    @pytest.mark.parametrize("raw,reason", [("{no es json", "json_JSONDecodeError"), ("[1, 2]", "no_es_objeto")])
    async def test_bad_json_row_is_skipped(self, switch_on, caplog, raw, reason):
        bad = row_for(self._base())
        bad["ficha"] = raw
        with caplog.at_level(logging.WARNING):
            assert await store.refresh(FakePool(rows=[bad])) == 0
        assert f"reason={reason}" in caplog.text


# ── Fallos: nunca una excepcion ─────────────────────────────────────────────────────────────────────────────────

class TestFailures:
    async def test_query_error_keeps_copy_which_keeps_ageing(self, switch_on, clock, caplog):
        await store.refresh(FakePool())
        clock.t += 100
        with caplog.at_level(logging.WARNING):
            assert await store.refresh(FakePool(error=ConnectionError("db caida"))) is None
        assert len(store.effective_facts()) == 6
        assert store.status()["age_s"] == 100.0                   # el fallo NO rejuvenece la copia
        assert "policy_facts_db_error stage=query error=ConnectionError" in caplog.text
        assert store.status()["last_error"] == "ConnectionError"

    async def test_slow_database_times_out(self, monkeypatch, switch_on, caplog):
        monkeypatch.setenv(store.TIMEOUT_ENV, "0.5")
        with caplog.at_level(logging.WARNING):
            assert await store.refresh(FakePool(delay=2.0)) is None
        assert "policy_facts_db_error stage=query error=TimeoutError" in caplog.text

    async def test_no_pool(self, switch_on, caplog):
        with caplog.at_level(logging.WARNING):
            assert await store.refresh(None) is None
        assert "error=RuntimeError" in caplog.text

    async def test_missing_table(self, switch_on, caplog):
        class UndefinedTableError(Exception):
            pass
        with caplog.at_level(logging.WARNING):
            assert await store.refresh(FakePool(error=UndefinedTableError("policy_fichas"))) is None
        assert "error=UndefinedTableError" in caplog.text

    async def test_store_failure_inside_load_gives_no_facts(self, monkeypatch, switch_on, caplog):
        def boom():
            raise ValueError("x")
        monkeypatch.setattr(store, "effective_facts", boom)
        monkeypatch.setattr(cpa, "_policy_facts_db_pool", lambda: None)
        with caplog.at_level(logging.WARNING):
            assert cpa.load_policy_facts() == {}                  # encendido: nunca el JSON
        assert "policy_answer_error stage=facts_db error=ValueError" in caplog.text


# ── Cierre "Mas detalles en la pagina ..." sin ficha ────────────────────────────────────────────────────────────

class FakeKB:
    """Base de conocimiento falsa: devuelve el texto real de la pagina (para que el sha coincida) y un titulo."""
    def __init__(self, texts, title="Titulo desde la KB"):
        self.texts, self.title = texts, title

    async def get_answer(self, sub_intent, language, category=None):
        text = self.texts.get((sub_intent.value, language))
        return SimpleNamespace(answer=text, title=self.title) if text else None


def _fixture_text(page, lang):
    import pathlib
    path = pathlib.Path(__file__).parent.parent / "fixtures" / "r41_policy_pages" / f"{page}_{lang}.md"
    return path.read_text(encoding="utf-8")


def _classified(topics):
    async def done():
        return cpa.PolicyClassification(topics=tuple(topics), origin="llm", elapsed_ms=1.0)
    return asyncio.ensure_future(done())


class TestClosingTitle:
    async def test_on_and_expired_gives_closing_with_kb_title_and_no_data(self, monkeypatch, switch_on, clock):
        kb = FakeKB({("policy_shipping", "es"): _fixture_text("policy_shipping", "es")})
        monkeypatch.setattr(cpa, "_policy_facts_db_pool", lambda: None)
        await store.refresh(FakePool())
        clock.t += 700                                            # copia caducada -> sin fichas
        store._STATE["loop"] = asyncio.get_running_loop().create_future()
        result = await cpa.finish_policy_answer(_classified(["shipping_cost"]), "cuanto cuesta el envio", "es", kb)
        assert result.metadata["reasons"] == {"policy_shipping": "sin_ficha"}
        assert result.metadata["data_written"] == {"policy_shipping": False}
        assert "Titulo desde la KB" in result.paragraph           # cierre presente
        assert "5.99" not in result.paragraph and "5,99" not in result.paragraph

    async def test_on_and_fresh_writes_data_as_with_the_json(self, monkeypatch, switch_on):
        kb = FakeKB({("policy_shipping", "es"): _fixture_text("policy_shipping", "es")})
        await store.refresh(FakePool())
        store._STATE["loop"] = asyncio.get_running_loop().create_future()
        on = await cpa.finish_policy_answer(_classified(["shipping_cost"]), "cuanto cuesta el envio", "es", kb)
        monkeypatch.setenv(store.SWITCH_ENV, "false")
        off = await cpa.finish_policy_answer(_classified(["shipping_cost"]), "cuanto cuesta el envio", "es", kb)
        assert on.metadata["data_written"] == {"policy_shipping": True}
        assert on.paragraph == off.paragraph                      # mismas fichas -> mismo parrafo

    async def test_off_without_ficha_keeps_old_behaviour_no_kb_title(self, monkeypatch):
        kb = FakeKB({("policy_shipping", "es"): _fixture_text("policy_shipping", "es")})
        monkeypatch.setattr(cpa, "load_policy_facts", lambda: {})
        result = await cpa.finish_policy_answer(_classified(["shipping_cost"]), "cuanto cuesta el envio", "es", kb)
        assert "Titulo desde la KB" not in result.paragraph       # apagado: como antes (titulo solo de la ficha)


# ── Logs sin contenido de las fichas ────────────────────────────────────────────────────────────────────────────

class TestLogs:
    async def test_logs_have_only_tokens(self, switch_on, caplog):
        bad = row_for(FILE_FACTS[("policy_shipping", "es")], source_content_sha256="c" * 64)
        with caplog.at_level(logging.INFO):
            await store.refresh(FakePool(rows=[bad] + rows_from(FILE_FACTS)[1:]))
            await store.refresh(FakePool(error=ConnectionError("password=secreto")))
        text = caplog.text
        assert "policy_facts_db_loaded rows=6 valid=5 store=ai-shoppings" in text
        assert "secreto" not in text and "USD" not in text and "80c90dd1" not in text
        for ficha in FILE_FACTS.values():
            assert str(ficha.get("page_title")) not in text
