"""LLM의 응답을 평가셋의 정답으로 채점한다. 비교 규칙은 `eval/CLAUDE.md`에 있다."""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from text_to_sql.baseline import SqlAnswer
from text_to_sql.compare import Row, ir_key, same_answer
from text_to_sql.compiler import TOTAL, Compiled, compile_ir
from text_to_sql.grouped import with_grouped
from text_to_sql.ir import IR, Dimension, Display, EntityDimension, PairDimension
from text_to_sql.ontology import Ontology
from text_to_sql.response import Answer, Clarification, Rejection

type Run = Callable[[str], Sequence[Row]]
type Kind = Literal["normal", "ambiguous", "reject"]


class Question(BaseModel):
    """평가셋의 문항 가운데 채점에 쓰는 칸."""

    model_config = ConfigDict(extra="ignore")

    id: str
    sentences: list[str]
    difficulty: str
    kind: Kind
    ir: list[IR]
    sql: list[str]
    terms: list[list[str]] = []


@dataclass(frozen=True)
class Grade:
    """`result`는 답이 맞았는지, `ir`은 정답 IR과 같은지다. IR로 답할 문항이 아니거나 IR로 답하지 않으면 `ir`이 없다.

    `display`는 질문이 정한 단위와 반올림을 따랐는지이고, 질문이 정하지 않았으면 없다. 따르지 않은 답은 틀린 것이다.
    """

    result: bool
    ir: bool | None = None
    display: bool | None = None


def load_questions(path: Path) -> list[Question]:
    return [Question.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines()]


def grade(
    question: Question, response: Answer | SqlAnswer | Clarification | Rejection | None, run: Run, ontology: Ontology
) -> Grade:
    """`response`가 없으면 다시 받아도 검증을 통과하지 못한 것이고, 틀린 것으로 본다."""
    match question.kind, response:
        case "normal", Answer(ir=ir):
            right_ir = ir_key(ir) in {ir_key(gold) for gold in question.ir}
            compiled = compile_ir(ir, ontology)
            _, rows = compiled.shown(run(compiled.sql()))
            displayed = _follows_display(question, compiled, rows, run, ontology)
            return Grade(_is_right(question, rows, run, ontology) and displayed is not False, right_ir, displayed)
        case "normal", SqlAnswer(sql=sql):
            return Grade(_is_right(question, run(sql), run, ontology))
        case "ambiguous", Clarification():
            return Grade(_points_at([term.term for term in response.terms], question.terms))
        case "reject", Rejection():
            return Grade(True)
        case _:
            return Grade(False)


def confidence(right: float, total: int) -> tuple[float, float]:
    """맞힌 비율의 95% 신뢰구간(Wilson). 여러 번 쟀으면 `right`는 한 번에 맞힌 수의 평균이다."""
    z = 1.96
    rate, spread = right / total, z * z / total
    middle = (rate + spread / 2) / (1 + spread)
    half = z * math.sqrt(rate * (1 - rate) / total + spread / (4 * total)) / (1 + spread)
    return middle - half, middle + half


def _is_right(question: Question, rows: Sequence[Row], run: Run, ontology: Ontology) -> bool:
    """정답 IR이 없는 문항은 모든 열의 값을 견주고 행 순서는 보지 않는다."""
    if not question.ir:
        return any(same_answer(run(sql), rows, 0, blanks=_blanks(ontology)) for sql in question.sql)
    for ir, sql in zip(question.ir, question.sql, strict=True):
        if _matches(ir, run(sql), rows, ontology, in_order=True):
            return True
    return False


def _matches(
    ir: IR, expected: Sequence[Row], rows: Sequence[Row], ontology: Ontology, *, in_order: bool = False
) -> bool:
    spread = ir.spread.dimension if ir.spread else None
    dimensions = [ref for ref in with_grouped(ir.dimensions, ontology) if ref.ref != spread]
    ranges = [i for i, item in enumerate(dimensions) if _names_ranges(item)]
    order = _asked_order(ir, len(dimensions)) if in_order else []
    return same_answer(expected, rows, len(dimensions), order, ranges, _blanks(ontology))


def _blanks(ontology: Ontology) -> set[str]:
    return {TOTAL}.union(*(ontology.null_labels(id_) for id_ in ontology.dimensions))


def _follows_display(
    question: Question, compiled: Compiled, rows: Sequence[Row], run: Run, ontology: Ontology
) -> bool | None:
    """정답이 단위나 자릿수를 정한 열마다, 답에서 값이 같은 열도 그렇게 보이는지. 정답이 정하지 않았으면 `None`이다."""
    if not any(metric.display for ir in question.ir for metric in ir.shown_metrics):
        return None
    if not rows:
        return True
    given = _by_display(compiled, rows)
    for ir, sql in zip(question.ir, question.sql, strict=True):
        asked = _by_display(compile_ir(ir, ontology), run(sql))
        if all(
            display is None or any(
                _is_shown_as(display, shown) and _matches(ir, expected, actual, ontology) for shown, actual in given
            )
            for display, expected in asked
        ):
            return True
    return False


def _by_display(compiled: Compiled, rows: Sequence[Row]) -> list[tuple[Display | None, list[Row]]]:
    """지표 열마다 그 열의 표시와, 차원 열에 그 열만 붙인 행."""
    displays = compiled.column_displays(len(rows[0]))
    keys = len(rows[0]) - len(displays)
    return [(display, [(*row[:keys], row[keys + i]) for row in rows]) for i, display in enumerate(displays)]


def _is_shown_as(asked: Display, given: Display | None) -> bool:
    """정답이 비워 둔 자릿수는 보지 않는다. 답이 비워 둔 percent의 자릿수는 1이다."""
    return given is not None and given.unit == asked.unit and asked.decimals in (None, given.rounds_to)


def _names_ranges(ref: Dimension) -> bool:
    """구간의 이름을 답마다 달리 지을 수 있는 차원인지."""
    if isinstance(ref, PairDimension):
        return False
    return bool(ref.bins) or (isinstance(ref, EntityDimension) and isinstance(ref.top_percent, list) and not ref.labels)


def _asked_order(ir: IR, keys: int) -> list[int]:
    if ir.limit is not None:
        return []
    metrics = {metric.ref: keys + i for i, metric in enumerate(ir.shown_metrics)}
    return [metrics[order.by] for order in ir.order_by if order.by in metrics]


def _points_at(asked: Sequence[str], unclear: Sequence[Sequence[str]]) -> bool:
    def about(term: str, words: Sequence[str]) -> bool:
        return any("".join(word.split()) in "".join(term.split()) for word in words)

    return all(any(about(term, words) for term in asked) for words in unclear) and all(
        any(about(term, words) for words in unclear) for term in asked
    )
