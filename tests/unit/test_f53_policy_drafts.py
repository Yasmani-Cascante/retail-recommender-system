"""
Fase 5.3 (DCT_Fase5_Fichas_Auditor_Plan_16122026.md, seccion 11): borradores anclados, propuestas y aprobacion.

Dos grupos de pruebas:
  A. SIN base de datos (siempre): el extractor y el borrador anclado con las 6 paginas reales
     (tests/fixtures/policy_pages, copiadas de la evidencia del laboratorio 5.3a; su sha256 es el de las fichas
     aprobadas) y la pagina de revision con el interruptor apagado.
  B. CON PostgreSQL real (solo si existe la variable F53_TEST_PG_DSN; si no, se saltan): reconciliador, indice
     unico, bloqueo, tope diario, token de un solo uso, aprobar/rechazar y la pagina de revision de punta a punta.
     El modelo es FALSO (una funcion que devuelve el JSON que se le da): sin red y sin coste.
"""
import asyncio
import copy
import datetime as dt
import json
import logging
import os
import re

import pytest

from src.api.core import policy_drafts as pd
from src.api.core import policy_extractor as px
from src.api.core.policy_facts import content_sha256, verify_ficha

HERE = os.path.dirname(__file__)
PAGES_DIR = os.path.join(HERE, "..", "fixtures", "policy_pages")
FACTS_FILE = os.path.join(HERE, "..", "..", "src", "api", "core", "policy_facts_data", "ai-shoppings.json")
STORE = "ai-shoppings"


def page_text(page: str, lang: str) -> str:
    # newline="" + replace: si git convierte LF en CRLF al sacar el fichero en Windows, el texto (y su sha) no cambia
    with open(os.path.join(PAGES_DIR, f"{page}_{lang}.md"), encoding="utf-8", newline="") as handle:
        return handle.read().replace("\r\n", "\n")


def approved_fichas() -> dict:
    with open(FACTS_FILE, encoding="utf-8") as handle:
        data = json.load(handle)
    return {(f["page"], f["lang"]): f for f in data["fichas"]}


def core(ficha: dict, page: str) -> dict:
    return {k: copy.deepcopy(ficha[k]) for k in px.FIELD_SPECS[page]}


# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
# A. Sin base de datos
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
def test_fixtures_are_the_pages_of_the_approved_fichas():
    for (page, lang), ficha in approved_fichas().items():
        assert content_sha256(page_text(page, lang)) == ficha["source_content_sha256"], (page, lang)


@pytest.mark.parametrize("page,lang", [(p, l) for p in px.PAGES for l in pd.LANGS])
def test_approved_ficha_passes_checks_and_keeps_its_values(page, lang):
    ficha = approved_fichas()[(page, lang)]
    result = px.check_extraction(page, core(ficha, page), page_text(page, lang))
    assert result.ok, result.errors
    assert px.diff_fichas(ficha, {**ficha, **result.core}, page) == []
    # la forma canonica sigue pasando la guarda de 5.1
    rebuilt = px.build_ficha(page, lang, STORE, result.core, page_text(page, lang), None, None, "prueba")
    assert verify_ficha(rebuilt, page_text(page, lang)) == []


def test_unchanged_page_draft_equals_approved_even_if_the_model_is_wrong():
    page, lang = "policy_return", "en"
    approved = core(approved_fichas()[(page, lang)], page)
    wrong = copy.deepcopy(approved)
    wrong["refund_processing_business_days"]["value"] = "5"          # truncado (como en el laboratorio)
    result = px.build_draft(page, approved, page_text(page, lang), page_text(page, lang), wrong)
    assert result.ok and px.diff_fichas(approved, result.core, page) == []


def test_changed_line_comes_from_the_model_and_only_that():
    page, lang = "policy_return", "es"
    old = page_text(page, lang)
    approved = core(approved_fichas()[(page, lang)], page)
    win = approved["return_window_days"]
    new = old.replace(win["evidence"], win["evidence"].replace(win["value"], "15"), 1)
    model = copy.deepcopy(approved)
    model["return_window_days"] = {"value": "15", "evidence": win["evidence"].replace(win["value"], "15")}
    draft, origin = px.anchor_draft(page, approved, old, new, model)
    result = px.check_extraction(page, draft, new)
    assert result.ok, result.errors
    assert [c["path"] for c in px.diff_fichas(approved, result.core, page)] == ["return_window_days"]
    assert origin["return_window_days"] == "modelo" and origin["refund_to"] == "aprobado"


def test_removed_list_item_disappears_and_diff_is_by_name():
    page, lang = "policy_shipping", "es"
    old = page_text(page, lang)
    approved = core(approved_fichas()[(page, lang)], page)
    mexico_line = approved["zones"][2]["name"]["evidence"]
    new = "\n".join(line for line in old.split("\n") if mexico_line not in line)
    model = copy.deepcopy(approved)
    del model["zones"][2]
    result = px.build_draft(page, approved, old, new, model)
    assert result.ok, result.errors
    paths = [c["path"] for c in px.diff_fichas(approved, result.core, page)]
    assert paths and all(p.startswith("zones[méxico].") for p in paths), paths      # D7: no "zones[3]..."


def test_model_garbage_gives_no_draft():
    page, lang = "policy_return", "es"
    approved = core(approved_fichas()[(page, lang)], page)
    assert not px.build_draft(page, approved, page_text(page, lang), page_text(page, lang), None).ok


def test_switch_off_by_default(monkeypatch):
    monkeypatch.delenv(pd.SWITCH_ENV, raising=False)
    assert pd.enabled() is False
    monkeypatch.setenv(pd.SWITCH_ENV, "TRUE")
    assert pd.enabled() is True


def test_token_hash_is_not_the_token():
    token = "abc"
    assert pd.token_sha256(token) != token and len(pd.token_sha256(token)) == 64


def test_review_route_is_404_with_switch_off(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.api.routers import policy_review_router
    monkeypatch.delenv(pd.SWITCH_ENV, raising=False)
    app = FastAPI()
    app.include_router(policy_review_router.router)
    client = TestClient(app)
    assert client.get("/policy-fichas/review/00000000-0000-0000-0000-000000000000?t=x").status_code == 404
    assert client.post("/policy-fichas/review/00000000-0000-0000-0000-000000000000",
                       content="t=x&accion=aprobar").status_code == 404


# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
# B. Con PostgreSQL real (F53_TEST_PG_DSN), base de pruebas con las migraciones 0001-0004 aplicadas
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
DSN = os.environ.get("F53_TEST_PG_DSN")
needs_pg = pytest.mark.skipif(not DSN, reason="sin F53_TEST_PG_DSN (PostgreSQL de pruebas)")


class FakeModel:
    """Modelo falso: devuelve `reply` (dict -> JSON) y cuenta las llamadas."""

    def __init__(self, reply):
        self.reply, self.calls = reply, 0

    async def __call__(self, system, user, schema, page):
        self.calls += 1
        if self.reply is None:
            return None, {"model": "falso", "error": "TimeoutError"}
        return (self.reply if isinstance(self.reply, str) else json.dumps(self.reply, ensure_ascii=False)), \
            {"model": "falso", "cost": 0.0005}


@pytest.fixture(autouse=True)
def _sin_espera_entre_avisos(monkeypatch):
    """R-67: en estas pruebas los avisos no esperan (la espera entre avisos se prueba en test_r67_notice_spacing)."""
    monkeypatch.setenv(pd.NOTICE_GAP_ENV, "0")


@pytest.fixture
async def pool():
    import asyncpg
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=4)
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM policy_fichas")
        await conn.execute("DELETE FROM kb_content_versions")
        await conn.execute("DELETE FROM kb_contents")
        # 6 paginas en la base de conocimiento y sus fichas aprobadas (como en produccion tras 5.1)
        for (page, lang), ficha in approved_fichas().items():
            text = page_text(page, lang)
            await conn.execute("""
                INSERT INTO kb_contents (sub_intent, language, content, title, shopify_page_id, content_hash)
                VALUES ($1, $2, $3, $4, 1, $5)""", page, lang, text, ficha.get("page_title"), content_sha256(text))
            await conn.execute("""
                INSERT INTO policy_fichas (store, page, lang, version, status, origin, ficha, source_content_sha256,
                                           approved_at, approved_by)
                VALUES ($1, $2, $3, 1, 'aprobada', 'manual', $4::jsonb, $5, now(), 'carga_inicial')""",
                               STORE, page, lang, json.dumps(ficha, ensure_ascii=False), ficha["source_content_sha256"])
    yield pool
    await pool.close()


async def change_page(pool, page, lang, new_text):
    """Como hace la sincronizacion (L2): archiva la version actual y escribe la nueva con su huella."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT id, content, content_hash, title FROM kb_contents "
                                  "WHERE sub_intent = $1 AND language = $2", page, lang)
        version = await conn.fetchval("SELECT COALESCE(MAX(version), 0) + 1 FROM kb_content_versions "
                                      "WHERE kb_content_id = $1", row["id"])
        await conn.execute("""INSERT INTO kb_content_versions (kb_content_id, version, content, content_hash, title,
                              replaced_at, sync_source) VALUES ($1, $2, $3, $4, $5, now(), 'prueba')""",
                           row["id"], version, row["content"], row["content_hash"], row["title"])
        await conn.execute("UPDATE kb_contents SET content = $3, content_hash = $4 WHERE id = $1 AND language = $2",
                           row["id"], lang, new_text, content_sha256(new_text))


def v9(page="policy_return", lang="es"):
    """Variante V9 del laboratorio: plazo de devolucion 30 -> 15. Devuelve (texto nuevo, respuesta del modelo)."""
    approved = core(approved_fichas()[(page, lang)], page)
    win = approved["return_window_days"]
    new_evidence = win["evidence"].replace(win["value"], "15")
    new = page_text(page, lang).replace(win["evidence"], new_evidence, 1)
    reply = copy.deepcopy(approved)
    reply["return_window_days"] = {"value": "15", "evidence": new_evidence}
    return new, reply


def link_from(caplog):
    for record in caplog.records:
        message = record.getMessage()
        if message.startswith("policy_ficha_proposed"):
            match = re.search(r"/policy-fichas/review/([0-9a-f-]{36})\?t=(\S+)$", message)
            return match.group(1), match.group(2), message
    return None, None, None


@needs_pg
async def test_unchanged_pages_do_nothing(pool):
    model = FakeModel({})
    results = await pd.reconcile_all(pool, pd.db_page_text(lambda: pool), model)
    assert set(results.values()) == {"al_dia"} and model.calls == 0


@needs_pg
async def test_changed_page_creates_one_proposal_with_link_and_only_its_hash(pool, caplog, monkeypatch):
    monkeypatch.setenv(pd.BASE_URL_ENV, "https://servicio.example")
    new, reply = v9()
    await change_page(pool, "policy_return", "es", new)
    model = FakeModel(reply)
    with caplog.at_level(logging.WARNING):
        assert await pd.reconcile_page(pool, pd.db_page_text(lambda: pool), model, "policy_return", "es") == "propuesta"
    row_id, token, message = link_from(caplog)
    assert message.startswith("policy_ficha_proposed") and "https://servicio.example/policy-fichas/review/" in message
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM policy_fichas WHERE id = $1", row_id)
        approved = await conn.fetchrow("SELECT status FROM policy_fichas WHERE page='policy_return' AND lang='es' "
                                       "AND version = 1")
    assert row["status"] == "propuesta" and row["origin"] == "extractor" and row["version"] == 2
    assert row["review_token_sha256"] == pd.token_sha256(token) and token not in json.dumps(dict(row), default=str)
    assert [c["path"] for c in json.loads(row["diff"])] == ["return_window_days"]
    assert json.loads(row["draft_meta"])["anchor"] == "pagina_anterior"
    assert approved["status"] == "aprobada"                     # el reconciliador nunca toca la aprobada
    # segundo ciclo: misma version de pagina -> no se vuelve a llamar al modelo
    assert await pd.reconcile_page(pool, pd.db_page_text(lambda: pool), model, "policy_return", "es") == "ya_tratada"
    assert model.calls == 1


@needs_pg
async def test_two_instances_at_once_make_one_proposal(pool):
    new, reply = v9()
    await change_page(pool, "policy_return", "es", new)
    models = [FakeModel(reply), FakeModel(reply)]
    results = await asyncio.gather(*(pd.reconcile_page(pool, pd.db_page_text(lambda: pool), m, "policy_return", "es")
                                     for m in models))
    assert sorted(results).count("propuesta") == 1, results
    async with pool.acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM policy_fichas WHERE origin = 'extractor'") == 1


@needs_pg
async def test_bad_draft_is_stored_as_fallida_and_not_retried(pool, caplog):
    new, reply = v9()
    reply["return_window_days"]["evidence"] = "dentro de 99 días"           # cita que no esta en la pagina
    await change_page(pool, "policy_return", "es", new)
    model = FakeModel(reply)
    with caplog.at_level(logging.WARNING):
        assert await pd.reconcile_page(pool, pd.db_page_text(lambda: pool), model, "policy_return", "es") == "fallida"
    assert any(r.getMessage().startswith("policy_ficha_draft_rejected") for r in caplog.records)
    assert await pd.reconcile_page(pool, pd.db_page_text(lambda: pool), model, "policy_return", "es") == "ya_tratada"
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT status, review_token_sha256, checks FROM policy_fichas WHERE status='fallida'")
    assert row["review_token_sha256"] is None and json.loads(row["checks"])["ok"] is False


@needs_pg
async def test_no_answer_stores_nothing_and_retries_next_cycle(pool):
    new, reply = v9()
    await change_page(pool, "policy_return", "es", new)
    assert await pd.reconcile_page(pool, pd.db_page_text(lambda: pool), FakeModel(None), "policy_return",
                                   "es") == "sin_respuesta"
    assert await pd.reconcile_page(pool, pd.db_page_text(lambda: pool), FakeModel(reply), "policy_return",
                                   "es") == "propuesta"


@needs_pg
async def test_daily_cap(pool, monkeypatch):
    monkeypatch.setenv(pd.CAP_ENV, "0")
    new, reply = v9()
    await change_page(pool, "policy_return", "es", new)
    model = FakeModel(reply)
    assert await pd.reconcile_page(pool, pd.db_page_text(lambda: pool), model, "policy_return", "es") == "tope"
    assert model.calls == 0


@needs_pg
async def test_without_previous_version_there_is_no_anchor(pool):
    new, reply = v9()
    await change_page(pool, "policy_return", "es", new)
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM kb_content_versions")            # la version anterior ya no existe
    assert await pd.reconcile_page(pool, pd.db_page_text(lambda: pool), FakeModel(reply), "policy_return",
                                   "es") == "propuesta"
    async with pool.acquire() as conn:
        meta = await conn.fetchval("SELECT draft_meta FROM policy_fichas WHERE status = 'propuesta'")
    assert json.loads(meta)["anchor"] == "sin_ancla"


async def _proposal(pool, caplog):
    new, reply = v9()
    await change_page(pool, "policy_return", "es", new)
    with caplog.at_level(logging.WARNING):
        await pd.reconcile_page(pool, pd.db_page_text(lambda: pool), FakeModel(reply), "policy_return", "es")
    row_id, token, _ = link_from(caplog)
    return row_id, token, new


@needs_pg
async def test_approve_replaces_the_approved_ficha_and_token_is_single_use(pool, caplog):
    row_id, token, new = await _proposal(pool, caplog)
    code, _msg = await pd.decide(pool, row_id, token, "aprobar", pd.db_page_text(lambda: pool))
    assert code == 200
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT version, status, ficha FROM policy_fichas WHERE page='policy_return' AND "
                                "lang='es' ORDER BY version")
    assert [(r["version"], r["status"]) for r in rows] == [(1, "sustituida"), (2, "aprobada")]
    new_ficha = json.loads(rows[1]["ficha"])
    assert new_ficha["return_window_days"]["value"] == "15" and verify_ficha(new_ficha, new) == []
    # el mismo enlace otra vez: no hace nada
    assert (await pd.decide(pool, row_id, token, "aprobar", pd.db_page_text(lambda: pool)))[0] == 403
    assert (await pd.decide(pool, row_id, token, "rechazar", pd.db_page_text(lambda: pool)))[0] == 403


@needs_pg
async def test_wrong_or_expired_token_and_page_changed_again(pool, caplog):
    row_id, token, new = await _proposal(pool, caplog)
    assert (await pd.decide(pool, row_id, "otro", "aprobar", pd.db_page_text(lambda: pool)))[0] == 403
    assert (await pd.decide(pool, "no-es-uuid", token, "aprobar", pd.db_page_text(lambda: pool)))[0] == 404
    assert (await pd.decide(pool, row_id, token, "borrar", pd.db_page_text(lambda: pool)))[0] == 400
    # la pagina vuelve a cambiar antes de aprobar
    await change_page(pool, "policy_return", "es", new + "\n\nTexto nuevo.")
    assert (await pd.decide(pool, row_id, token, "aprobar", pd.db_page_text(lambda: pool)))[0] == 409
    # caducado
    async with pool.acquire() as conn:
        await conn.execute("UPDATE policy_fichas SET review_token_expires_at = $2 WHERE id = $1", row_id,
                           dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1))
    assert (await pd.decide(pool, row_id, token, "rechazar", pd.db_page_text(lambda: pool)))[0] == 403
    async with pool.acquire() as conn:
        statuses = await conn.fetch("SELECT status FROM policy_fichas WHERE page='policy_return' AND lang='es'")
    assert sorted(r["status"] for r in statuses) == ["aprobada", "propuesta"]     # nada cambio


@needs_pg
async def test_reject_and_newer_proposal_supersedes_pending(pool, caplog):
    row_id, token, new = await _proposal(pool, caplog)
    # la pagina cambia otra vez -> nueva propuesta; la anterior pasa a sustituida
    newer = new.replace("15", "20", 1)
    await change_page(pool, "policy_return", "es", newer)
    reply = core(approved_fichas()[("policy_return", "es")], "policy_return")
    win = reply["return_window_days"]
    reply["return_window_days"] = {"value": "20", "evidence": win["evidence"].replace(win["value"], "20")}
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        assert await pd.reconcile_page(pool, pd.db_page_text(lambda: pool), FakeModel(reply), "policy_return",
                                       "es") == "propuesta"
    row2, token2, _ = link_from(caplog)
    async with pool.acquire() as conn:
        assert await conn.fetchval("SELECT status FROM policy_fichas WHERE id = $1", row_id) == "sustituida"
    assert (await pd.decide(pool, row_id, token, "aprobar", pd.db_page_text(lambda: pool)))[0] == 409
    assert (await pd.decide(pool, row2, token2, "rechazar", pd.db_page_text(lambda: pool)))[0] == 200
    async with pool.acquire() as conn:
        assert await conn.fetchval("SELECT status FROM policy_fichas WHERE id = $1", row2) == "rechazada"
        assert await conn.fetchval("SELECT status FROM policy_fichas WHERE version = 1 AND page='policy_return' "
                                   "AND lang='es'") == "aprobada"


@needs_pg
async def test_review_page_end_to_end(pool, caplog, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.api.routers import policy_review_router
    monkeypatch.setenv(pd.SWITCH_ENV, "true")
    row_id, token, _ = await _proposal(pool, caplog)
    # TestClient corre la app en otro bucle de eventos: se le da un pool propio de asyncpg creado ALLI (lifespan)
    import contextlib
    import asyncpg

    @contextlib.asynccontextmanager
    async def lifespan(app):
        app.state.db_pool = await asyncpg.create_pool(DSN, min_size=1, max_size=2)
        yield
        await app.state.db_pool.close()

    app = FastAPI(lifespan=lifespan)
    app.include_router(policy_review_router.router)
    with TestClient(app) as client:
        page = client.get(f"/policy-fichas/review/{row_id}?t={token}")
        assert page.status_code == 200 and "return_window_days" in page.text and "Aprobar" in page.text
        assert page.headers["cache-control"] == "no-store" and page.headers["referrer-policy"] == "no-referrer"
        assert client.get(f"/policy-fichas/review/{row_id}?t=malo").status_code == 403
        done = client.post(f"/policy-fichas/review/{row_id}", content=f"t={token}&accion=aprobar",
                           headers={"Content-Type": "application/x-www-form-urlencoded"})
        assert done.status_code == 200 and "aprobada" in done.text.lower()
        again = client.get(f"/policy-fichas/review/{row_id}?t={token}")
        assert again.status_code == 200 and "ya no está pendiente" in again.text and "Aprobar</button>" not in again.text
