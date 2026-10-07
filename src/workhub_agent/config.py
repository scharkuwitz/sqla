from pathlib import Path

import yaml
from pydantic import BaseModel, Field, model_validator

class TableSemantics(BaseModel):
    description: str = ""
    columns: dict[str, str] = Field(default_factory=dict)

class DatabaseConfig(BaseModel):
    global_notes: str = ""
    tables: dict[str, TableSemantics] = Field(default_factory=dict)

    def semantics_for(self, table: str) -> TableSemantics:
        return self.tables.get(table, TableSemantics())


def load_database_config(path: Path) -> DatabaseConfig:
    with path.open(encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return DatabaseConfig.model_validate(raw)

if __name__ == "__main__":
    from workhub_agent.settings import get_settings

    config = load_database_config(get_settings().schema_config_path)
    print(f"{len(config.tables)} allowed tables.")
    for name in config.tables.keys():
        sem = config.semantics_for(name)
        print(f"> Table name: {name:32}")
        print(f"> Columns:")
        for name, desc in sem.columns.items():
            print(f"\t{name}: {desc}")