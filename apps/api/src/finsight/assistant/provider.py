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


@dataclass
class Reply:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    model: str | None = None


class ChatProvider(Protocol):
    name: str

    def respond(self, system: str, messages: list[dict], tools: list[dict]) -> Reply: ...


class ClaudeChatProvider:
    name = "anthropic"

    def __init__(self, api_key: str, model: str):
        import anthropic

        self.client, self.model = anthropic.Anthropic(api_key=api_key, max_retries=1, timeout=60), model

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
        calls = [ToolCall(b.name, dict(b.input)) for b in r.content if b.type == "tool_use"]
        return Reply(text, calls, r.usage.input_tokens, r.usage.output_tokens, self.model)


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


def get_provider(db: Session) -> ChatProvider:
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
        return ScriptedProvider(_uat_script())
    return ClaudeChatProvider(s.anthropic_api_key, s.ai_chat_model)
