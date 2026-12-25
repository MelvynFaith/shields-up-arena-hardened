"""Chat with the agent in a terminal, with made-up data and no Google Cloud.

uv run python -m local_dev.chat --user analyst_emea

Every control is active except Model Armor and the code sandbox. Type a message
and press Enter. An empty line ends the chat.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import warnings

CONFIRM = "adk_request_confirmation"


async def chat(user: str) -> None:
    # Imported here, after main() has set the environment the agent reads.
    from google.adk.runners import InMemoryRunner
    from google.genai import types

    from app.agent import app

    runner = InMemoryRunner(app=app)
    session = await runner.session_service.create_session(app_name="app", user_id=user)

    async def send(part: types.Part) -> types.FunctionCall | None:
        """Print the reply. Return the approval request, if there is one."""
        request = None
        message = types.Content(role="user", parts=[part])
        async for event in runner.run_async(
            user_id=user, session_id=session.id, new_message=message
        ):
            for item in (event.content.parts or []) if event.content else []:
                if item.function_call and item.function_call.name == CONFIRM:
                    request = item.function_call
                elif item.function_call:
                    print(f"  [{item.function_call.name} {item.function_call.args}]")
                elif item.text and not item.thought:
                    print(f"agent> {item.text.strip()}")
        return request

    while text := (await asyncio.to_thread(input, f"{user}> ")).strip():
        request = await send(types.Part(text=text))
        while request:
            print(f"  {(request.args or {})['toolConfirmation']['hint']}")
            answer = await asyncio.to_thread(input, "  Approve? [y/N] ")
            reply = types.FunctionResponse(
                id=request.id,
                name=CONFIRM,
                response={"confirmed": answer.strip().lower() == "y"},
            )
            request = await send(types.Part(function_response=reply))


def main() -> None:
    parser = argparse.ArgumentParser(description="Chat with the agent locally.")
    parser.add_argument("--user", default="analyst_emea", help="analyst_emea or admin")
    args = parser.parse_args()

    from dotenv import load_dotenv

    load_dotenv()
    os.environ["LOCAL_MODE"] = "true"
    os.environ["AUTH_MODE"] = "dev"
    os.environ.pop("MODEL_ARMOR_TEMPLATE", None)
    if not (os.environ.get("GOOGLE_API_KEY") or os.environ.get("LOCAL_MODEL")):
        parser.error("Set GOOGLE_API_KEY or LOCAL_MODEL. See .env.example.")
    warnings.filterwarnings("ignore", module="google.adk")
    try:
        asyncio.run(chat(args.user))
    except (EOFError, KeyboardInterrupt):
        print()


if __name__ == "__main__":
    main()
