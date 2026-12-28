"""측정한 답을 정답과 견주어 보인다. LLM은 부르지 않는다.

    uv run python scripts/show_answers.py <측정 파일>                  # 틀린 답마다 정답과 다른 칸
    uv run python scripts/show_answers.py <측정 파일> --ids D16 D26    # 고른 문항의 답 모두
    uv run python scripts/show_answers.py <측정 파일> --against <파일>  # 새로 맞거나 틀린 문항과, 새로 틀린 답
    uv run python scripts/show_answers.py <측정 파일> --regrade        # 지금 코드로 다시 채점해 결과가 바뀐 답

정답은 지금 평가셋에서 읽는다. `--regrade`는 저장된 응답을 받은 순서대로 `ask`에 다시 넣는다. 지금 코드가 저장된 것보다
더 물어야 하면 결과를 모르는 것으로 센다. 다시 물은 말이 그때와 달라도 응답은 그때의 것이다.
"""

import argparse
import json
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
from chained import Dialogs, dialog_of, first_questions
from eval_rows import Row, eval_rows, gold_turns
from evaluate import EVAL, grade_or_error, read_rows, turn_question
from pydantic import TypeAdapter, ValidationError

from text_to_sql.ask import ask
from text_to_sql.baseline import run_select
from text_to_sql.compare import ir_key
from text_to_sql.config import DB_PATH
from text_to_sql.evaluate import Question, Run
from text_to_sql.ir import IR
from text_to_sql.llm import InvalidResponse, Message, Received, StoppedEarly, parse
from text_to_sql.ontology import Ontology, load_ontology
from text_to_sql.response import Answer, Response

type Record = dict[str, Any]
type Json = dict[str, Json] | list[Json] | str | float | bool | None

_RESPONSE: TypeAdapter[Response] = TypeAdapter(Response)


def gold_rows(folder: Path) -> dict[str, Row]:
    """문항, 턴, 이어서 잰 대화의 첫 질문(`MD01-1`)을 id로 찾는다."""
    rows = {row["id"]: row for _, row in eval_rows(folder)}
    firsts = {f"{dialog_of(id_)}-1": row["before"][0] for id_, row in rows.items() if "before" in row}
    return firsts | rows


def differences(answer: IR, golds: Sequence[IR]) -> list[str]:
    """가장 가까운 정답과 다른 칸. 이름과 순서처럼 뜻이 같은 차이는 IR 일치와 같은 규칙으로 뺀다."""
    same = [gold for gold in golds if ir_key(gold) == ir_key(answer)]
    return min((_difference(answer, gold) for gold in same or golds), key=lambda lines: len("".join(lines)))


def _difference(answer: IR, gold: IR) -> list[str]:
    wanted, given = (_pruned(json.loads(ir_key(ir))) for ir in (gold, answer))
    return list(_differing(wanted, given)) or [
        "IR 일치",
        *(f"{side} order_by: {_text([order.model_dump(mode='json') for order in ir.order_by])}"
          for side, ir in (("정답", gold), ("답", answer)) if ir.order_by),
    ]


def _differing(wanted: Json, given: Json, path: str = "") -> Iterator[str]:
    """목록은 순서를 보지 않고 같은 것을 뺀다. 양쪽에 하나씩 남으면 그 안에서 다른 칸까지 들어간다."""
    if wanted == given:
        return
    if isinstance(wanted, dict) and isinstance(given, dict):
        for key in sorted(wanted.keys() | given.keys()):
            yield from _differing(wanted.get(key), given.get(key), f"{path}.{key}" if path else key)
        return
    if isinstance(wanted, list) and isinstance(given, list):
        missing = [part for part in wanted if part not in given]
        extra = [part for part in given if part not in wanted]
        if len(missing) == len(extra) == 1:
            yield from _differing(missing[0], extra[0], path)
            return
        if missing or extra:
            yield from (f"정답에만 {path}: {_text(part)}" for part in missing)
            yield from (f"답에만 {path}: {_text(part)}" for part in extra)
            return
    if wanted is not None:
        yield f"정답 {path}: {_text(wanted)}"
    if given is not None:
        yield f"답 {path}: {_text(given)}"


def _text(value: Json) -> str:
    return json.dumps(value, ensure_ascii=False)


def _pruned(value: Json) -> Json:
    if isinstance(value, dict):
        pruned = {key: _pruned(part) for key, part in value.items()}
        return {
            key: part for key, part in pruned.items()
            if part is not None and part != {} and part != [] and (part is not False or key == "value")
        }
    return [_pruned(part) for part in value] if isinstance(value, list) else value


def description(record: Record, gold: Row | None) -> list[str]:
    """답 하나가 정답과 어떻게 다른지."""
    lines = [f"기대 {record['expected']}, 받음 {record['got'] or '없음'}"]
    if record.get("display_right") is False:
        lines.append("질문이 정한 단위나 반올림을 따르지 않음")
    if record.get("stopped"):
        lines.append(f"멈춤: {record['stopped']}")
    attempts = record["attempts"]
    if record["got"] is None:
        lines += [f"걸린 것: {problem}" for attempt in attempts for problem in attempt["problems"]]
    if not attempts:
        return lines
    chosen = next((attempt for attempt in reversed(attempts) if not attempt["problems"]), attempts[-1])
    try:
        response = parse(chosen["text"], _RESPONSE).value
        golds = [IR.model_validate(raw) for raw in (gold or {}).get("ir", [])]
    except (InvalidResponse, ValidationError):
        return [*lines, f"답: {chosen['text']}"]
    if isinstance(response, Answer) and golds and record["expected"] == "normal":
        return lines + differences(response.ir, golds)
    return [*lines, f"답: {response.model_dump_json(exclude_defaults=True)}"]


def show(records: list[Record], golds: dict[str, Row]) -> None:
    """문항마다 질문을 한 번 적고, 다르게 틀린 답끼리 나눠 회차와 함께 보인다."""
    questions: dict[tuple[str, str, str], dict[tuple[str, ...], list[str]]] = defaultdict(lambda: defaultdict(list))
    for record in records:
        mark = f"{record['round']}회 {'맞음' if record['right'] else '틀림'}"
        lines = tuple(description(record, golds.get(record["id"])))
        questions[record["id"], record["method"], record["sentence"]][lines].append(mark)
    for (id_, method, sentence), answers in questions.items():
        print(f"\n## {id_} ({method}) {sentence}")
        for lines, marks in answers.items():
            print(f"- {', '.join(marks)}")
            print("\n".join(f"    {line}" for line in lines))


@dataclass(frozen=True)
class Change:
    """두 측정에 모두 있는 문항 하나의 맞은 횟수와 잰 횟수."""

    id: str
    before: tuple[int, int]
    after: tuple[int, int]

    @property
    def gain(self) -> float:
        return self.after[0] / self.after[1] - self.before[0] / self.before[1]

    def __str__(self) -> str:
        return f"{self.id} {self.before[0]}/{self.before[1]}→{self.after[0]}/{self.after[1]}"


def changes(records: list[Record], others: list[Record]) -> list[Change]:
    """`others`에서 `records`로 오며 맞은 비율이 달라진 문항. 방식과 문장이 같은 것끼리 견준다."""
    after, before = _counts(records), _counts(others)
    if not after.keys() & before.keys():
        raise SystemExit("두 측정에 함께 든 문항이 없다")
    found = [Change(key[1], before[key], after[key]) for key in after if key in before]
    return [change for change in found if change.gain]


def _counts(records: list[Record]) -> dict[tuple[str, str, str], tuple[int, int]]:
    rights: dict[tuple[str, str, str], list[bool]] = defaultdict(list)
    for record in records:
        rights[record["method"], record["id"], record["sentence"]].append(record["right"])
    return {key: (sum(found), len(found)) for key, found in rights.items()}


class Saved:
    """저장된 응답을 받은 순서대로 돌려준다. 다 돌려준 뒤에 더 물으면 `ran_out`을 켜고 멈춘 것으로 알린다."""

    def __init__(self, texts: Sequence[str]) -> None:
        self._texts = iter(texts)
        self.ran_out = False

    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> Received[T]:
        text = next(self._texts, None)
        if text is None:
            self.ran_out = True
            raise StoppedEarly("저장된 응답을 모두 썼다")
        return parse(text, response_schema)


def regraded(
    records: list[Record], golds: dict[str, Row], run: Run, ontology: Ontology
) -> Iterator[tuple[Record, Record | None]]:
    """IR 방식의 답마다 지금 코드로 다시 처리하고 채점한 기록. 지금 평가셋에 없는 문장이거나 응답이 모자라면 없다."""
    turns = [row for row in golds.values() if "before" in row]
    questions = {question.id: question for question in first_questions(turns)}
    dialogs = Dialogs()
    for record in sorted(records, key=lambda record: (record["round"], record["id"])):
        if record["method"] != "ir":
            continue
        id_, row = record["id"], golds.get(record["id"])
        if row is None or record["sentence"] not in row.get("sentences", [row.get("sentence")]):
            yield record, None
            continue
        if id_ not in questions:
            questions[id_] = turn_question(row, ontology) if "before" in row else Question.model_validate(row)
        try:
            before = (
                dialogs.before(record["round"], id_) if record.get("chained")
                else gold_turns(row.get("before", []), run, ontology)
            )
            if before is None:
                dialogs.add(record["round"], id_, record["sentence"], "", None, run, ontology)
                yield record, {**record, "right": False, "got": None, "attempts": []}
                continue
            saved = Saved([attempt["text"] for attempt in record["attempts"]])
            reply = ask(record["sentence"], "", saved, ontology, before)
        except (LookupError, StoppedEarly):
            yield record, None
            continue
        if saved.ran_out:
            yield record, None
            continue
        graded, failed = grade_or_error(questions[id_], reply.response, run, ontology)
        if record.get("chained"):
            dialogs.add(record["round"], id_, record["sentence"], reply.raw, reply.response, run, ontology)
        yield record, {
            **record,
            "expected": questions[id_].kind,
            "got": reply.response.kind if reply.response else None,
            "right": graded.result,
            "display_right": graded.display,
            "stopped": failed,
            "attempts": [{"text": attempt.text, "problems": attempt.problems} for attempt in reply.attempts],
        }


def main(path: Path, ids: list[str], against: Path | None, regrade: bool) -> None:
    golds = gold_rows(EVAL)
    records = read_rows([path])
    if unknown := set(ids) - {record["id"] for record in records}:
        raise SystemExit(f"측정에 없는 문항: {', '.join(sorted(unknown))}")
    if regrade:
        ontology = load_ontology()
        with duckdb.connect(str(DB_PATH), read_only=True, config={"enable_external_access": "false"}) as con:
            pairs = list(regraded(records, golds, lambda sql: run_select(con, sql), ontology))
        pairs = [(old, new) for old, new in pairs if not ids or old["id"] in ids]
        known = [(old, new) for old, new in pairs if new is not None]
        turned = [new for old, new in known if new["right"] != old["right"]]
        print(f"다시 채점한 답 {len(known)}: 맞음 {sum(old['right'] for old, _ in known)}"
              f" → {sum(new['right'] for _, new in known)}, 바뀜 {len(turned)}, 알 수 없음 {len(pairs) - len(known)}")
        return show(turned, golds)
    if ids:
        records = [record for record in records if record["id"] in ids]
    if against:
        found = changes(records, read_rows([against]))
        worse = [change for change in found if change.gain < 0]
        print("새로 맞음:", ", ".join(str(change) for change in found if change.gain > 0) or "없음")
        print("새로 틀림:", ", ".join(map(str, worse)) or "없음")
        records = [record for record in records if record["id"] in {change.id for change in worse}]
    print(f"맞음 {sum(record['right'] for record in records)}/{len(records)}")
    show([record for record in records if ids or not record["right"]], golds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path", type=Path)
    parser.add_argument("--ids", nargs="+", default=[])
    only = parser.add_mutually_exclusive_group()
    only.add_argument("--against", type=Path)
    only.add_argument("--regrade", action="store_true")
    args = parser.parse_args()
    main(args.path, args.ids, args.against, args.regrade)
