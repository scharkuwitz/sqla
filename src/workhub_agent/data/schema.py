import asyncpg

from workhub_agent.data.config import DatabaseConfig, TableSemantics
from workhub_agent.data.db import get_table_metadata


def render_table(name: str, columns: list[tuple[str, str]], semantics: TableSemantics) -> str:
    lines = [f"### {name}"]
    if semantics.description:
        lines.append(semantics.description.strip())

    hidden = {name.lower() for name in semantics.hidden_columns}
    shown = [f"{column} {type_}" for column, type_ in columns if column.lower() not in hidden]
    lines.append("Columns: " + ", ".join(shown))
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
        raise ValueError(
            f"The following tables are documented in YAML database semantic metadata: {', '.join(missing)}. But they're not in the current live database. Check your database metadata configuration."
        )

    return "\n\n".join(render_table(t, live[t], db_config.tables[t]) for t in documented)
