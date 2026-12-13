"""Gemini Live relay: browser audio <-> Gemini Live, with business tools executed server-side.

Browser -> server:  binary frames = 16 kHz mono PCM16 mic audio
                    {"type": "text", "text": ...}   typed message / tapped chip ("Haan")
                    {"type": "alert", "alert_id": N} speak this alert (it fired before the session opened)
                    {"type": "audio_end"}           mic paused
                    {"type": "end"}                 owner ended the conversation
Server -> browser:  binary frames = 24 kHz mono PCM16 speech
                    {"type": "session.ready" | "transcript" | "tool" | "interrupted" | "turn.complete"
                     | "error" | "session.ended", ...}

All tool calls run through the same validated registry as the keyless mode, so the model never
does arithmetic and every state change still needs propose -> explicit yes -> confirm.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from ..agent.tools import REGISTRY, ToolResult, execute
from ..config import settings
from ..storage.actions import current_conversation, current_turn
from ..storage.state import Conversation
from ..agent.time_words import language_guide, owner_language, spoken_form
from .romanize import needs_romanizing
from ..agent.number_words import words_to_digits as shown  # captions show digits; the voice still says words

if TYPE_CHECKING:
    from ..deps import Services

log = logging.getLogger("ceevaa.voice")

INPUT_MIME = "audio/pcm;rate=16000"
SendJson = Callable[[dict[str, Any]], Awaitable[None]]
SendBytes = Callable[[bytes], Awaitable[None]]
WRITE_TOOLS = {name for name, tool in REGISTRY.items() if tool.writes}


class LiveRelay:
    """Turns Gemini Live server messages into browser events, tool executions and conversation logs."""

    def __init__(self, svc: "Services", session: Any, conversation: Conversation,
                 send_json: SendJson, send_bytes: SendBytes,
                 on_change: Callable[[str], Awaitable[None]] | None = None,
                 romanize: Callable[[str], Awaitable[str]] | None = None, tool_batch_seconds: float = 0.0):
        self.svc = svc
        self.session = session
        self.conversation = conversation
        self.send_json = send_json
        self.send_bytes = send_bytes
        self.on_change = on_change
        self.romanize = romanize
        self.background: set[asyncio.Task] = set()
        self.turn = 0
        self.reply_audio = bytearray()  # only kept when VOICE_DEBUG_AUDIO is on
        self.owner_lang: str | None = None  # from the script of the owner's speech (te / hi / ta)
        self.evidence: list[dict[str, Any]] = []  # tool calls behind the reply being built ("Why this number?")
        self.owner_text = ""
        self.turn_confirms = 0  # changes confirmed in this turn: only the last one's picture is current
        self.assistant_text = ""
        self.previous_assistant = ""  # Ceevaa's last finished line: context for a misheard owner caption
        self.typed_text: str | None = None
        self.system_turn = False  # current turn was triggered by an injected alert, not the owner
        self.awaiting_reply = False  # a tool was called; Gemini speaks in a follow-up turn
        self.proposed_this_turn: set[str] = set()
        self.spoken_alerts: set[Any] = set()  # the owner has not had a chance to answer these yet
        # Tool calls that arrive within this window are answered together: answered one by one, Gemini spoke a
        # confirmation after each ("dono orders track" said three times). 0 = answer at once (tests).
        self.tool_batch_seconds = tool_batch_seconds
        self.pending_responses: list[Any] = []
        self.flush_task: asyncio.Task | None = None
        # A reply that repeats the previous one word for word, or speaks up while Ceevaa is still waiting for an
        # answer to her question, with nothing new from the owner since (words, typed text, an alert or a scanned
        # note), is unprompted: its audio is dropped and it is not saved.
        self.last_reply = ""
        self.new_since_reply = True
        self.suppressing = False

    # ---- browser -> Gemini ------------------------------------------------------------------
    async def send_audio(self, chunk: bytes) -> None:
        from google.genai import types  # imported lazily: keyless mode never loads the SDK

        await self.session.send_realtime_input(audio=types.Blob(data=chunk, mime_type=INPUT_MIME))

    async def send_audio_end(self) -> None:
        await self.session.send_realtime_input(audio_stream_end=True)

    async def send_text(self, text: str, system: bool = False) -> None:
        from google.genai import types

        self.new_since_reply = True  # typed words, a scanned note or an alert: a new reply is expected
        if system:
            self.system_turn = True
        else:
            self.typed_text = text
        await self.session.send_client_content(
            turns=types.Content(role="user", parts=[types.Part(text=text)]), turn_complete=True
        )

    def guided(self, facts: str) -> str:
        """Facts the model will retell, with the same guides as a tool result: the reply language first (the one
        the owner last spoke, whatever it is), then clock times and numbers worded by the engine."""
        lead = language_guide(self.owner_lang).strip()
        # Amounts and times are written out in the text itself (a note at the end asking for that was ignored).
        return ((lead + " ") if lead else "") + spoken_form(facts, self.owner_lang)

    async def inject_alert(self, alert: dict[str, Any]) -> None:
        # The same alert can arrive from the event hub and from the browser: speak it once.
        if alert.get("id") in self.spoken_alerts or alert.get("data", {}).get("told_in_reply"):
            return  # spoken already, or the reply that made the change already said it
        self.spoken_alerts.add(alert.get("id"))
        facts = alert.get("data", {}).get("message_en") or alert.get("message", "")
        await self.send_text(f"[SYSTEM ALERT] {self.guided(facts)} Tell the owner now, briefly, in the language they "
                             "were last using.", system=True)

    async def inject_document(self, doc_id: str, facts: str) -> None:
        """A scanned note finished extracting: Ceevaa reads it back and asks for the yes, by voice."""
        if doc_id in self.spoken_alerts:
            return
        self.spoken_alerts.add(doc_id)
        await self.send_text(f"[SCANNED NOTE] {self.guided(facts)} Read the order back to the owner briefly, in the language they "
                             "were last using; ask about anything marked CHECK; then call propose_order_from_note.",
                             system=True)

    # ---- Gemini -> browser ------------------------------------------------------------------
    async def handle(self, msg: Any) -> None:
        if getattr(msg, "tool_call", None):
            await self._handle_tool_call(msg.tool_call)
        sc = getattr(msg, "server_content", None)
        if sc is None:
            return
        if getattr(sc, "interrupted", False):
            await self.send_json({"type": "interrupted", "turn": self.turn})
        it = getattr(sc, "input_transcription", None)
        if it is not None and getattr(it, "text", None):
            self.owner_text += it.text
            self.new_since_reply = True
            if self.suppressing:  # the owner did speak (transcription can lag): let the real answer through
                self.suppressing = False
            await self.send_json({"type": "transcript", "role": "owner", "text": shown(self.owner_text.strip()),
                                  "final": False, "turn": self.turn})
        # The transcript is checked before the audio of the same message, so a duplicate's audio is dropped too.
        ot = getattr(sc, "output_transcription", None)
        if ot is not None and getattr(ot, "text", None):
            self.assistant_text += ot.text
            unprompted = (not self.new_since_reply and
                          (repeats(self.assistant_text, self.last_reply) or asked(self.last_reply)))
            if not self.suppressing and unprompted:
                # A word-for-word repeat, or speaking up while still waiting for an answer to her question with
                # nothing new heard (room noise or her own echo started a phantom turn): drop it.
                self.suppressing = True
                log.info("unprompted reply suppressed: %s", self.assistant_text[:120])
                await self.send_json({"type": "interrupted", "turn": self.turn})  # the browser drops what it queued
            if not self.suppressing:
                await self.send_json({"type": "transcript", "role": "assistant", "text": shown(self.assistant_text.strip()),
                                      "final": False, "turn": self.turn})
        model_turn = getattr(sc, "model_turn", None)
        if model_turn is not None:
            for part in getattr(model_turn, "parts", None) or []:
                inline = getattr(part, "inline_data", None)
                if inline is not None and getattr(inline, "data", None):
                    if self.suppressing:
                        continue
                    await self.send_bytes(inline.data)
                    if settings.voice_debug_audio:
                        self.reply_audio += inline.data
        if getattr(sc, "turn_complete", False):
            if self.awaiting_reply and not self.assistant_text.strip():
                # Gemini ends a turn right after a tool call and speaks in the next one:
                # keep it as ONE caption turn (owner words, tool chips, spoken reply together).
                return
            await self._finish_turn()

    async def _handle_tool_call(self, tool_call: Any) -> None:
        from google.genai import types

        responses = []
        changed = False
        # A tool call Gemini makes on its own is not new input: only the owner's words, typed text or a server
        # announcement license speaking again (seen live: it called a tool, then repeated its question verbatim).
        for fc in getattr(tool_call, "function_calls", None) or []:
            args = dict(fc.args or {})
            await self.send_json({"type": "tool", "name": fc.name, "status": "started", "args": args, "turn": self.turn})
            token = current_conversation.set(self.conversation.id)
            turn_token = current_turn.set(f"{self.conversation.id}:{id(self)}:{self.turn}")
            try:
                if fc.name == "confirm_pending_action" and args.get("pending_action_id") in self.proposed_this_turn:
                    # Enforced, not just prompted: a change proposed in this reply cannot be confirmed in it.
                    result = ToolResult(ok=False, summary="Not confirmed: the owner has not answered yet. "
                                        "Read the change back, ask for confirmation and wait for their yes.",
                                        error="awaiting_owner")
                else:
                    result = execute(self.svc, fc.name, args)
            finally:
                current_conversation.reset(token)
                current_turn.reset(turn_token)
            # Business data only (no keys or audio): lets a wrong spoken answer be traced to its tool result.
            log.info("tool %s %s -> ok=%s: %s", fc.name, args, result.ok, result.summary[:400])
            self.evidence.append(evidence_entry(fc.name, args, result))
            # The engine, not the model, words clock times in the owner's language.
            # The reply language is stated first: the guides' English numbers must not pull the reply into English.
            self.owner_lang = owner_language(self.owner_text or self.typed_text or "", self.owner_lang)
            summary = result.summary
            if fc.name == "confirm_pending_action" and result.ok:
                if self.turn_confirms:  # an earlier change this turn described a state that no longer exists
                    summary = ("FINAL STATE after every change confirmed this turn: the earlier results this turn "
                               "are out of date. Say each change once, then only the SAY FIRST below. " + summary)
                self.turn_confirms += 1
            payload: dict[str, Any] = {"ok": result.ok,
                                       # The language line leads: at the end of a long result it was missed.
                                       "summary": self.guided(summary)}
            # Only propose_* creates a proposal; confirm/cancel results also carry the id but RESOLVE it.
            if fc.name.startswith("propose_") and "pending_action_id" in result.data:
                payload["pending_action_id"] = result.data["pending_action_id"]
                self.proposed_this_turn.add(result.data["pending_action_id"])
            resolved = None
            if result.ok and fc.name in ("confirm_pending_action", "cancel_pending_action"):
                cancelled = fc.name == "cancel_pending_action"
                if not cancelled or result.data.get("cancelled"):
                    resolved = {"id": args.get("pending_action_id"), "status": "cancelled" if cancelled else "confirmed"}
            if result.error:
                payload["error"] = result.error
            changed = changed or (result.ok and (fc.name in WRITE_TOOLS or bool(result.data.get("refresh_screen"))))
            await self.send_json({"type": "tool", "name": fc.name, "status": "completed", "ok": result.ok,
                                  "summary": result.summary, "pending_action_id": payload.get("pending_action_id"),
                                  "resolved": resolved, "source_refs": result.source_refs, "turn": self.turn})
            responses.append(types.FunctionResponse(id=fc.id, name=fc.name, response={"result": payload}))
        if responses:
            self.awaiting_reply = True
            self.pending_responses.extend(responses)
            if self.tool_batch_seconds <= 0:
                await self._flush_tools()
            else:
                if self.flush_task is not None:
                    self.flush_task.cancel()
                self.flush_task = asyncio.create_task(self._flush_tools(self.tool_batch_seconds))
        if changed and self.on_change:
            await self.on_change("voice_tool")

    async def _flush_tools(self, delay: float = 0.0) -> None:
        """Answer every tool call collected so far in one response, so Gemini replies once."""
        if delay:
            try:
                await asyncio.sleep(delay)
            except asyncio.CancelledError:
                return  # a later tool call arrived: it sends them all
        responses, self.pending_responses = self.pending_responses, []
        if responses:
            await self.session.send_tool_response(function_responses=responses)

    async def _finish_turn(self) -> None:
        now = self.svc.clock.now()
        owner = (self.owner_text.strip() or (self.typed_text or "").strip())
        assistant = "" if self.suppressing else self.assistant_text.strip()
        owner_message_id = assistant_message_id = None
        if owner and not self.system_turn:
            owner_message_id = self.svc.messages.add(self.conversation.id, "owner", shown(owner), "voice", now)
            self.svc.conversations.touch(self.conversation.id, self.svc.clock.now_fn(), first_text=owner)
        if assistant:
            # Language is whatever the owner spoke (mirrored), so it is not labelled here.
            evidence, self.evidence = self.evidence, []
            assistant_message_id = self.svc.messages.add(
                self.conversation.id, "assistant", shown(assistant), "voice", now,
                source_refs=sorted({ref for e in evidence for ref in e["sources"]}), evidence=evidence)
            self.svc.conversations.touch(self.conversation.id, self.svc.clock.now_fn())
        if owner and not self.system_turn:
            await self.send_json({"type": "transcript", "role": "owner", "text": shown(owner), "final": True, "turn": self.turn})
        if assistant:
            await self.send_json({"type": "transcript", "role": "assistant", "text": shown(assistant), "final": True,
                                  "turn": self.turn, "evidence": evidence, "message_id": assistant_message_id})
        await self.send_json({"type": "turn.complete", "turn": self.turn})
        if self.romanize is not None:
            for role, message_id, text in (("owner", owner_message_id, owner),
                                           ("assistant", assistant_message_id, assistant)):
                # Any non-Latin script, for both: the owner speaks Indian languages or English, so e.g. "好"
                # for "haan" is a mishearing (owner field bug), and katakana in Ceevaa's line is a glitch.
                if message_id is not None and needs_romanizing(text, any_script=True):
                    context = self.previous_assistant if role == "owner" else None  # captured now, not when run
                    task = asyncio.create_task(self._romanize(role, message_id, text, self.turn, context))
                    self.background.add(task)
                    task.add_done_callback(self.background.discard)
        if assistant:
            self.previous_assistant = assistant
            self.last_reply = assistant
            self.new_since_reply = False
        self.suppressing = False
        if settings.voice_debug_audio and self.reply_audio:
            save_reply_audio(self.conversation.id, self.turn, bytes(self.reply_audio), assistant)
        self.reply_audio = bytearray()
        if owner or assistant:
            await self.svc.hub.publish({"type": "conversations.changed", "id": self.conversation.id})
        self.turn += 1
        self.owner_text = self.assistant_text = ""
        self.turn_confirms = 0
        self.typed_text = None
        self.system_turn = False
        self.awaiting_reply = False
        self.proposed_this_turn = set()


    async def _romanize(self, role: str, message_id: int, text: str, turn: int, context: str | None = None) -> None:
        """Off the voice path: Indian-script caption -> Roman letters, in the UI, log and title."""
        if role == "owner":
            roman = await self.romanize(text, True, context)  # type: ignore[misc]
        else:
            roman = await self.romanize(text, True)  # type: ignore[misc]
        roman = shown(roman)
        if roman == shown(text):
            return
        self.svc.messages.update_text(message_id, roman)
        if role == "owner":
            self.svc.conversations.retitle(self.conversation.id, text, roman)
        try:
            await self.send_json({"type": "transcript", "role": role, "text": roman, "final": True, "turn": turn})
        except Exception:  # the session closed meanwhile; the saved log already has the Roman text
            pass
        # Always announce it: browsers whose voice socket is gone reload the open conversation from the log.
        await self.svc.hub.publish({"type": "conversations.changed", "id": self.conversation.id, "captions": True})


def _plain(text: str) -> list[str]:
    return re.sub(r"[^\w\s]", " ", text.lower()).split()


def asked(previous: str) -> bool:
    """Ceevaa's last reply ended with a question: she is waiting for the owner's answer."""
    return previous.rstrip().rstrip('"\'”’').endswith(("?", "？"))


def repeats(current: str, previous: str, min_words: int = 4) -> bool:
    """True when the reply being spoken starts exactly like the previous one (at least min_words words)."""
    now, before = _plain(current), _plain(previous)
    if len(now) < min_words or len(now) > len(before):
        return False
    *whole, last = now  # a streaming caption can stop mid-word ("... ke Co")
    return before[:len(whole)] == whole and before[len(whole)].startswith(last)


def evidence_entry(name: str, args: dict[str, Any], result: ToolResult) -> dict[str, Any]:
    """What the evidence view shows for one tool call: the engine's facts and the data they came from."""
    return {"tool": name, "args": args, "ok": result.ok, "facts": result.summary, "sources": list(result.source_refs)}


def save_reply_audio(conversation_id: str, turn: int, pcm: bytes, text: str) -> None:
    """Debug only: Gemini's reply audio exactly as sent to the browser (24 kHz PCM16), newest 40 kept."""
    import wave
    from pathlib import Path

    folder = Path(settings.database_path).parent / "voice-debug"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%H%M%S")
    with wave.open(str(folder / f"{stamp}-{conversation_id[:8]}-t{turn}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(pcm)
    (folder / f"{stamp}-{conversation_id[:8]}-t{turn}.txt").write_text(text, encoding="utf8")
    for old in sorted(folder.glob("*.wav"))[:-40]:
        old.unlink(missing_ok=True)
        old.with_suffix(".txt").unlink(missing_ok=True)


def live_config(svc: "Services", system_prompt: str) -> Any:
    from google.genai import types

    from ..config import settings
    from .schema import function_declarations

    return types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=system_prompt,
        speech_config={"voice_config": {"prebuilt_voice_config": {"voice_name": settings.gemini_voice}}},
        input_audio_transcription={},
        output_audio_transcription={},
        tools=[{"function_declarations": function_declarations()}],
        # Need a clear voice to start a turn: fewer phantom turns from speaker echo and room noise.
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_LOW,
                end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_LOW,
                silence_duration_ms=700,
            )
        ),
        # Sliding-window compression lifts the 15-minute audio session limit.
        context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()),
    )


async def pump_gemini(relay: LiveRelay) -> None:
    """receive() ends at every turn boundary, so keep re-entering it for the whole session."""
    while True:
        async for msg in relay.session.receive():
            await relay.handle(msg)


async def pump_browser(relay: LiveRelay, receive: Callable[[], Awaitable[dict[str, Any]]]) -> str:
    while True:
        message = await receive()
        if message.get("type") == "websocket.disconnect":
            return "browser_closed"
        if message.get("bytes"):
            await relay.send_audio(message["bytes"])
            continue
        if message.get("text"):
            try:
                data = json.loads(message["text"])
            except json.JSONDecodeError:
                continue
            kind = data.get("type")
            if kind == "text" and str(data.get("text", "")).strip():
                await relay.send_text(str(data["text"])[:1000])
            elif kind == "alert":
                # Only the id comes from the browser; the text is the server's own alert record.
                alert = next((a for a in relay.svc.alerts.list() if a.id == data.get("alert_id")), None)
                if alert is not None:
                    await relay.inject_alert(alert.model_dump(mode="json"))
            elif kind == "document" and data.get("document_id"):
                # Only the id comes from the browser; the facts are the server's own record.
                from ..documents import service as documents
                try:
                    doc = documents.get(relay.svc, str(data["document_id"]))
                except Exception:  # unknown id: nothing to read
                    continue
                if doc.status in ("needs_review", "approved"):
                    await relay.inject_document(doc.id, documents.facts(relay.svc, doc))
            elif kind == "audio_end":
                await relay.send_audio_end()
            elif kind == "end":
                return "owner_ended"


async def pump_alerts(relay: LiveRelay, queue: asyncio.Queue) -> None:
    while True:
        event = await queue.get()
        if event.get("type") == "alert.created":
            await relay.inject_alert(event["alert"])
        elif event.get("type") == "document.ready":
            await relay.inject_document(event["document"]["id"], event.get("facts", ""))
