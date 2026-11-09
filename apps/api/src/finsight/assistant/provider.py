"""Chat provider behind the single AI gate (NFR-AI-01): no client exists unless the server allows AI, a key is
configured and the owner switched AI on. The monthly token cap (shared with document extraction) is checked first.
Provider-swappable; tests and the UAT stack use a scripted provider that never touches the network."""

import json
from dataclasses import dataclass, field
from typing import Protocol

from sqlalchemy.orm import Session

from finsight.core.errors import Conflict


@dataclass
class ToolCall:
    name: str
    input: dict
    id: str | None = None


@dataclass
class Reply:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    model: str | None = None
    raw: list = field(default_factory=list)  # assistant content blocks, echoed back in a tool loop


class ChatProvider(Protocol):
    name: str

    def respond(self, system: str, messages: list[dict], tools: list[dict]) -> Reply: ...


class ClaudeChatProvider:
    name = "anthropic"

    def __init__(self, model: str):
        from finsight.settings import ai_provider

        self.client, self.model = ai_provider.client(timeout=60, max_retries=1), model  # CR-010: configured endpoint

    def respond(self, system: str, messages: list[dict], tools: list[dict]) -> Reply:
        import anthropic

        try:
            r = self.client.messages.create(
                model=self.model, max_tokens=2000, system=system, messages=messages, tools=tools
            )
        except anthropic.APIError as e:  # network / rate limit / server: nothing saved, the owner can retry
            raise Conflict(
                "ai_unavailable", "Claude couldn't be reached just now. Nothing was saved; try again."
            ) from e
        text = " ".join(b.text for b in r.content if b.type == "text").strip()
        calls = [ToolCall(b.name, dict(b.input), getattr(b, "id", None)) for b in r.content if b.type == "tool_use"]
        raw = [
            {"type": "text", "text": b.text}
            if b.type == "text"
            else {"type": "tool_use", "id": getattr(b, "id", None), "name": b.name, "input": dict(b.input)}
            if b.type == "tool_use"
            else b.model_dump(exclude_none=True)  # thinking blocks are echoed back unchanged in a tool loop
            for b in r.content
            if b.type in ("text", "tool_use", "thinking", "redacted_thinking")
        ]
        return Reply(text, calls, r.usage.input_tokens, r.usage.output_tokens, self.model, raw)


class ScriptedProvider:
    """Deterministic stand-in (tests / UAT). `script` maps a phrase in the owner's message to tool calls."""

    name = "scripted"

    def __init__(self, script: dict[str, list[dict]] | None = None):
        self.script = script or {}
        self.calls: list[dict] = []

    def respond(self, system: str, messages: list[dict], tools: list[dict]) -> Reply:
        last = messages[-1]["content"] if messages else ""
        self.calls.append({"system": system, "messages": messages})
        for phrase, calls in self.script.items():
            if phrase.lower() in last.lower():
                return Reply(
                    "Here's what I understood — please check each card.",
                    [ToolCall(**c) for c in calls],
                    120,
                    80,
                    "scripted",
                )
        return Reply("Could you tell me a bit more?", [], 60, 20, "scripted")


class AskScriptedProvider:
    """Deterministic multi-step stand-in for Ask (tests / UAT): `script[phrase]` is a list of steps; each step is a
    list of tool calls. The step taken = how many tool-result rounds have happened since the owner's message."""

    name = "scripted-ask"

    def __init__(self, script: dict[str, list[list[dict]]] | None = None):
        self.script = script or {}
        self.calls: list[dict] = []

    def respond(self, system: str, messages: list[dict], tools: list[dict]) -> Reply:
        self.calls.append(
            {
                "system": system,
                "messages": json.loads(json.dumps(messages, default=str)),
                "tools": [t["name"] for t in tools],
            }
        )
        last_owner = next(m for m in reversed(messages) if m["role"] == "user" and isinstance(m["content"], str))
        rounds = sum(
            1 for m in messages[messages.index(last_owner) :] if m["role"] == "user" and isinstance(m["content"], list)
        )
        for phrase, steps in self.script.items():
            if phrase.lower() in last_owner["content"].lower():
                step = steps[min(rounds, len(steps) - 1)]
                calls = [ToolCall(c["name"], c["input"], f"tu_{rounds}_{i}") for i, c in enumerate(step)]
                raw = [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.input} for c in calls]
                return Reply("", calls, 100, 50, "scripted", raw)
        return Reply(
            "I can't tell what you need — could you rephrase?",
            [],
            40,
            10,
            "scripted",
            [{"type": "text", "text": "I can't tell what you need — could you rephrase?"}],
        )


_test_provider: ChatProvider | None = None


def set_provider_for_tests(p: ChatProvider | None) -> None:
    global _test_provider
    _test_provider = p


def _uat_script() -> dict[str, list[dict]]:
    """UAT only (FINSIGHT_AI_FAKE_PROVIDER): fixed phrases → fixed drafts, so the browser test is deterministic."""
    return json.loads(
        """{
      "uat assistant setup": [
        {"name": "propose_account", "input": {"ref": "a1", "why": "uat", "kind": "bank", "nickname": "UAT Chat Bank",
          "last4": "7001", "opening_balance": "500.00", "opening_date": "2026-10-01"}},
        {"name": "propose_account", "input": {"ref": "a2", "why": "uat", "kind": "ewallet", "nickname": "UAT Chat TNG",
          "opening_balance": "0.00", "opening_date": "2026-10-01"}}],
      "uat assistant reload": [
        {"name": "propose_transaction", "input": {"ref": "t1", "why": "uat", "action": "ewallet_reload",
          "date": "2026-10-05", "amount": "50.00", "from_account": "a1", "to_account": "a2"}}]
    }"""
    )


def _uat_ask_script() -> dict[str, list[list[dict]]]:
    """UAT only: an offline multi-step Ask script (fixed phrases → tool calls → structured answer)."""
    return {
        "uat ask add wallet": [  # combined AI page: a draft made in Ask, confirmed by the owner in the same place
            [
                {
                    "name": "propose_account",
                    "input": {
                        "ref": "a1",
                        "why": "uat ask add wallet",
                        "kind": "cash",
                        "nickname": "UAT Ask Wallet",
                        "opening_balance": "25.00",
                        "opening_date": "2026-10-01",
                    },
                }
            ],
            [{"name": "answer", "input": {"interpretation": "I drafted the wallet — confirm it below to save it."}}],
        ],
        "uat ask balance": [
            [{"name": "get_position", "input": {}}],
            [
                {
                    "name": "answer",
                    "input": {
                        "facts": [
                            {"text": "Your spendable cash comes from Finsight's records.", "ref": "get_position"}
                        ],
                        "interpretation": "This is your recorded position; nothing was changed.",
                    },
                }
            ],
        ],
        "uat ask document": [
            [{"name": "read_document", "input": {"ref": "d1", "part": "summary"}}],
            [
                {
                    "name": "answer",
                    "input": {
                        "document_findings": [
                            {"text": "The attached statement was read on this machine.", "doc_ref": "d1"}
                        ],
                        "interpretation": "From your document — not verified by Finsight.",
                    },
                }
            ],
        ],
    }


def get_provider(db: Session, kind: str = "setup") -> ChatProvider:
    """The ONLY way to obtain a chat client. Refuses when AI is off or the monthly cap is used up."""
    from finsight.core.config import get_settings
    from finsight.imports.ai import ai_allowed, usage_this_month

    if not ai_allowed(db):
        raise Conflict("ai_disabled", "The assistant needs AI, which is turned off. Nothing was sent to Claude.")
    u = usage_this_month(db)
    if u["cap"] and u["tokens"] >= u["cap"]:
        raise Conflict("ai_cap_reached", "This month's AI token limit is used up. Nothing was sent to Claude.")
    if _test_provider is not None:
        return _test_provider
    s = get_settings()
    if s.ai_fake_provider:
        return AskScriptedProvider(_uat_ask_script()) if kind == "ask" else ScriptedProvider(_uat_script())
    from finsight.settings import ai_provider

    return ClaudeChatProvider(ai_provider.chat_model(db))
