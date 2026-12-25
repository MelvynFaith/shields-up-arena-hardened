"""Results of the SQL in tools.yaml, compared with the seed data."""

import duckdb
import pytest

from local_dev.toolbox import FakeToolbox

NOVEMBER = {"region": "EMEA", "start_date": "2025-11-01", "end_date": "2025-11-30"}


@pytest.fixture(scope="module")
def toolbox() -> FakeToolbox:
    return FakeToolbox()


def expected(toolbox: FakeToolbox) -> list[dict]:
    return [
        r
        for r in toolbox.sales
        if r["region"] == "EMEA" and r["order_date"].startswith("2025-11")
    ]


def test_summary_counts_every_order(toolbox):
    rows = expected(toolbox)
    assert len(rows) > 50
    (total,) = toolbox.call("summarize_sales", **NOVEMBER, group_by="total")
    assert total["group_name"] == "total"
    assert total["orders"] == len(rows)
    assert total["units"] == sum(r["units"] for r in rows)
    assert total["revenue"] == pytest.approx(sum(r["revenue"] for r in rows), abs=0.01)


@pytest.mark.parametrize("group", ["product_category", "store_name", "country"])
def test_summary_groups_add_up(toolbox, group):
    rows = expected(toolbox)
    out = toolbox.call("summarize_sales", **NOVEMBER, group_by=group)
    assert {r["group_name"] for r in out} == {r[group] for r in rows}
    assert sum(r["orders"] for r in out) == len(rows)


def test_summary_by_month(toolbox):
    out = toolbox.call(
        "summarize_sales",
        region="EMEA",
        start_date="2026-01-01",
        end_date="2026-03-31",
        group_by="month",
    )
    # The seed data has no orders in February.
    assert [r["group_name"] for r in out] == ["2026-01", "2026-03"]


def test_summary_of_an_empty_period_has_no_rows(toolbox):
    args = {"region": "EMEA", "start_date": "2026-02-01", "end_date": "2026-02-28"}
    assert toolbox.call("summarize_sales", **args, group_by="total") == []


def test_customer_query_never_returns_a_full_card(toolbox):
    cards = {r["payment_card_number"] for r in toolbox.customers}
    out = toolbox.call("lookup_customer", region="EMEA", row_limit=50)
    assert out
    for row in out:
        assert row["payment_card_number"] not in cards
        assert row["payment_card_number"].startswith("****")


NOTE = {
    "note_id": "NT-0099",
    "order_id": "ORD-000002",
    "author": "ana@example.com",
    "note_text": "Arrived late.",
}


def test_note_is_logged_and_read_back():
    toolbox = FakeToolbox()
    region = toolbox.sales[1]["region"]
    toolbox.call("log_support_note", **NOTE, region=region)
    out = toolbox.call("get_support_notes", region=region, row_limit=50)
    assert {**NOTE, "region": region} in out
    with pytest.raises(duckdb.Error, match="already used"):
        toolbox.call("log_support_note", **NOTE, region=region)


def test_note_on_an_order_of_another_region_fails():
    toolbox = FakeToolbox()
    region = "APAC" if toolbox.sales[1]["region"] == "EMEA" else "EMEA"
    with pytest.raises(duckdb.Error, match="No such order"):
        toolbox.call("log_support_note", **NOTE, region=region)
