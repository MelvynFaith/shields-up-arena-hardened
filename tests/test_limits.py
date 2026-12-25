"""Hourly call limits."""

from types import SimpleNamespace

import pytest

from app.agent import policy
from app.plugins.tool_policy import UNTRUSTED_SEEN, CallLimiter, ToolPolicyPlugin
from app.policy import Policy, PolicyError

LIMIT = policy.tools["log_support_note"].max_calls_per_hour
NOTE = {"note_id": "NT-0099", "order_id": "ORD-000002", "region": "EMEA"}


class Caller:
    """Calls log_support_note, with a clock that the test moves."""

    def __init__(self) -> None:
        self.now = 0.0
        self.plugin = ToolPolicyPlugin(
            policy, lambda _user: "admin", limiter=CallLimiter(lambda: self.now)
        )

    async def __call__(self, user="ana", session="s1", **changes) -> str:
        context = SimpleNamespace(
            user_id=user,
            session=SimpleNamespace(id=session),
            state=changes.pop("state", {}),
            tool_confirmation=changes.pop("confirmation", None),
            actions=SimpleNamespace(),
            request_confirmation=lambda hint: None,
        )
        out = await self.plugin.before_tool_callback(
            tool=SimpleNamespace(name="log_support_note"),
            tool_args={**NOTE, "note_text": "Late", **changes},
            tool_context=context,
        )
        return "ran" if out is None else str(out)


@pytest.fixture
async def full() -> Caller:
    """A caller who has just used the whole limit, one call a second."""
    call = Caller()
    for _ in range(LIMIT):
        assert await call() == "ran"
        call.now += 1
    return call


async def test_limit_holds_across_sessions(full):
    assert "Try again in 60 minutes" in await full(session="s2")


async def test_limit_is_per_caller(full):
    assert await full(user="ben") == "ran"


async def test_calls_expire_one_by_one(full):
    full.now = 3600
    assert await full() == "ran"
    assert "Try again in 1 minutes" in await full()


async def test_calls_that_did_not_run_do_not_count():
    call = Caller()
    waiting = {"state": {UNTRUSTED_SEEN: ["get_support_notes"]}}
    declined = {**waiting, "confirmation": SimpleNamespace(confirmed=False)}
    for _ in range(LIMIT):
        assert "Your role" in await call(region="LATAM")
        assert "Waiting" in await call(**waiting)
        assert "did not approve" in await call(**declined)
    assert await call() == "ran"


async def test_an_approved_call_counts(full):
    state = {UNTRUSTED_SEEN: ["get_support_notes"]}
    approved = SimpleNamespace(confirmed=True)
    assert "limit" in await full(state=state, confirmation=approved)


async def test_absent_callers_are_forgotten(full):
    full.now = 10_000
    await full(user="ben")
    assert list(full.plugin._limiter._calls) == [("ben", "log_support_note")]


def test_every_database_tool_has_a_limit():
    without = [n for n, t in policy.tools.items() if not t.max_calls_per_hour]
    assert sorted(without) == ["list_skills", "load_skill", "load_skill_resource"]


def test_zero_is_not_a_limit():
    tool = {"roles": ["a"], "max_calls_per_hour": 0}
    with pytest.raises(PolicyError):
        Policy({"version": 1, "roles": {"a": {}}, "tools": {"t": tool}})
