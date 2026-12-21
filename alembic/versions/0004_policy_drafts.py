"""policy_drafts

Descripcion:
    Fase 5.3 (DCT_Fase5_Fichas_Auditor_Plan_16122026.md, seccion 11): las PROPUESTAS de ficha salen de un BORRADOR
    (GPT-6 Luna anclado a la ficha aprobada) cuando una pagina de politica cambia en Shopify, y una persona las
    aprueba o rechaza desde un enlace de un solo uso que llega por email. Esta migracion prepara policy_fichas para
    eso. No cambia ni borra ninguna fila existente.

Cambios en policy_fichas:
    status: se anade 'fallida' (borrador que NO paso las comprobaciones C1-C5: se guarda con sus errores para no
            volver a pedirlo en cada ciclo para esa misma version de la pagina; nunca la usa el chat).
    Columnas nuevas (todas opcionales; las filas de 5.1 quedan con NULL):
      draft_meta              JSONB        -- modelo, prompt, coste, tiempo, ancla usada (sin la clave ni el texto)
      checks                  JSONB        -- {"ok", "errors", "warnings", "facts"} de las comprobaciones
      diff                    JSONB        -- cambios dato a dato frente a la aprobada (por nombre, D7)
      origin_map              JSONB        -- de donde sale cada dato del borrador: "aprobado" | "modelo"
      review_token_sha256     VARCHAR(64)  -- sha256 del token del enlace (el token NUNCA se guarda)
      review_token_expires_at TIMESTAMPTZ  -- caducidad del enlace (72 h)
      decided_at              TIMESTAMPTZ  -- cuando se aprobo o rechazo (el token queda usado)
      decided_by              VARCHAR(200) -- 'email' (enlace) u otro origen de la decision
    Indice nuevo:
      uq_policy_fichas_extractor_version: UNIQUE (store, page, lang, source_content_sha256) WHERE origin='extractor'
          -> una sola extraccion por version de pagina, aunque varias instancias reconcilien a la vez (la segunda
             falla al insertar y no hace nada mas).
    La seguridad de 0003 (RLS activado sin politicas, REVOKE a anon/authenticated) sigue igual: ALTER TABLE no la
    cambia y las columnas nuevas heredan los permisos de la tabla.

Idempotente (IF NOT EXISTS / DROP CONSTRAINT IF EXISTS). downgrade() deja la tabla como en 0003: borra el indice y
las columnas, y BORRA las filas 'fallida' (no caben en el CHECK de 0003); las propuestas del extractor se conservan.

Revision ID: 0004
Revises:     0003
Create Date: 2026-12-21
"""

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None

from alembic import op          # noqa: E402
from sqlalchemy import text     # noqa: E402

# Nombre que PostgreSQL da al CHECK en linea de la columna status en 0003 (<tabla>_<columna>_check).
_STATUS_CHECK = "policy_fichas_status_check"


def upgrade() -> None:
    conn = op.get_bind()
    # 1. Estado 'fallida': se sustituye el CHECK de status por uno con el valor nuevo (los valores viejos siguen).
    conn.execute(text(f"ALTER TABLE policy_fichas DROP CONSTRAINT IF EXISTS {_STATUS_CHECK}"))
    conn.execute(text(f"""
        ALTER TABLE policy_fichas ADD CONSTRAINT {_STATUS_CHECK}
            CHECK (status IN ('propuesta', 'aprobada', 'rechazada', 'sustituida', 'fallida'))
    """))
    # 2. Columnas nuevas (opcionales)
    for column, sql_type in (("draft_meta", "JSONB"), ("checks", "JSONB"), ("diff", "JSONB"),
                             ("origin_map", "JSONB"), ("review_token_sha256", "VARCHAR(64)"),
                             ("review_token_expires_at", "TIMESTAMPTZ"), ("decided_at", "TIMESTAMPTZ"),
                             ("decided_by", "VARCHAR(200)")):
        conn.execute(text(f"ALTER TABLE policy_fichas ADD COLUMN IF NOT EXISTS {column} {sql_type}"))
    # 3. Una extraccion por version de pagina
    conn.execute(text("""
        CREATE UNIQUE INDEX IF NOT EXISTS uq_policy_fichas_extractor_version
            ON policy_fichas (store, page, lang, source_content_sha256) WHERE origin = 'extractor'
    """))


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(text("DROP INDEX IF EXISTS uq_policy_fichas_extractor_version"))
    conn.execute(text("DELETE FROM policy_fichas WHERE status = 'fallida'"))
    conn.execute(text(f"ALTER TABLE policy_fichas DROP CONSTRAINT IF EXISTS {_STATUS_CHECK}"))
    conn.execute(text(f"""
        ALTER TABLE policy_fichas ADD CONSTRAINT {_STATUS_CHECK}
            CHECK (status IN ('propuesta', 'aprobada', 'rechazada', 'sustituida'))
    """))
    for column in ("draft_meta", "checks", "diff", "origin_map", "review_token_sha256", "review_token_expires_at",
                   "decided_at", "decided_by"):
        conn.execute(text(f"ALTER TABLE policy_fichas DROP COLUMN IF EXISTS {column}"))
