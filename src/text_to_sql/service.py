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
from pydantic import BaseModel

from text_to_sql.aggregate import DIALECT
from text_to_sql.ask import Reply, ask
from text_to_sql.catalog import dimension_values, system_prompt
from text_to_sql.compiler import Compiled, compile_ir
from text_to_sql.dialog import Turn, resolve_response, turn_of
from text_to_sql.execute import fetch_within
from text_to_sql.ir import IR
from text_to_sql.llm import LLM, InvalidResponse, StoppedEarly, parse
from text_to_sql.llm_http import APIFailed
from text_to_sql.ontology import Ontology
from text_to_sql.response import RESPONSE, Answer, Clarification, GlossaryTerm, Rejection, Response, response_problems
from text_to_sql.signed import InvalidDialog, Said, read_signed, sign
from text_to_sql.values import Grain

MAX_TURNS = 5
MAX_ROWS = 1000
MAX_SECONDS = 10

type Cell = str | int | float | bool | None

_log = logging.getLogger(__name__)


class Column(BaseModel):
    """`empty`는 이 열의 빈 값을 보일 이름이다. 데이터가 없는 기간의 행에 남은 빈 값에는 맞지 않는다.

    `grain`은 날짜를 묶은 단위이고 시간 차원에만 있다.
    """

    title: str
    kind: Literal["dimension", "metric"]
    empty: str | None = None
    grain: Grain | None = None


class Table(BaseModel):
    """`rows`는 앞의 `MAX_ROWS`행이고 `row_count`는 자르기 전의 행 수다. 합계는 `total`에 따로 둔다."""

    columns: list[Column]
    rows: list[list[Cell]]
    row_count: int
    total: list[Cell] | None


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


class Failed(BaseModel):
    """답을 만들지 못했다. `message`는 방문자에게 보일 안내다."""

    kind: Literal["failed"] = "failed"
    message: str


type Reaction = Answered | Clarified | Rejected | Failed


@dataclass
class Service:
    """`con`은 읽기 전용이고 `enable_external_access`를 끈 연결이어야 한다."""

    con: duckdb.DuckDBPyConnection
    ontology: Ontology
    llm: LLM
    key: bytes

    def __post_init__(self) -> None:
        self._system = system_prompt(self.ontology, dimension_values(self.con, self.ontology))

    def react(self, question: str, dialog: str | None) -> Reaction:
        """`dialog`는 앞 답에 든 것이다. 서버가 준 것이 아니면 `InvalidDialog`를 낸다."""
        said = read_signed(dialog, self.key) if dialog else []
        try:
            reply = ask(question, self._system, self.llm, self.ontology, self._turns(said))
            if reply.response is None:
                return Failed(message="질문을 조회로 옮기지 못했습니다. 다르게 물어봐 주세요.")
            said = [*said, Said(question=question, text=reply.raw)]
            return self._shown(reply, reply.response, sign(said, self.key) if len(said) < MAX_TURNS else None)
        except (StoppedEarly, APIFailed):
            _log.exception("LLM의 답을 받지 못함")
            return Failed(message="지금은 답을 받지 못했습니다. 잠시 뒤에 다시 물어봐 주세요.")
        except duckdb.InterruptException:
            return Failed(message=f"조회가 {MAX_SECONDS}초 안에 끝나지 않아 멈췄습니다. 기간이나 조건을 좁혀 물어봐 주세요.")
        except duckdb.Error:
            _log.exception("SQL을 실행하지 못함")
            return Failed(message="이 질문은 조회하지 못했습니다. 다르게 물어봐 주세요.")

    def _turns(self, said: Sequence[Said]) -> list[Turn]:
        turns: list[Turn] = []
        for item in said:
            try:
                response, problems = resolve_response(parse(item.text, RESPONSE).value, turns, self.ontology)
            except InvalidResponse as error:
                raise InvalidDialog("지금 스키마로 읽을 수 없는 응답이 있다") from error
            if problems or response_problems(response, self.ontology):
                raise InvalidDialog("지금 온톨로지와 맞지 않는 응답이 있다")
            turns.append(turn_of(item.question, item.text, response, self._run, self.ontology))
        return turns

    def _run(self, sql: str) -> list[tuple[object, ...]]:
        with self.con.cursor() as cursor:
            return fetch_within(cursor, sql, MAX_SECONDS)

    def _shown(self, reply: Reply[Response], response: Response, dialog: str | None) -> Reaction:
        match response:
            case Answer():
                compiled = compile_ir(response.ir, self.ontology)
                table = _table(compiled, self._run(compiled.sql()), response.ir)
                cut = f"결과가 {table.row_count:,}행이라 앞의 {MAX_ROWS:,}행만 보인다."
                return Answered(
                    dialog=dialog,
                    ir=json.loads(reply.text)["ir"],
                    sql=compiled.sql(),
                    table=table,
                    basis=compiled.basis,
                    conditions=compiled.conditions,
                    notes=[*([cut] if table.row_count > MAX_ROWS else []), *compiled.notes, *self._captions(compiled)],
                )
            case Clarification():
                return Clarified(dialog=dialog, terms=list(self._terms(response)))
            case Rejection():
                return Rejected(dialog=dialog, missing=response.missing, reason=response.reason)

    def _captions(self, compiled: Compiled) -> Iterator[str]:
        """값이 비어 뺀 대상과 가짓수에 넣지 않은 빈 값의 안내. 수가 0이면 내지 않는다."""
        for item in compiled.left_out:
            if count := self._count(item.query.sql(dialect=DIALECT)):
                yield f"{item.column}: {item.caption(count)}"
        for item in compiled.without_values:
            if count := self._count(item.query.sql(dialect=DIALECT)):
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


def _table(compiled: Compiled, found: Sequence[tuple[object, ...]], ir: IR) -> Table:
    names, _ = compiled.shown(found)
    titles, rows = compiled.displayed(found)
    keys = len(names) - len(compiled.column_displays(len(names)))
    grains = [getattr(dimension, "grain", None) for dimension in ir.dimensions]
    if len(grains) != keys:
        grains = [None] * keys
    columns = [
        Column(title=title, kind="dimension", empty=compiled.null_labels.get(name), grain=grains[place])
        if place < keys else Column(title=title, kind="metric")
        for place, (name, title) in enumerate(zip(names, titles, strict=True))
    ]
    cells = [[_cell(value) for value in row] for row in rows]
    total = cells.pop() if compiled.has_total and cells else None
    return Table(columns=columns, rows=cells[:MAX_ROWS], row_count=len(cells), total=total)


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
