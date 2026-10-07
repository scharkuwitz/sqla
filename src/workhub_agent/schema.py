import asyncpg
import asyncio

from workhub_agent.settings import get_settings
from workhub_agent.config import load_database_config, DatabaseConfig, TableSemantics
from workhub_agent.db import get_table_metadata, open_pool

def render_table(name: str, columns: list[tuple[str, str]], semantics: TableSemantics) -> str:
    lines = [f"### {name}"]
    if semantics.description:
        lines.append(semantics.description.strip())

    x = [f"{column} {type_}" for column, type_ in columns]
    lines.append("Columns: " + ", ".join(x))
    if semantics.columns:
        lines.append("Key columns:")
        lines.extend(f"- {column}: {meaning}" for column, meaning in semantics.columns.items())
    return "\n".join(lines)

async def load_schema_text(pool: asyncpg.Pool, db_config: DatabaseConfig) -> str:
    # documented parsed from YAML configuration.
    # live dict table name to column-type pairs.
    documented = list(db_config.tables)
    live = await get_table_metadata(pool, documented)
    # checking if YAML documented table is in live tables
    missing = [t for t in documented if t not in live]
    
    if missing:
        raise ValueError(f"The following tables are documented in YAML database semantic metadata: {', '.join(missing)}. But they're not in the current live database. Check your database metadata configuration.")
    
    return "\n\n".join(render_table(t, live[t], db_config.tables.get(t)) for t in documented)

async def _preview() -> None:
    settings = get_settings()
    db_config = load_database_config(settings.schema_config_path)
    async with open_pool(settings) as pool:
        text = await load_schema_text(pool, db_config)
    print(text)
    print(f"\n= {len(text) // 4} ширхэг токен (барагцаагаар)")
        

if __name__ == '__main__':
    asyncio.run(_preview())

    