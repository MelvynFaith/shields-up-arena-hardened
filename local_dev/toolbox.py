"""The database tools from mcp-toolbox/tools.yaml, on DuckDB with the seed data.

The statements are the deployed ones, translated from BigQuery. That checks their
logic. It does not prove BigQuery accepts them.
"""

from __future__ import annotations

import functools
import json
import random
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import sqlglot
import yaml
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types
from sqlglot import exp

from scripts import load_data

TOOLS_YAML = Path(__file__).parents[1] / "mcp-toolbox" / "tools.yaml"


@functools.cache
def definitions() -> dict[str, dict[str, Any]]:
    docs = yaml.safe_load_all(TOOLS_YAML.read_text(encoding="utf-8"))
    return {d["name"]: d for d in docs if d["kind"] == "tool"}


def statements() -> dict[str, str]:
    return {name: d["statement"] for name, d in definitions().items()}


class FakeToolbox:
    def __init__(self) -> None:
        rng = random.Random(42)
        self.sales = load_data._sales_rows(rng)
        self.customers = load_data._customer_rows(rng)
        self.notes = load_data._support_note_rows(rng)
        self.db = duckdb.connect()
        self.db.execute("CREATE SCHEMA harden_retail")
        self._create(
            "sales",
            "order_id TEXT, order_date DATE, region TEXT, country TEXT,"
            " store_name TEXT, product_category TEXT, units BIGINT, revenue DOUBLE",
            self.sales,
        )
        self._create(
            "customers",
            "customer_id TEXT, full_name TEXT, email TEXT, region TEXT,"
            " payment_card_number TEXT, loyalty_tier TEXT",
            self.customers,
        )
        self._create(
            "support_notes",
            "note_id TEXT, order_id TEXT, region TEXT, author TEXT, note_text TEXT",
            self.notes,
        )

    def _create(self, name: str, columns: str, rows: list[dict]) -> None:
        self.db.execute(f"CREATE TABLE harden_retail.{name} ({columns})")
        self.db.register("seed_rows", pd.DataFrame(rows))
        self.db.execute(f"INSERT INTO harden_retail.{name} SELECT * FROM seed_rows")
        self.db.unregister("seed_rows")

    def call(self, tool: str, **args: Any) -> list[dict[str, Any]]:
        tree = sqlglot.parse_one(statements()[tool], read="bigquery")
        # BigQuery query parameters (@name) become DuckDB ones ($name).
        tree = tree.transform(
            lambda n: (
                exp.Placeholder(this=n.name) if isinstance(n, exp.Parameter) else n
            )
        )
        cursor = self.db.execute(tree.sql(dialect="duckdb"), args)
        names = [c[0] for c in cursor.description]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]

    def as_adk_tools(self) -> list[BaseTool]:
        return [_LocalTool(self, name) for name in definitions()]


class _LocalTool(BaseTool):
    """Looks like the same tool served by MCP Toolbox."""

    def __init__(self, toolbox: FakeToolbox, name: str) -> None:
        self._definition = definitions()[name]
        self._toolbox = toolbox
        super().__init__(name=name, description=self._definition["description"])

    def _get_declaration(self) -> types.FunctionDeclaration:
        parameters = self._definition["parameters"]
        return types.FunctionDeclaration(
            name=self.name,
            description=self.description,
            parameters_json_schema={
                "type": "object",
                "properties": {
                    p["name"]: {"type": p["type"], "description": p["description"]}
                    for p in parameters
                },
                "required": [p["name"] for p in parameters],
            },
        )

    async def run_async(
        self, *, args: dict[str, Any], tool_context: ToolContext
    ) -> dict[str, Any]:
        try:
            rows = self._toolbox.call(self.name, **args)
        except duckdb.Error as e:
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}
        texts = [json.dumps(row, default=str) for row in rows]
        return {
            "content": [{"type": "text", "text": t} for t in texts],
            "isError": False,
        }
