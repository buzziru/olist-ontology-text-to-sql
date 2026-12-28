"""결과의 지표 열이 서로 어떤 사이인지 IR에서 구한다."""

from typing import Literal

from text_to_sql.ir import IR, Calc, Change, DimensionHaving, MetricRef, ResultMetric, RunningTotal, Share
from text_to_sql.notes import counts_again
from text_to_sql.ontology import Ontology, RatioMetric
from text_to_sql.values import Aggregation

type Role = Literal["previous", "difference", "running_total"]


def role_of(ir: IR, place: int) -> tuple[Role, int] | None:
    """`place`번째 지표 열이 다른 지표 열의 비교 기간 값, 증감, 누적이면 그 이름과 다른 열의 위치."""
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
        if not candidate.calc and _uncalculated(candidate) == plain:
            return role, other
    return None


_ADDED = (Aggregation.SUM, Aggregation.COUNT, Aggregation.COUNT_DISTINCT)


def makes_whole(ir: IR, place: int, ontology: Ontology) -> bool:
    """`place`번째 지표 열을 모든 행에서 더하면 전체의 값이 되는지 본다."""
    metric = ir.shown_metrics[place]
    if ir.having or ir.limit or not isinstance(metric, MetricRef) or metric.each or metric.top:
        return False
    if None in metric.split_by.values():
        return False
    if not all(_keeps_sum(calc) for calc in metric.calc):
        return False
    item = ontology.metrics[metric.id]
    if isinstance(item, RatioMetric):
        return False
    return item.aggregation in _ADDED and not counts_again(metric, ir, ontology)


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
    return not isinstance(item, RatioMetric) and item.aggregation in _ADDED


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


def _keeps_sum(calc: Calc) -> bool:
    return (isinstance(calc, Share) and not calc.within) or (isinstance(calc, Change) and calc.output == "difference")


def _uncalculated(metric: ResultMetric) -> ResultMetric:
    return metric.model_copy(update={"calc": [], "name": "", "display": None})
