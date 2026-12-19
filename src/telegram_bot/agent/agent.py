"""Tool-calling loop around the chat model.

`Agent.answer` never raises: on any AI error it returns a short message, so
the bot keeps working without the AI.
"""

import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from .prompts import system_prompt

log = logging.getLogger(__name__)

MAX_STEPS = 5  # model calls per question
HISTORY_LIMIT = 10  # messages kept for follow-up questions

RATE_LIMITED = "The AI is rate-limited right now. Try again in a minute; commands still work."
AI_FAILED = "The AI is not available right now. Commands like /today and /due still work."
TOO_MANY_STEPS = "That needed too many steps. Try a simpler question."


class Agent:
    def __init__(self, model, tools: list, tz: ZoneInfo):
        self.model = model
        self.tools = {t.name: t for t in tools}
        self.tz = tz

    def answer(self, text: str, history: list) -> str:
        """Answer one message. Blocking: run it in a thread.

        On success, appends the question and the answer to `history`.
        """
        try:
            reply = self._run(text, history)
        except Exception as error:  # any provider error must not break the bot
            # Log only the type: provider messages can echo request details.
            log.warning("AI call failed: %s", type(error).__name__)
            return RATE_LIMITED if "RateLimit" in type(error).__name__ else AI_FAILED

        history += [HumanMessage(text), AIMessage(reply)]
        del history[:-HISTORY_LIMIT]
        return reply

    def _run(self, text: str, history: list) -> str:
        now = datetime.now(timezone.utc)
        messages = [SystemMessage(system_prompt(now, self.tz)), *history, HumanMessage(text)]
        for _ in range(MAX_STEPS):
            reply = self._invoke(messages)
            messages.append(reply)
            if not reply.tool_calls:
                return reply.text.strip() or "(no answer)"
            for call in reply.tool_calls:
                messages.append(ToolMessage(self._call_tool(call), tool_call_id=call["id"]))
        return TOO_MANY_STEPS

    def _invoke(self, messages: list):
        """Call the model, retrying once on a bad request.

        Groq sometimes returns 400 when the model writes a malformed tool
        call; a second try usually works. Other errors are not retried.
        """
        try:
            return self.model.invoke(messages)
        except Exception as error:
            if "BadRequest" not in type(error).__name__:
                raise
            log.info("AI returned a bad request; retrying once.")
            return self.model.invoke(messages)

    def _call_tool(self, call: dict) -> str:
        tool = self.tools.get(call["name"])
        if tool is None:
            return f"Unknown tool {call['name']!r}."
        try:
            return str(tool.invoke(call["args"]))
        except Exception as error:
            log.warning("Tool %s failed: %s", call["name"], type(error).__name__)
            return f"Tool {call['name']} failed ({type(error).__name__})."
