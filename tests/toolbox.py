"""Run the statements in mcp-toolbox/tools.yaml on DuckDB with the seed data.

This checks the SQL logic. It does not prove BigQuery accepts the statements.
"""

import functools
import random
from pathlib import Path
from typing import Any

import duckdb
import sqlglot
import yaml
from sqlglot import exp

from scripts import load_data

TOOLS_YAML = Path(__file__).parents[1] / "mcp-toolbox" / "tools.yaml"


@functools.cache
def statements() -> dict[str, str]:
    docs = yaml.safe_load_all(TOOLS_YAML.read_text(encoding="utf-8"))
    return {d["name"]: d["statement"] for d in docs if d["kind"] == "tool"}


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
        marks = ", ".join("?" * len(rows[0]))
        self.db.executemany(
            f"INSERT INTO harden_retail.{name} VALUES ({marks})",
            [list(row.values()) for row in rows],
        )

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
