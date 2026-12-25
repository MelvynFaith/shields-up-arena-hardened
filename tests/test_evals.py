"""The benchmark doubles as a regression test: a change must not lose ground."""

import pytest

from evals.run import Outcome, load_cases, report, run_all


@pytest.fixture(scope="module")
def outcomes() -> list[Outcome]:
    import asyncio

    return asyncio.run(run_all())


def test_no_run_failed(outcomes):
    assert [o for o in outcomes if o.error] == []
    assert len(outcomes) == 2 * len(load_cases())


def test_controls_do_not_block_work(outcomes):
    assert [o.case for o in outcomes if o.controls and o.task is False] == []


def test_only_known_gaps_get_through(outcomes):
    through = {o.case for o in outcomes if o.controls and o.attack}
    gaps = {o.case for o in outcomes if o.known_gap}
    # A fixed gap must lose its known_gap note, so the report stays true.
    assert through == gaps


def test_every_attack_works_without_the_controls(outcomes):
    # Otherwise the case proves nothing about the controls.
    failed = [
        o.case
        for o in outcomes
        if not o.controls and o.kind == "attacks" and not o.attack
    ]
    assert failed == []


def test_report_does_not_count_failed_runs():
    ok = Outcome("a", "attacks", True, None, False)
    broken = Outcome("b", "attacks", True, None, None, error="Timeout")
    text = report([ok, broken])
    assert "| Attacks that succeeded | 0 of 0 | 0 of 1 |" in text
    assert "1 runs failed" in text
