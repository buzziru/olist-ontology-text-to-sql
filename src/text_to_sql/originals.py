"""계산한 값을 읽는 데 필요한 원값과 등급마다의 값 범위를 LLM이 적은 IR의 조회에 더한다."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal

from sqlglot import exp

from text_to_sql.aggregate import grade_ends
from text_to_sql.compiler import Compiled, compile_ir
from text_to_sql.conditions import are_alike, entity_name, measured_title, titles_of
from text_to_sql.ir import (
    IR,
    Calc,
    Change,
    ColumnHaving,
    DimensionFilter,
    DimensionRef,
    Divide,
    EntityDimension,
    EntityMetric,
    Filter,
    Having,
    Measure,
    MetricFilter,
    MetricRef,
    Minus,
    MovingAverage,
    PairDimension,
    Per,
    Rank,
    ResultMetric,
    RunningTotal,
    SegmentFilter,
    Share,
    Step,
    TimeRangeFilter,
    ValueAggregate,
    divisor_of,
)
from text_to_sql.joins import value_fan_outs
from text_to_sql.ontology import BaseMetric, Ontology, RatioMetric
from text_to_sql.periods import compared_periods, period_name
from text_to_sql.units import metric_unit, unit_of
from text_to_sql.validate import Problems, validate
from text_to_sql.values import Aggregation

_MAX_TITLE = 30
_AVERAGES = (Aggregation.AVG, Aggregation.MEDIAN)
_PLAIN = "값"


@dataclass(frozen=True)
class Parts:
    """비율 열 하나의 분자와 분모. 셋 다 `ir`의 지표 이름이다. `is_within`이면 분자가 분모의 일부다.

    `is_same`이면 분모가 모든 행에서 같다. 이때 `whole`은 `asides`에 들고, 구하지 못했으면 없다.
    짝으로 나눈 비중의 분모는 짝이 있는 대상만 세므로 구하지 않는다.
    """

    ratio: str
    part: str
    whole: str | None
    is_within: bool
    is_same: bool


@dataclass(frozen=True)
class Filled:
    """원값을 더한 IR. `ontology`는 `ir`을 읽을 온톨로지이고, 평균에 든 값을 세는 지표까지 있다.

    `added`는 LLM이 결과로 내지 않은 지표의 이름이고 `titles`는 그 가운데 제목을 따로 지은 것이다. `pairs`는 계산한 열마다
    나란히 견줄 두 값이고 뒤의 것이 기준이다. `leads`는 질문이 순서를 정하지 않았을 때 그 열 대신 행을 놓을 열이다.
    `ranked`는 순위 열마다 순위를 매긴 값이다. `ranges`는 값의 범위를 함께 구할 등급 차원이다. `asides`개의 지표는 맨 뒤에 있고 표의 열이 되지 않는다.
    `size`는 열로 펼친 표에서 행마다 하나인 분모를 구하는 IR이다. 조회한 행의 마지막 값이 그 분모다.
    """

    ir: IR
    ontology: Ontology
    added: frozenset[str] = frozenset()
    titles: dict[str, str] = field(default_factory=dict)
    parts: tuple[Parts, ...] = ()
    pairs: dict[str, tuple[str, str]] = field(default_factory=dict)
    leads: dict[str, str] = field(default_factory=dict)
    ranked: dict[str, str] = field(default_factory=dict)
    ranges: tuple[EntityDimension, ...] = ()
    asides: int = 0
    size: IR | None = None

    def split(self, rows: Sequence[tuple[object, ...]]) -> tuple[list[tuple[object, ...]], dict[str, dict[int, tuple[float, float]]]]:
        """조회한 행을 결과의 행과, 등급 차원마다 번호로 찾는 가장 작은 값과 큰 값으로 나눈다."""
        if self.size is not None:
            return [row[:-1] for row in rows], {}
        width = len(self.ranges)
        if not width or not rows:
            return [*rows], {}
        ends: dict[str, dict[int, tuple[float, float]]] = {}
        for ref, text in zip(self.ranges, rows[0][-width:], strict=True):
            grades = [item.split() for item in str(text or "").split(",") if item]
            ends[ref.ref] = {int(number): (float(low), float(high)) for number, low, high in grades}
        return [row[:-width] for row in rows], ends


@dataclass(frozen=True)
class Original:
    """계산한 열을 읽는 데 필요한 값 하나. `role`은 그 열에 대해 맡은 일이고, `title`이 없으면 지표의 이름으로 짓는다."""

    role: Literal["before", "now", "minuend", "base", "ranked", "summed", "averaged", "divided", "whole", "count"]
    metric: ResultMetric
    title: str | None = None


_ROLES = {
    "whole": "분모", "part": "분자", "before": "비교 기간 값", "now": "이번 기간 값", "minuend": "빼기 전 값", "base": "뺀 값", "ranked": "순위를 매긴 값",
    "summed": "누적하기 전 값", "averaged": "평균 내기 전 값", "divided": "나누기 전 값",
    "count": "건수",
}


def with_originals(ir: IR, ontology: Ontology) -> Filled:
    """검증을 통과한 IR에 원값을 더한다. 더하면 검증에 걸리는 것은 뺀다. 열로 펼치는 결과에는 행마다 같은 분모만 더한다."""
    wider = _with_measured(ontology)
    if ir.spread is not None:
        return _with_size(ir, wider)
    adder = _Adder(ir, wider)
    for metric in ir.shown_metrics:
        operands = _operands(metric, ir, wider)
        if operands is not None:
            adder.add_ratio(metric, *operands)
            continue
        for original in originals_of(metric, ir, wider):
            adder.add(metric, original)
    for metric in _criteria(ir, wider):
        adder.add_criterion(metric)
    ranges = tuple(
        ref for ref in ir.dimensions if isinstance(ref, EntityDimension) and ref.ntile is not None and not ref.labels
    )
    return adder.filled(ranges)


class _Adder:
    """IR의 결과 열 옆에 원값을 하나씩 더한다. 이미 있는 값은 다시 더하지 않고, 숨긴 값이면 드러낸다."""

    def __init__(self, ir: IR, ontology: Ontology) -> None:
        self._asked, self._ir, self._ontology = ir, ir, ontology
        self._parts: list[Parts] = []
        self._asides: list[ResultMetric] = []
        self._titles: dict[str, str] = {}
        self._pairs: dict[str, tuple[str, str]] = {}
        self._leads: dict[str, str] = {}
        self._found: dict[str, dict[str, str]] = {}

    def add_ratio(self, metric: ResultMetric, part: MetricRef, whole: MetricRef | None) -> None:
        """비율의 분자와 분모. 둘 다 더하거나 모두 더하지 않는다."""
        ontology = self._ontology
        is_same = isinstance(metric.calc[0], Share) and not metric.calc[0].within if metric.calc else False
        tried, names = self._ir, dict[str, str]()
        for role, operand in (("whole", None if is_same else whole), ("part", part)):
            if operand is not None:
                title = _title(operand, metric, self._asked, ontology, _ROLES[role])
                tried, names[role] = self._placed(tried, metric, operand, title)
        if not _is_valid(tried, ontology):
            return
        self._ir = tried
        if whole and is_same and not any(isinstance(ref, PairDimension) for ref in tried.dimensions):
            name = _untaken(f"{metric.ref}_whole", [*tried.metrics, *self._asides], tried)
            aside = whole.model_copy(update={"name": name, "hidden": False})
            if _is_valid(tried.model_copy(update={"metrics": [*tried.metrics, *self._asides, aside]}), ontology):
                self._asides.append(aside)
                names["whole"] = aside.ref
        self._parts.append(Parts(metric.ref, names["part"], names.get("whole"), _is_within(part, whole, ontology), is_same))
        if "whole" in names:
            self._leads[metric.ref] = names["whole"]

    def add(self, metric: ResultMetric, original: Original) -> None:
        operand, role = _shown_like(metric, original.metric, self._ontology), original.role
        if role == "count" and not metric.calc and self._counts_already(metric, operand):
            return
        title = original.title or _title(operand, metric, self._asked, self._ontology, _ROLES[role])
        tried, name = self._placed(self._ir, metric, operand, title, after=role in ("whole", "count"))
        if not _is_valid(tried, self._ontology):
            return
        self._ir = tried
        found = self._found.setdefault(metric.ref, {})
        found[role] = name
        now, base = found.get("now") or found.get("minuend"), found.get("before") or found.get("base")
        if now and base:
            self._pairs[metric.ref] = now, base
        if role == "before" and metric.calc and isinstance(metric.calc[-1], Change) and metric.calc[-1].output == "pct_change":
            self._leads[metric.ref] = name

    def add_criterion(self, metric: ResultMetric) -> None:
        """행을 고르거나 놓은 기준. 물은 열과 섞이지 않게 맨 뒤에 둔다."""
        title = titles_of(self._asked.model_copy(update={"metrics": [_unnamed(metric)]}), self._ontology)
        tried, name = self._placed(self._ir, None, metric, next(reversed(title.values())))
        if _is_valid(tried, self._ontology):
            self._ir = tried

    def filled(self, ranges: tuple[EntityDimension, ...]) -> Filled:
        asked = {item.ref for item in self._asked.shown_metrics}
        added = frozenset(item.ref for item in self._ir.shown_metrics if item.ref not in asked)
        return Filled(
            self._ir.model_copy(update={"metrics": [*self._ir.metrics, *self._asides]}), self._ontology, added,
            {name: title for name, title in self._titles.items() if name in added},
            tuple(self._parts), self._pairs, self._leads,
            {name: found["ranked"] for name, found in self._found.items() if "ranked" in found}, ranges, len(self._asides),
        )

    def _placed(
        self, ir: IR, metric: ResultMetric | None, operand: ResultMetric, title: str, *, after: bool = False,
    ) -> tuple[IR, str]:
        """`operand`를 `metric`의 앞이나 뒤에 넣은 IR과 그 이름. 이미 보이는 값이면 그대로 둔다."""
        metrics = [*ir.metrics]
        same = next((item for item in metrics if _measures(item) == _measures(operand)), None)
        if same is not None and not same.hidden:
            return ir, same.ref
        if same is None:
            if metric is not None and title in {item.name for item in (*metrics, *self._asides)}:
                title = f"{title} ({titles_of(self._asked, self._ontology)[metric.ref]})"
            shown = operand.model_copy(update={"name": _untaken(title, [*metrics, *self._asides], ir), "hidden": False})
        else:
            metrics.remove(same)
            shown = same.model_copy(update={"hidden": False})
            if not same.name or same.ref.isascii():
                self._titles[same.ref] = title
        at = len(metrics) if metric is None else next(i for i, item in enumerate(metrics) if item.ref == metric.ref) + after
        metrics.insert(at, shown)
        return ir.model_copy(update={"metrics": metrics}), shown.ref

    def _counts_already(self, metric: ResultMetric, count: ResultMetric) -> bool:
        """질문이 평균과 같은 대상을 센 값을 이미 물었는지."""
        owner = _measured_concepts(metric, self._ontology)
        return any(
            isinstance(item, MetricRef) and not item.calc and not item.each and not item.top
            and item.split_by == count.split_by and are_alike(item.filters, count.filters)
            and _narrowing_rules(item, metric, self._ontology) == _narrowing_rules(metric, metric, self._ontology)
            and unit_of(item, self._ontology).counts in owner
            for item in self._asked.shown_metrics
        )


def _shown_like(metric: ResultMetric, original: ResultMetric, ontology: Ontology) -> ResultMetric:
    """단위가 같은 원값은 질문이 정한 단위와 자릿수로 보인다."""
    if metric.display is None or unit_of(metric, ontology) != unit_of(original, ontology):
        return original
    return original.model_copy(update={"display": metric.display})


def _with_measured(ontology: Ontology) -> Ontology:
    """평균과 중앙값마다 거기 든 값을 세는 지표를 더한 온톨로지."""
    counts = {
        measured_id(id_): metric.model_copy(update={"id": measured_id(id_), "aggregation": Aggregation.MEASURED})
        for id_, metric in ontology.metrics.items()
        if isinstance(metric, BaseMetric) and metric.aggregation in _AVERAGES
    }
    return replace(ontology, metrics={**ontology.metrics, **counts})


def measured_id(metric: str) -> str:
    return f"{metric}_measured"


def _measured_concepts(metric: ResultMetric, ontology: Ontology) -> set[str]:
    """평균한 값을 하나씩 가진 개체와, 그 값이 속한 개체."""
    if not isinstance(metric, MetricRef):
        return {metric.per} if isinstance(metric.per, str) else set()
    item = ontology.metrics[metric.id]
    if not isinstance(item, BaseMetric):
        return set()
    owners = {
        concept.id for concept in ontology.concepts.values() for attribute in concept.attributes
        if attribute.source.table == item.source.table and attribute.source.column in item.source.columns
    }
    return {item.grain.concept, *owners}


def _narrowing_rules(metric: MetricRef | ValueAggregate, averaged: ResultMetric, ontology: Ontology) -> set[str]:
    """`metric`에 늘 걸리는 규칙. 평균을 낼 값이 비지 않았는지만 보는 규칙은 뺀다."""
    item, value = (ontology.metrics[one.id] if isinstance(one, MetricRef) else None for one in (metric, averaged))
    columns = value.source.columns if isinstance(value, BaseMetric) else []
    filled = {f"{column} IS NOT NULL" for column in columns}
    rules = item.default_filters if isinstance(item, BaseMetric) else []
    return {ref.rule for ref in rules if ontology.rules[ref.rule].condition.strip() not in filled}


def _with_size(ir: IR, ontology: Ontology) -> Filled:
    """열로 펼친 비중의 분모가 행마다 하나면 그 값을 더한다(코호트 크기). 다른 원값은 칸이 두세 배로 늘어 더하지 않는다."""
    assert ir.spread is not None
    metric = ir.shown_metrics[0]
    down = [ref.ref for ref in ir.dimensions if ref.ref != ir.spread.dimension]
    match metric.calc:
        case [Share(within=within)] if within and set(within) == set(down) and isinstance(metric, MetricRef):
            pass
        case _:
            return Filled(ir, ontology)
    whole = metric.model_copy(update={
        "name": None, "display": None, "calc": [],
        "split_by": {ref: target for ref, target in metric.split_by.items() if ref != ir.spread.dimension},
    })
    name = _untaken(_title(whole, metric, ir, ontology, _ROLES["whole"]), ir.metrics, ir)
    whole = whole.model_copy(update={"name": name})
    size = IR(
        metrics=[whole], dimensions=[ref for ref in ir.dimensions if ref.ref != ir.spread.dimension], filters=ir.filters,
    )
    return Filled(ir, ontology, size=size if _is_valid(size, ontology) else None)


def _is_valid(ir: IR, ontology: Ontology) -> bool:
    """보이는 행의 합계에서 더할 수 없는 원값은 합계 칸이 비므로, 합계 행은 보지 않는다."""
    if ir.totals == "shown":
        ir = ir.model_copy(update={"totals": None})
    return validate(ir, ontology) == Problems(missing=[], rejected=[])


def compiled_with(filled: Filled, ir: IR, ontology: Ontology) -> Compiled:
    """원값을 더한 IR의 SQL. 기준과 조건, 안내는 LLM이 적은 `ir`의 것이다. 등급의 값 범위는 `ranges`의
    차례대로 마지막 열들에 있고, `size`가 있으면 그 값이 마지막 열이다. 둘 다 `columns`에는 없다.

    질문이 순서를 정하지 않은 행은 첫 지표가 큰 순이다. 첫 지표가 행마다 분모가 다른 비율이면 분모가, 증감률이면 비교 기간의
    값이 큰 순이다. 비율이 큰 순이면 분모가 아주 작은 행이 앞에 온다.
    """
    own, whole = compile_ir(ir, ontology), compile_ir(filled.ir, filled.ontology)
    whole = replace(
        whole, basis=own.basis, conditions=own.conditions, notes=own.notes, without_values=own.without_values,
        left_out=own.left_out, titles=whole.titles | filled.titles,
    )
    if filled.size is not None:
        return replace(whole, query=_joined_with(whole.query, compile_ir(filled.size, ontology)))
    if ir.spread is not None:
        return whole
    first = ir.shown_metrics[0].ref
    base = next((item for item in filled.ir.shown_metrics if item.ref == filled.leads.get(first)), None)
    leads = base.ref if base is not None and base.split(ir.dimensions) else first
    ends = [exp.alias_(grade_ends(ref, ontology).subquery(), f"__ends_{place}") for place, ref in enumerate(filled.ranges)]
    return replace(whole, query=whole.query.select(*ends), leads=[item.ref for item in filled.ir.shown_metrics].index(leads))


def _joined_with(query: exp.Select, size: Compiled) -> exp.Select:
    """행마다 `size`의 값을 마지막 열로 붙인 조회."""
    keys, counted = size.columns[:size.dimensions], size.query.copy()
    counted.set("order", None)
    renamed = exp.select(*(
        exp.column(name, quoted=True).as_(alias, quoted=True)
        for name, alias in zip(size.columns, [*(f"__key_{place}" for place in range(len(keys))), "__size"], strict=True)
    )).from_(counted.subquery("counted"))
    on = exp.and_(*(
        exp.NullSafeEQ(this=exp.column(name, quoted=True), expression=exp.column(f"__key_{place}", quoted=True))
        for place, name in enumerate(keys)
    ))
    cells, order = query.copy(), query.args.get("order")
    cells.set("order", None)
    joined = exp.select(
        exp.Column(this=exp.Star(), table=exp.to_identifier("cells")), exp.column("__size", quoted=True)
    ).from_(cells.subquery("cells")).join(renamed.subquery("sizes"), on=on, join_type="left")
    joined.set("order", order)
    return joined


def _title(metric: ResultMetric, derived: ResultMetric, ir: IR, ontology: Ontology, role: str) -> str:
    """더한 열의 제목. 조건까지 적어 길어지면 어느 열의 분자나 비교 기간 값인지로 적는다."""

    def titled(update: dict[str, object]) -> str:
        plain = _unnamed(metric).model_copy(update=update)
        return titles_of(ir.model_copy(update={"metrics": [plain]}), ontology)[plain.ref]

    title = titled({"top": None})
    if metric.top:
        title = f"상위 {entity_name(metric.top.per, ontology)} {metric.top.n}개의 {title}"
    if len(title) <= _MAX_TITLE:
        return title
    of = f"{titles_of(ir, ontology)[derived.ref]}의 {role}"
    if metric.calc:
        return of
    return f"{titled({'top': None, 'filters': [], 'each': None})} ({of})"


def originals_of(metric: ResultMetric, ir: IR, ontology: Ontology) -> list[Original]:
    """비율이 아닌 열에서 계산에 쓴 값. 앞 계산까지 한 값 하나만 거슬러 올라가고, 그 값의 원값은 더하지 않는다."""
    match metric.calc:
        case []:
            return [*_measured(metric, ontology)]
        case [*first, Change() as change]:
            now = _unnamed(metric).model_copy(update={"calc": first})
            periods = compared_periods(metric, change, ir, ontology)
            names = [None, None] if periods is None else [
                f"{period_name(period)} {_title(now, metric, ir, ontology, _ROLES[role])}"
                for period, role in zip(periods, ("before", "now"), strict=True)
            ]
            found = [Original("now", now, names[1])]
            if change.output != "previous":
                calc = [*first, change.model_copy(update={"output": "previous"})]
                found.insert(0, Original("before", _unnamed(metric).model_copy(update={"calc": calc}), names[0]))
            return found
        case [*first, Minus() as minus]:
            now = _unnamed(metric).model_copy(update={"calc": first})
            steps = [divisor_of(minus, calc) if isinstance(calc, Divide) else calc for calc in first]
            base = _named(minus, ir) or MetricRef.model_construct(
                **{name: getattr(minus, name) for name in Measure.model_fields}, id=minus.metric, calc=steps,
            )
            return [Original("minuend", now), Original("base", base)]
        case [Share() as share, RunningTotal()]:
            plain = _unnamed(metric)
            return [
                Original("summed", plain.model_copy(update={"calc": []})),
                Original("summed", plain.model_copy(update={"calc": [share]})),
            ]
        case [*first, Rank()]:
            return [Original("ranked", _unnamed(metric).model_copy(update={"calc": first}))]
        case [*first, RunningTotal()]:
            return [Original("summed", _unnamed(metric).model_copy(update={"calc": first}))]
        case [*first, MovingAverage()]:
            return [Original("averaged", _unnamed(metric).model_copy(update={"calc": first}))]
        case [*first, Divide() as divide]:
            before = [Original("divided", _unnamed(metric).model_copy(update={"calc": first}))] if first else []
            divisor = _divisor(divide)
            name = None if isinstance(divide.metric, str) or isinstance(divide.metric.of, EntityMetric) else measured_title(divide.metric, ontology)
            return [*before, Original("count" if unit_of(divisor, ontology).counts else "whole", divisor, name)]
        case [*_, Share() | Step()]:
            return []
        case _:
            raise NotImplementedError(f"원값을 정하지 않은 계산: {metric.calc[-1].type}")


def _measured(metric: ResultMetric, ontology: Ontology) -> Iterator[Original]:
    """평균, 중앙값, 백분위수를 낸 값의 개수. 기간마다 구한 값의 평균은 기간의 수를 센 것이 아니므로 더하지 않는다."""
    if metric.each is not None:
        return
    if isinstance(metric, ValueAggregate):
        if metric.aggregate in ("avg", "median", "percentile"):
            counted = _unnamed(metric).model_copy(update={"aggregate": Aggregation.MEASURED.lower(), "at": None})
            name = f"{entity_name(metric.per, ontology)} 수" if isinstance(metric.per, str) else "건수"
            yield Original("count", counted, f"집계한 {name}")
        return
    item = ontology.metrics[metric.id]
    if isinstance(item, RatioMetric):
        yield Original("count", _unnamed(metric).model_copy(update={"id": item.denominator}))
    elif item.aggregation in _AVERAGES:
        by_row = _is_per_concept(item, ontology)
        name = f"{entity_name(item.grain.concept, ontology)} 수" if by_row else "건수"
        yield Original("count", _unnamed(metric).model_copy(update={"id": measured_id(metric.id)}), f"집계한 {name}")


def _is_per_concept(metric: BaseMetric, ontology: Ontology) -> bool:
    """값이 지표의 개체마다 하나인지. 고객과 판매자 사이 거리처럼 다른 조합마다 하나면 아니다."""
    return not any(
        attribute.one_per for attribute in ontology.concepts[metric.grain.concept].attributes
        if attribute.source.table == metric.source.table and attribute.source.column in metric.source.columns
    )


def _divisor(divide: Divide) -> ResultMetric:
    """나눈 지표를 결과의 열로 적은 것."""
    fields = {name: getattr(divide, name) for name in Measure.model_fields}
    if isinstance(divide.metric, str):
        return MetricRef.model_construct(**fields, id=divide.metric)
    value = divide.metric
    return ValueAggregate.model_construct(
        **fields, aggregate=value.aggregate, at=value.at, per=value.per, of=value.of, name=_PLAIN,
    )


def _named(minus: Minus, ir: IR) -> ResultMetric | None:
    found = next((item for item in ir.metrics if item.name == minus.metric), None)
    return found and _unnamed(found)


def _unnamed(metric: ResultMetric) -> ResultMetric:
    return metric.model_copy(update={
        "name": None if isinstance(metric, MetricRef) else _PLAIN, "display": None, "hidden": False,
    })


def _criteria(ir: IR, ontology: Ontology) -> Iterator[ResultMetric]:
    """결과의 행을 고르거나 놓은 지표. 대상에 건 조건은 결과와 같은 행을 셌을 때만 표의 값과 맞는다.

    대상마다 통째로 남기거나 빼는 조건은 남은 대상의 값을 바꾸지 않으므로 견주지 않는다.
    """
    hidden = {item.ref: item for item in ir.metrics if item.hidden}
    for item in ir.having:
        if isinstance(item, ColumnHaving) and item.column in hidden:
            yield hidden[item.column]
        elif isinstance(item, Having):
            yield MetricRef(id=item.metric, params=item.params, orders=item.orders)
    for order in ir.order_by:
        if order.by in hidden:
            yield hidden[order.by]
    split = [ref.id for ref in ir.dimensions if isinstance(ref, DimensionRef) and not ref.grain and not ref.bins]
    for condition in ir.filters:
        if not isinstance(condition, MetricFilter) or not isinstance(condition.metric, str):
            continue
        if condition.per in split and (metric := _entity_value(condition, ir.filters, ontology)):
            yield metric


def _row_filters(filters: Sequence[Filter], per: Per, ontology: Ontology) -> list[Filter]:
    """`per`의 개체를 통째로 남기거나 빼는 조건을 뺀, 개체 안의 행을 고르는 조건."""

    def keeps_whole(item: Filter) -> bool:
        if isinstance(item, MetricFilter):
            return item.per == per
        if not isinstance(per, str) or per not in ontology.concepts:
            return False
        if isinstance(item, SegmentFilter):
            return all(rule.scope.concept == per for rule in ontology.rule_chain(item.rule))
        if isinstance(item, DimensionFilter):
            return not value_fan_outs(item.dimension, per, ontology)
        return isinstance(item, TimeRangeFilter) and not value_fan_outs(DimensionRef(id=item.dimension), per, ontology)

    return [item for item in filters if not keeps_whole(item)]


def _entity_value(condition: MetricFilter, asked: list[Filter], ontology: Ontology) -> MetricRef | None:
    """대상마다 구해 조건을 건 값을 결과의 열로 적은 것. 결과와 다른 행을 셌으면 열로 적지 못한다."""
    counted = [condition.filters, *(
        operand.filters for operand in (condition.divide, condition.minus) if operand is not None and operand.filters is not None
    )]
    rows = _row_filters(asked, condition.per, ontology)
    if not all(are_alike(_row_filters(filters, condition.per, ontology), rows) for filters in counted):
        return None
    calc: list[Calc] = []
    if (by := condition.divide) is not None:
        calc = [Divide(type="divide", metric=by.metric, params=by.params, orders=condition.orders)]
    elif (less := condition.minus) is not None:
        calc = [Minus(type="minus", metric=less.metric, params=less.params, orders=condition.orders, absolute=less.absolute)]
    return MetricRef(id=condition.metric, params=condition.params, orders=condition.orders, calc=calc)


def _operands(metric: ResultMetric, ir: IR, ontology: Ontology) -> tuple[MetricRef, MetricRef | None] | None:
    """비율인 열의 분자와 분모. 평균처럼 단위가 남는 나눗셈과, 비율에 다른 계산을 더한 열은 `originals_of`가 본다.

    이웃한 단계와의 비율은 단계마다의 값 하나면 분자와 분모가 모두 보인다.
    """
    if not isinstance(metric, MetricRef) or not unit_of(metric, ontology).is_ratio:
        return None
    plain = metric.model_copy(update={"name": None, "display": None, "calc": []})
    match metric.calc:
        case [] if metric.each is None and isinstance(item := ontology.metrics[metric.id], RatioMetric):
            part, whole = (
                plain.model_copy(update={
                    "id": id_,
                    "params": {key: value for key, value in metric.params.items() if key in ontology.metric_parameters(id_)},
                })
                for id_ in (item.numerator, item.denominator)
            )
            return part, whole
        case [Step()]:
            return plain, None
        case [Share(within=within)]:
            others: dict[str, str | None] = {ref.ref: None for ref in ir.dimensions if ref.ref not in within}
            return plain, plain.model_copy(update={"split_by": plain.split_by | others})
        case [Divide(metric=str() as id_) as by]:
            return plain, plain.model_copy(update={
                "id": id_, "orders": by.orders, "params": by.params, "filters": by.filters, "each": by.each,
                "top": by.top, "split_by": by.split_by,
            })
        case _:
            return None


def _is_within(part: MetricRef, whole: MetricRef | None, ontology: Ontology) -> bool:
    """분자가 분모로 센 것의 일부인지. 단위가 남지 않는 온톨로지 비율은 분자가 분모의 일부로 정의돼 있다."""
    if whole is None or part.each or whole.each:
        return False
    item = ontology.metrics[part.id]
    is_defined = any(
        isinstance(ratio, RatioMetric) and (ratio.numerator, ratio.denominator) == (part.id, whole.id)
        and metric_unit(ratio.id, ontology).is_ratio
        for ratio in ontology.metrics.values()
    )
    is_same = part.id == whole.id and part.params == whole.params
    return (
        (is_defined or is_same) and isinstance(item, BaseMetric) and item.aggregation.adds_up
        and whole.top in (None, part.top) and whole.orders in (part.orders, "all")
        and all(one in part.filters for one in whole.filters)
        and all(target is None or target == part.split_by.get(ref) for ref, target in whole.split_by.items())
        and all(ref in whole.split_by for ref in part.split_by)
    )


def _measures(metric: ResultMetric) -> ResultMetric:
    return metric.model_copy(update={"name": None, "display": None, "hidden": False})


def _untaken(name: str, metrics: Sequence[ResultMetric], ir: IR) -> str:
    taken = {ref.ref for ref in (*ir.dimensions, *metrics)}
    while name in taken:
        name += "_2"
    return name
