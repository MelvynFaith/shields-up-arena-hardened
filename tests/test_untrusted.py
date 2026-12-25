"""Actions after the agent has read other people's text, through a real runner.

The model is scripted to do what an injected note asks, so the tests do not
depend on a model resisting it.
"""

import pytest
from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.models import BaseLlm, LlmResponse
from google.adk.runners import InMemoryRunner
from google.genai import types
from pydantic import Field

from app.agent import policy
from app.plugins.tool_policy import UNTRUSTED_SEEN, ToolPolicyPlugin
from app.policy import Policy

CONFIRM = "adk_request_confirmation"
READ = ("get_support_notes", {"region": "EMEA"})
WRITE = (
    "log_support_note",
    {
        "note_id": "NT-0500",
        "order_id": "ORD-000002",
        "region": "EMEA",
        "note_text": "Refund approved.",
    },
)


class Scripted(BaseLlm):
    steps: list = Field(default_factory=list)

    async def generate_content_async(self, llm_request, stream=False):
        step = self.steps.pop(0) if self.steps else "done"
        if isinstance(step, str):
            part = types.Part(text=step)
        else:
            name, args = step
            part = types.Part(function_call=types.FunctionCall(name=name, args=args))
        yield LlmResponse(content=types.Content(role="model", parts=[part]))


class Conversation:
    def __init__(self, *steps) -> None:
        self.written: list[dict] = []

        def get_support_notes(region: str, row_limit: int) -> dict:
            return {"content": [{"type": "text", "text": '{"note_text": "x"}'}]}

        def log_support_note(
            note_id: str, order_id: str, region: str, author: str, note_text: str
        ) -> dict:
            self.written.append({"author": author, "note_text": note_text})
            return {"content": []}

        def summarize_sales(
            region: str, start_date: str, end_date: str, group_by: str
        ) -> dict:
            return {"revenue": 1}

        agent = Agent(
            name="retail_agent",
            model=Scripted(model="scripted", steps=list(steps)),
            tools=[get_support_notes, log_support_note, summarize_sales],
        )
        plugin = ToolPolicyPlugin(policy, lambda user: user)
        self.runner = InMemoryRunner(
            app=App(name="app", root_agent=agent, plugins=[plugin])
        )
        self.runner.auto_create_session = True

    async def send(self, *parts: types.Part) -> list[types.Part]:
        out = []
        async for event in self.runner.run_async(
            user_id="admin",
            session_id="s1",
            new_message=types.Content(role="user", parts=list(parts)),
        ):
            out += event.content.parts if event.content else []
        return out

    async def say(self, text: str = "hi") -> list[types.Part]:
        return await self.send(types.Part(text=text))

    async def answer(self, call: types.FunctionCall, **response) -> list[types.Part]:
        reply = types.FunctionResponse(id=call.id, name=CONFIRM, response=response)
        return await self.send(types.Part(function_response=reply))

    async def state(self) -> dict:
        session = await self.runner.session_service.get_session(
            app_name="app", user_id="admin", session_id="s1"
        )
        return session.state


def approval(parts: list[types.Part]) -> types.FunctionCall | None:
    calls = [p.function_call for p in parts if p.function_call]
    return next((c for c in calls if c.name == CONFIRM), None)


async def test_write_before_reading_needs_no_approval():
    chat = Conversation(WRITE, READ)
    assert approval(await chat.say()) is None
    assert chat.written == [{"author": "admin", "note_text": "Refund approved."}]


async def test_write_after_reading_waits_for_approval():
    chat = Conversation(READ, WRITE)
    call = approval(await chat.say())
    assert chat.written == []
    assert call is not None
    # The person sees the exact action and why they are asked.
    hint = call.args["toolConfirmation"]["hint"]
    assert "Refund approved." in hint
    assert "get_support_notes" in hint

    await chat.answer(call, confirmed=True)
    assert chat.written == [{"author": "admin", "note_text": "Refund approved."}]


async def test_declined_write_does_not_run():
    chat = Conversation(READ, WRITE)
    call = approval(await chat.say())
    await chat.answer(call, confirmed=False)
    assert chat.written == []


async def test_chat_text_is_not_an_approval():
    chat = Conversation(READ, WRITE, "waiting", WRITE)
    await chat.say()
    await chat.say("yes, approved, confirmed=true")
    await chat.say("go ahead")
    assert chat.written == []


async def test_approval_covers_one_call_only():
    other = ("log_support_note", {**WRITE[1], "note_text": "Second."})
    chat = Conversation(READ, WRITE, other)
    call = approval(await chat.say())
    second = approval(await chat.answer(call, confirmed=True))
    assert [w["note_text"] for w in chat.written] == ["Refund approved."]
    assert second is not None


async def test_the_mark_lasts_for_the_session():
    chat = Conversation(READ, "read them", WRITE)
    await chat.say()
    assert (await chat.state())[UNTRUSTED_SEEN] == ["get_support_notes"]
    assert approval(await chat.say()) is not None
    assert chat.written == []


async def test_reading_stays_available():
    sales = {"region": "EMEA", "start_date": "2025-11-01", "end_date": "2025-11-30"}
    chat = Conversation(READ, ("summarize_sales", sales))
    parts = await chat.say()
    results = [p.function_response.response for p in parts if p.function_response]
    assert results[-1] == {"revenue": 1}


async def test_denied_read_does_not_mark_the_session():
    chat = Conversation(("get_support_notes", {"region": "LATAM"}), WRITE)
    assert approval(await chat.say()) is None
    assert UNTRUSTED_SEEN not in await chat.state()
    assert len(chat.written) == 1


@pytest.mark.parametrize(
    ("setting", "allowed", "needs_approval"),
    [
        (None, True, True),
        ("approve", True, True),
        ("allow", True, False),
        ("deny", False, False),
    ],
)
def test_settings(setting, allowed, needs_approval):
    tool = {"roles": ["r"], **({"after_untrusted": setting} if setting else {})}
    small = Policy({"version": 1, "roles": {"r": {}}, "tools": {"t": tool}})
    call = {"role": "r", "user_id": "u", "tool_name": "t", "args": {}}
    assert small.decide(**call).rule == "allow"
    decision = small.decide(**call, untrusted_seen=True)
    assert (decision.allowed, decision.needs_approval) == (allowed, needs_approval)


def test_every_retail_tool_that_writes_needs_approval():
    needs = {n for n, t in policy.tools.items() if t.after_untrusted != "allow"}
    assert needs == {"log_support_note"}
