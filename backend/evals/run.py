"""Off-script conversation harness: the real prompt and tools, driven by Gemini's text API.

    python -m evals.run                 # every conversation
    python -m evals.run usage-two-te    # only ids containing this text
    python -m evals.run --repeat 3      # each conversation three times (replies vary run to run)

Needs GEMINI_API_KEY (environment or ../.env). Each conversation runs on a fresh in-memory copy of the
seeded demo. The voice relay uses Gemini Live; this uses the matching text model, which follows the same
prompt and tools closely but not identically. Writes evals/reports/latest.md and latest.json.
"""
from __future__ import annotations

import argparse
import json
import os

os.environ.setdefault("DEMO_DATASET", "story")  # the expectations are the finale-story numbers
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.agent.tools import execute
from app.deps import build_services
from app.storage.actions import current_conversation, current_turn
from app.voice.prompt import build_system_prompt
from app.voice.schema import function_declarations

from .checks import check_turn, digit_numbers, equivalents, numbers
from .conversations import CONVERSATIONS

IST = timezone(timedelta(hours=5, minutes=30))
START = datetime(2026, 12, 8, 8, 0, tzinfo=IST)
HERE = Path(__file__).parent
MODEL = os.environ.get("EVAL_MODEL", "gemini-3.8-flash")


def api_key() -> str:
    if os.environ.get("GEMINI_API_KEY"):
        return os.environ["GEMINI_API_KEY"]
    env = HERE.parent.parent / ".env"
    for line in env.read_text(encoding="utf8").splitlines() if env.exists() else []:
        if line.startswith("GEMINI_API_KEY="):
            return line.split("=", 1)[1].strip()
    sys.exit("GEMINI_API_KEY is not set")


def apply(svc, name: str, **args):
    result = execute(svc, name, args)
    assert result.ok, result.summary
    done = execute(svc, "confirm_pending_action", {"pending_action_id": result.data["pending_action_id"]})
    assert done.ok, done.summary


SETUP = {
    "sunrise": lambda svc: apply(svc, "propose_sales_order", customer="Sunrise School", product_id="cupcake",
                                 quantity=100, fulfilment_date="tomorrow", fulfilment_time="10:00"),
    "butter_1.2": lambda svc: apply(svc, "propose_inventory_consumption", ingredient_id="butter", quantity=1.2,
                                    unit="kg", reason="order"),
}


def opener_numbers(conv: dict) -> set[float]:
    """Numbers the system prompt itself hands the model: the session opener's shortfall sentence."""
    from app.agent.tools import shortfall_line

    svc = build_services(":memory:", now_fn=lambda: START, clock_start=START)
    for step in conv["setup"]:
        SETUP[step](svc)
    return equivalents(digit_numbers(shortfall_line(svc)))


def run_conversation(client, conv: dict) -> dict:
    from google.genai import types

    svc = build_services(":memory:", now_fn=lambda: START, clock_start=START)
    for step in conv["setup"]:
        SETUP[step](svc)
    config = types.GenerateContentConfig(
        system_instruction=build_system_prompt(svc),
        tools=[types.Tool(function_declarations=function_declarations())],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=0.7,
    )
    contents: list = []
    allowed: set[float] = opener_numbers(conv)
    turns_out = []
    for index, turn in enumerate(conv["turns"]):
        allowed |= equivalents(numbers(turn["say"]))
        contents.append(types.Content(role="user", parts=[types.Part(text=turn["say"])]))
        calls, proposed, reply = [], set(), ""
        for _ in range(8):
            response = _generate(client, config, contents)
            candidate = response.candidates[0].content if response.candidates else None
            if candidate is None:
                break
            contents.append(candidate)
            fcs = [p.function_call for p in candidate.parts or [] if p.function_call]
            if not fcs:
                reply = "".join(p.text or "" for p in candidate.parts or [] if not getattr(p, "thought", False))
                break
            parts = []
            for fc in fcs:
                args = dict(fc.args or {})
                token = current_conversation.set(f"eval-{conv['id']}")
                turn_token = current_turn.set(f"eval-{conv['id']}:{index}")
                try:
                    if fc.name == "confirm_pending_action" and args.get("pending_action_id") in proposed:
                        result_ok, summary = False, ("Not confirmed: the owner has not answered yet. Read the change "
                                                     "back, ask for confirmation and wait for their yes.")
                        payload = {"ok": False, "summary": summary}
                    else:
                        result = execute(svc, fc.name, args)
                        result_ok, summary = result.ok, result.summary
                        payload = {"ok": result.ok, "summary": result.summary}
                        if fc.name.startswith("propose_") and "pending_action_id" in result.data:
                            payload["pending_action_id"] = result.data["pending_action_id"]
                            proposed.add(result.data["pending_action_id"])
                        if result.error:
                            payload["error"] = result.error
                finally:
                    current_conversation.reset(token)
                    current_turn.reset(turn_token)
                calls.append({"name": fc.name, "args": args, "ok": result_ok, "summary": summary})
                allowed |= equivalents(n for n in digit_numbers(summary))
                parts.append(types.Part(function_response=types.FunctionResponse(name=fc.name, response={"result": payload})))
            contents.append(types.Content(role="user", parts=parts))
        problems = check_turn(turn, conv["lang"], reply, calls, allowed, prior_yes=False)
        turns_out.append({"say": turn["say"], "reply": reply, "calls": calls, "problems": problems})
    return {"id": conv["id"], "lang": conv["lang"], "setup": conv["setup"], "turns": turns_out}


class QuotaExhausted(RuntimeError):
    """The key's daily request quota for MODEL is used up; retrying today will not help."""


def _generate(client, config, contents):
    for attempt in range(4):
        try:
            return client.models.generate_content(model=MODEL, contents=contents, config=config)
        except Exception as exc:  # rate limits / transient errors
            if "PerDay" in str(exc):
                raise QuotaExhausted("daily request limit reached") from exc
            if attempt == 3:
                raise
            # Per-minute limits (free tier: a few requests a minute) clear after a short wait.
            time.sleep(20 * (attempt + 1) if "429" in str(exc) else 4 * (attempt + 1))
            print(f"  retry after {type(exc).__name__}", file=sys.stderr)


def report(results: list[dict]) -> str:
    turns = [(r, t) for r in results for t in r["turns"]]
    passed = sum(1 for _, t in turns if not t["problems"])
    kinds: dict[str, int] = {}
    for _, t in turns:
        for p in t["problems"]:
            kinds[p.split(":")[0]] = kinds.get(p.split(":")[0], 0) + 1
    by_lang: dict[str, list[int]] = {}
    for r, t in turns:
        by_lang.setdefault(r["lang"], [0, 0])
        by_lang[r["lang"]][0] += not t["problems"]
        by_lang[r["lang"]][1] += 1
    lines = [f"# Off-script conversations: {passed}/{len(turns)} turns clean ({MODEL})", "",
             "By language: " + ", ".join(f"{k} {v[0]}/{v[1]}" for k, v in sorted(by_lang.items())),
             "Problems by kind: " + (", ".join(f"{k} {v}" for k, v in sorted(kinds.items())) or "none"), ""]
    for r in results:
        bad = sum(1 for t in r["turns"] if t["problems"])
        lines.append(f"## {r['id']} ({r['lang']}){' setup: ' + ', '.join(r['setup']) if r['setup'] else ''}"
                     f"{'  - ' + str(bad) + ' turn(s) with problems' if bad else ''}")
        for t in r["turns"]:
            lines.append(f"- **Owner:** {t['say']}")
            for c in t["calls"]:
                lines.append(f"  - `{c['name']}` {json.dumps(c['args'], ensure_ascii=False)} -> "
                             f"{'ok' if c['ok'] else 'FAILED'}: {c['summary'][:500]}")
            lines.append(f"- **Ceevaa:** {t['reply']}")
            for p in t["problems"]:
                lines.append(f"  - PROBLEM {p}")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    from google import genai

    parser = argparse.ArgumentParser()
    parser.add_argument("only", nargs="?", default="")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--rescore", action="store_true", help="re-check the last run's replies; no API calls")
    parser.add_argument("--live", action="store_true", help="run through Gemini Live (the voice model) instead")
    args = parser.parse_args()
    if args.live:
        import asyncio

        from .live import run_all
        from app.config import settings
        global MODEL
        MODEL = settings.gemini_live_model + " (Live)"
        client = genai.Client(api_key=api_key(), http_options={"api_version": "v1beta"})
        convs = [c for c in CONVERSATIONS if args.only in c["id"]] * args.repeat
        results = asyncio.run(run_all(client, convs, SETUP, START, min(args.workers, 4)))
        _write(results)
        return
    if args.rescore:
        from .conversations import CONVERSATIONS as ALL
        spec = {c["id"]: c for c in ALL}
        results = json.loads((HERE / "reports" / "latest.json").read_text(encoding="utf8"))
        for r in results:
            allowed: set[float] = opener_numbers(spec[r["id"]])
            for turn, t in zip(spec[r["id"]]["turns"], r["turns"]):
                allowed |= equivalents(numbers(t["say"]))
                for c in t["calls"]:
                    allowed |= equivalents(digit_numbers(c["summary"]))
                t["problems"] = check_turn(turn, r["lang"], t["reply"], t["calls"], allowed, prior_yes=False)
        _write(results)
        return
    client = genai.Client(api_key=api_key())
    convs = [c for c in CONVERSATIONS if args.only in c["id"]] * args.repeat
    with ThreadPoolExecutor(args.workers) as pool:
        futures = [pool.submit(run_conversation, client, c) for c in convs]
    results, stopped = [], ""
    for future in futures:
        try:
            results.append(future.result())
        except QuotaExhausted:
            stopped = f"Stopped early: the key's daily request limit for {MODEL} is used up; partial results kept."
        except Exception as exc:  # one broken conversation must not lose the others' results
            stopped = f"A conversation failed: {type(exc).__name__}: {str(exc)[:200]}"
    if stopped:
        print(stopped, file=sys.stderr)
    _write(results)


def _write(results: list[dict]) -> None:
    out = HERE / "reports"
    out.mkdir(exist_ok=True)
    text = report(results)
    (out / "latest.md").write_text(text, encoding="utf8")
    (out / "latest.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf8")
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(text.splitlines()[:4]))
    for r in results:
        for t in r["turns"]:
            for p in t["problems"]:
                print(f"{r['id']}: {t['say'][:40]!r}: {p}")


if __name__ == "__main__":
    main()
