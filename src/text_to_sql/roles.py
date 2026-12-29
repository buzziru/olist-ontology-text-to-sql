"""결과의 지표 열이 서로 어떤 사이인지 IR에서 구한다."""

from typing import Literal

from text_to_sql.adds_up import ADDED
from text_to_sql.ir import IR, Change, DimensionHaving, MetricRef, ResultMetric, RunningTotal
from text_to_sql.ontology import Ontology, RatioMetric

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
