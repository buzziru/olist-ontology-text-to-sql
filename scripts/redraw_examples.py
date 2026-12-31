"""`web/src/examples/saved.json`의 화면을 저장된 LLM의 응답에서 지금 코드로 다시 그린다. LLM은 부르지 않는다.
표와 차트는 DuckDB에서 조회하고, SQL은 배포한 서버가 실행하는 BigQuery의 것을 적는다.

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
from text_to_sql.ir import IR
from text_to_sql.llm import Message, Received, parse
from text_to_sql.ontology import Ontology, load_ontology
from text_to_sql.originals import compiled_with, with_originals
from text_to_sql.screen import messages
from text_to_sql.service import Answered, local_service


class _Said:
    def __init__(self, text: str) -> None:
        self._text = text

    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> Received[T]:
        return parse(self._text, response_schema)


def redrawn(example: dict[str, Any], con: duckdb.DuckDBPyConnection, ontology: Ontology) -> list[dict[str, Any]]:
    """저장한 예시 하나를 지금 코드로 그린 화면의 컴포넌트."""
    [said] = json.loads(base64.urlsafe_b64decode(example["reply"]["dialog"].partition(".")[0] + "=="))
    reaction = local_service(con, ontology, _Said(said["text"]), b"key").react(example["question"], None).reaction
    if isinstance(reaction, Answered):
        ir = IR.model_validate(reaction.ir)
        sql = compiled_with(with_originals(ir, ontology), ir, ontology).sql("bigquery")
        reaction = reaction.model_copy(update={"sql": sql})
    return json.loads(json.dumps(messages(reaction, "s")))[0]["createSurface"]["components"]


def main() -> None:
    examples: list[dict[str, Any]] = json.loads(SAVED.read_text())
    ontology = load_ontology()
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        for example in examples:
            saved = example["reply"]["screen"][0]["createSurface"]
            now = redrawn(example, con, ontology)
            print(example["question"], "그대로" if saved["components"] == now else "바뀜")
            saved["components"] = now
    SAVED.write_text(json.dumps(examples, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    main()
