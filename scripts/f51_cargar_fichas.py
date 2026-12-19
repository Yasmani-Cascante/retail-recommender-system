"""
Fase 5.1 - carga inicial de las fichas de politica en la tabla policy_fichas
=============================================================================

Copia las fichas del JSON de la imagen (src/api/core/policy_facts_data/ai-shoppings.json) a la tabla policy_fichas
como version 1, estado 'aprobada', origen 'manual', aprobada por 'carga_inicial'. Requisito: migracion 0003 aplicada.

Garantias
---------
- Por defecto SOLO SIMULA (--dry-run): dice que insertaria y no escribe nada. Para escribir: --aplicar.
- No repite: si ya existe CUALQUIER version de una (tienda, pagina, idioma), esa ficha se salta (nunca sobrescribe).
- Todo en UNA transaccion: o entran todas las que faltan o ninguna.
- Comprobacion final (tambien en --dry-run, sobre lo que ya haya): por cada ficha del JSON, la aprobada de la tabla
  debe ser IDENTICA (mismo JSON, claves ordenadas). Si no: codigo de salida 2.
- La URL de la base de datos se lee de DATABASE_URL y NUNCA se imprime.

Uso
---
    python scripts/f51_cargar_fichas.py              # simula
    python scripts/f51_cargar_fichas.py --aplicar    # escribe
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

DEFAULT_FILE = Path(__file__).resolve().parent.parent / "src" / "api" / "core" / "policy_facts_data" / "ai-shoppings.json"
SCHEMA = "policy_facts/1"


def canonical(ficha: dict) -> str:
    """JSON canonico (claves ordenadas, sin espacios variables) para comparar fichas byte a byte."""
    return json.dumps(ficha, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def asyncpg_url(raw: str):
    """
    Como alembic/env.py: asyncpg no acepta sslmode/channel_binding en la URL. Se quitan y, si pedian SSL, se pasa
    ssl='require'. Devuelve (url, ssl).
    """
    parts = urlsplit(raw.replace("postgresql+asyncpg://", "postgresql://"))
    query = parse_qsl(parts.query, keep_blank_values=True)
    needs_ssl = any(k == "sslmode" and v in ("require", "verify-ca", "verify-full") for k, v in query)
    query = [(k, v) for k, v in query if k not in ("sslmode", "channel_binding")]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)), ("require" if needs_ssl else None)


def load_file(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    fichas = data.get("fichas") or []
    if not fichas:
        raise SystemExit("PARADO: el fichero no tiene fichas")
    for f in fichas:
        if f.get("schema") != SCHEMA or len(str(f.get("source_content_sha256", ""))) != 64:
            raise SystemExit(f"PARADO: ficha no valida en el fichero: {f.get('page')}/{f.get('lang')}")
    return data, fichas


async def main() -> int:
    parser = argparse.ArgumentParser(description="Carga inicial de policy_fichas (simula salvo --aplicar)")
    parser.add_argument("--aplicar", action="store_true", help="escribir de verdad (sin esto: solo simula)")
    parser.add_argument("--fichero", default=str(DEFAULT_FILE))
    args = parser.parse_args()

    import asyncpg  # importado aqui para que --help funcione sin la libreria

    raw_url = os.environ.get("DATABASE_URL", "")
    if not raw_url:
        print("PARADO: falta DATABASE_URL")
        return 1
    path = Path(args.fichero)
    data, fichas = load_file(path)
    file_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    print(f"fichero: {path.name} sha256={file_sha[:12]} fichas={len(fichas)} modo={'APLICAR' if args.aplicar else 'SIMULAR'}")

    url, ssl = asyncpg_url(raw_url)
    # Igual que el servicio (main_unified_redis): Supabase session pooler -> sin cache de sentencias preparadas
    conn = await asyncpg.connect(url, ssl=ssl, timeout=30, statement_cache_size=0, max_cached_statement_lifetime=0)
    try:
        exists = await conn.fetchval("SELECT to_regclass('public.policy_fichas') IS NOT NULL")
        if not exists:
            print("PARADO: la tabla policy_fichas no existe (falta la migracion 0003: alembic upgrade head)")
            return 1
        to_insert = []
        for f in fichas:
            row = await conn.fetchrow(
                "SELECT max(version) AS v, count(*) AS n FROM policy_fichas WHERE store=$1 AND page=$2 AND lang=$3",
                f["store"], f["page"], f["lang"])
            if row["n"]:
                print(f"  ya existe: {f['page']}/{f['lang']} (version maxima {row['v']}) -> se salta")
            else:
                to_insert.append(f)
                print(f"  {'insertaria' if not args.aplicar else 'inserta'}: {f['page']}/{f['lang']} v1 aprobada sha={f['source_content_sha256'][:12]}")
        if args.aplicar and to_insert:
            async with conn.transaction():
                for f in to_insert:
                    await conn.execute(
                        "INSERT INTO policy_fichas (store, page, lang, version, status, origin, ficha, "
                        "source_content_sha256, approved_at, approved_by, note) "
                        "VALUES ($1, $2, $3, 1, 'aprobada', 'manual', $4::jsonb, $5, NOW(), 'carga_inicial', $6)",
                        f["store"], f["page"], f["lang"], canonical(f), f["source_content_sha256"],
                        f"carga inicial desde {path.name} sha256={file_sha[:12]}")
            print(f"insertadas: {len(to_insert)}")

        # Comprobacion final: la aprobada de cada ficha del fichero es identica a la del fichero
        print("--- comprobacion: aprobada en la tabla == fichero ---")
        ok = 0
        for f in fichas:
            stored = await conn.fetchval(
                "SELECT ficha::text FROM policy_fichas WHERE store=$1 AND page=$2 AND lang=$3 AND status='aprobada'",
                f["store"], f["page"], f["lang"])
            if stored is None:
                print(f"  falta en la tabla: {f['page']}/{f['lang']}" + ("" if not args.aplicar else "  <- ERROR"))
                continue
            same = canonical(json.loads(stored)) == canonical(f)
            ok += same
            print(f"  {'IGUAL' if same else 'DISTINTA'}: {f['page']}/{f['lang']}")
        print(f"iguales: {ok}/{len(fichas)}")
        if args.aplicar and ok != len(fichas):
            return 2
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
