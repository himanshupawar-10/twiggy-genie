"""The only file that knows which AI provider is used."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol

from twiggy.config import settings

# Dollars per million tokens: input, cached input, output. OpenAI list prices, December 2026.
PRICES = {"gpt-5.4-mini": (0.75, 0.075, 4.50), "gpt-6-sol": (2.00, 0.20, 10.00)}


@dataclass
class Call:
    id: str
    name: str
    arguments: str


@dataclass
class Step:
    """One reply from the model: some text, some tool calls, or both."""

    text: str = ""
    calls: list[Call] = field(default_factory=list)
    items: list[dict] = field(default_factory=list)  # passed back as they are, so the model keeps its train of thought
    cost: float = 0.0
    tokens: int = 0


class LLM(Protocol):
    def stream(self, instructions: str, items: list[dict], tools: list[dict], cache_key: str
               ) -> AsyncIterator[str | Step]:
        """Yields pieces of text as they are written, then one final Step."""


class OpenAILLM:
    def __init__(self, model: str, price_as: str | None = None, effort: str = "low"):
        self.model, self.effort = model, effort
        self.price = PRICES.get(price_as or model)
        from openai import AsyncOpenAI  # a second to load, so only when Genie is used and not each time the server wakes

        self.client = AsyncOpenAI(base_url=settings().azure_openai_base_url, api_key=settings().azure_openai_api_key,
                                  timeout=45, max_retries=2)

    async def stream(self, instructions, items, tools, cache_key):
        step = Step()
        events = await self.client.responses.create(
            model=self.model, instructions=instructions, input=items, tools=tools, stream=True, store=False,
            reasoning={"effort": self.effort}, max_output_tokens=4000, prompt_cache_key=cache_key)
        async for event in events:
            if event.type == "response.output_text.delta":
                step.text += event.delta
                yield event.delta
            elif event.type == "response.output_item.done":
                step.items.append(event.item.model_dump(mode="json", by_alias=True, exclude_none=True))
                if event.item.type == "function_call":
                    step.calls.append(Call(event.item.call_id, event.item.name, event.item.arguments))
            elif event.type in ("response.completed", "response.incomplete") and event.response.usage:
                usage = event.response.usage
                cached = usage.input_tokens_details.cached_tokens
                step.tokens = usage.total_tokens
                if self.price:
                    fresh, reused, out = self.price
                    step.cost = ((usage.input_tokens - cached) * fresh + cached * reused
                                 + usage.output_tokens * out) / 1e6
            elif event.type == "response.failed":
                raise RuntimeError(f"The model failed: {event.response.error}")
        yield step


def available() -> bool:
    s = settings()
    return bool(s.azure_openai_api_key and s.azure_openai_base_url and (s.azure_deployment_sol or s.azure_deployment_mini))


@lru_cache
def default_llm() -> LLM | None:
    """The model the website uses, or None if no key is set. The larger one won our evals (see README)."""
    if not available():
        return None
    s = settings()
    if s.azure_deployment_sol:
        return OpenAILLM(s.azure_deployment_sol, price_as="gpt-6-sol")
    return OpenAILLM(s.azure_deployment_mini, price_as="gpt-5.4-mini")
