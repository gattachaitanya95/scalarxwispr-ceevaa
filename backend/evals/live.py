"""The same conversations through Gemini Live, the model the owner actually hears.

Each owner turn is sent as text (as the app does for typed text and chips) with the app's own Live config;
the reply checked is Gemini's transcript of its spoken audio. Slower and dearer than the text run.
"""
from __future__ import annotations

import asyncio
from typing import Any

from app.agent.tools import execute
from app.config import settings
from app.deps import build_services
from app.storage.actions import current_conversation, current_turn
from app.voice.gemini_live import live_config
from app.voice.prompt import build_system_prompt

from .checks import check_turn, digit_numbers, equivalents, numbers

TURN_TIMEOUT = 60


async def run_live_conversation(client: Any, conv: dict, setup: dict, start) -> dict:
    from google.genai import types

    svc = build_services(":memory:", now_fn=lambda: start, clock_start=start)
    for step in conv["setup"]:
        setup[step](svc)
    allowed: set[float] = set()
    turns_out = []
    async with client.aio.live.connect(model=settings.gemini_live_model,
                                       config=live_config(svc, build_system_prompt(svc))) as session:
        for index, turn in enumerate(conv["turns"]):
            allowed |= equivalents(numbers(turn["say"]))
            await session.send_client_content(turns=types.Content(role="user", parts=[types.Part(text=turn["say"])]),
                                              turn_complete=True)
            calls: list[dict] = []
            proposed: set[str] = set()
            reply = ""

            async def collect() -> None:
                nonlocal reply
                pending_tool = False
                while True:
                    async for msg in session.receive():
                        if msg.tool_call:
                            pending_tool = True
                            responses = []
                            for fc in msg.tool_call.function_calls:
                                args = dict(fc.args or {})
                                token = current_conversation.set(f"eval-{conv['id']}")
                                turn_token = current_turn.set(f"eval-{conv['id']}:{index}")
                                try:
                                    if fc.name == "confirm_pending_action" and args.get("pending_action_id") in proposed:
                                        ok, summary, extra = False, ("Not confirmed: the owner has not answered yet. "
                                                                     "Read the change back and wait for their yes."), {}
                                    else:
                                        result = execute(svc, fc.name, args)
                                        ok, summary, extra = result.ok, result.summary, {}
                                        if fc.name.startswith("propose_") and "pending_action_id" in result.data:
                                            extra["pending_action_id"] = result.data["pending_action_id"]
                                            proposed.add(result.data["pending_action_id"])
                                finally:
                                    current_conversation.reset(token)
                                    current_turn.reset(turn_token)
                                calls.append({"name": fc.name, "args": args, "ok": ok, "summary": summary})
                                allowed.update(equivalents(digit_numbers(summary)))
                                responses.append(types.FunctionResponse(
                                    id=fc.id, name=fc.name, response={"result": {"ok": ok, "summary": summary, **extra}}))
                            await session.send_tool_response(function_responses=responses)
                        sc = msg.server_content
                        if sc and sc.output_transcription and sc.output_transcription.text:
                            reply += sc.output_transcription.text
                        if sc and sc.turn_complete and (reply.strip() or not pending_tool):
                            return

            try:
                await asyncio.wait_for(collect(), TURN_TIMEOUT)
            except asyncio.TimeoutError:
                reply = reply or ""
            reply = " ".join(reply.split())
            problems = check_turn(turn, conv["lang"], reply, calls, allowed, prior_yes=False)
            turns_out.append({"say": turn["say"], "reply": reply, "calls": calls, "problems": problems})
    return {"id": conv["id"], "lang": conv["lang"], "setup": conv["setup"], "turns": turns_out}


async def run_all(client: Any, convs: list[dict], setup: dict, start, workers: int) -> list[dict]:
    gate = asyncio.Semaphore(workers)

    async def one(conv: dict) -> dict:
        async with gate:
            for attempt in range(3):
                try:
                    return await run_live_conversation(client, conv, setup, start)
                except Exception as exc:  # transient connection errors
                    if attempt == 2:
                        return {"id": conv["id"], "lang": conv["lang"], "setup": conv["setup"],
                                "turns": [{"say": t["say"], "reply": "", "calls": [],
                                           "problems": [f"session: {type(exc).__name__}: {str(exc)[:120]}"]}
                                          for t in conv["turns"]]}
                    await asyncio.sleep(5)
        raise AssertionError("unreachable")

    return list(await asyncio.gather(*(one(c) for c in convs)))
