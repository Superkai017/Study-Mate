"""Tests for the agent loop with a scripted fake model (no real AI calls)."""

from zoneinfo import ZoneInfo

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool

from telegram_bot.agent import agent as agent_module
from telegram_bot.agent.agent import AI_FAILED, RATE_LIMITED, TOO_MANY_STEPS, Agent

TZ = ZoneInfo("Asia/Phnom_Penh")


class FakeModel:
    """Returns scripted replies in order and records what it was sent."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def invoke(self, messages):
        self.calls.append(list(messages))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class BadRequestError(Exception):
    """Same class name as the Groq SDK's error."""


class RateLimitError(Exception):
    """Same class name as the Groq SDK's error."""


@tool
def echo(text: str) -> str:
    """Echo the text."""
    return f"echo: {text}"


@tool
def broken() -> str:
    """Always fails."""
    raise RuntimeError("boom")


def tool_call(name, args, call_id="c1"):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": call_id}])


def test_plain_answer_is_returned_and_kept_in_history():
    model = FakeModel([AIMessage("Hello!")])
    history = []
    reply = Agent(model, [echo], TZ).answer("hi", history)

    assert reply == "Hello!"
    assert [m.content for m in history] == ["hi", "Hello!"]
    sent = model.calls[0]
    assert isinstance(sent[0], SystemMessage) and "Asia/Phnom_Penh" in sent[0].content
    assert isinstance(sent[-1], HumanMessage)


def test_tool_result_is_sent_back_to_model():
    model = FakeModel([tool_call("echo", {"text": "x"}), AIMessage("Done")])
    reply = Agent(model, [echo], TZ).answer("use the tool", [])

    assert reply == "Done"
    tool_message = model.calls[1][-1]
    assert isinstance(tool_message, ToolMessage)
    assert tool_message.content == "echo: x"
    assert tool_message.tool_call_id == "c1"


def test_failing_and_unknown_tools_report_to_model_without_raising():
    model = FakeModel(
        [tool_call("broken", {}), tool_call("missing", {}, "c2"), AIMessage("Sorry")]
    )
    reply = Agent(model, [broken], TZ).answer("go", [])

    assert reply == "Sorry"
    assert "failed (RuntimeError)" in model.calls[1][-1].content
    assert "Unknown tool" in model.calls[2][-1].content


def test_rate_limit_gives_short_message_and_keeps_history_unchanged():
    history = []
    reply = Agent(FakeModel([RateLimitError("429")]), [], TZ).answer("hi", history)
    assert reply == RATE_LIMITED
    assert history == []


def test_other_ai_error_gives_short_message():
    reply = Agent(FakeModel([ConnectionError("down")]), [], TZ).answer("hi", [])
    assert reply == AI_FAILED


def test_step_limit_stops_endless_tool_calls(monkeypatch):
    monkeypatch.setattr(agent_module, "MAX_STEPS", 3)
    model = FakeModel([tool_call("echo", {"text": "again"})] * 3)
    reply = Agent(model, [echo], TZ).answer("loop", [])
    assert reply == TOO_MANY_STEPS
    assert len(model.calls) == 3


def test_history_is_trimmed(monkeypatch):
    monkeypatch.setattr(agent_module, "HISTORY_LIMIT", 4)
    history = []
    agent = Agent(FakeModel([AIMessage(f"a{i}") for i in range(3)]), [], TZ)
    for i in range(3):
        agent.answer(f"q{i}", history)
    assert [m.content for m in history] == ["q1", "a1", "q2", "a2"]


def test_bad_request_is_retried_once():
    model = FakeModel([BadRequestError("400"), AIMessage("Fine")])
    assert Agent(model, [], TZ).answer("hi", []) == "Fine"


def test_second_bad_request_gives_short_message():
    model = FakeModel([BadRequestError("400"), BadRequestError("400")])
    assert Agent(model, [], TZ).answer("hi", []) == AI_FAILED
