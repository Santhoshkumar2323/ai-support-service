import asyncio
import json
import os
from collections import namedtuple
from time import perf_counter
from dotenv import load_dotenv
from groq import AsyncGroq, APIConnectionError, APIStatusError
from backend.config import ROOT, load_config

LLMReply = namedtuple("LLMReply", "message calls input_tokens output_tokens duration_ms finish_reason")


class LLMError(RuntimeError):
    pass


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def parse_arguments(raw):
    try:
        value = json.loads(raw, object_pairs_hook=unique_object)
        if not isinstance(value, dict):
            raise ValueError("Expected object")
        json.dumps(value, allow_nan=False)
        return value
    except (ValueError, TypeError, RecursionError):
        raise LLMError("Invalid tool arguments") from None


def parse_reply(response, allowed, started):
    if not response.choices or response.choices[0].finish_reason not in ("stop", "tool_calls"):
        raise LLMError("Incomplete model response")
    choice = response.choices[0]
    message = choice.message
    assistant = message.model_dump(include={"role", "content", "tool_calls"}, exclude_none=True)
    raw = assistant.get("tool_calls", [])
    calls = [dict(id=c["id"], name=c["function"]["name"],
                  arguments=parse_arguments(c["function"]["arguments"])) for c in raw]
    if any(c["name"] not in allowed or not c["id"] for c in calls) or len(calls) > 1:
        raise LLMError("Invalid tool identity or parallel call")
    if bool(calls) != (choice.finish_reason == "tool_calls") or not (calls or (message.content or "").strip()):
        raise LLMError("Inconsistent model response")
    usage = response.usage
    return LLMReply(assistant, calls, usage.prompt_tokens if usage else None,
                    usage.completion_tokens if usage else None,
                    round((perf_counter() - started) * 1000), choice.finish_reason)


class LLM:
    def __init__(self, client=None, config=None):
        load_dotenv(ROOT / ".env")
        settings = (config or load_config()).llm
        self.model = settings.model
        self.temperature = settings.temperature
        self.timeout = settings.timeout
        self.max_tokens = settings.max_output_tokens
        self.retries = settings.max_retries
        self.client = client or AsyncGroq(
            api_key=os.environ["GROQ_API_KEY"], timeout=self.timeout, max_retries=self.retries)

    async def close(self):
        await self.client.close()

    async def complete(self, messages, tools=None, tool_choice="auto"):
        options = dict(model=self.model, messages=messages, temperature=self.temperature, max_completion_tokens=self.max_tokens)
        if tools:
            options.update(tools=tools, tool_choice=tool_choice, parallel_tool_calls=False)
        started = perf_counter()
        try:
            response = await asyncio.wait_for(self.client.chat.completions.create(**options), self.timeout)
        except (TimeoutError, APIConnectionError):
            raise LLMError("Model connection failed or timed out") from None
        except APIStatusError as exc:
            raise LLMError(f"Model API returned HTTP {exc.status_code}") from None
        return parse_reply(response, {t["function"]["name"] for t in tools or []}, started)