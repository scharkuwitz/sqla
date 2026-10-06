from pathlib import Path

import yaml
from pydantic import BaseModel, Field, model_validator

class TableSemantics(BaseModel):
    description: str = ""
    columns: dict[str, str] = Field(default_factory=dict)

class DatabaseConfig(BaseModel):
    allowed_tables: list[str]
    global_notes: str = ""
    tables: dict[str, TableSemantics] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _normalise_and_check(self) -> "DatabaseConfig":
        self.allowed_tables = [name.strip().lower() for name in self.allowed_tables]
        self.tables = { name.strip().lower(): sem for name, sem in self.tables.items() }

        unknown = sorted(set(self.tables) - set(self.allowed_tables))
        if unknown:
            raise ValueError(f"Semantics given for tables not in allowed_tables: {unknown}")

        return self

    def semantics_for(self, table: str) -> TableSemantics:
        return self.tables.get(table, TableSemantics())


def load_database_config(path: Path) -> DatabaseConfig:
    with path.open(encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return DatabaseConfig.model_validate(raw)

if __name__ == "__main__":
    from workhub_agent.settings import get_settings

    config = load_database_config(get_settings().schema_config_path)
    print(f"{len(config.allowed_tables)} allowed tables.")
    for name in config.allowed_tables:
        sem = config.semantics_for(name)
        print(f"> Table name: {name:32}")
        print(f"> Columns:")
        for name, desc in sem.columns.items():
            print(f"\t{name}: {desc}")