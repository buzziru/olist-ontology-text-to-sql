"""LLM이 IR 방식의 질문에서 받는 글 전체를 파일에 적는다. LLM은 부르지 않는다.

사용법: uv run python scripts/show_prompt.py <파일>
"""

import sys
from collections.abc import Sequence
from pathlib import Path

import duckdb
from pydantic import TypeAdapter

from text_to_sql.ask import ask
from text_to_sql.catalog import dimension_values, system_prompt
from text_to_sql.config import DB_PATH
from text_to_sql.dialog import Turn
from text_to_sql.llm import Message, Received, parse, system_with_schema
from text_to_sql.ontology import load_ontology
from text_to_sql.response import Rejection

REJECT = Rejection(kind="reject", missing=["<없는 것>"], reason="<까닭>")
BEFORE = Turn("<앞 질문>", REJECT.model_dump_json(), REJECT)


class Recorder:
    """받은 글을 적어 두고 늘 거절로 답한다."""

    def __init__(self) -> None:
        self.received = ""

    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> Received[T]:
        turns = [f"## {message.role}\n\n{message.content}" for message in messages if message.role != "system"]
        self.received = "\n\n".join([system_with_schema(messages, response_schema), *turns])
        return parse(REJECT.model_dump_json(), response_schema)


def main(path: Path) -> None:
    ontology = load_ontology()
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        system = system_prompt(ontology, dimension_values(con, ontology))
    llm = Recorder()
    ask("<질문>", system, llm, ontology, [BEFORE])
    path.write_text(llm.received, encoding="utf-8")
    print(f"{path}: {len(llm.received):,}자")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
