"""
R-67 (23/12/2026): los avisos policy_ficha_proposed salen separados al menos POLICY_DRAFTS_NOTICE_GAP_S segundos,
contando todas las instancias. DCT_Fase5_Fichas_Auditor_Plan_16122026.md, seccion 12 (criterio LA3).

Por que: una alerta basada en logs de Cloud Monitoring crea como maximo 2 incidentes NUEVOS por minuto. En el
paquete 3 de 5.3 las 3 propuestas de Chile (es, en, fr) cayeron en el mismo minuto y llegaron 2 emails de 3.
Con 31 s entre avisos, en ningun minuto puede haber mas de 2. En estas pruebas la distancia es corta (0,6 s) para
que vayan rapido; la logica es la misma.

Necesitan el PostgreSQL de pruebas (F53_TEST_PG_DSN), como las de test_f53_policy_drafts.py, cuyas ayudas se usan.
"""
import asyncio
import copy
import json
import logging
import re
import time

import pytest

from src.api.core import policy_drafts as pd
from src.api.core.policy_facts import content_sha256
from tests.unit.test_f53_policy_drafts import (
    DSN, STORE, approved_fichas, change_page, core, needs_pg, page_text,
)

GAP_S = 0.6
# La zona nueva de la prueba real (Chile), con la linea tal como se escribe en la pagina de cada idioma
CHILE = {"es": ("- México (todo el territorio)\n", "Chile", "todo el territorio"),
         "en": ("- Mexico (entire territory)\n", "Chile", "entire territory"),
         "fr": ("- Mexique (tout le territoire)\n", "Chili", "tout le territoire")}


async def _seed(pool):
    """Estado de partida, el mismo que el fixture `pool` de test_f53_policy_drafts.py: las 6 paginas en la base de
    conocimiento y sus fichas aprobadas (como en produccion tras 5.1)."""
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM policy_fichas")
        await conn.execute("DELETE FROM kb_content_versions")
        await conn.execute("DELETE FROM kb_contents")
        for (page, lang), ficha in approved_fichas().items():
            text = page_text(page, lang)
            await conn.execute("INSERT INTO kb_contents (sub_intent, language, content, title, shopify_page_id, "
                               "content_hash) VALUES ($1, $2, $3, $4, 1, $5)", page, lang, text,
                               ficha.get("page_title"), content_sha256(text))
            await conn.execute("INSERT INTO policy_fichas (store, page, lang, version, status, origin, ficha, "
                               "source_content_sha256, approved_at, approved_by) VALUES ($1, $2, $3, 1, "
                               "'aprobada', 'manual', $4::jsonb, $5, now(), 'carga_inicial')", STORE, page, lang,
                               json.dumps(ficha, ensure_ascii=False), ficha["source_content_sha256"])


@pytest.fixture
async def pool():
    import asyncpg
    created = await asyncpg.create_pool(DSN, min_size=1, max_size=4)
    await _seed(created)
    yield created
    await created.close()


def chile_text(lang):
    mexico, name, detail = CHILE[lang]
    old = page_text("policy_shipping", lang)
    assert old.count(mexico) == 1
    return old.replace(mexico, mexico + f"- {name} ({detail})\n")


async def chile_model(system, user, schema, page):
    """Modelo falso con la respuesta ideal: la ficha aprobada + la zona de Chile (cita = linea entera, D5)."""
    lang = "fr" if "Chili (tout le territoire)" in user else "en" if "Chile (entire territory)" in user else "es"
    reply = copy.deepcopy(core(approved_fichas()[("policy_shipping", lang)], "policy_shipping"))
    _mexico, name, detail = CHILE[lang]
    quote = f"{name} ({detail})"
    reply["zones"].append({"name": {"value": name, "evidence": quote}, "detail": {"value": detail, "evidence": quote}})
    return json.dumps(reply, ensure_ascii=False), {"model": "falso", "cost": 0.0005}


def proposed_records(caplog):
    return [r for r in caplog.records if r.getMessage().startswith("policy_ficha_proposed")]


async def notified_times(pool):
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT (draft_meta->>'notified_at')::timestamptz AS t FROM policy_fichas "
                                "WHERE origin = 'extractor' AND draft_meta ? 'notified_at' ORDER BY 1")
    return [r["t"] for r in rows]


@needs_pg
async def test_three_proposals_in_one_cycle_are_announced_once_each_and_spaced(pool, caplog, monkeypatch):
    monkeypatch.setenv(pd.NOTICE_GAP_ENV, str(GAP_S))
    caplog.set_level(logging.INFO, logger=pd.__name__)
    for lang in ("es", "en", "fr"):
        await change_page(pool, "policy_shipping", lang, chile_text(lang))
    results = await pd.reconcile_all(pool, pd.db_page_text(lambda: pool), chile_model, store=STORE)
    assert sorted(v for v in results.values() if v == "propuesta") == ["propuesta"] * 3
    records = proposed_records(caplog)
    ids = [re.search(r"id=(\S+)", r.getMessage()).group(1) for r in records]
    assert len(records) == 3 and len(set(ids)) == 3                   # 3 avisos, cada propuesta una vez
    times = await notified_times(pool)
    assert len(times) == 3
    gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:])]
    assert all(g >= GAP_S for g in gaps), gaps                          # reloj de PostgreSQL: exacto
    log_gaps = [b.created - a.created for a, b in zip(records, records[1:])]
    assert all(g >= GAP_S - 0.05 for g in log_gaps), log_gaps          # y los avisos del log tambien


async def _three_pending_notices(pool):
    """Crea las 3 propuestas de Chile SIN anunciarlas (como si 3 instancias las acabaran de guardar)."""
    notices = []
    async with pool.acquire() as conn:
        for lang in ("es", "en", "fr"):
            text = chile_text(lang)
            await change_page(pool, "policy_shipping", lang, text)
            approved = await conn.fetchrow(pd.Q_APPROVED, STORE, "policy_shipping", lang)
            outcome = await pd._draft_and_store(conn, chile_model, STORE, "policy_shipping", lang, text, None,
                                                content_sha256(text), approved, notices)
            assert outcome == "propuesta"
    assert len(notices) == 3
    return notices


@needs_pg
async def test_concurrent_announcers_still_respect_the_gap(pool, caplog, monkeypatch):
    # Tres "instancias" anuncian a la vez: el bloqueo global y la hora de PostgreSQL las ponen en fila
    monkeypatch.setenv(pd.NOTICE_GAP_ENV, str(GAP_S))
    caplog.set_level(logging.INFO, logger=pd.__name__)
    notices = await _three_pending_notices(pool)
    waits = await asyncio.gather(*(pd._announce(pool, n) for n in notices))
    times = await notified_times(pool)
    gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:])]
    assert len(times) == 3 and all(g >= GAP_S for g in gaps), gaps
    assert sorted(round(w) for w in waits)[0] == 0 and max(waits) >= GAP_S   # la primera no espera
    assert len(proposed_records(caplog)) == 3


@needs_pg
async def test_gap_zero_does_not_wait(pool, caplog, monkeypatch):
    monkeypatch.setenv(pd.NOTICE_GAP_ENV, "0")
    caplog.set_level(logging.INFO, logger=pd.__name__)
    notices = await _three_pending_notices(pool)
    start = time.monotonic()
    waits = [await pd._announce(pool, n) for n in notices]
    assert waits == [0.0, 0.0, 0.0] and time.monotonic() - start < 2.0
    assert all("notice_wait_s=0 " in r.getMessage() for r in proposed_records(caplog))


@needs_pg
async def test_waiting_announcer_holds_no_connection(monkeypatch):
    # Grupo de UNA conexion: si _announce la retuviera mientras espera, la otra peticion no la conseguiria
    import asyncpg
    monkeypatch.setenv(pd.NOTICE_GAP_ENV, "1.5")
    big = await asyncpg.create_pool(DSN, min_size=1, max_size=4)
    try:
        await _seed(big)                            # estado inicial como el fixture `pool`
        notices = await _three_pending_notices(big)
        await pd._announce(big, notices[0])         # aviso reciente: el siguiente tendra que esperar 1,5 s
    finally:
        await big.close()
    one = await asyncpg.create_pool(DSN, min_size=1, max_size=1)
    try:
        waiting = asyncio.create_task(pd._announce(one, notices[1]))
        await asyncio.sleep(0.4)                     # _announce ya esta esperando
        assert not waiting.done()
        async with one.acquire(timeout=0.5) as conn:  # la unica conexion esta libre
            assert await conn.fetchval("SELECT 1") == 1
        assert await waiting >= 1.0
    finally:
        await one.close()


async def test_database_failure_still_announces():
    # Si la base de datos falla al anunciar, el aviso sale igualmente (mejor un aviso que ninguno)
    class BrokenPool:
        def acquire(self):
            raise ConnectionError("sin base de datos")

    notice = {"id": "x", "page": "policy_shipping", "lang": "fr", "changes": 2, "anchor": "pagina_anterior",
              "link": "https://servicio.example/policy-fichas/review/x?t=abc"}
    seen = []

    class Grab(logging.Handler):
        def emit(self, record):
            seen.append(record.getMessage())

    handler = Grab()
    logging.getLogger(pd.__name__).addHandler(handler)
    try:
        assert await pd._announce(BrokenPool(), notice) == 0.0
    finally:
        logging.getLogger(pd.__name__).removeHandler(handler)
    assert any(m.startswith("policy_ficha_draft_error stage=notice") for m in seen)
    assert any(m.startswith("policy_ficha_proposed id=x ") and m.endswith("t=abc") for m in seen)


def test_alert_extractors_still_read_the_new_line():
    # Las 4 etiquetas de la alerta de email (f53p_6_alerta.ps1, REGEXP_EXTRACT "campo=([^ ]+)") siguen saliendo
    notice = {"id": "4e11cec4-7ffc-4903-b1dd-a2d8f9de8568", "page": "policy_shipping", "lang": "fr", "changes": 2,
              "anchor": "pagina_anterior",
              "link": "https://retail-recommender.example/policy-fichas/review/4e11cec4-7ffc-4903-b1dd-a2d8f9de8568"
                      "?t=Ab-_0123456789"}
    seen = []

    class Grab(logging.Handler):
        def emit(self, record):
            seen.append(record.getMessage())

    handler = Grab()
    logging.getLogger(pd.__name__).addHandler(handler)
    try:
        pd._log_proposed(notice, 24.4)
    finally:
        logging.getLogger(pd.__name__).removeHandler(handler)
    line = seen[-1]
    extract = {field: re.search(field + r"=([^ ]+)", line).group(1) for field in ("page", "lang", "changes", "link")}
    assert extract == {"page": "policy_shipping", "lang": "fr", "changes": "2", "link": notice["link"]}
    assert "notice_wait_s=24 " in line and line.endswith(notice["link"])     # el enlace sigue al final
