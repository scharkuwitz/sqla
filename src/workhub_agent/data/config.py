from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from workhub_agent.auth import UserClaims


class TableSemantics(BaseModel):
    description: str = ""
    columns: dict[str, str] = Field(default_factory=dict)
    # Left out of the schema text the model sees (personal data, credentials). This only
    # keeps the names out of the prompt; it does not stop a query from selecting them.
    hidden_columns: list[str] = Field(default_factory=list)


class DatabaseConfig(BaseModel):
    global_notes: str = ""
    tables: dict[str, TableSemantics] = Field(default_factory=dict)
    row_filters: dict[Literal[1, 2], dict[str, str]]

    def semantics_for(self, table: str) -> TableSemantics:
        return self.tables.get(table, TableSemantics())

    def filters_for(self, user: UserClaims) -> dict[str, str]:
        permission = user.permission
        if permission == 3:  # master: never row-filtered
            return {}
        templates = self.row_filters.get(permission, {})
        return {
            table.lower(): template.format(
                user_id=int(user.user_id), company_id=int(user.company_id)
            )
            for table, template in templates.items()
        }


def load_database_config(path: Path) -> DatabaseConfig:
    with path.open(encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    return DatabaseConfig.model_validate(raw)
