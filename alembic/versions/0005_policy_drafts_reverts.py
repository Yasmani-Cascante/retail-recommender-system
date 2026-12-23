"""policy_drafts_reverts

Descripcion:
    R-68 (23/12/2026, DCT_Fase5_Fichas_Auditor_Plan_16122026.md, seccion 12): una pagina de politica que VUELVE a un
    texto que ya tuvo (por ejemplo: se quita una linea y despues se vuelve a poner) se quedaba sin propuesta para
    siempre. El indice uq_policy_fichas_extractor_version (0004) admitia UNA sola extraccion por version de pagina
    en toda la historia, y la extraccion de esa version era de ANTES, de una ficha que despues se sustituyo. El chat
    dejaba de dar los datos de esa pagina ("fallar cerrado") hasta que el texto cambiara a algo nunca visto.
    Comprobado en el laboratorio el 23/12: poner Chili -> aprobar -> quitarlo -> aprobar -> volver a ponerlo ->
    reconcile_page devolvia 'ya_tratada' y la ficha aprobada ya no coincidia con la pagina.

    Ahora (codigo de policy_drafts.py): solo cuentan las extracciones hechas DESPUES de aprobar la ficha actual.
    Esta migracion cambia el indice para que lo permita:
      - se borra uq_policy_fichas_extractor_version (una extraccion por version, para siempre);
      - se crea uq_policy_fichas_extractor_pending: UNIQUE (store, page, lang, source_content_sha256)
        WHERE origin = 'extractor' AND status = 'propuesta'
        -> como mucho UNA propuesta PENDIENTE por version de pagina. Que dos instancias no llamen a la vez al
           modelo lo sigue garantizando el bloqueo consultivo por pagina de policy_drafts.reconcile_page().
    No cambia ni borra ninguna fila. La seguridad de 0003 (RLS sin politicas, REVOKE a anon/authenticated) no cambia.

    downgrade(): vuelve al indice de 0004 SOLO si no hay dos extracciones con la misma version de pagina; si las hay
    (justo el caso que arregla R-68), se para con un error claro en vez de borrar historia sin avisar.

Revision ID: 0005
Revises:     0004
Create Date: 2026-12-23
"""

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None

from alembic import op          # noqa: E402
from sqlalchemy import text     # noqa: E402

_OLD_INDEX = "uq_policy_fichas_extractor_version"
_NEW_INDEX = "uq_policy_fichas_extractor_pending"


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(text(f"DROP INDEX IF EXISTS {_OLD_INDEX}"))
    conn.execute(text(f"""
        CREATE UNIQUE INDEX IF NOT EXISTS {_NEW_INDEX}
            ON policy_fichas (store, page, lang, source_content_sha256)
            WHERE origin = 'extractor' AND status = 'propuesta'
    """))


def downgrade() -> None:
    conn = op.get_bind()
    # El indice de 0004 no admite dos extracciones de la misma version: si ya las hay, no se puede volver sin borrar
    # historia (decision que no debe tomar una migracion en silencio).
    duplicated = conn.execute(text("""
        SELECT count(*) FROM (
            SELECT 1 FROM policy_fichas WHERE origin = 'extractor'
            GROUP BY store, page, lang, source_content_sha256 HAVING count(*) > 1
        ) AS repeated
    """)).scalar()
    if duplicated:
        raise RuntimeError(
            f"no se puede volver a 0004: {duplicated} version(es) de pagina tienen mas de una extraccion (R-68, "
            "pagina que volvio a un texto anterior). El indice de 0004 no las admite. Revisar esas filas a mano "
            "antes de bajar.")
    conn.execute(text(f"DROP INDEX IF EXISTS {_NEW_INDEX}"))
    conn.execute(text(f"""
        CREATE UNIQUE INDEX IF NOT EXISTS {_OLD_INDEX}
            ON policy_fichas (store, page, lang, source_content_sha256) WHERE origin = 'extractor'
    """))
