"""적어 둔 글로 답하는 LLM."""

from collections.abc import Sequence

from pydantic import TypeAdapter

from text_to_sql.llm import Message, Received, parse


class Scripted:
    """적어 둔 글을 차례로 내고, 받은 메시지를 남긴다."""

    def __init__(self, *texts: str) -> None:
        self.texts = list(texts)
        self.received: list[list[Message]] = []

    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> Received[T]:
        self.received.append(list(messages))
        return parse(self.texts.pop(0), response_schema)
