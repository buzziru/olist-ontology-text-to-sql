"""평가셋 파일을 문항과 다중 턴의 턴으로 읽는다."""

import json
from pathlib import Path
from typing import Any

from text_to_sql.compiler import compile_ir
from text_to_sql.dialog import Result, Turn, resolve
from text_to_sql.evaluate import Run
from text_to_sql.ir import IR
from text_to_sql.ontology import Ontology
from text_to_sql.response import Answer, Clarification, GlossaryTerm, NewTerm, Response

type Row = dict[str, Any]


def read_sets(folder: Path) -> dict[str, list[Row]]:
    return {
        path.stem: [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        for path in sorted(folder.glob("*.jsonl"))
    }


def turns(dialogs: list[Row], questions: list[Row]) -> list[Row]:
    """턴마다 `MD01-2` 꼴의 id와, 앞 질문의 행을 차례로 담은 `before`를 붙인다. 첫 질문이 1이다.

    `first`가 다른 대화의 턴이면 그 앞 대화까지 잇는다. `given`이 있으면 그 IR을 `first`의 답으로 준다. `corrects`인
    턴의 정답은 따로 적지 않으면 `first`의 정답이다.
    """
    by_id = {row["id"]: row for row in questions}
    found = []
    for dialog in dialogs:
        first = by_id[dialog["first"]]
        before = [*first.get("before", []), {**first, "ir": [dialog["given"]]} if "given" in dialog else first]
        for number, written in enumerate(dialog["turns"], start=len(before) + 1):
            turn = {"ir": first["ir"], "sql": first["sql"], **written} if written.get("corrects") else written
            found.append({"id": f"{dialog['id']}-{number}", "needs": [], **turn, "before": list(before)})
            before.append(turn)
    return found


def gold_ir(raw: Row, before: list[Row], ontology: Ontology) -> IR:
    """정답 IR 하나. `from_result`에는 앞 질문의 첫째 정답 IR을 붙인다. 되물은 질문에는 결과가 없다."""
    irs: list[IR | None] = []
    for row in before:
        has_result = row["kind"] == "normal" and row["ir"]
        irs.append(_resolved(row["ir"][0], irs, ontology) if has_result else None)
    return _resolved(raw, irs, ontology)


def gold_turns(before: list[Row], run: Run, ontology: Ontology) -> list[Turn]:
    """채점할 턴의 앞 대화. 만드는 규칙은 `eval/CLAUDE.md`의 다중 턴 절에 있다."""
    found = []
    for number, row in enumerate(before):
        question = row["sentence"] if "sentence" in row else row["sentences"][0]
        if row["kind"] == "ambiguous":
            asked = _clarification(row, ontology)
            found.append(Turn(question, asked.model_dump_json(), asked))
            continue
        raw = row["ir"][0]
        text = json.dumps({"kind": "answer", "ir": raw}, ensure_ascii=False)
        answer = Answer(kind="answer", ir=gold_ir(raw, before[:number], ontology))
        found.append(turn_of(question, text, answer, run, ontology))
    return found


def turn_of(question: str, text: str, response: Response, run: Run, ontology: Ontology) -> Turn:
    """주고받은 질문 하나. 답이면 IR을 컴파일해 실행한 결과를 붙인다."""
    if not isinstance(response, Answer):
        return Turn(question, text, response)
    compiled = compile_ir(response.ir, ontology)
    return Turn(question, text, response, Result(*compiled.shown(run(compiled.sql()))))


def _clarification(row: Row, ontology: Ontology) -> Clarification:
    return Clarification(kind="clarify", terms=[
        GlossaryTerm(source="glossary", term=words[0]) if words[0] in ontology.ambiguous_terms
        else NewTerm(source="new", term=words[0], question=f"'{words[0]}'은 어떤 뜻인가요?", options=row["readings"])
        for words in row["terms"]
    ])


def _resolved(raw: Row, before: list[IR | None], ontology: Ontology) -> IR:
    ir, problems = resolve(IR.model_validate(raw), before, ontology)
    if problems:
        raise ValueError("\n".join(problems))
    return ir


def eval_rows(folder: Path) -> list[tuple[str, Row]]:
    """`folder`의 문항과 `dialogs/`의 턴을 읽어, 온 파일의 이름과 함께 낸다."""
    sets, dialogs = read_sets(folder), read_sets(folder / "dialogs")
    found = [(name, row) for name, rows in sets.items() for row in rows]
    for name, rows in dialogs.items():
        found += [(f"dialogs/{name}", turn) for turn in turns(rows, [row for _, row in found])]
    return found
