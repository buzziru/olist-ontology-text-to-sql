"""다중 턴의 앞 대화를 LLM에 줄 메시지로 옮기고, IR이 가리키는 앞 결과를 찾아 붙인다."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from pydantic import BaseModel, TypeAdapter

from text_to_sql.aggregate import DIALECT
from text_to_sql.grouped import with_grouped
from text_to_sql.ir import IR, DimensionRef, FromResult, ResultFilter
from text_to_sql.llm import Message
from text_to_sql.ontology import Ontology
from text_to_sql.originals import compiled_with, with_originals
from text_to_sql.response import Answer, Response
from text_to_sql.schema_types import definition_of

ROWS_GIVEN = 10

_GUIDE = f"""\
이어지는 질문이다. 앞 질문과 응답, 결과를 보고 답한다.

- 응답 스키마와 지킬 것은 첫 질문과 같다. 앞 IR의 일부만 적지 않고 이 질문의 IR 전체를 새로 적는다.
- 이 질문이 바꾸지 않은 기간, 조건, 지표의 뜻, 보이는 단위와 반올림은 앞 질문에서 이어받아 적는다. 앞 IR의
  `filters`에 있던 조건은 새 지표를 더해도 `filters`에 두어 모든 지표에 건다. 다만 새 지표를 `split_by`로 다른 차원으로
  나누면, 바꾸기 전 차원의 조건은 `filters`에 두지 않고 지표마다 적는다. 되물어 사용자가 정한 뜻은 온톨로지에
  비슷한 규칙이 있어도 사용자가 정한 조건으로 적는다. 결과 표의 값은 단위를 바꾸거나 반올림하지 않은 것이다.
- 앞 결과에 값을 더해 달라고 하면("~도 보여줘") 앞의 지표를 모두 남기고 더한다.
- 결과는 앞의 {ROWS_GIVEN}행까지만 준다. "그 판매자들"처럼 앞 결과에 나온 대상을 모두 이어받으면 값을 옮겨 적지 않고
  `filters`에 `from_result`를 적는다. 앞 결과의 한 행을 가리키면("1위 카테고리") 그 값을 적는다.
- 앞 결과에 나온 기간들을 앞선 기간과 비교하거나(전월 대비, 전년 대비) 이동평균을 구하면 결과에 없는 기간의 값도 쓴다.
  이때는 `from_result` 대신 그 기간이 모두 드는 `time_range`로 구하고, 보일 기간의 값을 `having`에 `in`으로 적는다.
- 답의 기준이 질문에 없으면("이상한 판매자") 되묻는다. 원인이나 총평처럼 조회 하나로 답할 수 없는 것을 물으면 거절한다.

{definition_of(TypeAdapter(FromResult).json_schema(), "FromResult")}
"""


@dataclass(frozen=True)
class Result:
    """질문에 답한 결과 표. 행은 모두 담고, LLM에는 앞의 `ROWS_GIVEN`행만 준다. 합계는 `total`에 이름과 함께 따로
    둔다."""

    columns: list[str]
    rows: Sequence[tuple[object, ...]]
    total: tuple[str, tuple[object, ...]] | None = None


@dataclass(frozen=True)
class Turn:
    """앞에 주고받은 질문 하나. `text`는 채택한 응답을 LLM이 적은 그대로이고, 답이 아니면 `result`가 없다."""

    question: str
    text: str
    response: Response
    result: Result | None = None


def turn_of(
    question: str, text: str, response: Response, run: Callable[[str], Sequence[tuple[object, ...]]], ontology: Ontology,
    dialect: str = DIALECT,
) -> Turn:
    """주고받은 질문 하나. 답이면 IR을 컴파일해 실행한 결과를 붙인다. 행의 순서는 화면과 같고, 서버가 더한 분자와 분모는 뺀다."""
    if not isinstance(response, Answer):
        return Turn(question, text, response)
    filled = with_originals(response.ir, ontology)
    compiled = compiled_with(filled, response.ir, ontology)
    columns, rows = compiled.shown(filled.split(run(compiled.sql(dialect)))[0])
    if len(filled.ir.shown_metrics) > len(response.ir.shown_metrics):
        own = [*columns[:compiled.dimensions], *(metric.ref for metric in response.ir.shown_metrics)]
        places = [columns.index(name) for name in own]
        columns, rows = own, [tuple(row[place] for place in places) for row in rows]
    total = (compiled.total_name, rows.pop()[compiled.dimensions:]) if compiled.has_total and rows else None
    return Turn(question, text, response, Result(columns, rows, total))


def dialog_messages(system: str, question: str, before: Sequence[Turn]) -> list[Message]:
    """앞 대화를 고치지 않고 차례로 놓은 메시지. 앞부분이 턴마다 같아 캐시를 다시 읽는다."""
    messages = [Message("system", system)]
    given = ""
    for number, turn in enumerate(before, start=1):
        messages += [Message("user", given + turn.question), Message("assistant", turn.text)]
        shown = "" if turn.result is None else _shown(number, turn.result)
        given = f"{shown}{_GUIDE if number == 1 else ''}\n질문 {number + 1}: "
    return [*messages, Message("user", given + question)]


def _shown(number: int, result: Result) -> str:
    def line(values: Sequence[object]) -> str:
        return " | ".join("없음" if value is None else str(value) for value in values)

    rows = [line(row) for row in result.rows[:ROWS_GIVEN]]
    if result.total is not None:
        name, values = result.total
        rows.append(f"{name}: {line(values)}")
    count = f"전체 {len(result.rows)}행"
    if len(result.rows) > ROWS_GIVEN:
        count += f" 가운데 앞의 {ROWS_GIVEN}행"
    return "\n".join([f"질문 {number}의 결과({count})", " | ".join(result.columns), *rows, "", ""])


def resolve(ir: IR, before: Sequence[IR | None], ontology: Ontology) -> tuple[IR, list[str]]:
    """`from_result`마다 그것이 가리키는 앞 IR을 붙인 IR과, 붙이지 못한 까닭.

    `before`는 앞 질문마다 그 IR이고, 답이 아니었으면 None이다. 앞 IR의 `from_result`는 이미 붙인 것이어야 한다.
    """
    problems: list[str] = []

    def found(item: FromResult) -> FromResult | ResultFilter:
        source = before[item.turn - 1] if item.turn <= len(before) else None
        if source is None:
            answered = [str(number) for number, ir in enumerate(before, start=1) if ir is not None]
            problems.append(
                f"from_result: 질문 {item.turn}에는 결과가 없다. 결과가 있는 질문: {', '.join(answered) or '없음'}"
            )
            return item
        refs = {ref.ref: ref for ref in with_grouped(source.dimensions, ontology) if isinstance(ref, DimensionRef)}
        if item.column not in refs:
            problems.append(
                f"from_result: {item.column}은 질문 {item.turn}의 결과에서 대상을 고를 수 있는 열이 아니다. "
                f"고를 수 있는 열: {', '.join(refs) or '없음'}. 개체를 묶은 차원은 조건을 다시 적는다"
            )
            return item
        dimension = refs[item.column]
        partners = ontology.dimensions[dimension.id].group_with if dimension.id is not None else []
        return ResultFilter(
            kind="dimension", dimension=dimension, turn=item.turn, column=item.column, source=source,
            partners={name: ref for name, ref in refs.items() if ref.id in partners},
        )

    def swapped(node: object) -> object:
        match node:
            case FromResult():
                return found(node)
            case ResultFilter():
                return node
            case BaseModel():
                fields = {name: getattr(node, name) for name in type(node).model_fields}
                changed = {name: new for name, old in fields.items() if (new := swapped(old)) is not old}
                return node.model_copy(update=changed) if changed else node
            case list():
                items: list[object] = [swapped(item) for item in node]
                return items if any(new is not old for new, old in zip(items, node, strict=True)) else node
            case _:
                return node

    changed = swapped(ir)
    assert isinstance(changed, IR)
    return changed, problems


def resolve_response(response: Response, before: Sequence[Turn], ontology: Ontology) -> tuple[Response, list[str]]:
    if not isinstance(response, Answer):
        return response, []
    irs = [turn.response.ir if isinstance(turn.response, Answer) else None for turn in before]
    ir, problems = resolve(response.ir, irs, ontology)
    return response.model_copy(update={"ir": ir}), problems
