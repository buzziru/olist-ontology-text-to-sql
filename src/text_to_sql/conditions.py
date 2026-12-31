"""IR에 적힌 조건을 사용자가 읽을 말로 옮긴다. 질문을 잘못 옮긴 IR을 답에서 알아보게 하려는 것이다."""

from collections.abc import Iterator, Sequence
from datetime import date, timedelta
from itertools import chain, count

from text_to_sql.grouped import with_grouped
from text_to_sql.ir import (
    AGGREGATE_NAMES,
    IR,
    UNRESOLVED,
    Aggregated,
    Calc,
    Change,
    ColumnHaving,
    Dimension,
    DimensionFilter,
    DimensionHaving,
    DimensionRef,
    Divide,
    Elapsed,
    EntityDimension,
    EntityMetric,
    Filter,
    FromResult,
    HasGroup,
    Measure,
    MetricFilter,
    MetricRef,
    MetricUse,
    Minus,
    MovingAverage,
    PairDimension,
    Per,
    PerEntity,
    PeriodUnit,
    Rank,
    ResultFilter,
    RunningTotal,
    SecondOfPair,
    SegmentFilter,
    Share,
    Step,
    TimeRangeFilter,
    ValueAggregate,
    ValueDivisor,
    operands_of,
)
from text_to_sql.joins import narrows_pair
from text_to_sql.ontology import CategoryDimension, Ontology, TimeDimension, label_of
from text_to_sql.periods import range_before, time_bounds
from text_to_sql.values import Grain, Op

_COMPARED = {Op.GT: "초과", Op.GTE: "이상", Op.LT: "미만", Op.LTE: "이하"}
_UNITS = {
    PeriodUnit.DAY: "일", PeriodUnit.WEEK: "주", PeriodUnit.MONTH: "개월",
    PeriodUnit.QUARTER: "분기", PeriodUnit.YEAR: "년",
}
_PERIODS = {unit.value for unit in _UNITS}
_GRAINS = {
    Grain.DAY: "일", Grain.WEEK: "주", Grain.MONTH: "월", Grain.QUARTER: "분기", Grain.YEAR: "연도",
    Grain.DAY_OF_WEEK: "요일", Grain.MONTH_OF_YEAR: "연도를 가리지 않은 월", Grain.HOUR: "시간대",
}
_ELAPSED = {
    "hour": "시간", "day": "일수", "week": "주 수", "month": "달 수(달력의 달로 셈)",
    "full_month": "달 수(꽉 찬 달로 셈)",
}


def titles_of(ir: IR, ontology: Ontology) -> dict[str, str]:
    """결과 열의 참조 이름마다 사용자에게 보일 제목. `group_with`로 함께 나누는 차원과 짝의 둘째 열도 든다.

    LLM이 적은 `name`이 있으면 그것을 쓴다. 없거나 온톨로지의 id를 적었으면 온톨로지의 별칭에 계산과 그 열에만 걸린
    조건을 붙여 짓는다. 지은 제목이 다른 제목과 같으면 세는 주문을, 그래도 같으면 번호를 붙인다.
    """
    dimensions = with_grouped(ir.dimensions, ontology)
    ids = {*ontology.metrics, *ontology.dimensions}
    unnamed = {ref.ref for ref in (*dimensions, *ir.metrics) if ref.ref in ids}
    unnamed |= {ref.ref for ref in dimensions if isinstance(ref, SecondOfPair) and ref.name in ids}
    refs = [ref.ref for ref in (*dimensions, *ir.metrics)]
    titles = {ref: ref for ref in refs if ref not in unnamed}
    for ref in dimensions:
        if ref.ref in unnamed:
            titles[ref.ref] = _told_apart(_dimension_title(ref, ontology), [], titles)
    for metric in ir.metrics:
        if metric.ref in unnamed:
            title = (
                _metric_title(metric, ir, titles, ontology) if isinstance(metric, MetricRef)
                else _value_title(metric, ontology)
            )
            orders = "모든 상태의 주문" if metric.orders == "all" else "배송 완료 주문"
            titles[metric.ref] = _told_apart(title, [orders], titles)
    return {ref: titles[ref] for ref in refs}


def _told_apart(title: str, more: list[str], titles: dict[str, str]) -> str:
    taken = set(titles.values())
    choices = chain([title], (f"{title} ({part})" for part in more), (f"{title} {n}" for n in count(2)))
    return next(choice for choice in choices if choice not in taken)


def _dimension_title(ref: Dimension, ontology: Ontology) -> str:
    match ref:
        case DimensionRef():
            return _dimension(ref, ontology) + (" 구간" if ref.bins else "")
        case EntityDimension():
            made = " 구간" if ref.bins or ref.top_percent else " 등급" if ref.ntile or ref.cumulative_share else ""
            return f"{entity_name(ref.per, ontology)}별 {_per_entity(ref, ontology)[0]}{made}"
        case SecondOfPair():
            return f"{label_of(ontology.dimensions[ref.pair])} 2"
        case PairDimension():
            return f"{label_of(ontology.dimensions[ref.pair])} 1"


def _value_title(metric: ValueAggregate, ontology: Ontology) -> str:
    if not isinstance(metric.of, EntityMetric):
        return measured_title(metric, ontology)
    value, _ = _per_entity(metric.of, ontology)
    return f"{entity_name(metric.per, ontology)}마다 구한 {value}의 {metric.summary}"


def _metric_title(metric: MetricRef, ir: IR, titles: dict[str, str], ontology: Ontology) -> str:
    measures = [metric, *operands_of(metric)]
    parts = [
        (_measure_title(use, measure, ontology), _narrowed(use, measure, ir, titles, ontology))
        for use, measure in zip(ir.column_uses(metric), measures, strict=True)
    ]
    if len({measure.orders for measure in measures}) > 1:
        parts = [
            (text, [*narrowed, *_orders(measure.orders)]) for (text, narrowed), measure in zip(parts, measures, strict=True)
        ]
    shared = parts[0][1] if all(narrowed == parts[0][1] for _, narrowed in parts) else []
    texts = iter([f"{text}{_in_brackets([] if shared else narrowed)}" for text, narrowed in parts])
    title = next(texts)
    for calc in metric.calc:
        if isinstance(calc, Divide):
            title = f"{_grouped(title)} ÷ {next(texts)}"
        elif isinstance(calc, Minus):
            title = _minus_title(title, metric.calc[0], texts, ir, titles)
            title = f"절댓값({title})" if calc.absolute else title
        else:
            title = f"{_grouped(title)} {_step_title(calc, ir, titles)}"
    within = [
        f"{titles[name]}마다" for calc in metric.calc if isinstance(calc, (Share, Rank)) for name in calc.within
    ]
    return title + _in_brackets([*shared, *within])


def _minus_title(title: str, first: Calc, texts: Iterator[str], ir: IR, titles: dict[str, str]) -> str:
    """앞에 한 계산은 뺄 지표에도 같이 한다."""
    subtracted = next(texts)
    if isinstance(first, Divide):
        subtracted = f"{subtracted} ÷ {next(texts)}"
    elif not isinstance(first, Minus):
        subtracted = f"{subtracted} {_step_title(first, ir, titles)}"
    return f"{title} - {subtracted}"


def _grouped(title: str) -> str:
    return f"({title})" if " ÷ " in title or " - " in title else title


def _step_title(calc: Calc, ir: IR, titles: dict[str, str]) -> str:
    match calc:
        case Share():
            return "비중"
        case RunningTotal():
            return "누적"
        case Rank():
            return "순위"
        case MovingAverage():
            along = _along(calc.along, ir)
            grain = along.grain if isinstance(along, DimensionRef) else None
            return f"{calc.n}{_UNITS[PeriodUnit(grain)] if grain in _PERIODS else '행'} 이동평균"
        case Change():
            output = {"previous": "값", "difference": "대비 차이", "pct_change": "대비 증감률"}[calc.output]
            return f"{calc.shift}{_UNITS[calc.unit]} 전 {output}"
        case Step():
            along = titles[_along(calc.along, ir).ref]
            return f"대비 다음 {along}의 비율" if calc.to == "next" else f"앞 {along} 대비 비율"
        case Minus() | Divide():
            raise ValueError("빼기와 나누기는 다른 지표의 제목이 있어야 짓는다")


def _along(name: str, ir: IR) -> Dimension:
    """계산이 따라가는 결과의 차원. 이름이나 id로 적는다."""
    return next(ref for ref in ir.dimensions if name in (ref.ref, ref.id if isinstance(ref, DimensionRef) else None))


def _measure_title(use: MetricUse, measure: Measure, ontology: Ontology) -> str:
    title = measured_title(use.metric, ontology)
    if "days" in use.params:
        title = title.replace("N일", f"{use.params['days']}일")
    if measure.each is None:
        return title
    return f"{title}의 {_GRAINS[measure.each.grain]}별 {AGGREGATE_NAMES[measure.each.stat]}"


def _narrowed(
    use: MetricUse, measure: Measure, ir: IR, titles: dict[str, str], ontology: Ontology
) -> list[str]:
    """지표 하나에만 걸린 조건과, 결과의 차원과 다르게 나눈 기준."""
    found = [filter_text(item, ontology) for item in use.filters if item not in ir.filters]
    for ref, other in measure.split_by.items():
        found.append(f"{titles[ref]} 구분 없이" if other is None else f"{label_of(ontology.dimensions[other])} 기준")
    if measure.top is not None:
        found.append(f"행마다 값이 큰 {entity_name(measure.top.per, ontology)} {measure.top.n}개만")
    return found


def conditions_of(ir: IR, ontology: Ontology) -> list[str]:
    """결과 전체에 걸린 조건, 열 하나에만 걸린 조건, 개체를 묶은 기준, 결과 행을 고른 조건을 차례로 낸다."""
    titles = titles_of(ir, ontology)
    return [
        *_common_conditions(ir, ontology),
        *_column_conditions(ir, titles, ontology),
        *periods_compared(ir, titles, ontology),
        *(_entity_group(ref, titles, ontology) for ref in ir.dimensions if isinstance(ref, EntityDimension)),
        *(_named_ranges(ref, titles, ontology) for ref in ir.dimensions if isinstance(ref, DimensionRef) and ref.labels),
        *_row_conditions(ir, titles, ontology),
    ]


def _common_conditions(ir: IR, ontology: Ontology) -> Iterator[str]:
    pair = next((ref for ref in ir.dimensions if isinstance(ref, PairDimension)), None)
    for item in ir.filters:
        both = "짝의 양쪽 모두 " if pair is not None and narrows_pair(item, ontology) else ""
        yield f"{both}{filter_text(item, ontology)}"
    if pair is not None and pair.same:
        yield f"짝의 양쪽이 같은 것: {', '.join(label_of(ontology.dimensions[id_]) for id_ in pair.same)}"


def _column_conditions(ir: IR, titles: dict[str, str], ontology: Ontology) -> Iterator[str]:
    for metric in ir.metrics:
        title = titles[metric.ref]
        roles = [None, *("뺀" if isinstance(operand, Minus) else "나눈" for operand in operands_of(metric))]
        found: list[str] = []
        for role, use in zip(roles, ir.column_uses(metric), strict=True):
            own = [filter_text(item, ontology) for item in use.filters if item not in ir.filters]
            if parts := [*own, *_params(use.params)]:
                column = title if role is None else f"{title} 계산에서 {role} {measured_title(use.metric, ontology)}"
                found.append(f"{column}에만: {', '.join(parts)}")
        for role, measure in zip(roles, (metric, *operands_of(metric)), strict=True):
            if measure.top is not None:
                column = title if role is None else f"{title} 계산에서 {role} 값"
                found.append(f"{column}: 행마다 값이 큰 {entity_name(measure.top.per, ontology)} {measure.top.n}개만 더함")
        if isinstance(metric, ValueAggregate) and isinstance(metric.of, EntityMetric):
            value, inside = _per_entity(metric.of, ontology)
            entity = entity_name(metric.per, ontology)
            inside.append("집계할 행이 없으면 뺌")
            found.append(f"{title}: {entity}마다 구한 {value}의 {metric.summary}{_in_brackets(inside)}")
        yield from dict.fromkeys(found)


def periods_compared(ir: IR, titles: dict[str, str], ontology: Ontology) -> list[str]:
    """증감을 구한 비교 기간. 기간마다 나눈 결과는 행마다 비교하므로 얼마나 앞선 기간인지를 낸다."""
    found: dict[str, list[str]] = {}
    for metric in ir.metrics:
        for change in (calc for calc in metric.calc if isinstance(calc, Change)):
            if change.compared_in(metric.split(ir.dimensions)):
                period = f"행마다 {change.shift}{_UNITS[change.unit]} 전"
            else:
                bounds = [
                    time_bounds(range_before(item, change, ontology), ontology)
                    for item in [*ir.filters, *metric.filters]
                    if isinstance(item, TimeRangeFilter) and item.dimension == change.time_dimension
                ]
                start = max((start for start, _ in bounds if start is not None), default=None)
                end = min((end for _, end in bounds if end is not None), default=None)
                shared = [(start, end)] if start is None or end is None or start < end else bounds
                period = ", ".join(
                    _range(TimeRangeFilter(
                        kind="time_range", dimension=change.time_dimension, start=start, end=end), ontology)
                    for start, end in shared
                )
            found.setdefault(period, []).append(titles[metric.ref])
    if len(found) == 1:
        return [f"비교 기간: {period}" for period in found]
    return [f"{', '.join(columns)}의 비교 기간: {period}" for period, columns in found.items()]


def _entity_group(ref: EntityDimension, titles: dict[str, str], ontology: Ontology) -> str:
    entity = entity_name(ref.per, ontology)
    metric, inside = _per_entity(ref, ontology)
    group = f"{entity}별 {metric}"
    if ref.cumulative_share is not None:
        edges = ", ".join(f"{edge:g}%" for edge in ref.cumulative_share)
        group = f"{metric} 내림차순으로 {entity}의 비중을 쌓아 {edges}에서 나눈 등급"
    elif isinstance(ref.top_percent, list):
        edges = ", ".join(f"{edge:g}%" for edge in ref.top_percent)
        group = f"{metric} 내림차순으로 {entity} 수의 상위 {edges}에서 나눈 구간"
    elif ref.top_percent is not None:
        group = f"{entity} 중 {metric} 상위 {ref.top_percent:g}%"
    elif ref.ntile is not None:
        group += f"에 따라 나눈 1~{ref.ntile}등급(1등급이 가장 {'작음' if ref.smallest_first else '큼'})"
    if ref.labels:
        group += f", 이름은 {'작은' if ref.bins or ref.smallest_first else '큰'} 쪽부터 {', '.join(ref.labels)}"
    if ref.labels and ref.bins:
        group += f"(경계 {', '.join(f'{edge:g}' for edge in ref.bins)})"
    return f"{titles[ref.ref]}: {group}{_in_brackets(inside)}"


def _named_ranges(ref: DimensionRef, titles: dict[str, str], ontology: Ontology) -> str:
    edges = ", ".join(f"{edge:g}" for edge in ref.bins or [])
    return f"{titles[ref.ref]}: {_dimension(ref, ontology)}의 구간, 이름은 작은 쪽부터 {', '.join(ref.labels)}(경계 {edges})"


def _row_conditions(ir: IR, titles: dict[str, str], ontology: Ontology) -> Iterator[str]:
    named = titles | {ref.ref: _dimension(ref, ontology) for ref in ir.dimensions if isinstance(ref, DimensionRef)}
    for item in ir.having:
        if isinstance(item, DimensionHaving):
            ref = next(ref for ref in ir.dimensions if ref.ref == item.dimension)
            compared = _compared(item.op, item.value, ref, ontology)
            yield f"결과 행: {named.get(item.dimension, item.dimension)} {compared}"
        elif isinstance(item, ColumnHaving):
            yield f"결과 행: {titles[item.column]} {_compared(item.op, item.value, None, ontology)}"
        else:
            extra = [*_params(item.params), *_orders(item.orders)]
            value = _compared(item.op, item.value, None, ontology)
            yield f"결과 행: {label_of(ontology.metrics[item.metric])} {value}{_in_brackets(extra)}"
    if ir.spread is not None:
        name = named.get(ir.spread.dimension, ir.spread.dimension)
        yield f"결과 열: {name}" + (f" 가운데 전체 값이 {'작은' if ir.spread.smallest_first else '큰'} {ir.spread.n}개" if ir.spread.n else "")
    if ir.limit is not None:
        order = ", ".join(
            f"{named.get(item.by, item.by)} {'내림차순' if item.direction == 'desc' else '오름차순'}"
            for item in ir.order_by
        )
        per = ", ".join(named.get(name, name) for name in ir.limit.per)
        yield f"결과 행: {f'{per}마다 ' if per else ''}{order} {ir.limit.n}개".replace("  ", " ")


def filter_text(item: Filter, ontology: Ontology) -> str:
    match item:
        case TimeRangeFilter():
            return f"{label_of(ontology.dimensions[item.dimension])}: {_range(item, ontology)}"
        case ResultFilter():
            return f"{_dimension(item.dimension, ontology)}: 질문 {item.turn}의 결과에 나온 것 모두"
        case FromResult() | HasGroup():
            raise ValueError(UNRESOLVED)
        case DimensionFilter():
            return f"{_dimension(item.dimension, ontology)}: {_compared(item.op, item.value, item.dimension, ontology)}"
        case SegmentFilter():
            rule = ontology.rules[item.rule].description.split(". ")[0].strip().rstrip(".")
            return f"{'다음이 아닌 것: ' if item.negate else ''}{rule}{_in_brackets(_params(item.params))}"
        case MetricFilter():
            return _metric_filter(item, ontology)


def _metric_filter(item: MetricFilter, ontology: Ontology) -> str:
    value, inside = _per_entity(item, ontology)
    compared = _compared(item.op, item.value, None, ontology)
    return f"{entity_name(item.per, ontology)}마다 {value}: {compared}{_in_brackets(inside)}"


def _per_entity(item: PerEntity, ontology: Ontology) -> tuple[str, list[str]]:
    """개체마다 구한 값의 이름과 그 집계에 걸린 조건."""
    value = measured_title(item.metric, ontology)
    inside = [*(filter_text(nested, ontology) for nested in item.filters), *_params(item.params), *_orders(item.orders)]
    for operand, sign, role in ((item.minus, "-", "뺀"), (item.divide, "÷", "나눈")):
        if operand is None:
            continue
        value = f"{value} {sign} {measured_title(operand.metric, ontology)}"
        own = [filter_text(nested, ontology) for nested in operand.filters or []] or ["조건 없음"] * (
            operand.filters is not None and bool(item.filters)
        )
        inside += [f"{role} 값에만 {part}" for part in (*own, *_params(operand.params))]
    if item.minus is not None and item.minus.absolute:
        value = f"절댓값({value})"
    return value, inside


def measured_title(metric: Aggregated | ValueDivisor, ontology: Ontology) -> str:
    """집계한 지표나 차원값의 이름."""
    if isinstance(metric, str):
        return label_of(ontology.metrics[metric])
    if isinstance(metric.of, DimensionRef):
        return f"{_dimension(metric.of, ontology)}의 {metric.summary}"
    return metric.ref


def entity_name(per: Per, ontology: Ontology) -> str:
    ids = [per] if isinstance(per, str) else per
    return "·".join(
        ontology.concepts[id_].aliases[0] if id_ in ontology.concepts else label_of(ontology.dimensions[id_])
        for id_ in ids
    )


def _dimension(ref: DimensionRef, ontology: Ontology) -> str:
    if ref.elapsed is not None:
        return _elapsed(ref.elapsed, ontology)
    assert ref.id is not None
    item = ontology.dimensions[ref.id]
    if isinstance(item, TimeDimension) and ref.grain is not None:
        named = [alias.text for alias in item.aliases if not isinstance(alias, str) and alias.grain is ref.grain]
        return named[0] if named else f"{label_of(item)}({_GRAINS[ref.grain]})"
    return label_of(item)


def _elapsed(elapsed: Elapsed, ontology: Ontology) -> str:
    if elapsed.neighbor is not None:
        ends = "이 구매부터 다음 구매까지" if elapsed.neighbor == "next" else "앞 구매부터 이 구매까지"
        return f"{ends}의 {_ELAPSED[elapsed.unit]}"
    start, end = (label_of(ontology.dimensions[id_]) for id_ in (elapsed.start, elapsed.end))
    return f"{start}부터 {end}까지의 {_ELAPSED[elapsed.unit]}"


def _range(item: TimeRangeFilter, ontology: Ontology) -> str:
    start, end = time_bounds(item, ontology)
    parts = [f"{start}부터"] if start is not None else []
    if end is not None:
        parts.append(f"{end - timedelta(days=1)}까지")
    if item.last is None:
        return " ".join(parts)
    cut = " 가운데 날짜로 적을 수 있는 기간" if start == date.min else ""
    return f"{' '.join(parts)} (최근 {item.last.n}{_UNITS[item.last.unit]}{cut})"


def _compared(op: Op, value: object, ref: Dimension | None, ontology: Ontology) -> str:
    values = [_shown(one, ref, ontology) for one in (value if isinstance(value, list) else [value])]
    match op:
        case Op.IS_NULL:
            return "값 없음"
        case Op.IS_NOT_NULL:
            return "값 있음"
        case Op.BETWEEN:
            return f"{values[0]}부터 {values[1]}까지"
        case Op.NE | Op.NOT_IN:
            return f"{', '.join(values)} 제외"
        case Op.EQ | Op.IN:
            return ", ".join(values)
        case _:
            return f"{values[0]} {_COMPARED[op]}"


def _shown(value: object, ref: Dimension | None, ontology: Ontology) -> str:
    if isinstance(value, bool) and isinstance(ref, EntityDimension):
        return "해당" if value else "나머지"
    if isinstance(ref, DimensionRef) and ref.id is not None:
        item = ontology.dimensions[ref.id]
        if isinstance(value, bool) and isinstance(item, CategoryDimension) and item.labels is not None:
            return item.labels[value]
        if ref.grain is Grain.DAY_OF_WEEK and isinstance(value, int):
            return ref.grain.number_names[value - 1]
    return f"{value:,}" if isinstance(value, float | int) and not isinstance(value, bool) else str(value)


PARAMS = {"days": "첫 구매일부터 {}일까지"}


def _params(params: dict[str, int]) -> list[str]:
    return [PARAMS[name].format(value) for name, value in params.items()]


def _orders(orders: str) -> list[str]:
    return ["모든 상태의 주문"] if orders == "all" else []


def _in_brackets(parts: list[str]) -> str:
    return f" ({', '.join(parts)})" if parts else ""


def are_alike(one: Sequence[Filter], other: Sequence[Filter]) -> bool:
    """조건과 목록 값의 순서를 빼면 같은 조건들인지."""
    return _meaning([item.model_dump() for item in one]) == _meaning([item.model_dump() for item in other])


def _meaning(value: object) -> object:
    """목록의 순서를 뺀 내용. `between`의 값은 [하한, 상한]이라 순서를 남긴다."""
    if isinstance(value, dict):
        return {key: item if key == "value" and value.get("op") == "between" else _meaning(item) for key, item in value.items()}
    return sorted(map(_meaning, value), key=repr) if isinstance(value, list) else value
