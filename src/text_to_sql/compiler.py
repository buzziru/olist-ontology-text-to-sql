"""`validate`를 통과한 IR을 SQL로 옮긴다. 옮기는 규칙은 `ontology/CLAUDE.md`에 있다."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from itertools import takewhile

from sqlglot import exp

from text_to_sql.adds_up import makes_whole
from text_to_sql.aggregate import (
    COLUMN_PLACE,
    DIALECT,
    HAS_ROWS,
    VALUE,
    aggregate,
    compare_value,
    days_between,
    days_meeting,
    elapsed_reached,
    empty_names,
    grouped_time,
    is_same_span,
    is_text,
    left_out,
    listed,
    median,
    named_numbers,
    ordered_names,
    ratio,
    turn_table,
    with_value,
    without_value,
)
from text_to_sql.bigquery_sql import sql_for
from text_to_sql.conditions import conditions_of, measured_title, titles_of
from text_to_sql.display import display_name, display_value
from text_to_sql.grouped import grouped_names, grouped_split, with_grouped
from text_to_sql.ir import (
    BLANK_IN_TOTALS,
    IR,
    Aggregated,
    Calc,
    Change,
    ColumnHaving,
    Dimension,
    DimensionFilter,
    DimensionHaving,
    DimensionRef,
    Display,
    Divide,
    Each,
    Elapsed,
    EntityDimension,
    Filter,
    HasGroup,
    Having,
    Measure,
    MetricRef,
    MetricUse,
    Minus,
    MovingAverage,
    PairDimension,
    PeriodUnit,
    Rank,
    ResultFilter,
    ResultMetric,
    RunningTotal,
    Share,
    Spread,
    Step,
    TimeRangeFilter,
    Top,
    ValueAggregate,
    compared_time,
    conditions_on,
    divisor_of,
)
from text_to_sql.joins import aggregation_of, filter_nodes, row_concept
from text_to_sql.notes import basis_of, notes_of
from text_to_sql.ontology import (
    ANALYSIS_START_DATE,
    AttributeRef,
    CategoryDimension,
    Ontology,
    RatioMetric,
    TimeDimension,
)
from text_to_sql.periods import moved_back, period_start, range_before, time_bounds
from text_to_sql.row_order import Place, in_order
from text_to_sql.units import Unit, counting, unit_of
from text_to_sql.validate import shown_total_problems
from text_to_sql.values import NO_DATA, Grain, Op, Scalar

_KEYS = "keys"
_STATE_OF = {"first_purchase_date": "customer_state", "seller_first_sale_date": "seller_state"}
_OBSERVED = "observed_keys"
_PERIOD = "__period"
_PLACE = "__place"
_SHOWN = "shown"
_IS_TOTAL = "__is_total"
TOTAL = "합계"
_IS_EMPTY = "__is_empty"


@dataclass(frozen=True)
class WithoutValue:
    """가짓수에 넣지 않은 빈 값. `query`는 값이 빈 `per` 개체의 수를 한 행으로 내고, `label`은 그 빈 값의 이름이다.

    결과에 나온 행이 아니라 조건에 맞는 전체에서 센다. `column`은 가짓수를 쓴 결과 열이고, `name`은 그 열의 이름이거나
    `divide`로 나눌 가짓수의 이름이다. `compile_ir`이 낸 것의 두 이름은 사용자에게 보일 제목이다. `change`가 있으면
    그 계산이 비교하는 기간에서 센 것이다. 두 기간은 겹칠 수 있어 수를 더하지 않는다.
    """

    column: str
    name: str
    label: str
    per: str
    change: Change | None
    query: exp.Select

    def caption(self, count: int) -> str:
        """결과 표 아래에 보일 문장. 0이면 보이지 않는다."""
        period = "비교하는 기간에서 " if self.change else ""
        counted = "" if self.name == self.column else f"{self.name}에서 "
        return (
            f"{self.column}: {counted}빈 값({self.label})은 세지 않았다. "
            f"{period}조건에 맞는 전체 {self.per} 가운데 {count:,}개가 여기에 해당한다."
        )


@dataclass(frozen=True)
class LeftOut:
    """값이 비어 결과에서 뺀 대상. 구간으로 나눈 차원과, IR의 `filters`나 `having`에 `is_not_null`을 적은 차원에서
    뺀다. `query`는 그 수를 한 행으로 낸다.

    `column`은 그 수를 센 지표 열이고, `compile_ir`이 낸 것은 사용자에게 보일 제목이다. 지표마다 조건이 달라 수가 다르면 지표마다 하나씩 있다.
    """

    column: str
    label: str
    per: str
    query: exp.Select

    def caption(self, count: int) -> str:
        """결과 표 아래에 보일 문장. 0이면 보이지 않는다."""
        return f"제외한 {self.per} 수: {count:,} ({self.label})"


@dataclass(frozen=True)
class SpreadColumn:
    """열로 놓을 차원의 결과 열 위치, 빈 값의 이름, 집계할 행이 없는 칸의 값.

    아직 오지 않은 달이 섞인 코호트 표는 집계할 행이 없는 달을 `query`가 이미 0으로 내므로 `missing`이 None이다.
    `shares_within`은 `missing`이 0일 때 비중의 분모를 함께 쓰는 칸끼리 값이 같은 차원의 위치다.
    """

    place: int
    null_label: str
    missing: int | None
    shares_within: tuple[int, ...] | None


@dataclass(frozen=True)
class Compiled:
    """`columns`는 IR이 결과 열을 가리키는 이름이고 앞의 `dimensions`개가 차원이다. `titles`는 그 이름마다 사용자에게
    보일 제목이다.

    `null_labels`는 빈 값이 NULL로 남는 차원 열과, 그 값을 보일 때 쓸 이름이다. 데이터가 없는 기간의 행에도 NULL이
    남지만 이 이름으로 부르지 않는다. `has_total`이면 마지막 행이 합계이고 그 이름이
    `total_name`이다. `places`는 질문이 순서를 정하지 않았을 때 차원 열마다의 순서이고, 정했으면 None이다.
    `zero_within`은 지표 열마다, 결과에 없는 차원 조합의 값이 0이면 비중의 분모를 함께 쓰는 차원의 위치이고 아니면
    None이다. 비중이 아니면 위치가 비어 있다.
    `basis`는 어떤 상태의 주문을 세었는지이고, `conditions`는 IR에 적힌 조건을 말로
    옮긴 것이다. 둘 다 결과마다 보인다. `notes`는 그 결과에서만 조심할 점을 알리는 안내다.
    `without_values`는 가짓수를 센 값마다 결과와 함께 알릴 빈 값의 수이고, 0이면
    알리지 않는다. `left_out`은 값이 비어 결과에서 뺀 대상이고 마찬가지로 0이면 알리지 않는다.
    `spread`가 있으면 `query`는 열로 펼치기 전의 행을 내고 마지막 열이 열의 순서다. 이 값이 NULL인 행은 열을
    만들지 않고 행만 남긴다. `shown`으로 펼친다.
    `units`는 지표 열마다 값을 재는 단위이고, `displays`는 질문이 정한 단위와 반올림이다.
    `shown`의 값은 바꾸지 않은 것이고 `displayed`가 바꾼다. 질문이 순서를 정하지 않은 행은 `leads`번째 지표로 놓는다.
    """

    query: exp.Select
    columns: list[str]
    titles: dict[str, str]
    dimensions: int
    null_labels: dict[str, str]
    has_total: bool
    total_name: str
    places: list[Place] | None
    zero_within: list[tuple[int, ...] | None]
    basis: list[str]
    conditions: list[str]
    notes: list[str]
    without_values: list[WithoutValue]
    left_out: list[LeftOut]
    displays: list[Display | None]
    units: list[Unit]
    spread: SpreadColumn | None = None
    leads: int = 0

    def displayed(self, rows: Sequence[tuple[object, ...]]) -> tuple[list[str], list[tuple[object, ...]]]:
        """`query`를 실행한 행을 질문이 정한 단위와 자릿수로 바꾼, 사용자에게 보일 열 이름과 행."""
        names, shown = self.shown(rows)
        named = len(names) if self.spread is None else self.dimensions - 1
        names = [*(self.titles[name] for name in names[:named]), *names[named:]]
        metrics = self.column_displays(len(names))
        keys = len(names) - len(metrics)
        displays = [*[None] * keys, *metrics]
        units = self.units * (len(metrics) // len(self.units))
        titles = [display_name(*column) for column in zip(names[keys:], units, metrics, strict=True)]
        return [*names[:keys], *titles], [
            tuple(display_value(value, item) for value, item in zip(row, displays, strict=True)) for row in shown
        ]

    def column_displays(self, width: int) -> list[Display | None]:
        """`shown`이 낸 `width`개 열 가운데 지표 열마다의 표시. 열로 펼치면 지표 하나가 여러 열이 된다."""
        return self.displays if self.spread is None else self.displays * (width - self.dimensions + 1)

    def shown(self, rows: Sequence[tuple[object, ...]]) -> tuple[list[str], list[tuple[object, ...]]]:
        """`query`를 실행한 행으로 만든 행과, IR이 가리키는 열 이름."""
        if self.spread is None:
            total = [rows[-1]] if self.has_total and rows else []
            return self.columns, [*self._in_order(rows[:len(rows) - len(total)], self.places), *total]
        place = self.spread.place
        placed = sorted((row for row in rows if row[-1] is not None), key=lambda row: int(str(row[-1])))
        values = list(dict.fromkeys(row[place] for row in placed))
        filled = {self._shared(row[:self.dimensions]) for row in rows if row[self.dimensions] is not None}
        cells: dict[tuple[object, ...], dict[object, object]] = {}
        for row in rows:
            kept = tuple(value for i, value in enumerate(row[:self.dimensions]) if i != place)
            cells.setdefault(kept, {})[row[place]] = row[self.dimensions]
        names = [name for i, name in enumerate(self.columns[:self.dimensions]) if i != place]
        names += [self.spread.null_label if value is None else str(value) for value in values]
        spread = [
            (*kept, *(
                found.get(value, self.spread.missing if self._shared((*kept[:place], value, *kept[place:])) in filled
                          else None)
                for value in values
            ))
            for kept, found in cells.items()
        ]
        places = self.places and [item for i, item in enumerate(self.places) if i != place]
        return names, self._in_order(spread, places)

    def _in_order(self, rows: Sequence[tuple[object, ...]], places: list[Place] | None) -> list[tuple[object, ...]]:
        if places is None:
            return list(rows)
        if self.spread is not None:
            return in_order(rows, places, sums_all=True, smallest_first=self.units[0].is_rank)
        keys = self.dimensions
        led = [(*row[:keys], row[keys + self.leads], *row[keys:]) for row in rows]
        ordered = in_order(led, places, sums_all=False, smallest_first=self.units[self.leads].is_rank)
        return [(*row[:keys], *row[keys + 1:]) for row in ordered]

    def _shared(self, values: Sequence[object]) -> tuple[object, ...]:
        """비중의 분모를 함께 쓰는 칸끼리 같은 값. 이 값의 칸이 모두 비었으면 분모가 0이다."""
        assert self.spread is not None
        return tuple(values[i] for i in self.spread.shares_within or ())

    def sql(self, dialect: str = DIALECT) -> str:
        return sql_for(self.query, dialect)


def _without_needless_total(ir: IR, ontology: Ontology) -> IR:
    """차원마다 값 하나만 남긴 결과는 한 행이라, 보이는 행의 합계가 그 행과 같으므로 뺀다."""
    fixed = {item.dimension for item in ir.having if isinstance(item, DimensionHaving) and item.op is Op.EQ}
    names = {ref.ref for ref in with_grouped(ir.dimensions, ontology)}
    return ir.model_copy(update={"totals": None}) if ir.totals == "shown" and names and names <= fixed else ir


def _picks_empty(item: DimensionFilter) -> bool:
    """수치 차원에서 빈 값을 고르는 조건인지. 수가 아닌 문자열은 빈 값의 이름이다."""
    named = any(isinstance(value, str) for value in listed(item.value))
    return item.op is Op.IS_NULL or (named and not item.op.is_negative)


def _drops_empty(item: Filter, ref: DimensionRef | EntityDimension) -> bool:
    return (
        isinstance(item, DimensionFilter) and isinstance(ref, DimensionRef)
        and item.op is Op.IS_NOT_NULL and item.dimension.has_same_value(ref)
    )


def _names_empty(item: Filter, ref: DimensionRef | EntityDimension) -> bool:
    """질문이 조건으로 `ref`의 빈 값을 골랐는지."""
    return (
        isinstance(item, DimensionFilter) and isinstance(ref, DimensionRef)
        and item.dimension.has_same_value(ref) and _picks_empty(item)
    )


def _with_values_of_targets[M: Measure](measure: M, dropped: Sequence[DimensionRef]) -> M:
    """`dropped` 대신 `split_by`의 차원으로 나누는 집계에서는 그 차원의 값이 빈 대상을 뺀다."""
    targets = [ref for ref in measure.split(list(dropped)) if isinstance(ref, DimensionRef) and ref not in dropped]
    return measure.model_copy(update={"filters": [*measure.filters, *map(with_value, targets)]})


def _without_blank_groups(ir: IR) -> IR:
    """구간이나 등급으로 나눈 차원의 값이 빈 대상을 질문 전체에서 뺀다. `filters`가 그 대상을 골랐으면 빼지 않는다.

    집계하기 전에 빼므로 합계, 비중의 분모, 순위에도 들지 않는다.
    """
    dropped = [
        ref for ref in ir.dimensions
        if isinstance(ref, DimensionRef | EntityDimension) and ref.leaves_out_empty
        and not any(_names_empty(item, ref) for item in ir.filters)
    ]
    names = {ref.ref for ref in dropped}
    refs = [ref for ref in dropped if isinstance(ref, DimensionRef)]
    kept = [item for item in ir.filters if not any(_drops_empty(item, ref) for ref in dropped)]
    return ir.model_copy(update={
        "filters": [*kept, *(with_value(ref) for ref in dropped)],
        "metrics": [
            _with_values_of_targets(metric, refs).model_copy(update={"calc": [
                _with_values_of_targets(calc, refs) if isinstance(calc, Divide | Minus) else calc
                for calc in metric.calc
            ]})
            for metric in ir.metrics
        ] if refs else ir.metrics,
        "having": [
            item for item in ir.having
            if not (isinstance(item, DimensionHaving) and item.op is Op.IS_NOT_NULL and item.dimension in names)
        ],
    })


def _query_of(ir: IR, ontology: Ontology, widened_from: date | None = None) -> tuple[exp.Select, "_Table", list[str]]:
    """빈 묶음을 이미 뺀 IR의 질의와, 그것을 만든 표와 열 이름.

    `widened_from`은 이동평균의 앞부분을 채우려고 넓힌 IR의 첫 기간이다. 그 기간부터 빈 기간도 결과 행이 된다.
    """
    table = _Table(ir, ontology, widened_from=widened_from)
    metrics = {metric.ref: table.metric(metric) for metric in ir.metrics}
    tests: list[exp.Expr] = []
    for having in ir.having:
        if isinstance(having, Having):
            measure = Measure(params=having.params, orders=having.orders)
            tests.append(compare_value(table.value(having.metric, measure), having.op, listed(having.value)))
        elif isinstance(having, ColumnHaving):
            tests.append(compare_value(metrics[having.column], having.op, listed(having.value)))
        else:
            tests.append(table.dimension_test(having))
    chosen_by = {having.column for having in ir.having if isinstance(having, ColumnHaving)}
    if ir.limit:
        chosen_by |= {order.by for order in ir.order_by}
    uses: list[Measure] = [metric for metric in ir.metrics if metric.ref in chosen_by]
    uses += [Measure(params=item.params, orders=item.orders) for item in ir.having if isinstance(item, Having)]
    tests += table.linked_tests(uses)
    is_empty = len(table.dimensions) > 1 and table.time_to_fill() is not None
    tests += [
        exp.or_(
            table.dimension_test(DimensionHaving(dimension=ref.ref, op=Op.IS_NOT_NULL)),
            *(table.has_rows(metric, ref.ref) for metric in ir.shown_metrics),
            *([_output(_IS_EMPTY, _KEYS)] if is_empty else []),
        )
        for ref in table.drops_empty
    ]
    for metric in ir.metrics:
        if tests and any(isinstance(calc, Rank) and calc.after_having for calc in metric.calc):
            for window in metrics[metric.ref].find_all(exp.Window):
                window.set("partition_by", [*(window.args.get("partition_by") or []), exp.and_(*tests)])
    if ir.spread is not None:
        place, chosen = table.column_places(ir.spread)
        if table.time_to_fill() is not None:
            chosen.append(exp.not_(_output(_IS_EMPTY, _KEYS)))
        metrics[COLUMN_PLACE] = exp.case().when(exp.and_(*chosen), place) if chosen else place
    query = table.query(metrics, tests)

    ordered = [
        exp.Ordered(this=_sort_key(order.by, table.dimensions), desc=order.direction == "desc") for order in ir.order_by
    ]
    if ordered:
        given = {order.by for order in ir.order_by}
        ordered += [exp.Ordered(this=_sort_key(name, table.dimensions)) for name in table.names if name not in given]
    if (ordered and any(map(ordered_names, table.dimensions))) or (ir.limit and ir.limit.per):
        query = exp.select("*").from_(query.subquery("result"))
    if ir.limit and ir.limit.per:
        per = grouped_names(ir.limit.per, ir.dimensions, ontology)
        groups = [_output(name) for name in per]
        rank = exp.Window(this=exp.RowNumber(), partition_by=groups, order=exp.Order(expressions=ordered))
        query = query.qualify(rank <= exp.Literal.number(ir.limit.n))
        ordered = [*(exp.Ordered(this=_sort_key(name, table.dimensions)) for name in per), *ordered]
    elif ir.limit:
        query = query.order_by(*ordered).limit(ir.limit.n)
    columns = [*table.names, *(metric.ref for metric in ir.shown_metrics)]
    if ir.spread is not None:
        query = exp.select(*map(_output, [*columns, COLUMN_PLACE])).from_(query.subquery("result"))
    elif ir.totals:
        query = _with_total(query, _total(ir, table, ontology), columns)
        ordered = [exp.Ordered(this=_output(_IS_TOTAL)), *ordered]
    elif len(ir.shown_metrics) < len(ir.metrics):
        query = exp.select(*map(_output, columns)).from_(query.subquery("result"))
    if ordered:
        query = query.order_by(*ordered, append=False)
    return query, table, columns


def compile_ir(ir: IR, ontology: Ontology) -> Compiled:
    asked = ir
    ir = _without_blank_groups(_without_needless_total(ir, ontology))
    query, table, columns = _query_of(ir, ontology)
    before = _results_before(ir, ontology)
    titles = titles_of(asked, ontology)
    units = [unit_of(metric, ontology) for metric in ir.shown_metrics]
    return Compiled(
        query=_with_results(query, before),
        columns=columns,
        titles=titles,
        dimensions=len(table.names),
        null_labels=table.null_labels(),
        has_total=ir.totals is not None,
        total_name=_total_name(ir, ontology),
        places=None if ir.order_by or ir.limit else table.places(),
        zero_within=[None if ir.limit else table.zero_within(metric) for metric in ir.shown_metrics],
        basis=basis_of(ir, titles, ontology),
        conditions=conditions_of(asked, ontology),
        notes=notes_of(ir, titles, ontology),
        without_values=[
            replace(
                item, column=titles[item.column], name=titles.get(item.name, item.name),
                query=_with_results(item.query, before),
            )
            for item in table.without_values
        ],
        left_out=[
            replace(item, column=titles[item.column], query=_with_results(item.query, before))
            for item in _left_out(ir, asked, ontology)
        ],
        displays=[_display_of(metric, unit) for metric, unit in zip(ir.shown_metrics, units, strict=True)],
        units=units,
        spread=table.spread_column(),
    )


def _total_name(ir: IR, ontology: Ontology) -> str:
    """합계 행의 이름. 보이는 행을 더한 값일 때만 합계라고 부른다."""
    places = range(len(ir.shown_metrics))
    is_sum = ir.totals == "shown" or all(makes_whole(ir, place, ontology) for place in places)
    return TOTAL if is_sum else "전체"


def _display_of(metric: ResultMetric, unit: Unit) -> Display | None:
    """열의 단위와 반올림. 비율은 %로 보이므로 자릿수만 정했으면 %로 바꾼 값의 자릿수다."""
    display = metric.display
    if display is None or display.unit is not None or not unit.is_ratio:
        return display
    return display.model_copy(update={"unit": "percent"})


def _left_out(ir: IR, asked: IR, ontology: Ontology) -> list[LeftOut]:
    """비율 지표는 분모가 세는 행에서 뺀 수를 낸다. 여러 지표에서 뺀 것이 같으면 하나만 낸다.

    `asked`는 빈 묶음을 빼는 조건을 넣기 전의 `ir`이다. 지표에만 넣은 조건으로 뺀 것은 그 지표에서만 센다.
    """
    dropped: list[tuple[DimensionRef | EntityDimension, list[Filter]]] = [
        (item.dimension, [other for other in ir.filters if other is not item])
        for item in ir.filters
        if isinstance(item, HasGroup) or (isinstance(item, DimensionFilter) and item.op is Op.IS_NOT_NULL)
    ]
    by_name = {ref.ref: ref for ref in ir.dimensions}
    for having in ir.having:
        if isinstance(having, DimensionHaving) and having.op is Op.IS_NOT_NULL:
            ref = by_name[having.dimension]
            if isinstance(ref, DimensionRef | EntityDimension):
                dropped.append((ref, ir.filters))
    found: dict[tuple[str, str], LeftOut] = {}
    for before, metric in zip(asked.shown_metrics, ir.shown_metrics, strict=True):
        targets = [
            (item.dimension, ir.filters) for item in metric.filters
            if isinstance(item, DimensionFilter) and item not in before.filters
        ]
        for ref, filters in [*dropped, *targets]:
            source = metric if isinstance(metric, ValueAggregate) else ontology.base_metrics(metric.id)[-1].id
            use = MetricUse(VALUE, source, metric.params, metric.orders, [], [*filters, *before.filters])
            for label, concepts, query in left_out(ref, use, ontology):
                names = [next(iter(ontology.concepts[item].aliases), item) for item in concepts]
                per = names[0] if len(names) == 1 else f"{'·'.join(names)} 조합"
                found.setdefault((label, query.sql(dialect=DIALECT)), LeftOut(metric.ref, label, per, query))
    return list(found.values())


def _results_before(ir: IR, ontology: Ontology) -> dict[int, exp.Select]:
    """`ResultFilter`가 가리키는 앞 질문마다 그 결과를 내는 질의. 합계 행은 결과의 대상이 아니다."""
    found: dict[int, exp.Select] = {}
    for item in ir.all_filters():
        if not isinstance(item, ResultFilter) or item.turn in found:
            continue
        found[item.turn] = compile_ir(item.source.model_copy(update={"totals": None}), ontology).query
    return found


def _with_results(query: exp.Select, before: dict[int, exp.Select]) -> exp.Select:
    """앞 결과를 CTE로 둔 질의. `query`에 있던 CTE도 앞 결과를 읽으므로 그보다 앞에 둔다."""
    if not before:
        return query
    own = query.ctes
    for turn, result in sorted(before.items()):
        query = query.with_(turn_table(turn), as_=result)
    with_ = query.find(exp.With)
    assert with_ is not None
    with_.set("expressions", [*with_.expressions[len(own):], *with_.expressions[:len(own)]])
    return query


@dataclass(frozen=True)
class _Part:
    """결과 행에 결합할 집계 하나. 결과 열은 `names`와 `VALUE`다.

    `moved_back`이 있으면 결과 행의 그 시간 차원을 비교 기간으로 옮긴 값과 결합한다. `adds_rows`이면 이 집계에만 있는
    차원값도 결과 행이 된다. 비교 기간으로 옮긴 집계의 행은 원래 기간으로 되돌려, 비교하지 않는 집계에 있는 기간만 낸다.
    """

    query: exp.Select
    names: list[str]
    adds_rows: bool = True
    moved_back: dict[str, exp.Interval] = field(default_factory=dict)


@dataclass(frozen=True)
class _Before:
    """`change`가 비교할 기간. `column`은 비교할 시간 차원을 놓은 결과 열이고, 그 시간으로 나누지 않았으면 None이다."""

    change: Change
    column: str | None


class _Table:
    """차원으로 나눈 결과 표 하나. 지표가 쓰는 집계를 모아 두었다가 차원값으로 결합한다.

    `is_total`이면 차원으로 나누지 않고 다시 집계하는 합계 행이다.
    """

    def __init__(
        self, ir: IR, ontology: Ontology, is_total: bool = False, widened_from: date | None = None,
    ) -> None:
        self.dimensions = [] if is_total else with_grouped(ir.dimensions, ontology)
        self.names = [ref.ref for ref in self.dimensions]
        self._ir = ir
        self._ontology = ontology
        self._is_total = is_total
        self._widened_from = widened_from
        self.without_values: list[WithoutValue] = []
        self._parts: list[_Part] = []
        self._rows_from: list[MetricUse] = []
        self._counts: list[tuple[MetricUse, Change | None]] = []
        self._empty_names = self._names_of_empty_values()
        asked = {having.dimension for having in ir.having if isinstance(having, DimensionHaving)}
        self.drops_empty = [ref for ref in self.dimensions if isinstance(ref, EntityDimension) and ref.ref not in asked]

    def metric(self, metric: ResultMetric) -> exp.Expr:
        """지표 열의 식. 가짓수를 셌으면 `without_values`에 그 열의 빈 값을 더한다."""
        undivided = {ref for ref, target in metric.split_by.items() if target is None}
        follows_rows = any(isinstance(calc, (RunningTotal, MovingAverage, Step)) for calc in metric.calc)
        if undivided and follows_rows and not self._is_total:
            return self._without_dimensions(metric, undivided)
        source = metric if isinstance(metric, ValueAggregate) else metric.id
        self._counts.clear()
        value = self._calculated(source, metric, metric.calc, None)
        self.without_values += _without_values(metric.ref, self._counts, self._ontology)
        return value

    def _without_dimensions(self, metric: ResultMetric, undivided: set[str]) -> exp.Expr:
        """행을 따라가는 계산을 `undivided`로 나누지 않은 표에서 한 값. 결과 표에서 하면 행이 없는 칸의 값이 빠진다."""

        def divided[M: Measure](measure: M) -> M:
            split = {ref: target for ref, target in measure.split_by.items() if ref not in undivided}
            return measure.model_copy(update={"split_by": split})

        calcs = [divided(calc) if isinstance(calc, Minus | Divide) else calc for calc in metric.calc]
        target = divided(metric).model_copy(update={"calc": calcs, "hidden": False})
        others = [
            divided(item).model_copy(update={"calc": [], "hidden": False})
            for item in self._ir.metrics if item is not metric
        ]
        whole = self._ir.model_copy(update={
            "metrics": [target, *others],
            "dimensions": [ref for ref in self._ir.dimensions if ref.ref not in undivided],
            "having": [], "order_by": [], "limit": None, "spread": None, "totals": None,
        })
        query, table, _ = _query_of(whole, self._ontology, self._widened_from)
        columns = [*map(_output, table.names), _output(target.ref).as_(VALUE, quoted=True)]
        rows = exp.select(*columns).from_(query.subquery("whole"))
        return self._column(_Part(rows, table.names, adds_rows=False), False)

    def has_rows(self, metric: ResultMetric, dimension: str) -> exp.Expr:
        """행에 지표로 집계한 원본 행이 있는지. 나누는 지표와, `dimension`으로 나누지 않은 집계는 보지 않는다."""
        source = metric if isinstance(metric, ValueAggregate) else metric.id
        values = self._aggregated(source, metric, metric.calc, None)
        tables = {column.table for value in values for column in value.find_all(exp.Column)}
        parts = {f"a{i}": part for i, part in enumerate(self._parts) if f"a{i}" in tables}
        return exp.or_(exp.false(), *(
            exp.func("COALESCE", _output(HAS_ROWS, table), exp.false())
            for table, part in parts.items() if dimension in part.names
        ))

    def _aggregated(
        self, metric: Aggregated, measure: Measure, calcs: Sequence[Calc], before: _Before | None
    ) -> list[exp.Expr]:
        """`calcs`를 하는 데 쓰는, 계산하기 전의 값들. 나누는 지표의 값은 넣지 않는다."""
        if not calcs:
            return [self.value(metric, measure, before)]
        *earlier, calc = calcs
        values = self._aggregated(metric, measure, earlier, before)
        if isinstance(calc, Minus):
            undivided = [item for item in earlier if not isinstance(item, Divide)]
            values += self._aggregated(calc.metric, calc, undivided, before)
        if isinstance(calc, Change):
            column = next((ref.ref for ref in calc.compared_in(measure.split(self.dimensions))), None)
            values += self._aggregated(metric, measure, earlier, _Before(calc, column))
        return values

    def value(
        self, metric: Aggregated, measure: Measure, before: _Before | None = None,
        within: list[str] | None = None,
    ) -> exp.Expr:
        """계산을 하지 않은 지표 값. `before`가 있으면 비교 기간의 값, `within`이 있으면 그 차원으로만 나눈 값이다.

        결과 행이 비교할 시간을 갖고 이 값은 그 시간으로 나누지 않았으면, 비교 기간에도 원래 범위의 값을 쓴다.
        """
        split = grouped_split(measure, self._ir.dimensions, self._ontology)
        measure = measure.model_copy(update={"split_by": split})
        rows = [ref for ref in self.dimensions if within is None or ref.ref in within]
        dimensions = measure.split(rows)
        filters = [*self._ir.filters, *measure.filters]
        moved: dict[str, exp.Interval] = {}
        if before is not None and (time := compared_time(before.change, before.column, dimensions)) is not None:
            filters = [self._moved(item, time, before.change) for item in filters]
            if before.column is not None:
                moved = {before.column: _interval(before.change.shift, before.change.unit)}
        pair = next((ref for ref in self.dimensions if isinstance(ref, PairDimension) and ref not in rows), None)
        part = _Part(
            exp.select(), [ref.ref for ref in dimensions],
            adds_rows=len(dimensions) == len(self.dimensions) and not (moved and len(dimensions) == 1),
            moved_back=moved,
        )
        use = MetricUse(VALUE, metric, measure.params, measure.orders, dimensions, filters, having_pair=pair)
        if part.adds_rows and before is None:
            self._rows_from.append(use)
        is_moved = before is not None and filters != [*self._ir.filters, *measure.filters]
        self._counts.append((use, before.change if before is not None and is_moved else None))
        if measure.each is not None:
            fills = self._is_filled(use) and not measure.each.skip_empty
            query = self._each(use, measure.each, split)
            return self._column(replace(part, query=query), fills)
        if measure.top is not None:
            query = self._marked(self._top(use, measure.top, split))
            return self._column(replace(part, query=query), self._is_filled(use))
        marks_rows = bool(self.drops_empty)
        values = [
            self._column(replace(part, query=self._aggregate(base, split, marks_rows)), self._is_filled(base))
            for base in self._bases(use)
        ]
        return ratio(*values) if len(values) > 1 else values[0]

    def column_places(self, spread: Spread) -> tuple[exp.Expr, list[exp.Expr]]:
        """열로 놓을 차원값의 순서와, 열이 될 값만 남기는 조건."""
        order = [exp.Ordered(this=_sort_key(spread.dimension, self.dimensions, _KEYS), nulls_first=False)]
        if spread.n is None:
            return _dense_rank(order), []
        [metric] = self._ir.shown_metrics
        source = metric if isinstance(metric, ValueAggregate) else metric.id
        whole = self.value(source, metric, None, [spread.dimension])
        is_left_out = exp.or_(
            self._is_blank(spread.dimension),
            *(
                exp.not_(exp.paren(self.dimension_test(having))) for having in self._ir.having
                if isinstance(having, DimensionHaving) and having.dimension == spread.dimension
            ),
        )
        place = _dense_rank([
            exp.Ordered(this=is_left_out), exp.Ordered(this=whole, desc=not spread.smallest_first, nulls_first=False), *order
        ])
        return place, [exp.not_(exp.paren(is_left_out.copy())), place.copy() <= exp.Literal.number(spread.n)]

    def spread_column(self) -> SpreadColumn | None:
        spread = self._ir.spread
        if spread is None:
            return None
        [metric] = self._ir.shown_metrics
        within = self.zero_within(metric)
        label = next(iter(self._empty_names[spread.dimension]), "값 없음")
        return SpreadColumn(self.names.index(spread.dimension), label, None if within is None else 0, within)

    def zero_within(self, metric: ResultMetric) -> tuple[int, ...] | None:
        """집계할 행이 없는 차원 조합의 값이 0이면, 비중의 분모를 함께 쓰는 차원의 위치."""
        uses = [use for use in self._ir.metric_uses() if use.name == metric.ref and use.per is None]
        shares = [calc for calc in metric.calc if isinstance(calc, Share)]
        is_cut = any(not isinstance(having, DimensionHaving) for having in self._ir.having)
        if is_cut or metric.each is not None or metric.top is not None or metric.calc not in ([], shares[:1]):
            return None
        if None in metric.split_by.values():
            return None
        if not uses or not self._is_filled(uses[0]) or any(_since_start(ref, self._ontology) for ref in self.dimensions):
            return None
        within = grouped_names(shares[0].within, self._ir.dimensions, self._ontology) if shares else []
        return tuple(self.names.index(name) for name in within)

    def places(self) -> list[Place]:
        """결과의 차원 열마다의 순서."""
        found = {
            ref.ref: Place(ordered_names(ref), is_named=is_text(ref, self._ontology)) for ref in self._ir.dimensions
        }
        return [found.get(name, Place(is_named=True)) for name in self.names]

    def dimension_test(self, having: DimensionHaving) -> exp.Expr:
        """결과 행의 차원값에 거는 조건. 빈 값은 그 이름을 값으로 본다."""
        ref = next(ref for ref in self.dimensions if ref.ref == having.dimension)
        op, wanted, value = having.op, listed(having.value), _output(having.dimension, _KEYS)
        shows_text = is_text(ref, self._ontology)
        if isinstance(ref, DimensionRef) and ref.grain is not None and ref.grain.number_names:
            shows_text, value = False, _sort_key(having.dimension, self.dimensions, _KEYS)
        names = self._empty_names[having.dimension]
        known = self._ontology.null_labels(ref.id) if isinstance(ref, DimensionRef) and ref.id else set(names)
        empty = value.is_(exp.null())
        if shows_text and names:
            empty = value.isin(*names)
        if op is Op.IS_NULL:
            missing = self._unlinked_names(ref)
            own = [name for name in names if name not in missing]
            if own and missing and is_text(ref, self._ontology):
                return _output(having.dimension, _KEYS).isin(*own)
            return empty
        if op is Op.IS_NOT_NULL:
            return exp.not_(empty)
        if not op.is_matching:
            return compare_value(value, op, wanted)
        if shows_text:
            test = value.isin(*(exp.convert(item) for item in self._labelled(ref, wanted)))
        else:
            given = [exp.convert(item) for item in wanted if item not in known]
            same = value.isin(*given) if given else exp.false()
            test = exp.and_(exp.not_(empty), same) if names else same
            if names and names[0] in wanted:
                test = exp.or_(empty, test)
        return exp.not_(exp.paren(test)) if op.is_negative else test

    def _is_blank(self, column: str) -> exp.Expr:
        """차원값이 비었는지. 값을 가질 대상이 없는 행도 든다."""
        has_value = self.dimension_test(DimensionHaving(dimension=column, op=Op.IS_NOT_NULL))
        return exp.not_(exp.paren(has_value))

    def linked_tests(self, uses: Sequence[Measure], chooses_rows: bool = True) -> list[exp.Expr]:
        """`uses`의 지표를 나누는 차원마다, 값을 가질 대상이 없는 행(상품 없는 주문의 카테고리)을 빼는 조건.

        질문이 그 행을 이름으로 골랐으면 빼지 않는다. 행을 고를 때(`chooses_rows`)는 열로 펼친 차원도 그대로 둔다.
        """
        split = {ref.ref for use in uses for ref in use.split(self.dimensions)}
        if chooses_rows and self._ir.spread is not None:
            split.discard(self._ir.spread.dimension)
        filters = [*self._ir.filters, *(item for use in uses for item in use.filters)]
        tests = [self._linked_test(ref, filters) for ref in self.dimensions if ref.ref in split]
        return [test for test in tests if test is not None]

    def _linked_test(self, ref: Dimension, filters: list[Filter]) -> exp.Expr | None:
        names, missing = self._empty_names[ref.ref], self._unlinked_names(ref)
        if not missing or self._is_chosen(missing, filters):
            return None
        value = _output(ref.ref, _KEYS)
        has_value = exp.not_(value.is_(exp.null()))
        if is_text(ref, self._ontology):
            return exp.or_(exp.not_(has_value), exp.not_(value.isin(*missing)))
        if len(missing) < len(names):
            return None
        is_filled = len(self.dimensions) > 1 and self.time_to_fill() is not None
        return exp.or_(has_value, _output(_IS_EMPTY, _KEYS)) if is_filled else has_value

    def _unlinked_names(self, ref: Dimension) -> list[str]:
        """차원의 빈 값을 부르는 이름 가운데 값을 가질 대상이 없을 때의 것."""
        own = self._ontology.dimensions[ref.id].null_label if isinstance(ref, DimensionRef) and ref.id else None
        unlinked = {item.null_label for item in self._ontology.relationships.values()} - {own}
        return [name for name in self._empty_names[ref.ref] if name in unlinked]

    def _is_chosen(self, names: list[str], filters: list[Filter]) -> bool:
        """질문이 대상이 없는 행을 골랐는지. 다른 차원으로 골라도 같은 행이면 고른 것이다."""
        blank = {
            ref.ref: set(self._unlinked_names(ref)) for ref in self.dimensions
            if set(self._unlinked_names(ref)) == set(self._empty_names[ref.ref])
        }
        tests: list[tuple[set[str], DimensionHaving | DimensionFilter]] = [
            (blank.get(item.dimension, set()), item) for item in self._ir.having if isinstance(item, DimensionHaving)
        ]
        for item in filters:
            if isinstance(item, DimensionFilter) and item.dimension.id is not None:
                has_own = self._ontology.dimensions[item.dimension.id].null_label is not None
                tests.append((set() if has_own else self._ontology.null_labels(item.dimension.id), item))
        return any(
            not blanks.isdisjoint(names) if item.op is Op.IS_NULL
            else item.op.is_matching and not item.op.is_negative and not {*names}.isdisjoint(listed(item.value))
            for blanks, item in tests
        )

    def null_labels(self) -> dict[str, str]:
        """결과에서 NULL로 남는 차원 열과, 그 빈 값을 보일 때 쓸 이름."""
        return {
            ref.ref: names[0]
            for ref in self.dimensions
            if not is_text(ref, self._ontology) and (names := self._empty_names[ref.ref])
        }

    def query(self, metrics: dict[str, exp.Expr], tests: list[exp.Expr]) -> exp.Select:
        """지표 식에 쓴 집계를 결합하고 `tests`를 만족하는 행만 남긴 결과."""
        first, *others = self._ir.metrics
        time, elapsed = self.time_to_fill(), self._elapsed_to_fill()
        is_plain = not (others or tests or first.calc or self._is_total or time or elapsed or self._ir.spread)
        if is_plain and len(self._parts) == 1:
            query = self._parts[0].query.copy()
            query.expressions[-1].set("alias", exp.to_identifier(first.ref, quoted=True))
            return query
        query = _joined(self._parts, self.names, metrics, tests)
        if elapsed is not None:
            query = self._with_empty_months(query, elapsed)
        if time is None:
            return query
        return self._with_empty_periods(query, time)

    def time_to_fill(self) -> DimensionRef | None:
        """결과를 나누는 차원 가운데 이어지는 기간이 하나면 그 차원.

        다른 차원과 함께 나누면서 결과 행을 고르는 IR이면 None이다. 데이터가 없다는 행이 고른 행에 섞이기 때문이다.
        열로 펼치는 IR은 행에 기간 하나만 남을 때만 채운다.
        """
        spread = self._ir.spread
        times = [
            ref for ref in self.dimensions
            if isinstance(ref, DimensionRef) and ref.grain is not None and not ref.grain.is_extracted
        ]
        if len(times) != 1:
            return None
        [time] = times
        if spread is not None and (len(self.dimensions) > 2 or time.ref == spread.dimension):
            return None
        limit = self._ir.limit
        chooses_rows = bool(self._ir.having) or (limit is not None and time.ref not in (limit.per or []))
        return None if len(self.dimensions) > 1 and chooses_rows else time

    def _elapsed_to_fill(self) -> DimensionRef | None:
        """빈 달을 채울 경과 기간. 고객이나 판매자의 시작 시점부터 달로 센 것으로만 나누거나, 그 시작 시점이나 주로도
        나눈 결과에 있다."""
        found = [ref for ref in self.dimensions if isinstance(ref, DimensionRef) and ref.elapsed is not None]
        if self._is_total or len(found) != 1 or found[0].bins or not _since_start(found[0], self._ontology):
            return None
        [ref] = found
        assert ref.elapsed is not None
        if ref.elapsed.unit not in (PeriodUnit.MONTH, "full_month") or ref.elapsed.neighbor is not None:
            return None
        others = [other for other in self.dimensions if other is not ref]
        groups = (ref.elapsed.start, _STATE_OF[ref.elapsed.start])
        if len(others) > 1 or not all(isinstance(other, DimensionRef) and other.id in groups for other in others):
            return None
        is_plain = all(
            use.dimensions == self.dimensions and all(_can_test_days(item, ref.elapsed) for item in use.filters)
            for use in self._rows_from
        )
        return ref if is_plain else None

    def _with_empty_months(self, query: exp.Select, ref: DimensionRef) -> exp.Select:
        """집계할 행이 없는 경과 개월도 결과 행으로 넣는다. 데이터의 마지막 날까지 지나지 않은 달은 넣지 않는다."""
        [keys] = [cte for cte in query.ctes if cte.alias == _KEYS]
        keys.replace(exp.CTE(this=keys.this, alias=exp.TableAlias(this=exp.to_identifier(_OBSERVED))))
        elapsed = ref.elapsed
        assert elapsed is not None
        source = self._ontology.dimensions[elapsed.start].source
        assert isinstance(source, AttributeRef)
        others = [other for other in self.dimensions if other is not ref]
        started = DimensionRef(id=elapsed.start, grain=Grain.DAY, name=_PERIOD)
        every: exp.Query = exp.select(*map(_output, self.names)).from_(_OBSERVED)
        for use in self._rows_from:
            starts = self._rows_of(MetricUse(
                VALUE, counting(source.concept, self._ontology), {}, use.orders,
                [*others, started], [item for item in use.filters if self._narrows(item, elapsed.start)],
            ))
            starts = exp.select(*(_output(name) for name in [*(other.ref for other in others), _PERIOD])).from_(
                starts.subquery("rows"))
            seen = exp.select("1").from_(_OBSERVED).where(*(
                exp.NullSafeEQ(this=_output(other.ref, _OBSERVED), expression=_output(other.ref, "starts"))
                for other in others
            ))
            begun, ended = self._day_range(use, elapsed.start), self._day_range(use, elapsed.end)
            reached = elapsed_reached(elapsed, begun, ended, use.filters, self._ontology)
            months = {ref.ref: exp.column("reached").as_(ref.ref, quoted=True)}
            found = exp.select(*(months.get(name, _output(name, "starts")) for name in self.names)).from_(
                starts.subquery("starts")
            ).join(
                reached.subquery("months"), on=exp.EQ(this=_output(_PERIOD, "starts"), expression=exp.column("start_day"))
            ).where(exp.Exists(this=seen))
            every = exp.union(every, found, distinct=True)
        return query.with_(_KEYS, as_=every)

    def _narrows(self, condition: Filter, start: str) -> bool:
        """시작 시점이 있는 고객이나 판매자를 좁히는 조건인지. 주문이나 상품에 건 조건은 아니다."""
        sources = [self._ontology.dimensions[id_].source for id_ in (start, _STATE_OF[start])]
        concepts = {source.concept for source in sources if isinstance(source, AttributeRef)}
        return {node.concept for node in filter_nodes(condition, self._ontology)} <= concepts

    def _day_range(self, use: MetricUse, dimension: str) -> exp.Select:
        """시간 차원의 값이 있는 첫 날(`first`)과 마지막 날(`last`). 지표의 기본 조건만 본다."""
        day = DimensionRef(id=dimension, grain=Grain.DAY, name=_PERIOD)
        rows = self._rows_of(replace(use, dimensions=[day], filters=[], having_pair=None))
        return exp.select(exp.Min(this=_output(_PERIOD)).as_("first"), exp.Max(this=_output(_PERIOD)).as_("last")).from_(
            rows.subquery("rows"))

    def _rows_of(self, use: MetricUse) -> exp.Query:
        """집계할 행이 있는 차원값."""
        first, *others = [
            exp.select(*(_output(ref.ref) for ref in use.dimensions)).from_(self._aggregate(base, []).subquery("rows"))
            for base in self._bases(use)
        ]
        return exp.union(first, *others, distinct=True) if others else first

    def _with_empty_periods(self, query: exp.Select, ref: DimensionRef) -> exp.Select:
        """결과의 첫 기간과 마지막 기간 사이에 집계할 행이 없는 기간도 결과 행으로 넣는다."""
        [keys] = [cte for cte in query.ctes if cte.alias == _KEYS]
        keys.replace(exp.CTE(this=keys.this, alias=exp.TableAlias(this=exp.to_identifier(_SHOWN))))
        shown = exp.select(_output(ref.ref)).from_(_SHOWN)
        periods = self._periods(ref)
        if len(self.dimensions) == 1:
            return query.with_(_KEYS, as_=exp.union(shown, *periods, distinct=True))
        columns = query.expressions[len(self.names):][:len(self._ir.metrics)]
        for column, metric in zip(columns, self._ir.metrics, strict=True):
            for window in column.find_all(exp.Window):
                window.set("partition_by", [*(window.args.get("partition_by") or []), _output(_IS_EMPTY, _KEYS)])
            if self._is_blank_without_rows(metric, ref):
                column.set("this", exp.case().when(_output(_IS_EMPTY, _KEYS), exp.null()).else_(column.this))
        every = exp.union(*periods, distinct=True) if len(periods) > 1 else periods[0]
        names = {
            other.ref: exp.Literal.string(NO_DATA) if is_text(other, self._ontology) else exp.null()
            for other in self.dimensions
        } | {ref.ref: _output(ref.ref)}
        empty = exp.select(
            *(value.as_(name, quoted=True) for name, value in names.items()), exp.true().as_(_IS_EMPTY, quoted=True),
        ).from_(exp.except_(every, shown).subquery("empty_periods"))
        rows = exp.select(*map(_output, self.names), exp.false().as_(_IS_EMPTY, quoted=True)).from_(_SHOWN)
        return query.with_(_KEYS, as_=exp.union(rows, empty, distinct=False))

    def _is_blank_without_rows(self, metric: ResultMetric, time: DimensionRef) -> bool:
        """집계할 행이 없는 기간의 행에서 비워 둘 열인지.

        계산한 열과, 일부 차원으로만 나눠 그 행에 놓을 값이 정해지지 않는 열이다.
        """
        split = grouped_split(metric, self._ir.dimensions, self._ontology)
        kept = [name for name in self.names if name not in split or split[name] is not None]
        is_partly_split = len(kept) < len(self.dimensions) and any(name != time.ref for name in kept)
        return bool(metric.calc) or metric.each is not None or metric.top is not None or is_partly_split

    def _periods(self, ref: DimensionRef) -> list[exp.Select]:
        """결과의 첫 기간(넓힌 IR이면 `widened_from`)과 마지막 기간 사이의 기간.

        행을 내는 집계 가운데 하나라도 조건이 받는 기간이면 든다."""
        key = _output(ref.ref)
        if self._widened_from is None:
            first = exp.Min(this=key)
        else:
            first = exp.cast(exp.Literal.string(self._widened_from.isoformat()), "DATE")
        bounds = exp.select(first.as_("first"), exp.Max(this=key).as_("last")).from_(_SHOWN)
        position = self.names.index(ref.ref)
        periods: list[exp.Select] = []
        for use in self._rows_from:
            split = use.dimensions[position]
            assert isinstance(split, DimensionRef) and split.id is not None and split.grain is not None
            days, day = days_between(bounds, use.filters, split.id, self._ontology)
            query_of_days = days.select(_shown_time(day, split.grain).as_(ref.ref, quoted=True))
            if query_of_days not in periods:
                periods.append(query_of_days)
        return periods

    def _names_of_empty_values(self) -> dict[str, list[str]]:
        """차원마다 빈 값을 부르는 이름. 그 차원을 다른 차원으로 바꾸지 않은 집계의 조인에서 구한다."""
        found: dict[str, list[str]] = {name: [] for name in self.names}
        for use in self._ir.metric_uses():
            if use.per is not None or self._is_total:
                continue
            rows = with_grouped([ref for ref in use.dimensions if ref in self._ir.dimensions], self._ontology)
            for base in self._bases(replace(use, dimensions=rows)):
                for name, labels in empty_names(base, self._ontology).items():
                    found[name] += [label for label in labels if label not in found[name]]
        return found

    def _calculated(
        self, metric: Aggregated, measure: Measure, calcs: list[Calc], before: _Before | None
    ) -> exp.Expr:
        """`calcs`를 차례로 한 값. `before`가 있으면 같은 계산을 비교 기간에서 한다."""
        if not calcs:
            return self.value(metric, measure, before)
        *earlier, calc = calcs
        if self._is_total and isinstance(calc, BLANK_IN_TOTALS):
            return exp.null()
        if self._is_total and isinstance(calc, Share):
            return exp.Literal.number(1)
        if isinstance(calc, Change):
            column = next((ref.ref for ref in calc.compared_in(measure.split(self.dimensions))), None)
            now = self._calculated(metric, measure, earlier, None)
            return _changed(now, self._calculated(metric, measure, earlier, _Before(calc, column)), calc)
        if isinstance(calc, Minus):
            divided = [divisor_of(calc, item) if isinstance(item, Divide) else item for item in earlier]
            subtracted = self._calculated(calc.metric, calc, divided, before)
            difference = exp.paren(self._calculated(metric, measure, earlier, before)) - exp.paren(subtracted)
            return exp.Abs(this=difference) if calc.absolute else difference
        value = self._calculated(metric, measure, earlier, before)
        if isinstance(calc, MovingAverage):
            shown = next(item for item in self._ir.metrics if item is measure)
            first = self._first_period(shown, calc) if self._widened_from is None else None
            if first is None:
                value = self._in_its_periods(value, shown, calc)
            else:
                wide = self._widened(shown, calc, first)
                table = _query_of(wide, self._ontology, widened_from=first)[0].subquery("widened")
                columns = [*map(_output, self.names), _output(shown.ref).as_(VALUE, quoted=True)]
                return self._column(_Part(exp.select(*columns).from_(table), self.names, adds_rows=False), False)
        if isinstance(calc, Divide):
            return ratio(value, self.value(calc.metric, calc, before))
        if isinstance(calc, Share):
            within = grouped_names(calc.within, self._ir.dimensions, self._ontology)
            return ratio(value, self.value(metric, measure, before, within))
        if isinstance(calc, Rank):
            within = [_output(name, _KEYS) for name in grouped_names(calc.within, self._ir.dimensions, self._ontology)]
            linked = self.linked_tests([measure], chooses_rows=False)
            within = [*within, *linked]
            if calc.is_unique:
                rank = exp.Window(this=exp.RowNumber(), partition_by=within, order=self._largest_first(value))
            else:
                order = exp.Order(expressions=[exp.Ordered(this=value, desc=True, nulls_first=False)])
                rank = exp.Window(this=exp.Anonymous(this="RANK"), partition_by=within, order=order)
            ranked = exp.and_(exp.not_(exp.paren(value.copy()).is_(exp.null())), *(test.copy() for test in linked))
            return exp.Case(ifs=[exp.If(this=ranked, true=rank)])
        return self._window(value, calc)

    def _largest_first(self, value: exp.Expr) -> exp.Order:
        """값이 큰 행부터, 값이 같으면 차원값 순서로 놓는 정렬."""
        ties = [exp.Ordered(this=_sort_key(name, self.dimensions, _KEYS), nulls_first=False) for name in self.names]
        return exp.Order(expressions=[exp.Ordered(this=value.copy(), desc=True, nulls_first=False), *ties])

    def _first_period(self, metric: ResultMetric, calc: MovingAverage) -> date | None:
        """이동평균의 앞부분을 채울 때 집계를 시작할 기간. 채우지 않으면 `None`이다.

        분석 시작일보다 앞서지 않는다. 시작일이 기간의 중간이면 그다음 기간이다."""
        ref = self._averaged_time(metric, calc)
        assert ref.grain is not None
        starts = [
            start for item in conditions_on([*self._ir.filters, *metric.filters], ref.id)
            if isinstance(item, TimeRangeFilter) and (start := time_bounds(item, self._ontology)[0]) is not None
        ]
        analysis_start = self._ontology.reference_dates[ANALYSIS_START_DATE].value
        if not starts or max(starts) < analysis_start:
            return None
        unit = PeriodUnit(ref.grain.value)
        first = period_start(max(starts), unit)
        begins = (moved_back(first, count, unit) for count in range(-1, calc.n))
        return min(takewhile(lambda day: day >= analysis_start, begins), default=None)

    def _in_its_periods(self, value: exp.Expr, metric: ResultMetric, calc: MovingAverage) -> exp.Expr:
        """지표에 건 기간 조건이 받지 않는 기간의 값을 비운다. 그런 기간의 행은 다른 지표가 만든다."""
        ref = self._averaged_time(metric, calc)
        assert ref.id is not None and ref.grain is not None
        filters = [*self._ir.filters, *metric.filters]
        if not conditions_on(filters, ref.id):
            return value
        key = _output(ref.ref, _KEYS)
        after = exp.cast(exp.Max(this=key) + _interval(1, ref.grain), "DATE")
        bounds = exp.select(exp.Min(this=key).as_("first"), after.as_("last")).from_(_KEYS)
        days, day = days_between(bounds, filters, ref.id, self._ontology)
        periods = days.select(_shown_time(day, ref.grain).as_(ref.ref, quoted=True))
        return exp.Case(ifs=[exp.If(this=key.copy().isin(query=periods), true=value)])

    def _averaged_time(self, metric: ResultMetric, calc: MovingAverage) -> DimensionRef:
        [ref] = [ref for ref in metric.split(self.dimensions) if ref.ref == calc.along]
        assert isinstance(ref, DimensionRef)
        return ref

    def _widened(self, metric: ResultMetric, calc: MovingAverage, first: date) -> IR:
        """시간 범위를 `first`부터로 넓힌 IR. 결과 행을 만드는 지표는 모두 남기고, 행을 고르거나 세우는 것은 뺀다."""
        time = self._averaged_time(metric, calc).id

        def widened(items: list[Filter]) -> list[Filter]:
            return [
                self._from(item, first) if isinstance(item, TimeRangeFilter) and item.dimension == time else item
                for item in items
            ]

        rows = [
            item.model_copy(update={"filters": widened(item.filters), "hidden": False}) for item in self._ir.metrics
        ]
        compared = [
            MetricRef(id=item.metric, name=f"__having{i}", params=item.params, orders=item.orders)
            for i, item in enumerate(self._ir.having) if isinstance(item, Having)
        ]
        return self._ir.model_copy(update={
            "metrics": [*rows, *compared], "filters": widened(self._ir.filters), "having": [], "order_by": [],
            "limit": None, "spread": None, "totals": None,
        })

    def _from(self, item: TimeRangeFilter, first: date) -> TimeRangeFilter:
        """시간 범위가 `first`보다 늦게 시작하면 `first`부터로 넓힌다."""
        start, end = time_bounds(item, self._ontology)
        return item.model_copy(update={"start": start and min(start, first), "end": end, "last": None})

    def _window(self, value: exp.Expr, calc: RunningTotal | MovingAverage | Step) -> exp.Expr:
        if calc.along is None:
            frame = exp.WindowSpec(
                kind="ROWS", start=exp.var("UNBOUNDED"), start_side="PRECEDING", end="CURRENT ROW")
            return exp.Window(this=exp.Sum(this=value), order=self._largest_first(value), spec=frame)
        ref = next(ref for ref in self.dimensions if ref.ref == calc.along)
        others = [_output(name, _KEYS) for name in self.names if name != calc.along]
        order = exp.Order(expressions=[
            exp.Ordered(this=_sort_key(calc.along, self.dimensions, _KEYS), nulls_first=False)
        ])
        if isinstance(calc, Step):
            shifted = (exp.Lead if calc.to == "next" else exp.Lag)(this=value)
            no_place = self._is_blank(calc.along)
            neighbor = exp.Window(this=shifted, partition_by=[*others, no_place], order=order)
            compared = ratio(neighbor, value.copy()) if calc.to == "next" else ratio(value.copy(), neighbor)
            return exp.Case(ifs=[exp.If(this=exp.not_(no_place.copy()), true=compared)])
        kind, start = "ROWS", exp.var("UNBOUNDED")
        if isinstance(calc, MovingAverage):
            kind, start = "RANGE", exp.Literal.number(calc.n - 1)
            if isinstance(ref, DimensionRef) and ref.grain is not None:
                start = _interval(calc.n - 1, ref.grain)
        frame = exp.WindowSpec(kind=kind, start=start, start_side="PRECEDING", end="CURRENT ROW")

        def over(function: exp.Expr) -> exp.Window:
            return exp.Window(this=function, partition_by=others, order=order, spec=frame)

        if isinstance(calc, RunningTotal):
            return over(exp.Sum(this=value))
        full = over(exp.Count(this=value)).eq(exp.Literal.number(calc.n))
        return exp.Case(ifs=[exp.If(this=full, true=over(exp.Avg(this=value)))])

    def _column(self, part: _Part, fills: bool) -> exp.Expr:
        if part not in self._parts:
            self._parts.append(part)
        column = _output(VALUE, f"a{self._parts.index(part)}")
        return _filled(column) if fills else column

    def _is_filled(self, use: MetricUse) -> bool:
        """값이 없는 행을 0으로 채우는 지표인지 본다."""
        is_ratio = isinstance(use.metric, str) and isinstance(self._ontology.metrics[use.metric], RatioMetric)
        return not is_ratio and aggregation_of(use.metric, self._ontology).adds_up

    def _bases(self, use: MetricUse) -> list[MetricUse]:
        """비율 지표를 분자와 분모의 집계로 푼다."""
        if not isinstance(use.metric, str):
            return [use]
        return [replace(use, metric=base.id) for base in self._ontology.base_metrics(use.metric)]

    def _aggregate(self, use: MetricUse, split: Collection[str], marks_rows: bool = False) -> exp.Select:
        renamed = {name: self._empty_names[name] for name in split if name in self._empty_names}
        return aggregate(use, self._ontology, renamed=renamed, marks_rows=marks_rows)

    def _marked(self, query: exp.Select) -> exp.Select:
        return query.select(exp.true().as_(HAS_ROWS, quoted=True)) if self.drops_empty else query

    def _top(self, use: MetricUse, top: Top, split: Collection[str]) -> exp.Select:
        """`top.per` 개체마다 집계한 값 가운데 행마다 큰 것 `top.n`개를 더한다."""
        names = [ref.ref for ref in use.dimensions]
        each = self._aggregate(replace(use, per=top.per), split)
        ids = [column.alias for column in each.selects if column.alias not in {*names, VALUE}]
        value = exp.column(VALUE, quoted=True)
        order = exp.Order(expressions=[
            exp.Ordered(this=value, desc=True, nulls_first=False), *(exp.column(name) for name in ids)
        ])
        rows = [exp.column(name, quoted=True) for name in names]
        place = exp.Window(this=exp.RowNumber(), partition_by=[row.copy() for row in rows], order=order)
        ranked = exp.select(*rows, value, place.as_(_PLACE)).from_(each.subquery("e"))
        return (
            exp.select(*(row.copy() for row in rows), exp.Sum(this=value.copy()).as_(VALUE, quoted=True))
            .from_(ranked.subquery("r")).where(exp.column(_PLACE) <= exp.Literal.number(top.n))
            .group_by(*(exp.Literal.number(i + 1) for i in range(len(names))))
        )

    def _each(self, use: MetricUse, each: Each, split: Collection[str]) -> exp.Select:
        """기간마다 집계한 값을 `each.stat`으로 다시 집계한다."""
        names = [ref.ref for ref in use.dimensions]
        period = DimensionRef(id=each.dimension, grain=each.grain, name=_PERIOD)
        uses = self._bases(replace(use, dimensions=[*use.dimensions, period]))
        marks_rows = bool(self.drops_empty) and len(uses) == 1
        parts = [_Part(self._aggregate(base, split, marks_rows), [*names, _PERIOD]) for base in uses]
        values = [
            _filled(_output(VALUE, f"a{i}")) if self._is_filled(base) else _output(VALUE, f"a{i}")
            for i, base in enumerate(uses)
        ]
        by_period = parts[0].query
        if len(parts) > 1:
            by_period = _joined(parts, [*names, _PERIOD], {VALUE: ratio(*values)}, [])
        value: exp.Expr = _output(VALUE, "p")
        outer = [_output(name, "p") for name in names]
        if not self._is_filled(use) or each.skip_empty:
            query = exp.select().from_(exp.alias_(by_period.subquery(), "p", table=True))
        else:
            value = _filled(value)
            outer = [_output(name, "g") for name in names]
            query = _every_period(by_period, use, each, self._ontology)
        stats = {"avg": exp.Avg, "min": exp.Min, "max": exp.Max}
        query = query.select(*(column.as_(column.name, quoted=True) for column in outer))
        query = query.select((median(value) if each.stat == "median" else stats[each.stat](this=value)).as_(VALUE, quoted=True))
        if marks_rows:
            query = query.select(exp.LogicalOr(this=_output(HAS_ROWS, "p")).as_(HAS_ROWS, quoted=True))
        else:
            query = self._marked(query)
        return query.group_by(*(exp.Literal.number(i + 1) for i in range(len(names))))

    def _moved(self, item: Filter, time: str, change: Change) -> Filter:
        """시간 차원에 걸린 범위를 비교 기간으로 옮긴다."""
        if not isinstance(item, TimeRangeFilter) or item.dimension != time:
            return item
        return range_before(item, change, self._ontology)

    def _labelled(self, ref: Dimension, wanted: list[Scalar]) -> list[Scalar]:
        dimension = self._ontology.dimensions[ref.id] if isinstance(ref, DimensionRef) and ref.id else None
        labels = (dimension.labels or {}) if isinstance(dimension, CategoryDimension) else {}
        return [labels[item] if isinstance(item, bool) else item for item in wanted]


def _without_values(
    column: str, counts: list[tuple[MetricUse, Change | None]], ontology: Ontology
) -> list[WithoutValue]:
    """`column`을 만들며 가짓수를 센 집계마다, 같은 조건에서 값이 빈 개체를 세는 질의.

    빈 값이 없는 차원이면 내지 않는다. 비중의 분모처럼 같은 가짓수를 같은 기간에서 다시 집계한 것은 하나만 낸다.
    """
    found: dict[tuple[str, bool], WithoutValue] = {}
    for use, change in counts:
        metric = use.metric
        if isinstance(metric, str) or metric.aggregate != "count_distinct":
            continue
        if not isinstance(metric.of, DimensionRef) or metric.of.id is None:
            continue
        label, key = ontology.dimensions[metric.of.id].null_label, (metric.ref, change is not None)
        if label is not None and key not in found:
            query = without_value(metric, use, ontology)
            concept = row_concept(metric.per, ontology)
            per = next(iter(ontology.concepts[concept].aliases), concept)
            name = metric.ref if isinstance(metric, ValueAggregate) else measured_title(metric, ontology)
            found[key] = WithoutValue(column, name, label, per, change, query)
    return list(found.values())


def _dense_rank(order: list[exp.Ordered]) -> exp.Expr:
    return exp.Window(this=exp.Anonymous(this="DENSE_RANK"), order=exp.Order(expressions=order))


def _output(name: str, table: str | None = None) -> exp.Column:
    return exp.column(name, table=table, quoted=True)


def _filled(value: exp.Expr) -> exp.Expr:
    return exp.Coalesce(this=value, expressions=[exp.Literal.number(0)])


def _interval(count: int, unit: str) -> exp.Interval:
    return exp.Interval(this=exp.Literal.string(str(count)), unit=exp.var(unit.upper()))


def _sort_key(name: str, dimensions: list[Dimension], table: str | None = None) -> exp.Expr:
    """구간과 요일은 이름의 글자순이 아니라 정해진 순서로 정렬한다."""
    names = next((ordered_names(ref) for ref in dimensions if ref.ref == name), ())
    if not names:
        return _output(name, table)
    ranks = enumerate(names, 1)
    ifs = [exp.If(this=exp.Literal.string(label), true=exp.Literal.number(i)) for i, label in ranks]
    return exp.Case(this=_output(name, table), ifs=ifs)


def _changed(now: exp.Expr, before: exp.Expr, change: Change) -> exp.Expr:
    if change.output == "previous":
        return before
    difference = exp.paren(now) - exp.paren(before)
    return difference if change.output == "difference" else ratio(exp.paren(difference), before)


def _joined(
    parts: list[_Part], names: list[str], metrics: dict[str, exp.Expr], tests: list[exp.Expr]
) -> exp.Select:
    """집계마다 CTE `a0`, `a1`, …을 만들고 차원값으로 결합한다. 한쪽에만 있는 차원값도 남긴다."""
    aliases = [f"a{i}" for i in range(len(parts))]
    columns = [value.as_(name, quoted=True) for name, value in metrics.items()]
    every: exp.Query | None = None
    if names:
        adding = [(alias, part) for alias, part in zip(aliases, parts, strict=True) if part.adds_rows]
        current = [alias for alias, part in adding if not part.moved_back]
        for alias, part in adding:
            rows = _moved_rows(alias, part, names, current) if part.moved_back else (
                exp.select(*(_output(name) for name in names)).from_(alias)
            )
            every = rows if every is None else exp.union(every, rows, distinct=True)
        query = exp.select(*(_output(name, _KEYS) for name in names), *columns).from_(_KEYS)
    else:
        query = exp.select(*columns)
    for alias, part in zip(aliases, parts, strict=True):
        same = [
            exp.NullSafeEQ(this=_moved_key(name, part), expression=_output(name, alias)) for name in part.names
        ]
        if same:
            query = query.join(alias, on=exp.and_(*same), join_type="left")
        elif query.args.get("from_"):
            query = query.join(alias, join_type="cross")
        else:
            query = query.from_(alias)
    if any(expression.find(exp.Window) for expression in (*metrics.values(), *tests)):
        query = query.qualify(exp.and_(*tests)) if tests else query
    else:
        for test in tests:
            query = query.where(test)
    for alias, part in zip(aliases, parts, strict=True):
        query = query.with_(alias, as_=part.query)
    return query if every is None else query.with_(_KEYS, as_=every)


def _moved_key(name: str, part: _Part) -> exp.Expr:
    key = _output(name, _KEYS)
    return exp.cast(key - part.moved_back[name], "date") if name in part.moved_back else key


def _since_start(ref: Dimension, ontology: Ontology) -> bool:
    """고객이나 판매자의 시작 시점부터 흐른 기간인지."""
    if not isinstance(ref, DimensionRef) or ref.elapsed is None:
        return False
    start = ontology.dimensions[ref.elapsed.start]
    return isinstance(start, TimeDimension) and start.is_start


def _can_test_days(item: Filter, elapsed: Elapsed) -> bool:
    """조건에 맞는 달을 날짜만으로 가릴 수 있는지. 시각까지 재는 기간과 앞 결과에서 고른 달은 가리지 못한다."""
    if not isinstance(item, DimensionFilter):
        return True
    if isinstance(item, ResultFilter):
        return item.dimension.elapsed is None and item.dimension.id != elapsed.end
    return not is_same_span(item.dimension.elapsed, elapsed) or item.dimension.elapsed.unit != "hour"


def _moved_rows(alias: str, part: _Part, names: list[str], current: list[str]) -> exp.Select:
    """비교 기간의 집계에 있는 차원값을, 그 기간과 비교하는 원래 기간마다 한 행으로 낸다.

    2월 28일의 값은 3월 28~31일이 모두 비교하므로 네 행이 되고, 1월 31일과 비교하는 날은 없어 행이 없다."""
    [(time, interval)] = part.moved_back.items()
    periods = [exp.select(_output(time)).distinct().from_(name) for name in current]
    shown = exp.union(*periods, distinct=True) if len(periods) > 1 else periods[0]
    now = _output(time, "periods")
    return exp.select(*(now if name == time else _output(name, alias) for name in names)).from_(alias).join(
        shown.subquery("periods"), on=exp.cast(now - interval, "date").eq(_output(time, alias))
    )


def _shown_time(day: exp.Expr, grain: Grain) -> exp.Expr:
    value = grouped_time(day, grain)
    return exp.Case(ifs=named_numbers(value, grain.number_names)) if grain.number_names else value


def _every_period(by_period: exp.Select, use: MetricUse, each: Each, ontology: Ontology) -> exp.Select:
    """집계할 행이 없는 기간도 넣은 표. `p`는 기간마다의 값이고 `g`는 결과의 차원값이다."""
    names = [ref.ref for ref in use.dimensions]
    days, day = days_meeting(use.filters, each.dimension, ontology)
    grains = {
        ref.ref: ref.grain
        for ref in use.dimensions
        if isinstance(ref, DimensionRef) and ref.id == each.dimension and ref.grain is not None
    }
    periods = days.select(*(
        _shown_time(day, grain).as_(name, quoted=True) for name, grain in {**grains, _PERIOD: each.grain}.items()
    )).distinct()
    query = exp.select().with_("by_period", as_=by_period).with_("periods", as_=periods)
    same = [exp.EQ(this=_output(_PERIOD, "d"), expression=_output(_PERIOD, "p"))]
    if names:
        groups = exp.select(*(_output(name) for name in names)).distinct().from_("by_period")
        inside = [_output(name, "g").eq(_output(name, "d")) for name in grains]
        query = query.from_(groups.subquery("g")).join(
            exp.alias_(exp.to_table("periods"), "d", table=True),
            on=exp.and_(*inside) if inside else exp.true(),
        )
        same += [exp.NullSafeEQ(this=_output(name, "g"), expression=_output(name, "p")) for name in names]
    else:
        query = query.from_(exp.alias_(exp.to_table("periods"), "d", table=True))
    return query.join(
        exp.alias_(exp.to_table("by_period"), "p", table=True), on=exp.and_(*same), join_type="left"
    )


def _total(ir: IR, table: _Table, ontology: Ontology) -> exp.Select:
    """합계 행 하나. `shown`이면 `shown`이라는 표의 행을 더하고, 더할 수 없는 값은 비운다."""
    if ir.totals == "all":
        whole = _Table(ir, ontology, is_total=True)
        query = whole.query({metric.ref: whole.metric(metric) for metric in ir.metrics}, [])
    else:
        blank = {
            metric.ref for metric in ir.metrics
            if metric.hidden or any(isinstance(calc, BLANK_IN_TOTALS) for calc in metric.calc)
            or any(shown_total_problems(metric, ontology))
        }
        query = exp.select(*(
            (exp.null() if metric.ref in blank else exp.Sum(this=_output(metric.ref))).as_(metric.ref, quoted=True)
            for metric in ir.metrics
        )).from_("shown")
    keys = [
        (exp.Literal.string(TOTAL) if is_text(ref, ontology) else exp.null()).as_(ref.ref, quoted=True)
        for ref in table.dimensions
    ]
    return exp.select(*keys, *(_output(metric.ref) for metric in ir.metrics)).from_(query.subquery("total"))


def _with_total(query: exp.Select, total: exp.Select, names: list[str]) -> exp.Select:
    rows = exp.select("*", exp.false().as_(_IS_TOTAL, quoted=True)).from_("shown")
    both = exp.union(rows, total.select(exp.true().as_(_IS_TOTAL, quoted=True)), distinct=False)
    return exp.select(*(_output(name) for name in names)).from_(both.subquery("result")).with_("shown", as_=query)
