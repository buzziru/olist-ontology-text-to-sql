"""지표 열을 행끼리 더한 값이 전체의 값인지 본다."""

from text_to_sql.ir import IR, Calc, Change, DimensionRef, MetricRef, PairDimension, ResultMetric, Share, ValueAggregate
from text_to_sql.joins import dimension_nodes, value_dimensions
from text_to_sql.ontology import Ontology, RatioMetric
from text_to_sql.values import Aggregation


def counts_again(metric: ResultMetric, ir: IR, ontology: Ontology) -> bool:
    """한 대상을 결과의 여러 행에서 셀 수 있어, 행마다의 값을 더하면 전체보다 클 수 있는지 본다."""
    if isinstance(metric, ValueAggregate):
        counted = {ref.id for ref in value_dimensions(metric, ontology)}
        rows = metric.split(ir.dimensions)
        return metric.aggregate == "count_distinct" and any(
            not isinstance(ref, DimensionRef) or ref.id not in counted for ref in rows
        )
    item = ontology.metrics[metric.id]
    if isinstance(item, RatioMetric):
        return False
    if item.aggregation.counts_items and any(isinstance(ref, PairDimension) for ref in ir.dimensions):
        return True
    nodes = [node for ref in metric.split(ir.dimensions) for node in dimension_nodes(ref, ontology)]
    return any(ontology.counts_again(item, node.concept) for node in nodes)


ADDED = (Aggregation.SUM, Aggregation.COUNT, Aggregation.COUNT_DISTINCT)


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
    return item.aggregation in ADDED and not counts_again(metric, ir, ontology)


def _keeps_sum(calc: Calc) -> bool:
    return (isinstance(calc, Share) and not calc.within) or (isinstance(calc, Change) and calc.output == "difference")
