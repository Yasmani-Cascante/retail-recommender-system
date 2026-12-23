"""
R-68 (23/12/2026): una pagina que VUELVE a un texto que ya tuvo vuelve a tener propuesta.
DCT_Fase5_Fichas_Auditor_Plan_16122026.md, seccion 12.

Por que: 5.3 no repetia la extraccion de una version de pagina que ya habia visto NUNCA (indice unico de 0004 y
Q_ALREADY sin fecha). Al quitar una linea y volver a ponerla, la version "con la linea" ya tenia extraccion (de
antes, de una ficha que despues se sustituyo): reconcile_page devolvia 'ya_tratada', no habia propuesta y el chat
dejaba de dar los datos de esa pagina para siempre. Ahora solo cuentan las extracciones hechas DESPUES de aprobar
la ficha actual (codigo) y el indice unico solo protege las propuestas pendientes (Alembic 0005).

Necesitan el PostgreSQL de pruebas (F53_TEST_PG_DSN) con la base en 0005.
"""
import json
import logging
import re

import asyncpg
import pytest

from src.api.core import policy_drafts as pd
from tests.unit.test_f53_policy_drafts import STORE, approved_fichas, change_page, core, needs_pg, page_text
from tests.unit.test_r67_notice_spacing import _seed, chile_model, chile_text

PAGE, LANG = "policy_shipping", "fr"


@pytest.fixture(autouse=True)
def _sin_espera_entre_avisos(monkeypatch):
    monkeypatch.setenv(pd.NOTICE_GAP_ENV, "0")


@pytest.fixture
async def pool():
    from tests.unit.test_f53_policy_drafts import DSN
    created = await asyncpg.create_pool(DSN, min_size=1, max_size=4)
    await _seed(created)
    yield created
    await created.close()


async def original_model(system, user, schema, page):
    """Respuesta ideal para la pagina SIN Chili: la ficha aprobada original."""
    return json.dumps(core(approved_fichas()[(PAGE, LANG)], PAGE), ensure_ascii=False), {"model": "falso"}


class Links(logging.Handler):
    """Recoge (id, token) de cada aviso policy_ficha_proposed."""

    def __init__(self):
        super().__init__()
        self.items = []

    def emit(self, record):
        message = record.getMessage()
        if message.startswith("policy_ficha_proposed"):
            self.items.append(re.search(r"/review/([0-9a-f-]{36})\?t=(\S+)$", message).groups())


@pytest.fixture
def links():
    handler = Links()
    logging.getLogger(pd.__name__).addHandler(handler)
    yield handler
    logging.getLogger(pd.__name__).removeHandler(handler)


async def step(pool, links, text, model, decision="aprobar"):
    """Cambia la pagina fr, reconcilia y (si hay propuesta) decide. Devuelve (resultado, codigo de la decision)."""
    await change_page(pool, PAGE, LANG, text)
    page_text_fn = pd.db_page_text(lambda: pool)
    result = await pd.reconcile_page(pool, page_text_fn, model, PAGE, LANG, STORE)
    code = None
    if result == "propuesta":
        row_id, token = links.items[-1]
        code = (await pd.decide(pool, row_id, token, decision, page_text_fn))[0]
    return result, code


async def approved_matches_page(pool):
    async with pool.acquire() as conn:
        approved = await conn.fetchval("SELECT source_content_sha256 FROM policy_fichas WHERE store = $1 AND "
                                       "page = $2 AND lang = $3 AND status = 'aprobada'", STORE, PAGE, LANG)
        page_hash = await conn.fetchval("SELECT content_hash FROM kb_contents WHERE sub_intent = $1 AND "
                                        "language = $2", PAGE, LANG)
    return approved == page_hash


@needs_pg
async def test_put_remove_put_again_gets_a_proposal_each_time(pool, links):
    original, chile = page_text(PAGE, LANG), chile_text(LANG)
    assert await step(pool, links, chile, chile_model) == ("propuesta", 200)
    assert await step(pool, links, original, original_model) == ("propuesta", 200)
    # Antes de R-68: 'ya_tratada' (la version "con Chili" ya tuvo extraccion) y la ficha ya no coincidia
    assert await step(pool, links, chile, chile_model) == ("propuesta", 200)
    assert await approved_matches_page(pool)


@needs_pg
async def test_rejected_version_is_not_proposed_again_under_the_same_approved_ficha(pool, links):
    # Rechazar es una decision: mientras la ficha aprobada sea la misma, esa version no se vuelve a proponer
    chile = chile_text(LANG)
    assert await step(pool, links, chile, chile_model, decision="rechazar") == ("propuesta", 200)
    result = await pd.reconcile_page(pool, pd.db_page_text(lambda: pool), chile_model, PAGE, LANG, STORE)
    assert result == "ya_tratada"


@needs_pg
async def test_after_a_new_approval_a_previously_rejected_version_can_be_proposed_again(pool, links):
    original, chile = page_text(PAGE, LANG), chile_text(LANG)
    other = original.replace("- Mexique (tout le territoire)\n", "")          # otra version distinta
    assert await step(pool, links, chile, chile_model, decision="rechazar") == ("propuesta", 200)

    async def other_model(system, user, schema, page):
        reply = core(approved_fichas()[(PAGE, LANG)], PAGE)
        reply["zones"] = [z for z in reply["zones"] if z["name"]["value"] != "Mexique"]
        return json.dumps(reply, ensure_ascii=False), {"model": "falso"}

    assert await step(pool, links, other, other_model) == ("propuesta", 200)   # se aprueba otra version
    # La version rechazada es de ANTES de esta aprobacion: ya no bloquea
    assert await step(pool, links, chile, chile_model) == ("propuesta", 200)
    assert await approved_matches_page(pool)


@needs_pg
async def test_failed_draft_is_not_retried_under_the_same_approved_ficha(pool):
    # Un borrador que no pasa las comprobaciones se guarda como 'fallida' y no se vuelve a pedir (como en 5.3)
    async def garbage(system, user, schema, page):
        return "esto no es JSON", {"model": "falso"}

    await change_page(pool, PAGE, LANG, chile_text(LANG))
    page_text_fn = pd.db_page_text(lambda: pool)
    assert await pd.reconcile_page(pool, page_text_fn, garbage, PAGE, LANG, STORE) == "fallida"
    assert await pd.reconcile_page(pool, page_text_fn, garbage, PAGE, LANG, STORE) == "ya_tratada"


@needs_pg
async def test_index_allows_history_but_only_one_pending_proposal_per_version(pool):
    # Alembic 0005: varias filas del extractor con la misma version (historia) caben; dos PENDIENTES no
    async with pool.acquire() as conn:
        sha = "a" * 64
        insert = ("INSERT INTO policy_fichas (store, page, lang, version, status, origin, ficha, "
                  "source_content_sha256) VALUES ($1, $2, $3, $4, $5, 'extractor', '{}'::jsonb, $6)")
        await conn.execute(insert, STORE, PAGE, LANG, 10, "sustituida", sha)
        await conn.execute(insert, STORE, PAGE, LANG, 11, "fallida", sha)
        await conn.execute(insert, STORE, PAGE, LANG, 12, "propuesta", sha)
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(insert, STORE, PAGE, LANG, 13, "propuesta", sha)
