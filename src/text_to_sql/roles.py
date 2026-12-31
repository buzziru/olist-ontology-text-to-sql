"""결과의 지표 열이 서로 어떤 사이인지 IR에서 구한다."""

from collections.abc import Sequence
from datetime import date
from itertools import combinations
from typing import Literal

from text_to_sql.adds_up import ADDED
from text_to_sql.ir import (
    IR,
    Calc,
    Change,
    DimensionFilter,
    DimensionHaving,
    Divide,
    Filter,
    MetricRef,
    ResultMetric,
    RunningTotal,
    SegmentFilter,
    Step,
    TimeRangeFilter,
)
from text_to_sql.joins import dimension_nodes
from text_to_sql.ontology import Ontology, RatioMetric
from text_to_sql.values import Op, Scalar, is_number

type Role = Literal["previous", "difference", "running_total"]


def role_of(ir: IR, place: int) -> tuple[Role, int] | None:
    """`place`번째 지표 열이 다른 지표 열의 비교 기간 값, 증감, 누적이면 그 이름과 다른 열의 위치.

    보이는 단위가 다른 열끼리는 더하거나 뺄 수 없으므로 잇지 않는다.
    """
    metrics = ir.shown_metrics
    metric = metrics[place]
    match metric.calc:
        case [Change(output="previous" | "difference" as role)]:
            pass
        case [RunningTotal()]:
            role = "running_total"
        case _:
            return None
    plain = _uncalculated(metric)
    for other, candidate in enumerate(metrics):
        if not candidate.calc and _uncalculated(candidate) == plain and _shown_unit(candidate) == _shown_unit(metric):
            return role, other
    return None


def compared_with(ir: IR, place: int, ontology: Ontology) -> tuple[int, int] | None:
    """`place`번째 지표 열이 나란히 견줄 두 값에 들거나 그 증감이면, 두 값의 위치. 뒤의 것이 기준이다.

    같은 지표의 비교 기간 값, 겹치지 않는 두 기간의 값이 그렇고 앞선 기간이 기준이다. 평균이나 비율은 결과를 나누지 않은 전체의 값이나 겹치지 않는
    두 조건의 값과도 견준다. 개수나 합은 전체와 견주면 늘 작아서 뺀다. 비율의 조건은 나누는 지표에도 똑같이 걸려 있을 수 있다.
    """
    metrics = ir.shown_metrics
    metric = metrics[place]
    change = metric.calc[-1] if metric.calc and isinstance(metric.calc[-1], Change) else None
    calc = metric.calc[:-1] if change else metric.calc
    same = [at for at, other in enumerate(metrics) if _is_alike(other, metric)]
    now = next((at for at in same if metrics[at].calc == calc), None)
    before = next((at for at in same if _is_previous(metrics[at], calc, change)), None)
    if now is not None and before is not None and _shown_unit(metrics[now]) == _shown_unit(metrics[before]):
        return now, before
    if not all(isinstance(one, Divide) for one in metric.calc):
        return None
    is_added = _is_added(metric, ontology)
    apart = _apart(ir, place)
    if len(apart) == 2:
        conditions = [_own_filter(ir, apart, at) for at in apart]
        starts = [one.start or date.min for one in conditions if isinstance(one, TimeRangeFilter)]
        if starts:
            return (apart[0], apart[1]) if starts[0] > starts[1] else (apart[1], apart[0])
        if not is_added:
            return apart[0], apart[1]
    for at, other in enumerate(metrics):
        if _shown_unit(other) != _shown_unit(metric) or _as_whole(other) != _as_whole(metric):
            continue
        wholes = [not one.split(ir.dimensions) for one in (metric, other)]
        if wholes == [False, True] and not is_added:
            return place, at
        if wholes == [True, False] and not _is_added(other, ontology):
            return at, place
    return None


def parts_of(ir: IR, place: int, ontology: Ontology) -> tuple[int, ...]:
    """`place`번째 지표 열이 개수나 합을 한 차원의 겹치지 않는 조건으로 나눈 것이면 그 열들의 위치.

    한 대상을 여러 조건에서 셀 수 있으면(시간대별 고객 수) 더한 값이 전체보다 커서 비어 있다.
    """
    metric = ir.shown_metrics[place]
    if not isinstance(metric, MetricRef) or metric.calc or not _is_added(metric, ontology):
        return ()
    apart = _apart(ir, place)
    if not apart or not isinstance(found := _own_filter(ir, apart, place), DimensionFilter):
        return ()
    item = ontology.metrics[metric.id]
    if isinstance(item, RatioMetric):
        return ()
    nodes = dimension_nodes(found.dimension, ontology)
    return () if any(ontology.counts_again(item, node.concept) for node in nodes) else apart


def _is_alike(one: ResultMetric, other: ResultMetric) -> bool:
    return _uncalculated(one) == _uncalculated(other)


def _as_whole(metric: ResultMetric) -> ResultMetric:
    """결과를 나누는 방법을 뺀 지표. 행마다의 값과 전체의 값이 같은 지표인지 볼 때 쓴다."""
    calc = [one.model_copy(update={"split_by": {}}) if isinstance(one, Divide) else one for one in metric.calc]
    return metric.model_copy(update={"calc": calc, "split_by": {}, "name": "", "display": None})


def _is_previous(metric: ResultMetric, calc: Sequence[object], change: Change | None) -> bool:
    """`calc`까지 구한 값의 비교 기간 값인지. `change`가 있으면 그것과 비교 기간이 같아야 한다."""
    match metric.calc:
        case [*first, Change(output="previous") as own]:
            return first == [*calc] and (change is None or change.model_copy(update={"output": "previous"}) == own)
        case _:
            return False


def _is_added(metric: ResultMetric, ontology: Ontology) -> bool:
    """개수나 합이라 부분을 더한 값이 전체인지 본다. 기간마다 구해 평균한 값은 아니고, 전체 하나로 나눈 몫은 그렇다."""
    if any(isinstance(one, Divide) and None not in one.split_by.values() for one in metric.calc):
        return False
    if not isinstance(metric, MetricRef):
        return metric.aggregate == "count_distinct"
    item = ontology.metrics[metric.id]
    return not isinstance(item, RatioMetric) and item.aggregation in ADDED and not metric.each and not metric.top


type _Condition = DimensionFilter | TimeRangeFilter | SegmentFilter


def _apart(ir: IR, place: int) -> tuple[int, ...]:
    """`place`번째 열과 지표가 같고, 한 대상에 건 조건 하나만 서로 겹치지 않게 다른 열들의 위치."""
    metrics = ir.shown_metrics
    metric = metrics[place]
    for left_out, condition in enumerate(metric.filters):
        if not isinstance(condition, DimensionFilter | TimeRangeFilter | SegmentFilter):
            continue
        rest = [one for at, one in enumerate(metric.filters) if at != left_out]
        found: dict[int, _Condition] = {}
        for at, other in enumerate(metrics):
            own = [one for one in other.filters if one not in rest]
            if len(own) != 1 or len(other.filters) != len(metric.filters):
                continue
            [one] = own
            if _calc_apart_from(other, one) != _calc_apart_from(metric, condition):
                continue
            if _shown_unit(other) != _shown_unit(metric) or not isinstance(one, DimensionFilter | TimeRangeFilter | SegmentFilter):
                continue
            if _is_alike(other.model_copy(update={"filters": metric.filters}), metric):
                found[at] = one
        if len(found) > 1 and all(_is_disjoint(one, other) for one, other in combinations(found.values(), 2)):
            return tuple(found)
    return ()


def _calc_apart_from(metric: ResultMetric, condition: Filter) -> tuple[list[Calc], bool]:
    """나누는 지표에도 걸린 `condition`을 뺀 계산과, 걸려 있었는지."""
    calc: list[Calc] = [
        one.model_copy(update={"filters": [each for each in one.filters if each != condition]}) if isinstance(one, Divide) else one
        for one in metric.calc
    ]
    return calc, calc != metric.calc


def _own_filter(ir: IR, apart: tuple[int, ...], place: int) -> object:
    """`_apart`가 찾은 열들에서 `place`번째 열에만 있는 조건."""
    other = next(at for at in apart if at != place)
    others = ir.shown_metrics[other].filters
    return next(condition for condition in ir.shown_metrics[place].filters if condition not in others)


type _Bound = tuple[float, int]


def _is_disjoint(one: _Condition, other: _Condition) -> bool:
    """같은 대상에 건 두 조건이 함께 맞을 수 없는지 본다."""
    if isinstance(one, TimeRangeFilter) and isinstance(other, TimeRangeFilter):
        if one.last or other.last or one.dimension != other.dimension:
            return False
        return any(first.end and then.start and first.end <= then.start for first, then in ((one, other), (other, one)))
    if isinstance(one, SegmentFilter) and isinstance(other, SegmentFilter):
        return other == one.model_copy(update={"negate": not one.negate})
    if not isinstance(one, DimensionFilter) or not isinstance(other, DimensionFilter) or one.dimension != other.dimension:
        return False
    if {one.op, other.op} == {Op.IS_NULL, Op.IS_NOT_NULL}:
        return True
    for picked, left_out in ((one, other), (other, one)):
        if picked.op in (Op.EQ, Op.IN) and left_out.op in (Op.NE, Op.NOT_IN):
            return {*_listed(picked)} <= {*_listed(left_out)}
    if one.op in (Op.EQ, Op.IN) and other.op in (Op.EQ, Op.IN):
        return not {*_listed(one)} & {*_listed(other)}
    ranges, others = _ranges(one), _ranges(other)
    return bool(ranges and others) and all(
        high < other_low or other_high < low for low, high in ranges for other_low, other_high in others
    )


def _listed(condition: DimensionFilter) -> list[Scalar]:
    value = condition.value
    return value if isinstance(value, list) else [] if value is None else [value]


def _ranges(condition: DimensionFilter) -> list[tuple[_Bound, _Bound]]:
    """수에 건 조건이 고르는 범위. 경계의 둘째 값은 그 수를 넣지 않는 쪽으로 1만큼 옮긴 것이다."""
    values = [value for value in _listed(condition) if is_number(value)]
    if not values or len(values) != len(_listed(condition)):
        return []
    lowest, highest = (float("-inf"), 0), (float("inf"), 0)
    first = values[0]
    match condition.op:
        case Op.EQ | Op.IN:
            return [((value, 0), (value, 0)) for value in values]
        case Op.BETWEEN:
            return [((first, 0), (values[1], 0))]
        case Op.LT:
            return [(lowest, (first, -1))]
        case Op.LTE:
            return [(lowest, (first, 0))]
        case Op.GT:
            return [((first, 1), highest)]
        case Op.GTE:
            return [((first, 0), highest)]
        case _:
            return []


def has_mean(ir: IR, place: int, ontology: Ontology) -> bool:
    """`place`번째 지표 열을 행끼리 평균해 읽을 수 있는지 본다. 비율과 평균은 다시 평균하면 전체의 값과 어긋난다.

    지표나 개수로 고른 행의 평균은 고른 것끼리의 평균이라 뺀다. 차원으로 고른 행은 질문이 정한 범위다.
    """
    metric = ir.shown_metrics[place]
    is_chosen = ir.limit or not all(isinstance(item, DimensionHaving) for item in ir.having)
    if is_chosen or not isinstance(metric, MetricRef) or metric.each or metric.top or metric.calc:
        return False
    if None in metric.split_by.values():
        return False
    item = ontology.metrics[metric.id]
    return not isinstance(item, RatioMetric) and item.aggregation in ADDED


def is_change(ir: IR, place: int) -> bool:
    match ir.shown_metrics[place].calc:
        case [*_, Change(output="difference")]:
            return True
        case _:
            return False


def is_step(ir: IR, place: int) -> bool:
    """다음 단계로 넘어간 비율인지."""
    metric = ir.shown_metrics[place]
    return bool(metric.calc) and isinstance(metric.calc[-1], Step)


def is_signed(ir: IR, place: int) -> bool:
    match ir.shown_metrics[place].calc:
        case [*_, Change(output="difference" | "pct_change")]:
            return True
        case _:
            return False


def _shown_unit(metric: ResultMetric) -> str | None:
    """값을 나눈 배수. 비율은 적지 않아도 %로 보이므로 percent는 적지 않은 것과 같다."""
    unit = metric.display.unit if metric.display else None
    return None if unit == "percent" else unit


def _uncalculated(metric: ResultMetric) -> ResultMetric:
    return metric.model_copy(update={"calc": [], "name": "", "display": None})
