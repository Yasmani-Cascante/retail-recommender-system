"""
Fase 5.3: pagina de REVISION de una propuesta de ficha (DCT_Fase5_Fichas_Auditor_Plan_16122026.md, 11.1-11.2)
==========================================================================================================

  GET  /policy-fichas/review/{id}?t=<token>   muestra que cambio en la pagina y en la ficha. NUNCA cambia nada.
  POST /policy-fichas/review/{id}             formulario con t=<token> y accion=aprobar|rechazar.

Decisiones [Y 21/12]: "ver y decidir" (sin editar); enlace con token de un solo uso (solo su sha256 en la base de
datos, caduca a las 72 h). Toda la logica (validar el token, comprobar contra la pagina actual, la transaccion)
esta en policy_drafts; aqui solo se dibuja HTML.

Seguridad de la pagina:
- Todo el texto que se muestra pasa por html.escape (las citas vienen de una pagina de Shopify).
- Cabeceras: no-store (no se guarda en caches), no-referrer (el token va en la URL), noindex, frame-ancestors none.
- El formulario se lee a mano (application/x-www-form-urlencoded) para no anadir dependencias.
- Con el interruptor apagado, 404: la pagina no existe.
"""
import html
import logging
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from src.api.core import policy_drafts

logger = logging.getLogger(__name__)
router = APIRouter()

_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                               "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
}
_PAGE_NAMES = {"policy_shipping": "Envíos", "policy_return": "Devoluciones"}


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    doc = f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex,nofollow">
<title>{_e(title)}</title><style>
body{{font-family:system-ui,sans-serif;max-width:56rem;margin:1.5rem auto;padding:0 1rem;color:#1b1b1b;line-height:1.45}}
h1{{font-size:1.35rem}} h2{{font-size:1.05rem;margin-top:1.6rem}} table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #d0d0d0;padding:.35rem .5rem;vertical-align:top;text-align:left;font-size:.92rem}}
.del{{background:#fde8e8}} .add{{background:#e6f4ea}} .muted{{color:#666;font-size:.88rem}}
.box{{border:1px solid #d0d0d0;border-radius:.4rem;padding:.8rem 1rem;margin:.8rem 0}}
button{{font-size:1rem;padding:.55rem 1.2rem;margin-right:.6rem;border-radius:.35rem;border:1px solid #888;cursor:pointer}}
.ok{{background:#1e7d34;color:#fff;border-color:#1e7d34}} code{{font-size:.88rem}}
</style></head><body>{body}</body></html>"""
    return HTMLResponse(doc, status_code=status, headers=_HEADERS)


def _lines_diff(old: Optional[List[str]], new: Optional[List[str]]) -> str:
    """Lineas que se quitaron y que se anadieron en la pagina (sin las que no cambian)."""
    if old is None or new is None:
        return "<p class='muted'>No se puede mostrar: falta la versión anterior o la actual de la página.</p>"
    old_set, new_set = set(old), set(new)
    removed = [line for line in old if line not in new_set]
    added = [line for line in new if line not in old_set]
    if not removed and not added:
        return "<p class='muted'>Ninguna línea de texto cambió (solo el formato).</p>"
    rows = "".join(f"<tr class='del'><td>quitada</td><td>{_e(line)}</td></tr>" for line in removed)
    rows += "".join(f"<tr class='add'><td>nueva</td><td>{_e(line)}</td></tr>" for line in added)
    return f"<table><tr><th>Cambio</th><th>Línea de la página</th></tr>{rows}</table>"


def _facts_diff(row: Any) -> str:
    """Cambios dato a dato frente a la ficha aprobada, con su cita en la propuesta y de donde sale."""
    diff = policy_drafts._parse_json(row["diff"]) or []
    if not diff:
        return ("<p><strong>Los datos no cambian.</strong> Cambió otra parte de la página; al aprobar, la ficha "
                "vuelve a valer para la página nueva y el chat recupera sus datos.</p>")
    ficha = policy_drafts._parse_json(row["ficha"]) or {}
    origin = policy_drafts._parse_json(row["origin_map"]) or {}
    leaf_evidence = _leaf_evidence(ficha, row["page"])
    rows = ""
    for change in diff:
        path = change.get("path")
        source = origin.get(path) or origin.get(path.split(".")[0]) or "-"
        rows += (f"<tr><td><code>{_e(path)}</code></td><td class='del'>{_e(change.get('old'))}</td>"
                 f"<td class='add'>{_e(change.get('new'))}</td><td>{_e(leaf_evidence.get(path, '-'))}</td>"
                 f"<td>{_e(source)}</td></tr>")
    return ("<table><tr><th>Dato</th><th>Antes</th><th>Después</th><th>Cita en la página nueva</th>"
            f"<th>Origen</th></tr>{rows}</table>")


def _leaf_evidence(ficha: Dict[str, Any], page: str) -> Dict[str, str]:
    """{ruta por nombre: cita} con las mismas rutas que diff_fichas (D7)."""
    from src.api.core import policy_extractor as px
    out: Dict[str, str] = {}
    for name, (spec, _d) in px.FIELD_SPECS[page].items():
        node = ficha.get(name)
        if px._kind(spec) == "list":
            for i, item in enumerate(node or []):
                key = px._item_key(item, i)
                for sub in spec[1]:
                    fact = (item or {}).get(sub)
                    if isinstance(fact, dict):
                        out[f"{name}[{key}].{sub}"] = fact.get("evidence")
        elif isinstance(node, dict):
            out[name] = node.get("evidence")
    return out


def _pool(request: Request) -> Any:
    return getattr(request.app.state, "db_pool", None)


@router.get("/policy-fichas/review/{row_id}", include_in_schema=False)
async def review_page(row_id: str, request: Request, t: Optional[str] = None) -> HTMLResponse:
    if not policy_drafts.enabled() or _pool(request) is None:
        return _page("No encontrada", "<h1>No encontrada</h1>", 404)
    try:
        code, data = await policy_drafts.load_review(_pool(request), row_id, t)
    except Exception as error:  # noqa: BLE001
        logger.warning("policy_ficha_review_error stage=get error=%s", type(error).__name__)
        return _page("Error", "<h1>No se pudo cargar la propuesta</h1><p>Inténtalo de nuevo en unos minutos.</p>", 503)
    if code != 200:
        return _page("Propuesta", f"<h1>Propuesta</h1><p>{_e(data.get('error'))}.</p>", code)
    row = data["row"]
    checks = policy_drafts._parse_json(row["checks"]) or {}
    meta = policy_drafts._parse_json(row["draft_meta"]) or {}
    head = (f"<h1>Propuesta de ficha: {_e(_PAGE_NAMES.get(row['page'], row['page']))} ({_e(row['lang'])}), "
            f"versión {_e(row['version'])}</h1>"
            f"<p class='muted'>Estado: <strong>{_e(row['status'])}</strong> · creada {_e(row['created_at'])} · "
            f"modelo {_e(meta.get('model'))} · ancla: {_e(meta.get('anchor'))}</p>")
    warnings = checks.get("warnings") or []
    warn_html = ("<div class='box'><strong>Avisos de las comprobaciones</strong> (no bloquean):<ul>"
                 + "".join(f"<li>{_e(w)}</li>" for w in warnings) + "</ul></div>") if warnings else ""
    if data["decided"] or row["status"] != "propuesta":
        actions = f"<div class='box'>Esta propuesta ya no está pendiente (estado: {_e(row['status'])}).</div>"
    else:
        token = _e(t)
        actions = (f"<div class='box'><form method='post' action='/policy-fichas/review/{_e(row['id'])}'>"
                   f"<input type='hidden' name='t' value='{token}'>"
                   "<button class='ok' type='submit' name='accion' value='aprobar'>Aprobar</button>"
                   "<button type='submit' name='accion' value='rechazar'>Rechazar</button></form>"
                   "<p class='muted'>Al aprobar se vuelve a comprobar la ficha contra la página actual. "
                   "Si algo no es correcto: rechazar y corregir la ficha a mano.</p></div>")
    body = (head + "<h2>1. Qué cambió en la página</h2>" + _lines_diff(data["old_lines"], data["new_lines"])
            + "<h2>2. Qué cambia en la ficha</h2>" + _facts_diff(row) + warn_html
            + "<p class='muted'>Origen «aprobado»: dato de la ficha aprobada cuya línea no cambió. «modelo»: dato "
              "nuevo o de una línea cambiada, comprobado contra la página (cita literal).</p>" + actions)
    return _page("Propuesta de ficha", body)


@router.post("/policy-fichas/review/{row_id}", include_in_schema=False)
async def review_decide(row_id: str, request: Request) -> HTMLResponse:
    if not policy_drafts.enabled() or _pool(request) is None:
        return _page("No encontrada", "<h1>No encontrada</h1>", 404)
    try:
        raw = (await request.body())[:4096].decode("utf-8", "replace")
        form = parse_qs(raw)
        token = (form.get("t") or [None])[0]
        action = (form.get("accion") or [""])[0]
        code, message = await policy_drafts.decide(_pool(request), row_id, token, action,
                                                   policy_drafts.db_page_text(lambda: _pool(request)))
    except Exception as error:  # noqa: BLE001
        logger.warning("policy_ficha_review_error stage=post error=%s", type(error).__name__)
        return _page("Error", "<h1>No se pudo guardar la decisión</h1><p>No cambió nada. Inténtalo de nuevo.</p>",
                     503)
    return _page("Decisión", f"<h1>{'Hecho' if code == 200 else 'No se pudo'}</h1><p>{_e(message)}</p>", code)

