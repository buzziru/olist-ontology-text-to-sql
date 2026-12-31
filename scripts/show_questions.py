"""데모가 저장한 질문을 종류별로 세고, 질문마다 그때의 응답으로 답을 다시 만들어 보인다. LLM은 부르지 않는다.

    uv run python scripts/show_questions.py <deploy/questions.sh로 뽑은 파일>
    uv run python scripts/show_questions.py <파일> --kind failed      # answer, clarify, reject, failed 가운데 하나만
    uv run python scripts/show_questions.py <파일> --screens <파일>   # 화면에 그릴 메시지도 JSON으로 적기

두 파일에는 방문자가 쓴 글이 들어 있으므로 저장소에 올리지 않는다.

답은 지금 코드로 만든다. 그때의 답을 보려면 보인 커밋을 꺼내 돌린다.
"""

import argparse
import json
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from uuid import uuid4

import duckdb
from pydantic import TypeAdapter

from text_to_sql.config import DB_PATH
from text_to_sql.llm import Message, Received, parse
from text_to_sql.ontology import load_ontology
from text_to_sql.question_log import Entry
from text_to_sql.screen import drawn
from text_to_sql.service import Answered, Clarified, Failed, Handled, Rejected, Service, local_service
from text_to_sql.signed import sign

_KEY = b"replay"


class Replayed:
    """저장한 응답을 그대로 내는 LLM."""

    def __init__(self) -> None:
        self.text = ""

    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> Received[T]:
        return parse(self.text, response_schema)


def read(path: Path) -> list[Entry]:
    found = [row["document"]["fields"]["body"]["stringValue"] for row in json.loads(path.read_text()) if "document" in row]
    return [Entry.model_validate_json(body) for body in found]


type Again = tuple[Handled, list[dict[str, Any]]]


def replay(entry: Entry, service: Service, llm: Replayed) -> Again | None:
    """저장한 응답으로 다시 만든 답과 화면. 저장한 JSON이 없으면 없다."""
    if not entry.response:
        return None
    llm.text = entry.response
    return drawn(service.react(entry.question, sign(entry.before, _KEY) if entry.before else None), f"asked_{uuid4().hex}")


def show(entry: Entry, again: Again | None) -> None:
    cause = f" ({entry.cause})" if entry.cause else ""
    print(f"\n== {entry.at:%Y-%m-%d %H:%M} {entry.kind}{cause} {entry.seconds}초 {entry.commit[:7]}")
    for said in entry.before:
        print(f"앞 질문: {said.question}")
    print(f"질문: {entry.question}")
    if entry.response:
        print(f"응답: {entry.response}")
    for problem in entry.problems:
        print(f"걸린 것: {problem}")
    if again is None:
        print("다시 만들기: 저장한 JSON이 없다")
        return
    handled, screen = again
    match handled.reaction:
        case Answered() as answer:
            parts = [part["component"] for part in screen[0]["createSurface"]["components"]]
            shown = [part for part in parts if part not in ("Stack", "CodeBlock")]
            print(f"다시 만들기: {', '.join(shown)} {answer.table.row_count}행")
            print(f"조건: {' / '.join([*answer.basis, *answer.conditions])}")
        case Failed() as failed:
            print(f"다시 만들기: failed ({failed.cause})")
        case Clarified() | Rejected() as other:
            print(f"다시 만들기: {other.kind}")


def main() -> None:
    parser = argparse.ArgumentParser(description="저장한 질문 보기")
    parser.add_argument("file", type=Path)
    parser.add_argument("--kind", choices=["answer", "clarify", "reject", "failed"])
    parser.add_argument("--screens", type=Path)
    args = parser.parse_args()
    entries = read(args.file)
    counts = Counter(f"{entry.kind}({entry.cause})" if entry.cause else entry.kind for entry in entries)
    print(f"질문 {len(entries)}개:", ", ".join(f"{kind} {count}" for kind, count in counts.most_common()))
    screens: list[dict[str, Any]] = []
    with duckdb.connect(DB_PATH, read_only=True, config={"enable_external_access": "false"}) as con:
        llm = Replayed()
        service = local_service(con, load_ontology(), llm, _KEY)
        for entry in entries:
            if args.kind in (None, entry.kind):
                again = replay(entry, service, llm)
                show(entry, again)
                if again is not None:
                    screens.append({"question": entry.question, "screen": again[1]})
    if args.screens:
        args.screens.write_text(json.dumps(screens, ensure_ascii=False))


if __name__ == "__main__":
    main()
