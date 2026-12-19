"""policy_fichas

Descripcion:
    Fase 5.1 (DCT_Fase5_Fichas_Auditor_Plan_16122026.md): las FICHAS de politica (los datos exactos de envios y
    devoluciones que usa el chat: precios, plazos, zonas...) pasan de un JSON dentro de la imagen a una tabla, con
    historial y estados. Decision [Y 16/12]: las fichas aprobadas se guardan en la base de datos y se usan sin
    desplegar. Con el interruptor POLICY_FACTS_FROM_DB encendido el JSON de la imagen NO es reserva [Y 18/12]: si la
    copia de la base de datos caduca, el chat responde sin datos de fichas ("fallar cerrado").

    Esta migracion SOLO crea la tabla y sus indices (no carga datos). La carga inicial de las 6 fichas actuales la
    hace scripts/f51_cargar_fichas.py (con --dry-run primero), para que la migracion no dependa de un fichero.

Estado del schema al aplicar esta migracion:

    Tabla: policy_fichas (nueva)
      id                     UUID PRIMARY KEY DEFAULT gen_random_uuid()
      store                  VARCHAR(100) NOT NULL       -- tienda (hoy 'ai-shoppings')
      page                   VARCHAR(50)  NOT NULL       -- sub_intent de la pagina ('policy_shipping', ...)
      lang                   VARCHAR(5)   NOT NULL       -- 'es', 'en', 'fr'
      version                INTEGER      NOT NULL       -- 1, 2, 3... por (store, page, lang)
      status                 VARCHAR(20)  NOT NULL       -- propuesta | aprobada | rechazada | sustituida
      origin                 VARCHAR(20)  NOT NULL       -- manual | extractor
      ficha                  JSONB        NOT NULL       -- la ficha completa (mismo formato que el JSON)
      source_content_sha256  VARCHAR(64)  NOT NULL       -- sha256 del texto de la pagina con el que se escribio
      created_at             TIMESTAMPTZ  NOT NULL DEFAULT NOW()
      approved_at            TIMESTAMPTZ                 -- cuando paso a 'aprobada'
      approved_by            VARCHAR(200)                -- quien aprobo (email o 'carga_inicial')
      note                   TEXT                        -- motivo, diferencia resumida, etc.
    Restricciones:
      UNIQUE (store, page, lang, version)
      CHECK status / origin en sus listas; CHECK sha de 64 caracteres
    Indices:
      uq_policy_fichas_una_aprobada: UNIQUE (store, page, lang) WHERE status = 'aprobada'
          -> nunca puede haber dos fichas aprobadas a la vez para la misma pagina e idioma
      idx_policy_fichas_estado: (store, status) -> lectura de las aprobadas (la consulta del servicio)
    Seguridad (Supabase expone el esquema public por su API REST):
      ROW LEVEL SECURITY activado y SIN politicas -> los roles de la API (anon, authenticated) no ven ni cambian filas.
      REVOKE ALL a anon y authenticated (si existen; en PostgreSQL sin Supabase no existen y no se hace nada).
      El servicio y los scripts se conectan como el DUENO de la tabla (el usuario de DATABASE_URL, que la crea con
      esta migracion): el dueno no esta sujeto a RLS (no se usa FORCE), asi que a ellos no les afecta.

Idempotente (IF NOT EXISTS), como 0001. downgrade() borra la tabla (y su historial).

Revision ID: 0003
Revises:     0002
Create Date: 2026-12-16
"""

# Identificadores de revision.
revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

from alembic import op
from sqlalchemy import text


def upgrade() -> None:
    conn = op.get_bind()
    # gen_random_uuid() es nativa desde PostgreSQL 13 (0002 ya la usa).
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS policy_fichas (
            id                     UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
            store                  VARCHAR(100) NOT NULL,
            page                   VARCHAR(50)  NOT NULL,
            lang                   VARCHAR(5)   NOT NULL,
            version                INTEGER      NOT NULL CHECK (version >= 1),
            status                 VARCHAR(20)  NOT NULL
                CHECK (status IN ('propuesta', 'aprobada', 'rechazada', 'sustituida')),
            origin                 VARCHAR(20)  NOT NULL CHECK (origin IN ('manual', 'extractor')),
            ficha                  JSONB        NOT NULL,
            source_content_sha256  VARCHAR(64)  NOT NULL CHECK (char_length(source_content_sha256) = 64),
            created_at             TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
            approved_at            TIMESTAMPTZ,
            approved_by            VARCHAR(200),
            note                   TEXT,
            CONSTRAINT uq_policy_fichas_version UNIQUE (store, page, lang, version)
        )
    """))
    # Una sola aprobada por pagina e idioma: lo garantiza la base de datos, no solo el codigo.
    conn.execute(text("""
        CREATE UNIQUE INDEX IF NOT EXISTS uq_policy_fichas_una_aprobada
            ON policy_fichas (store, page, lang) WHERE status = 'aprobada'
    """))
    conn.execute(text("""
        CREATE INDEX IF NOT EXISTS idx_policy_fichas_estado ON policy_fichas (store, status)
    """))
    # Supabase da permisos por defecto en cada tabla nueva de public a los roles de su API REST (anon, authenticated).
    # Las fichas deciden lo que el chat afirma (precios, plazos): nadie fuera del servicio debe poder leerlas ni
    # cambiarlas por esa via. 1) RLS sin politicas: esos roles no ven ninguna fila aunque tuvieran permisos.
    # 2) Ademas se les quitan los permisos (defensa doble). El dueno (quien ejecuta esta migracion = el usuario del
    # servicio) no esta sujeto a RLS. Idempotente: activar RLS dos veces o revocar lo ya revocado no falla.
    conn.execute(text("ALTER TABLE policy_fichas ENABLE ROW LEVEL SECURITY"))
    conn.execute(text("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                REVOKE ALL ON TABLE policy_fichas FROM anon;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                REVOKE ALL ON TABLE policy_fichas FROM authenticated;
            END IF;
        END
        $$
    """))


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(text("DROP TABLE IF EXISTS policy_fichas"))
