"""결과의 지표 열이 서로 어떤 사이인지 IR에서 구한다."""

from collections.abc import Sequence
from itertools import combinations
from typing import Literal

from text_to_sql.adds_up import ADDED
from text_to_sql.ir import (
    IR,
    Change,
    DimensionFilter,
    DimensionHaving,
    MetricRef,
    ResultMetric,
    RunningTotal,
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

    같은 지표의 비교 기간 값, 겹치지 않는 두 기간의 값이 그렇다. 평균이나 비율은 결과를 나누지 않은 전체의 값이나 겹치지 않는
    두 조건의 값과도 견준다. 개수나 합은 전체와 견주면 늘 작아서 뺀다.
    """
    metrics = ir.shown_metrics
    metric = metrics[place]
    calc = metric.calc[:-1] if metric.calc and isinstance(metric.calc[-1], Change) else metric.calc
    same = [at for at, other in enumerate(metrics) if _is_alike(other, metric)]
    now = next((at for at in same if metrics[at].calc == calc), None)
    before = next((at for at in same if _is_previous(metrics[at], calc)), None)
    if now is not None and before is not None and _shown_unit(metrics[now]) == _shown_unit(metrics[before]):
        return now, before
    if not isinstance(metric, MetricRef) or metric.calc:
        return None
    apart = _apart(ir, place)
    if len(apart) == 2 and (not _is_added(metric, ontology) or isinstance(_only_filter(ir, apart), TimeRangeFilter)):
        return apart[0], apart[1]
    if _is_added(metric, ontology):
        return None
    for at, other in enumerate(metrics):
        if not isinstance(other, MetricRef) or other.calc or _shown_unit(other) != _shown_unit(metric):
            continue
        if _is_alike(other.model_copy(update={"split_by": metric.split_by}), metric):
            wholes = [not one.split(ir.dimensions) for one in (metric, other)]
            if wholes == [False, True]:
                return place, at
            if wholes == [True, False]:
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
    if not apart or not isinstance(found := _only_filter(ir, apart), DimensionFilter):
        return ()
    item = ontology.metrics[metric.id]
    if isinstance(item, RatioMetric):
        return ()
    nodes = dimension_nodes(found.dimension, ontology)
    return () if any(ontology.counts_again(item, node.concept) for node in nodes) else apart


def _is_alike(one: ResultMetric, other: ResultMetric) -> bool:
    return _uncalculated(one) == _uncalculated(other)


def _is_previous(metric: ResultMetric, calc: Sequence[object]) -> bool:
    match metric.calc:
        case [*first, Change(output="previous")]:
            return first == [*calc]
        case _:
            return False


def _is_added(metric: MetricRef, ontology: Ontology) -> bool:
    """개수나 합이라 부분을 더한 값이 전체인지 본다. 기간마다 구해 평균한 값은 아니다."""
    item = ontology.metrics[metric.id]
    return not isinstance(item, RatioMetric) and item.aggregation in ADDED and not metric.each and not metric.top


def _apart(ir: IR, place: int) -> tuple[int, ...]:
    """`place`번째 열과 지표가 같고, 한 차원에 건 조건 하나만 서로 겹치지 않게 다른 열들의 위치."""
    metrics = ir.shown_metrics
    metric = metrics[place]
    if not isinstance(metric, MetricRef):
        return ()
    for left_out, condition in enumerate(metric.filters):
        if not isinstance(condition, DimensionFilter | TimeRangeFilter):
            continue
        rest = [one for at, one in enumerate(metric.filters) if at != left_out]
        found: dict[int, DimensionFilter | TimeRangeFilter] = {}
        for at, other in enumerate(metrics):
            if not isinstance(other, MetricRef) or other.calc != metric.calc:
                continue
            if _shown_unit(other) != _shown_unit(metric):
                continue
            own = [one for one in other.filters if one not in rest]
            if len(own) != 1 or len(other.filters) != len(metric.filters):
                continue
            [one] = own
            if not isinstance(one, DimensionFilter | TimeRangeFilter) or one.dimension != condition.dimension:
                continue
            if _is_alike(other.model_copy(update={"filters": metric.filters}), metric):
                found[at] = one
        if len(found) > 1 and all(_is_disjoint(one, other) for one, other in combinations(found.values(), 2)):
            return tuple(found)
    return ()


def _only_filter(ir: IR, apart: tuple[int, ...]) -> object:
    """`_apart`가 찾은 열들에서 서로 다른 조건 가운데 첫 열의 것."""
    one, other = (ir.shown_metrics[at] for at in apart[:2])
    assert isinstance(one, MetricRef)
    assert isinstance(other, MetricRef)
    return next(condition for condition in one.filters if condition not in other.filters)


type _Bound = tuple[float, int]


def _is_disjoint(one: DimensionFilter | TimeRangeFilter, other: DimensionFilter | TimeRangeFilter) -> bool:
    if isinstance(one, TimeRangeFilter) and isinstance(other, TimeRangeFilter):
        if one.last or other.last:
            return False
        return any(first.end and then.start and first.end <= then.start for first, then in ((one, other), (other, one)))
    if not isinstance(one, DimensionFilter) or not isinstance(other, DimensionFilter):
        return False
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
