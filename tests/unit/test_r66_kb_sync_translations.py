"""
R-66 (23/12/2026): la sincronizacion incremental ve una TRADUCCION editada sola, y el cursor solo avanza si todo
fue bien. DCT_Fase5_Fichas_Auditor_Plan_16122026.md, seccion 12 (criterio LA2).

Por que existen estas pruebas
-----------------------------
Editar una traduccion en Shopify (Translate & Adapt) no mueve el updated_at de la pagina (L0, API real: "como
devolver un producto", pagina 18/01, traduccion fr 14/06). Antes, el ciclo incremental solo miraba esa fecha y el
cambio se veia solo al arrancar otra instancia. Ademas el cursor avanzaba aunque una pagina fallara o aunque
get_pages() devolviera [] por un error: ese cambio se perdia hasta otro arranque.

Todo con dobles (sin red ni base de datos): un cliente de Shopify falso y un servicio de sincronizacion falso que
apunta que paginas se sincronizan.
"""
from datetime import datetime

import pytest

from src.api.integrations.shopify_kb_client import ShopifyKBClient
from src.api.services.shopify_kb_sync import KBBackgroundSyncJob

CURSOR = datetime(2026, 12, 23, 10, 0, 0)          # ultimo ciclo correcto (UTC sin zona, como datetime.utcnow())
CYCLE_START = datetime(2026, 12, 23, 10, 5, 0)     # inicio del ciclo que se prueba
OLD = "2026-01-18T12:13:31-05:00"                  # fecha REST antigua (con zona, como la da Shopify)


class FakeShopify:
    """Cliente falso: paginas (REST) y fecha de la traduccion mas reciente por pagina (GraphQL)."""

    def __init__(self, pages, translations=None, translation_error=None):
        self.pages = pages
        self.translations = translations or {}
        self.translation_error = translation_error
        self.translation_calls = 0

    async def get_pages(self):
        return list(self.pages)

    async def get_translation_updates(self, page_ids):
        self.translation_calls += 1
        if self.translation_error:
            raise self.translation_error
        return {pid: ts for pid, ts in self.translations.items() if pid in page_ids}


class FakeSyncService:
    """Servicio falso: apunta cada sync_single_page y devuelve el estado configurado por pagina."""

    def __init__(self, shopify, statuses=None, raises=None):
        self.shopify = shopify
        self.statuses = statuses or {}
        self.raises = raises or set()
        self.synced = []

    async def sync_single_page(self, page_id):
        self.synced.append(page_id)
        if page_id in self.raises:
            raise RuntimeError("fallo de prueba")
        return {"status": self.statuses.get(page_id, "synced")}


def make_job(shopify, **service_kwargs):
    job = KBBackgroundSyncJob(sync_service=FakeSyncService(shopify, **service_kwargs), interval_minutes=5)
    job._last_sync_at = CURSOR
    return job


async def test_translation_only_change_syncs_that_page_and_advances_cursor():
    # Pagina 1: base antigua, traduccion fr editada despues del cursor -> se sincroniza (antes NO se veia)
    # Pagina 2: base y traduccion antiguas -> no
    shopify = FakeShopify([{"id": 1, "updated_at": OLD}, {"id": 2, "updated_at": OLD}],
                          {1: "2026-12-23T10:02:00Z", 2: "2026-06-14T19:50:00Z"})
    job = make_job(shopify)
    result = await job._incremental_cycle(CYCLE_START)
    assert job.sync_service.synced == [1]
    assert result["changed_base"] == [] and result["changed_translations"] == [1]
    assert result["cursor_advanced"] and job._last_sync_at == CYCLE_START


async def test_base_and_translation_change_on_the_same_page_syncs_it_once():
    # Al guardar la pagina base Shopify mueve tambien la fecha de sus traducciones (L0): una sola sincronizacion
    shopify = FakeShopify([{"id": 7, "updated_at": "2026-12-23T05:01:00-05:00"}], {7: "2026-12-23T10:01:00Z"})
    job = make_job(shopify)
    result = await job._incremental_cycle(CYCLE_START)
    assert job.sync_service.synced == [7]
    assert result["changed_base"] == [7] and result["changed_translations"] == []


async def test_time_zones_are_compared_as_moments():
    # REST "-05:00" frente al cursor en UTC: 05:02-05:00 = 10:02Z, posterior a 10:00 -> cambiada
    # y 04:59-05:00 = 09:59Z, anterior -> no
    shopify = FakeShopify([{"id": 1, "updated_at": "2026-12-23T05:02:00-05:00"},
                           {"id": 2, "updated_at": "2026-12-23T04:59:00-05:00"}], {})
    job = make_job(shopify)
    await job._incremental_cycle(CYCLE_START)
    assert job.sync_service.synced == [1]


async def test_no_changes_syncs_nothing_and_advances_cursor():
    shopify = FakeShopify([{"id": 1, "updated_at": OLD}], {1: "2026-06-14T19:50:00Z"})
    job = make_job(shopify)
    result = await job._incremental_cycle(CYCLE_START)
    assert job.sync_service.synced == []
    assert result["cursor_advanced"] and job._last_sync_at == CYCLE_START


async def test_failed_translation_check_keeps_base_changes_holds_cursor_and_next_cycle_catches_up():
    shopify = FakeShopify([{"id": 1, "updated_at": "2026-12-23T05:03:00-05:00"}, {"id": 2, "updated_at": OLD}],
                          {2: "2026-12-23T10:04:00Z"}, translation_error=RuntimeError("GraphQL errors: x"))
    job = make_job(shopify)
    result = await job._incremental_cycle(CYCLE_START)
    # La pagina base cambiada se sincroniza igualmente; el cursor NO avanza (no se sabe si hubo traducciones)
    assert job.sync_service.synced == [1]
    assert not result["translation_check_ok"] and not result["cursor_advanced"] and job._last_sync_at == CURSOR
    # Ciclo siguiente con la consulta funcionando: recoge la traduccion de la pagina 2 (posterior al cursor viejo)
    shopify.translation_error = None
    job.sync_service.synced.clear()
    result2 = await job._incremental_cycle(datetime(2026, 12, 23, 10, 10, 0))
    assert 2 in job.sync_service.synced and result2["changed_translations"] == [2]
    assert result2["cursor_advanced"]


async def test_page_error_holds_cursor_and_next_cycle_retries_it():
    shopify = FakeShopify([{"id": 1, "updated_at": "2026-12-23T05:03:00-05:00"}], {})
    job = make_job(shopify, statuses={1: "error"})
    result = await job._incremental_cycle(CYCLE_START)
    assert result["errors"] == 1 and not result["cursor_advanced"] and job._last_sync_at == CURSOR
    # La pagina se arregla: el ciclo siguiente la vuelve a sincronizar (sigue siendo posterior al cursor)
    job.sync_service.statuses = {}
    job.sync_service.synced.clear()
    result2 = await job._incremental_cycle(datetime(2026, 12, 23, 10, 10, 0))
    assert job.sync_service.synced == [1] and result2["cursor_advanced"]


async def test_page_exception_also_holds_cursor():
    shopify = FakeShopify([{"id": 1, "updated_at": "2026-12-23T05:03:00-05:00"}], {})
    job = make_job(shopify, raises={1})
    result = await job._incremental_cycle(CYCLE_START)
    assert result["errors"] == 1 and job._last_sync_at == CURSOR


async def test_skipped_page_is_normal_and_does_not_hold_cursor():
    # Paginas sin metadatos de la KB (p. ej. "contact") devuelven "skipped": no es un fallo
    shopify = FakeShopify([{"id": 9, "updated_at": "2026-12-23T05:03:00-05:00"}], {})
    job = make_job(shopify, statuses={9: "skipped"})
    result = await job._incremental_cycle(CYCLE_START)
    assert result["errors"] == 0 and result["cursor_advanced"]


async def test_empty_page_list_holds_cursor():
    # get_pages() devuelve [] cuando falla: antes el cursor avanzaba y el cambio se perdia
    shopify = FakeShopify([], {})
    job = make_job(shopify)
    result = await job._incremental_cycle(CYCLE_START)
    assert not result["cursor_advanced"] and job._last_sync_at == CURSOR
    assert shopify.translation_calls == 0          # sin paginas no se pregunta por traducciones


# ── ShopifyKBClient.get_translation_updates ───────────────────────────────────────────────────────────────────

def make_client(responses_by_locale, locales=("en", "fr")):
    """Cliente sin red: idiomas y respuestas GraphQL falsas; apunta cada consulta (idioma y numero de ids)."""
    client = ShopifyKBClient.__new__(ShopifyKBClient)
    calls = []

    async def fake_locales():
        return "es", list(locales)

    async def fake_graphql(query, variables):
        assert "translatableResourcesByIds" in query and "updatedAt" in query
        calls.append((variables["locale"], len(variables["ids"])))
        nodes = []
        for gid in variables["ids"]:
            page_id = int(gid.rsplit("/", 1)[-1])
            translations = responses_by_locale.get(variables["locale"], {}).get(page_id)
            if translations is not None:
                nodes.append({"resourceId": gid, "translations": translations})
        nodes.append({"resourceId": "gid://shopify/Product/x", "translations": [{"key": "title",
                                                                                "updatedAt": "2030-01-01T00:00:00Z"}]})
        return {"translatableResourcesByIds": {"nodes": nodes}}

    client._get_shop_locales = fake_locales
    client._graphql_query_with_retry = fake_graphql
    return client, calls


async def test_get_translation_updates_latest_across_keys_and_locales_in_batches():
    responses = {
        "en": {1: [{"key": "title", "updatedAt": "2026-01-20T16:02:58Z"},
                   {"key": "body_html", "updatedAt": "2026-01-20T16:03:00Z"}],
               150: [{"key": "body_html", "updatedAt": "2026-12-01T00:00:00Z"}]},
        "fr": {1: [{"key": "body_html", "updatedAt": "2026-06-14T19:50:00+00:00"}],
               2: [{"key": "body_html", "updatedAt": None}]},
    }
    client, calls = make_client(responses)
    latest = await client.get_translation_updates(list(range(1, 151)))   # 150 paginas -> 2 lotes por idioma
    assert calls == [("en", 100), ("en", 50), ("fr", 100), ("fr", 50)]
    assert latest == {1: "2026-06-14T19:50:00+00:00", 150: "2026-12-01T00:00:00Z"}   # la mas reciente, como fecha
    assert 2 not in latest                    # traduccion sin fecha -> no aparece


async def test_get_translation_updates_without_pages_makes_no_call():
    client, calls = make_client({})
    assert await client.get_translation_updates([]) == {} and calls == []


async def test_get_translation_updates_lets_graphql_errors_reach_the_caller():
    client, _calls = make_client({})

    async def failing(query, variables):
        raise Exception("GraphQL errors: Field 'translatableResourcesByIds' doesn't exist")

    client._graphql_query_with_retry = failing
    with pytest.raises(Exception, match="GraphQL errors"):
        await client.get_translation_updates([1])


async def test_run_loop_first_full_sync_then_incremental_cycles_with_translations():
    # El bucle real (_run): ciclo 1 = sincronizacion completa (como siempre); ciclos 2+ = _incremental_cycle, que
    # pregunta por las traducciones. Intervalo minimo para que de tiempo a varios ciclos.
    import asyncio
    from types import SimpleNamespace

    shopify = FakeShopify([{"id": 1, "updated_at": OLD}], {1: "2026-06-14T19:50:00Z"})
    service = FakeSyncService(shopify)
    full_syncs = []

    async def sync_all_pages():
        full_syncs.append(1)
        return SimpleNamespace(successful=1, total_pages=1, failed=0, duration_seconds=0.01)

    service.sync_all_pages = sync_all_pages
    job = KBBackgroundSyncJob(sync_service=service, interval_minutes=5)
    job.interval_minutes = 0.002                     # 0,12 s entre ciclos
    await job.start()
    await asyncio.sleep(0.5)
    await job.stop()
    assert full_syncs == [1] and job._full_sync_cycles == 1
    assert job._incremental_cycles >= 2 and shopify.translation_calls == job._incremental_cycles
    assert service.synced == []                     # nada cambio despues del primer ciclo
