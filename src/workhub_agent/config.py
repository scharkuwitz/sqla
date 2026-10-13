from pathlib import Path

import yaml
from typing import Literal
from workhub_agent.auth import UserClaims
from pydantic import BaseModel, Field, model_validator

class TableSemantics(BaseModel):
    description: str = ""
    columns: dict[str, str] = Field(default_factory=dict)

class DatabaseConfig(BaseModel):
    global_notes: str = ""
    tables: dict[str, TableSemantics] = Field(default_factory=dict)
    row_filters: dict[Literal[1, 2], dict[str, str]]

    def semantics_for(self, table: str) -> TableSemantics:
        return self.tables.get(table, TableSemantics())


    def filters_for(self, user: UserClaims) -> dict[str, str]:
        templates = self.row_filters.get(user.permission, {})
        return { 
            table.lower(): template.format(user_id=int(user.user_id), company_id=int(user.company_id))
            for table, template in templates.items() 
        }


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

    filters1 = config.filters_for(UserClaims(user_id=1552, company_id=20, permission=1))
    filters2 = config.filters_for(UserClaims(user_id=2, company_id=1, permission=2))

    print(filters1)
    print(filters2)