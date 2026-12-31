"""`web/src/examples/saved.json`의 화면을 저장된 LLM의 응답에서 지금 코드로 다시 그린다. LLM은 부르지 않는다.

사용법: uv run python scripts/redraw_examples.py
"""

import base64
import json
from collections.abc import Sequence
from typing import Any

import duckdb
from pydantic import TypeAdapter
from save_examples import SAVED

from text_to_sql.config import DB_PATH
from text_to_sql.llm import Message, Received, parse
from text_to_sql.ontology import load_ontology
from text_to_sql.screen import messages
from text_to_sql.service import local_service


class _Said:
    def __init__(self, text: str) -> None:
        self._text = text

    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> Received[T]:
        return parse(self._text, response_schema)


def main() -> None:
    examples: list[dict[str, Any]] = json.loads(SAVED.read_text())
    ontology = load_ontology()
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        for example in examples:
            question, reply = example["question"], example["reply"]
            [said] = json.loads(base64.urlsafe_b64decode(reply["dialog"].partition(".")[0] + "=="))
            redrawn = messages(local_service(con, ontology, _Said(said["text"]), b"key").react(question, None).reaction, "s")
            saved = reply["screen"][0]["createSurface"]
            now = json.loads(json.dumps(redrawn))[0]["createSurface"]["components"]
            print(question, "그대로" if saved["components"] == now else "바뀜")
            saved["components"] = now
    SAVED.write_text(json.dumps(examples, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    main()
