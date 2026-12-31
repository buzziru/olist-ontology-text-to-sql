"""질문 하나를 받아 화면에 보일 답으로 만든다."""

import json
import logging
import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal

import duckdb
from pydantic import BaseModel, Field

from text_to_sql.adds_up import makes_whole
from text_to_sql.aggregate import ordered_names
from text_to_sql.ask import Reply, ask
from text_to_sql.bigquery_sql import sql_for
from text_to_sql.catalog import Values, dimension_values, system_prompt
from text_to_sql.compiler import Compiled
from text_to_sql.deadline import ends_within, seconds_left
from text_to_sql.dialog import Turn, resolve_response, turn_of
from text_to_sql.display import display_name
from text_to_sql.execute import Database, DuckDatabase, OverBudget, QueryFailed, TooSlow
from text_to_sql.folded import Folded, folded
from text_to_sql.grouped import grouped_names
from text_to_sql.ir import IR, Change, DimensionRef, ResultMetric
from text_to_sql.llm import LLM, InvalidResponse, StoppedEarly, parse
from text_to_sql.llm_http import APIFailed
from text_to_sql.ontology import Ontology, TimeDimension
from text_to_sql.originals import Filled, compiled_with, with_originals
from text_to_sql.periods import compared_periods, period_name
from text_to_sql.response import RESPONSE, Answer, Clarification, GlossaryTerm, Rejection, Response, response_problems
from text_to_sql.roles import Role, compared_with, has_mean, is_change, is_signed, is_step, parts_of, role_of
from text_to_sql.signed import InvalidDialog, Said, read_signed, sign
from text_to_sql.units import entity_unit, unit_of
from text_to_sql.values import Grain

MAX_TURNS = 5
MAX_ROWS = 1000
MAX_SECONDS = 15
ANSWER_SECONDS = 90
LATER = "지금은 답을 받지 못했습니다. 잠시 뒤에 다시 물어봐 주세요."
OVER_BUDGET = {
    "query": "이 질문은 읽을 데이터가 너무 많아 조회하지 않았습니다. 기간이나 조건을 좁혀 물어봐 주세요.",
    "daily": "오늘 쓸 수 있는 조회량을 모두 썼습니다. 예시 질문은 계속 볼 수 있습니다.",
}
NOT_RUN = "이 질문은 조회하지 못했습니다. 다르게 물어봐 주세요."

type Cell = str | int | float | bool | None

_log = logging.getLogger(__name__)


class Column(BaseModel):
    """`empty`는 이 열의 빈 값을 보일 이름이다. 데이터가 없는 기간의 행에 남은 빈 값에는 맞지 않는다.

    `grain`은 날짜를 묶은 단위이고 시간 차원에만 있다. `elapsed`는 경과 기간을 센 단위이고 경과 기간 차원에만 있다.
    `is_start`면 고객이나 판매자의 시작 시점이다.
    `dimension`은 온톨로지의 차원 id다. `names`는 구간이나 등급처럼 순서가 정해진 값의 이름을 그 순서로 적은 것이다.
    `tied`는 늘 함께 나누는 열(도시와 그 주, 짝의 두 값)에 똑같이 적는 이름이다.
    `is_ratio`면 값이 1을 전체로 본 비율이다. `role`은 이 열이 지표 열 `of`의
    비교 기간 값, 증감, 누적이라는 뜻이다. `of`는 `columns`에서의 위치다. `makes_whole`이면 모든 행을 더한 값이 전체의
    값이고, `is_change`면 그 값이 비교 기간보다 늘거나 준 양이다. `is_signed`는
    증감률까지 넣어, 부호가 늘고 준 것을 나타낸다는 뜻이다. `has_mean`이면 행끼리 평균한 값도 뜻이 있다.
    `asked`는 질문이 결과를 이 열로 정렬한 방향이다. `compared`는 나란히 견줄 두 값의 위치이고 뒤의 것이 기준이다.
    `is_repeated`면 결과의 차원으로 나누지 않아 모든 행에서 같은 값이다(전국 평균).
    `periods`는 이 열이 견준 비교 기간과 이번 기간의 이름이고, 행마다 기간이 다르면 없다. `ranked`는 이 열이 매긴 순위의 값이 있는 열이다.
    `parts`는 이 열과 더하면 전체가 되는 열들의 위치다. `is_added`면 질문에 없어 서버가 더한 원값이다. `made_of`는 비율인
    이 열의 분자와 분모의 위치이고, 분자가 분모의 일부일 때만 있다. `full_marks`는 만점이 있는 점수의 만점이고, `is_step`이면
    다음 단계로 넘어간 비율이다.
    `zero_within`이 있으면 결과에 없는 차원 조합의 값은 0이다. 다만 여기 적힌 위치의 차원값이 같아
    분모를 함께 쓰는 행에 값이 하나도 없으면 빈 값이다.
    """

    title: str
    kind: Literal["dimension", "metric"]
    empty: str | None = None
    grain: Grain | None = None
    elapsed: str | None = None
    is_start: bool = False
    dimension: str | None = None
    names: Sequence[str] = ()
    tied: str | None = None
    is_ratio: bool = False
    role: Role | None = None
    of: int | None = None
    makes_whole: bool = False
    is_change: bool = False
    is_signed: bool = False
    has_mean: bool = False
    zero_within: tuple[int, ...] | None = None
    asked: Literal["asc", "desc"] | None = None
    compared: tuple[int, int] | None = None
    is_repeated: bool = False
    periods: tuple[str, str] | None = None
    ranked: int | None = None
    parts: tuple[int, ...] = ()
    is_added: bool = False
    made_of: tuple[int, int] | None = None
    full_marks: int | None = None
    is_step: bool = False


class Across(BaseModel):
    """열로 펼친 차원과, 칸에 든 지표. 이때 `Table.columns`의 지표 열마다 `by`의 값 하나를 이름으로 쓴다."""

    by: Column
    metric: Column


class Table(BaseModel):
    """`rows`는 앞의 `MAX_ROWS`행이고 `row_count`는 자르기 전의 행 수다. 합계는 `total`에 따로 두고
    그 이름이 `total_name`이다."""

    columns: list[Column]
    rows: list[list[Cell]]
    row_count: int
    total: list[Cell] | None
    total_name: str = "합계"
    across: Across | None = None


class _Reply(BaseModel):
    """`dialog`는 이어서 물을 때 그대로 돌려보낼 앞 대화다. 더 이어 물을 수 없으면 없다."""

    dialog: str | None


class Answered(_Reply):
    kind: Literal["answer"] = "answer"
    ir: dict[str, Any]
    sql: str
    table: Table
    basis: list[str]
    conditions: list[str]
    notes: list[str]


class TermToClarify(BaseModel):
    term: str
    question: str
    options: list[str]


class Clarified(_Reply):
    kind: Literal["clarify"] = "clarify"
    terms: list[TermToClarify]


class Rejected(_Reply):
    kind: Literal["reject"] = "reject"
    missing: list[str]
    reason: str


type Cause = Literal["no_ir", "llm", "slow", "budget", "sql", "bug", "dialog"]


class Failed(BaseModel):
    """답을 만들지 못했다. `message`는 방문자에게 보일 안내이고, `cause`는 화면에 보내지 않는다."""

    kind: Literal["failed"] = "failed"
    message: str
    cause: Cause = Field(exclude=True)


type Reaction = Answered | Clarified | Rejected | Failed


@dataclass(frozen=True)
class Handled:
    """질문 하나의 답과 그 답이 나온 앞 대화, LLM의 응답. 응답을 받지 못했으면 `reply`가 없다."""

    reaction: Reaction
    before: list[Said]
    reply: Reply[Response] | None = None


@dataclass
class Service:
    """`values`는 LLM에 알려 줄 차원의 값이다."""

    db: Database
    ontology: Ontology
    llm: LLM
    key: bytes
    values: Values

    def __post_init__(self) -> None:
        self._system = system_prompt(self.ontology, self.values)

    def react(self, question: str, dialog: str | None) -> Handled:
        """`dialog`는 앞 답에 든 것이다. `ANSWER_SECONDS`초 안에 답이나 실패 안내를 낸다."""
        with ends_within(ANSWER_SECONDS):
            return self._react(question, dialog)

    def _react(self, question: str, dialog: str | None) -> Handled:
        before: list[Said] = []
        reply: Reply[Response] | None = None

        def failed(cause: Cause, message: str) -> Handled:
            return Handled(Failed(cause=cause, message=message), before, reply)

        try:
            before = read_signed(dialog, self.key) if dialog else []
            turns = self._turns(before)
            with ends_within(seconds_left() - 2 * MAX_SECONDS):
                reply = ask(question, self._system, self.llm, self.ontology, turns)
            if reply.response is None:
                return failed("no_ir", "질문을 조회로 옮기지 못했습니다. 다르게 물어봐 주세요.")
            said = [*before, Said(question=question, text=reply.raw)]
            token = sign(said, self.key) if len(said) < MAX_TURNS else None
            return Handled(self._shown(reply, reply.response, token), before, reply)
        except InvalidDialog:
            return failed("dialog", "앞 대화를 이어갈 수 없습니다. 새로 물어봐 주세요.")
        except (StoppedEarly, APIFailed):
            _log.exception("LLM의 답을 받지 못함")
            return failed("llm", LATER)
        except TooSlow:
            _log.exception("조회가 시간을 넘김")
            if seconds_left() <= 0:
                return failed("slow", LATER)
            return failed(
                "slow", f"조회가 {MAX_SECONDS}초 안에 끝나지 않아 멈췄습니다. 기간이나 조건을 좁혀 물어봐 주세요.")
        except OverBudget as error:
            _log.exception("조회량의 상한을 넘음")
            return failed("budget", OVER_BUDGET[error.limit])
        except QueryFailed:
            _log.exception("SQL을 실행하지 못함")
            return failed("sql", NOT_RUN)
        except Exception:
            _log.exception("답을 만들다가 코드가 멈춤")
            return failed("bug", NOT_RUN)

    def _turns(self, said: Sequence[Said]) -> list[Turn]:
        turns: list[Turn] = []
        for item in said:
            try:
                response, problems = resolve_response(parse(item.text, RESPONSE).value, turns, self.ontology)
            except InvalidResponse as error:
                raise InvalidDialog("지금 스키마로 읽을 수 없는 응답이 있다") from error
            if problems or response_problems(response, self.ontology):
                raise InvalidDialog("지금 온톨로지와 맞지 않는 응답이 있다")
            try:
                turns.append(turn_of(item.question, item.text, response, self._run, self.ontology, self.db.dialect))
            except OverBudget:
                raise
            except Exception as error:
                _log.exception("앞 답을 다시 조회하지 못함")
                raise InvalidDialog("앞 답을 다시 조회하지 못했다") from error
        return turns

    def _run(self, sql: str) -> list[tuple[object, ...]]:
        if (left := seconds_left()) <= 0:
            raise TooSlow("정한 시간이 지났다")
        return self.db.fetch(sql, min(MAX_SECONDS, left))

    def _shown(self, reply: Reply[Response], response: Response, dialog: str | None) -> Reaction:
        match response:
            case Answer():
                filled = with_originals(response.ir, self.ontology)
                compiled = compiled_with(filled, response.ir, self.ontology)
                sql = compiled.sql(self.db.dialect)
                table, conditions, told = finished(self._run(sql), filled, compiled, self.ontology)
                cut = f"결과가 {table.row_count:,}행이라 앞의 {MAX_ROWS:,}행만 보인다."
                return Answered(
                    dialog=dialog,
                    ir=json.loads(reply.text)["ir"],
                    sql=sql,
                    table=table,
                    basis=compiled.basis,
                    conditions=conditions,
                    notes=[*([cut] if table.row_count > MAX_ROWS else []), *told, *compiled.notes, *self._captions(compiled)],
                )
            case Clarification():
                return Clarified(dialog=dialog, terms=list(self._terms(response)))
            case Rejection():
                return Rejected(dialog=dialog, missing=response.missing, reason=response.reason)

    def _captions(self, compiled: Compiled) -> Iterator[str]:
        """값이 비어 뺀 대상과 가짓수에 넣지 않은 빈 값의 안내. 수가 0이면 내지 않는다."""
        for item in compiled.left_out:
            if count := self._count(sql_for(item.query, self.db.dialect)):
                yield f"{item.column}: {item.caption(count)}"
        for item in compiled.without_values:
            if count := self._count(sql_for(item.query, self.db.dialect)):
                yield item.caption(count)

    def _count(self, sql: str) -> int:
        [(count,)] = self._run(sql)
        assert isinstance(count, int)
        return count

    def _terms(self, clarification: Clarification) -> Iterator[TermToClarify]:
        for item in clarification.terms:
            if isinstance(item, GlossaryTerm):
                listed = self.ontology.ambiguous_terms[item.term]
                options = [option.label for option in listed.options]
                yield TermToClarify(term=item.term, question=listed.question, options=options)
            else:
                yield TermToClarify(term=item.term, question=item.question, options=item.options)


def local_service(con: duckdb.DuckDBPyConnection, ontology: Ontology, llm: LLM, key: bytes) -> Service:
    """DuckDB에서 답하는 서비스. `con`은 읽기 전용이고 `enable_external_access`를 끈 연결이어야 한다."""
    return Service(DuckDatabase(con), ontology, llm, key, dimension_values(con, ontology))


def table_of(compiled: Compiled, found: Sequence[tuple[object, ...]], ir: IR, ontology: Ontology) -> Table:
    names, _ = compiled.shown(found)
    titles, rows = compiled.displayed(found)
    keys = len(names) - len(compiled.column_displays(len(names)))
    dimensions = [_dimension(name, compiled, ir, ontology) for name in compiled.columns[:compiled.dimensions]]
    across = None
    if compiled.spread is not None:
        by = dimensions.pop(compiled.spread.place)
        across = Across(by=by, metric=_metric(0, compiled, ir, ontology))
        metrics = [Column(title=title, kind="metric", is_ratio=across.metric.is_ratio) for title in titles[keys:]]
    else:
        metrics = [_metric(place, compiled, ir, ontology) for place in range(len(titles) - keys)]
    cells = [[_cell(value) for value in row] for row in rows]
    total = cells.pop() if compiled.has_total and cells else None
    return Table(
        columns=[*dimensions, *metrics], rows=cells[:MAX_ROWS], row_count=len(cells), total=total,
        total_name=compiled.total_name, across=across,
    )


def finished(
    fetched: Sequence[tuple[object, ...]], filled: Filled, compiled: Compiled, ontology: Ontology
) -> tuple[Table, list[str], list[str]]:
    """`compiled_with`의 SQL로 조회한 행으로 만든, 화면에 보일 표와 조건, 모든 행에 같은 분모를 알리는 말.

    더한 원값의 자리를 표시하고, 등급 번호를 값의 범위가 붙은 이름으로 바꾼다. 합계 행이 있으면 분모가 거기에
    이미 나오므로 알리지 않는다. 대상마다 같은 지표를 한 행에 늘어놓은 결과는 대상을 행으로 접는다.
    """
    rows, ranges = filled.split(fetched)
    ontology = filled.ontology
    table = table_of(compiled, rows, filled.ir, ontology)
    if filled.ir.spread is not None:
        return _with_size(table, fetched, filled, compiled), compiled.conditions, []
    told: list[str] = []
    places = {name: place for place, name in enumerate(compiled.columns)}
    for name in filled.added:
        table.columns[places[name]].is_added = True
    for name, (now, base) in filled.pairs.items():
        table.columns[places[name]].compared = places[now], places[base]
    for name, value in filled.ranked.items():
        table.columns[places[name]].ranked = places[value]
    for parts in filled.parts:
        if parts.is_within and not parts.is_same and parts.whole:
            table.columns[places[parts.ratio]].made_of = places[parts.part], places[parts.whole]
        elif parts.is_same and parts.whole and table.total is None:
            at = places[parts.whole]
            value = next((row[at] for row in table.rows if row[at] is not None), None)
            if value is not None:
                title = table.columns[places[parts.part]].title.partition("(단위: ")[0]
                told.append(f"전체 {title}: {_rounded(value)}{compiled.units[at - compiled.dimensions].name}")
    for grade in filled.ranges:
        ends, at, unit = ranges.get(grade.ref, {}), places[grade.ref], entity_unit(grade, ontology)
        if all(low == high for low, high in ends.values()):
            continue
        times, sign = (100, "%") if unit.is_ratio else (1, unit.name)
        names = {number: f"{number}등급 ({_rounded(low * times)}~{_rounded(high * times)}{sign})" for number, (low, high) in ends.items()}
        shown = {row[at] for row in table.rows}
        table.columns[at].names = [names[number] for number in sorted(names) if number in shown]
        for row in table.rows:
            row[at] = names.get(number) if isinstance(number := row[at], int) else number
    width = len(table.columns) - filled.asides
    table = table.model_copy(update={
        "columns": table.columns[:width], "rows": [row[:width] for row in table.rows],
        "total": table.total and table.total[:width],
    })
    if filled.asides or len(table.rows) != 1 or (fold := folded(filled.ir, filled.added, ontology)) is None:
        return table, compiled.conditions, told
    return _folded(table, fold, compiled), [*fold.conditions], told


def _with_size(table: Table, rows: Sequence[tuple[object, ...]], filled: Filled, compiled: Compiled) -> Table:
    """열로 펼친 표에서 행마다 하나인 분모를 차원 바로 뒤의 열로 놓은 표."""
    if filled.size is None or compiled.spread is None:
        return table
    keys, place = compiled.dimensions - 1, compiled.spread.place
    sizes: dict[tuple[Cell, ...], Cell] = {}
    for row in rows:
        key = tuple(_cell(value) for at, value in enumerate(row[:compiled.dimensions]) if at != place)
        sizes[key] = _cell(row[-1])
    [size] = filled.size.metrics
    column = Column(title=display_name(size.ref, unit_of(size, filled.ontology), None), kind="metric", is_added=True)
    return table.model_copy(update={
        "columns": [*table.columns[:keys], column, *table.columns[keys:]],
        "rows": [[*row[:keys], sizes.get(tuple(row[:keys])), *row[keys:]] for row in table.rows],
    })


def _folded(table: Table, fold: Folded, compiled: Compiled) -> Table:
    [row], first = table.rows, fold.rows[0]
    columns = [Column(title="구분", kind="dimension")]
    for title, place in zip(fold.titles, first, strict=True):
        old = table.columns[place]
        columns.append(Column(
            title=display_name(title, compiled.units[place], compiled.displays[place]), kind="metric",
            is_ratio=old.is_ratio, is_signed=old.is_signed, is_added=old.is_added, full_marks=old.full_marks,
            made_of=(first.index(old.made_of[0]) + 1, first.index(old.made_of[1]) + 1) if old.made_of else None,
            compared=(first.index(old.compared[0]) + 1, first.index(old.compared[1]) + 1)
            if old.compared and {*old.compared} <= {*first} else None,
        ))
    rows: list[list[Cell]] = [[name, *(row[place] for place in places)] for name, places in zip(fold.names, fold.rows, strict=True)]
    return Table(columns=columns, rows=rows, row_count=len(rows), total=None)


def _rounded(value: Cell) -> str:
    assert isinstance(value, int | float)
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:,.2f}".rstrip("0").rstrip(".")


def _dimension(name: str, compiled: Compiled, ir: IR, ontology: Ontology) -> Column:
    column = Column(title=compiled.titles[name], kind="dimension", empty=compiled.null_labels.get(name))
    groups = {ref.ref: grouped_names([ref.ref], ir.dimensions, ontology) for ref in ir.dimensions}
    column.tied = next((main for main, names in groups.items() if len(names) > 1 and name in names), None)
    ref = next((ref for ref in ir.dimensions if ref.ref == name), None)
    if ref is not None:
        column.names = ordered_names(ref)
    if isinstance(ref, DimensionRef) and ref.bins is None:
        column.grain = ref.grain
        column.elapsed = ref.elapsed.unit if ref.elapsed else None
        column.dimension = ref.id
        found = ontology.dimensions.get(ref.id) if ref.id else None
        column.is_start = isinstance(found, TimeDimension) and found.is_start
    return column


def _metric(place: int, compiled: Compiled, ir: IR, ontology: Ontology) -> Column:
    """제목에 단위가 이미 들어 있으면(`%`로 보인 비율) `is_ratio`가 아니다."""
    name, unit, display = compiled.columns[compiled.dimensions + place], compiled.units[place], compiled.displays[place]
    column = Column(
        title=display_name(compiled.titles[name], unit, display),
        kind="metric",
        is_ratio=unit.is_ratio and (display is None or display.unit is None),
        makes_whole=makes_whole(ir, place, ontology),
        is_change=is_change(ir, place),
        is_signed=is_signed(ir, place),
        has_mean=has_mean(ir, place, ontology),
        zero_within=compiled.zero_within[place],
        full_marks=unit.full_marks if display is None or display.unit is None else None,
        is_step=is_step(ir, place),
        is_repeated=bool(ir.dimensions) and not ir.shown_metrics[place].split(ir.dimensions),
    )
    related = role_of(ir, place)
    if related is not None:
        column.role, column.of = related[0], compiled.dimensions + related[1]
    if ir.order_by and ir.order_by[0].by == name:
        column.asked = ir.order_by[0].direction
    if periods := _periods(ir.shown_metrics[place], ir, ontology):
        column.periods = periods
    if pair := compared_with(ir, place, ontology):
        column.compared = compiled.dimensions + pair[0], compiled.dimensions + pair[1]
    column.parts = tuple(compiled.dimensions + at for at in parts_of(ir, place, ontology))
    return column


def _periods(metric: ResultMetric, ir: IR, ontology: Ontology) -> tuple[str, str] | None:
    match metric.calc:
        case [*_, Change() as change] if found := compared_periods(metric, change, ir, ontology):
            return period_name(found[0]), period_name(found[1])
        case _:
            return None


def _cell(value: object) -> Cell:
    match value:
        case Decimal():
            return float(value)
        case float() if not math.isfinite(value):
            return None
        case str() | int() | float() | None:
            return value
        case date():
            return value.isoformat()
        case _:
            raise TypeError(f"화면에 보일 줄 모르는 값: {type(value).__name__}")
