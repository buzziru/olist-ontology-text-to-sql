"""지표 열의 값을 재는 단위를 온톨로지의 속성과 개체, 열에 적은 계산에서 구한다."""

from dataclasses import dataclass, replace

from text_to_sql.ir import (
    Change,
    DimensionRef,
    Divide,
    EntityDimension,
    EntityMetric,
    MetricRef,
    MovingAverage,
    Rank,
    ResultMetric,
    Share,
    Step,
    ValueAggregate,
    ValueDivisor,
)
from text_to_sql.ontology import BaseMetric, Ontology, RatioMetric
from text_to_sql.values import Aggregation


@dataclass(frozen=True)
class Unit:
    """`counts`는 세는 대상(개체나 차원의 id)이고, 센 값이 아니면 `None`이다. `full_marks`는 만점이 있는 점수의 만점이다."""

    name: str
    counts: str | None = None
    full_marks: int | None = None

    @property
    def is_ratio(self) -> bool:
        return self == RATIO

    @property
    def is_rank(self) -> bool:
        return self == _RANK

    def shown_with(self, prefix: str) -> str:
        """열 이름에 붙일 말. `prefix`는 천, 만 같은 배수다. 비율은 단위가 없다."""
        return " ".join(part for part in (prefix, "" if self.is_ratio else self.name) if part)

    def divided_by(self, other: "Unit") -> "Unit":
        """단위가 같으면 비율이고, 센 값으로 나누면 하나당의 값이라 단위가 그대로다."""
        if self == other:
            return RATIO
        return replace(self, full_marks=None) if other.counts else Unit(f"{self.name}/{other.name}")


RATIO = Unit("비율")
_RANK = Unit("위")
_OPERATIONS = {"days_between": Unit("일"), "hours_between": Unit("시간")}
_ELAPSED = {
    "hour": Unit("시간"), "day": Unit("일"), "week": Unit("주"), "month": Unit("개월"), "full_month": Unit("개월"),
}


def unit_of(metric: ResultMetric, ontology: Ontology) -> Unit:
    """계산까지 마친 지표 열의 단위."""
    unit = metric_unit(metric.id, ontology) if isinstance(metric, MetricRef) else _aggregate_unit(metric, ontology)
    for calc in metric.calc:
        match calc:
            case Share() | Step() | Change(output="pct_change"):
                unit = RATIO
            case Rank():
                unit = _RANK
            case Divide():
                unit = unit.divided_by(_operand_unit(calc.metric, ontology))
            case Change(output="previous") | MovingAverage():
                pass
            case _:
                unit = replace(unit, full_marks=None)
    return unit


def metric_unit(id_: str, ontology: Ontology) -> Unit:
    metric = ontology.metrics[id_]
    if isinstance(metric, RatioMetric):
        return metric_unit(metric.numerator, ontology).divided_by(metric_unit(metric.denominator, ontology))
    if metric.aggregation.counts_items:
        concept = ontology.concepts[_counted_concept(metric, ontology)]
        return Unit(concept.count_unit, concept.id)
    if metric.source.operation in _OPERATIONS:
        return _OPERATIONS[metric.source.operation]
    attribute = ontology.measured_column(metric.source.table, metric.source.columns[0])
    assert attribute.unit is not None
    return Unit(attribute.unit, full_marks=None if metric.aggregation.adds_up else attribute.full_marks)


def counting(concept: str, ontology: Ontology) -> str:
    """개념의 개체를 조건 없이 세는 지표. 기본 조건이 가장 적은 것이다."""
    found = [
        metric for metric in ontology.metrics.values()
        if isinstance(metric, BaseMetric) and metric.aggregation is Aggregation.COUNT_DISTINCT
        and _counted_concept(metric, ontology) == concept
    ]
    return min(found, key=lambda metric: len(metric.default_filters)).id


def _counted_concept(metric: BaseMetric, ontology: Ontology) -> str:
    """센 컬럼 하나로 식별하는 개체. 없으면 지표의 grain 개체다."""
    by_identity = {concept.identity_columns: id_ for id_, concept in ontology.concepts.items()}
    return by_identity.get(tuple(metric.source.columns), metric.grain.concept)


def _aggregate_unit(value: ValueAggregate | ValueDivisor, ontology: Ontology) -> Unit:
    if Aggregation(value.aggregate.upper()) is Aggregation.MEASURED:
        concept = ontology.concepts.get(value.per) if isinstance(value.per, str) else None
        return Unit(concept.count_unit if concept else "개", str(value.per))
    if isinstance(value.of, EntityMetric):
        return entity_unit(value.of, ontology)
    if value.aggregate == "count_distinct":
        return Unit("개", value.of.id)
    return _value_unit(value.of, ontology)


def entity_unit(entity: EntityMetric | EntityDimension, ontology: Ontology) -> Unit:
    unit = _operand_unit(entity.metric, ontology)
    return unit.divided_by(_operand_unit(entity.divide.metric, ontology)) if entity.divide else unit


def _operand_unit(operand: str | ValueDivisor, ontology: Ontology) -> Unit:
    return metric_unit(operand, ontology) if isinstance(operand, str) else _aggregate_unit(operand, ontology)


def _value_unit(value: DimensionRef, ontology: Ontology) -> Unit:
    if value.elapsed is not None:
        return _ELAPSED[value.elapsed.unit]
    attribute = ontology.dimension_attribute(value.id) if value.id else None
    if attribute is None or attribute.unit is None:
        raise ValueError(f"{value.ref}: 단위가 없는 차원은 집계하지 못한다")
    return Unit(attribute.unit, full_marks=attribute.full_marks)
