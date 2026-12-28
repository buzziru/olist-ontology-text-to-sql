"""LLM 제공자를 부르는 어댑터."""

import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from pydantic import BaseModel, TypeAdapter, ValidationError

from text_to_sql.llm_http import Endpoint
from text_to_sql.schema_types import type_definitions

type Effort = Literal["low", "medium", "high", "xhigh", "max"]


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class Received[T]:
    """LLM이 적은 글과, 그 글을 스키마로 읽은 값."""

    text: str
    value: T


class InvalidResponse(Exception):
    """받은 글이 응답 스키마와 맞지 않는다. `text`는 받은 글이고 `problems`는 어긋난 곳이다."""

    def __init__(self, text: str, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.text = text
        self.problems = problems


class StoppedEarly(Exception):
    """모델이 답을 마치지 않고 멈췄다."""


class LLM(Protocol):
    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> Received[T]:
        """메시지에 대한 답을 스키마의 모델로 받는다. 스키마와 맞지 않으면 `InvalidResponse`를 낸다."""
        ...


@dataclass(frozen=True)
class Price:
    """100만 토큰의 달러 가격."""

    input: float
    output: float
    cache_write: float
    cache_read: float


GEMMA = "google/gemma-4-31b-it"
HAIKU = "claude-haiku-5-5"

# Claude: https://platform.claude.com/docs/en/about-claude/pricing 의 프롬프트 10만 토큰 이하 가격
# Gemma: https://openrouter.ai/api/v1/models/google/gemma-4-31b-it/endpoints 의 PrimeIntellect(fp8) 가격
PRICES = {
    HAIKU: Price(input=0.10, output=0.50, cache_write=0.125, cache_read=0.01),
    "claude-sonnet-5-6": Price(input=2.00, output=10.00, cache_write=2.50, cache_read=0.10),
    GEMMA: Price(input=0.069, output=0.115, cache_write=0.069, cache_read=0.034),
}


@dataclass(frozen=True)
class Usage:
    input: int
    output: int
    cache_write: int
    cache_read: int

    def cost(self, price: Price) -> float:
        """이 호출의 달러 비용."""
        return (
            self.input * price.input
            + self.output * price.output
            + self.cache_write * price.cache_write
            + self.cache_read * price.cache_read
        ) / 1_000_000


class _ClaudeBlock(BaseModel):
    type: str
    text: str = ""


class _ClaudeUsage(BaseModel):
    input_tokens: int
    output_tokens: int
    cache_creation_input_tokens: int | None = None
    cache_read_input_tokens: int | None = None


class _ClaudeReply(BaseModel):
    content: list[_ClaudeBlock]
    stop_reason: str | None
    usage: _ClaudeUsage


@dataclass
class AnthropicLLM:
    """Claude API로 답을 받는다. 부를 때마다 쓴 토큰을 `calls`에 더한다. 이어지는 대화는 앞 대화까지 캐시한다.

    IR 스키마는 재귀라서 구조화 출력에 넣을 수 없다. 스키마를 시스템 프롬프트에 적고 받은 글을 검증한다.
    """

    endpoint: Endpoint
    model: str
    effort: Effort = "medium"
    max_tokens: int = 16_000
    calls: list[Usage] = field(default_factory=list)

    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> Received[T]:
        cached = {"cache_control": {"type": "ephemeral"}}
        turns: list[dict[str, object]] = [
            {"role": message.role, "content": message.content} for message in messages if message.role != "system"
        ]
        if len(turns) > 1:
            turns[-1] = {"role": "user", "content": [{"type": "text", "text": messages[-1].content, **cached}]}
        system = {"type": "text", "text": system_with_schema(messages, response_schema), **cached}
        body: dict[str, object] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "output_config": {"effort": self.effort},
            "system": [system],
            "messages": turns,
        }
        reply = self.endpoint.post(body, _ClaudeReply)
        usage = reply.usage
        self.calls.append(
            Usage(
                input=usage.input_tokens,
                output=usage.output_tokens,
                cache_write=usage.cache_creation_input_tokens or 0,
                cache_read=usage.cache_read_input_tokens or 0,
            )
        )
        if reply.stop_reason != "end_turn":
            raise StoppedEarly(f"stop_reason: {reply.stop_reason}")
        return parse("".join(block.text for block in reply.content if block.type == "text"), response_schema)


class _CachedTokens(BaseModel):
    cached_tokens: int | None = None


class _CompatibleUsage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    prompt_tokens_details: _CachedTokens | None = None


class _CompatibleMessage(BaseModel):
    content: str | None = None


class _Choice(BaseModel):
    finish_reason: str | None
    message: _CompatibleMessage


class _CompatibleReply(BaseModel):
    choices: tuple[_Choice]
    usage: _CompatibleUsage | None = None


@dataclass
class OpenAICompatibleLLM:
    """OpenAI 호환 API(OpenRouter, vLLM)로 답을 받는다. 부를 때마다 쓴 토큰을 `calls`에 더한다.

    `extra_body`에는 서버마다 다른 설정(OpenRouter의 `reasoning` 등)을 적는다.
    """

    endpoint: Endpoint
    model: str
    max_tokens: int = 16_000
    extra_body: dict[str, object] = field(default_factory=dict)
    calls: list[Usage] = field(default_factory=list)

    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> Received[T]:
        turns = [
            {"role": "system", "content": system_with_schema(messages, response_schema)},
            *({"role": message.role, "content": message.content} for message in messages if message.role != "system"),
        ]
        body = {"model": self.model, "messages": turns, "max_tokens": self.max_tokens, **self.extra_body}
        reply = self.endpoint.post(body, _CompatibleReply)
        if (usage := reply.usage) is not None:
            details = usage.prompt_tokens_details
            cached = (details.cached_tokens or 0) if details else 0
            self.calls.append(
                Usage(
                    input=usage.prompt_tokens - cached,
                    output=usage.completion_tokens,
                    cache_write=0,
                    cache_read=cached,
                )
            )
        [choice] = reply.choices
        if choice.finish_reason != "stop":
            raise StoppedEarly(f"finish_reason: {choice.finish_reason}")
        return parse(choice.message.content or "", response_schema)


def connect(model: str, effort: Effort = "medium") -> AnthropicLLM | OpenAICompatibleLLM:
    """`PRICES`에 있는 모델. Claude는 `ANTHROPIC_API_KEY`, Gemma는 `OPENROUTER_API` 환경 변수의 키로 부른다."""
    if model == GEMMA:
        return _gemma(os.environ["OPENROUTER_API"])
    claude = Endpoint(
        "https://api.anthropic.com/v1/messages", os.environ["ANTHROPIC_API_KEY"], {"anthropic-version": "2026-10-21"}
    )
    return AnthropicLLM(claude, model, effort)


def _gemma(api_key: str) -> OpenAICompatibleLLM:
    """OpenRouter의 Gemma 4 31B. 제공사마다 양자화와 가격이 달라 하나로 고정한다."""
    openrouter = Endpoint("https://openrouter.ai/api/v1/chat/completions", api_key)
    provider = {"only": ["PrimeIntellect"], "allow_fallbacks": False}
    return OpenAICompatibleLLM(openrouter, GEMMA, extra_body={"reasoning": {"enabled": True}, "provider": provider})


def system_with_schema[T](messages: Sequence[Message], response_schema: TypeAdapter[T]) -> str:
    schema = type_definitions(response_schema.json_schema())
    system = [message.content for message in messages if message.role == "system"]
    return "\n".join([*system, "## 응답 스키마\n", schema])


def parse[T](text: str, schema: TypeAdapter[T]) -> Received[T]:
    """글에 든 JSON 하나를 스키마로 읽는다. JSON 앞뒤의 글은 버린다."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise InvalidResponse(text, ["JSON이 없다"])
    try:
        return Received(text, schema.validate_json(text[start : end + 1]))
    except ValidationError as error:
        raise InvalidResponse(
            text, [f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in error.errors()]
        ) from error
