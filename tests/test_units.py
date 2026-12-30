from typing import Any, NamedTuple

import pytest
from eval_set import PAIRS

from text_to_sql.ir import IR
from text_to_sql.ontology import load_ontology
from text_to_sql.units import metric_unit, unit_of
from text_to_sql.validate import validate

ONTOLOGY = load_ontology()
YEAR_AGO = {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year"}
YEAR = {"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-07-01"}
ELAPSED = {"elapsed": {"start": "carrier_date", "end": "delivered_date", "unit": "day"}}


class Column(NamedTuple):
    metric: dict[str, Any]
    unit: str


COLUMNS = {
    "금액": Column({"id": "product_amount"}, "헤알"),
    "두 컬럼을 더한 금액": Column({"id": "order_total_amount"}, "헤알"),
    "두 날짜 사이": Column({"id": "average_delivery_days"}, "일"),
    "주문에서 센 고객": Column({"id": "customer_count"}, "명"),
    "복합키로 식별하는 개체": Column({"id": "order_item_count"}, "개"),
    "객단가": Column({"id": "average_order_value"}, "헤알"),
    "비율 지표": Column({"id": "late_delivery_rate"}, "비율"),
    "비중": Column({"id": "product_amount", "calc": [{"type": "share"}]}, "비율"),
    "다음 단계로 넘어간 비율": Column(
        {"id": "customer_count", "calc": [{"type": "step", "along": "purchase_number", "to": "next"}]}, "비율"),
    "증감률": Column({"id": "product_amount", "calc": [YEAR_AGO | {"output": "pct_change"}]}, "비율"),
    "증감액": Column({"id": "product_amount", "calc": [YEAR_AGO | {"output": "difference"}]}, "헤알"),
    "금액 나누기 금액": Column(
        {"id": "freight_amount", "calc": [{"type": "divide", "metric": "product_amount"}]}, "비율"),
    "금액 나누기 개수": Column(
        {"id": "product_amount", "calc": [{"type": "divide", "metric": "seller_count"}]}, "헤알"),
    "금액 나누기 거리": Column(
        {"id": "freight_amount", "calc": [{"type": "divide", "metric": "average_distance_km"}]}, "헤알/km"),
    "같은 대상을 센 두 지표": Column(
        {"id": "late_order_count", "calc": [{"type": "divide", "metric": "order_count"}]}, "비율"),
    "단위 이름은 같고 대상이 다른 두 지표": Column(
        {"id": "review_count", "calc": [{"type": "divide", "metric": "order_count"}]}, "건"),
    "나눈 값의 순위": Column(
        {"id": "freight_amount", "calc": [{"type": "divide", "metric": "product_amount"}, {"type": "rank"}]}, "위"),
    "차원값의 평균": Column({"aggregate": "avg", "per": "product", "of": {"id": "product_weight"}}, "g"),
    "경과 기간의 중앙값": Column({"aggregate": "median", "per": "order", "of": ELAPSED}, "일"),
    "도시의 가짓수": Column({"aggregate": "count_distinct", "per": "order", "of": {"id": "customer_city"}}, "개"),
    "개체마다 집계한 금액": Column({"aggregate": "median", "per": "order", "of": {"metric": "freight_amount"}}, "헤알"),
    "개체마다 나눈 비율": Column(
        {"aggregate": "median", "per": "order", "of": {
            "metric": "freight_amount", "divide": {"metric": "product_amount"}}}, "비율"),
}


@pytest.mark.parametrize("case", COLUMNS.values(), ids=COLUMNS.keys())
def test_a_column_has_the_unit_its_calculation_leaves(case: Column) -> None:
    [metric] = _ir(case.metric).metrics
    assert unit_of(metric, ONTOLOGY).name == case.unit


@pytest.mark.parametrize("case", COLUMNS.values(), ids=COLUMNS.keys())
def test_only_ratios_are_shown_in_percent(case: Column) -> None:
    rejected = validate(_ir(case.metric | {"display": {"unit": "percent"}}), ONTOLOGY).rejected
    assert any("percent로 보이지 못한다" in problem for problem in rejected) == (case.unit != "비율")


@pytest.mark.parametrize("aggregate", ["avg", "median", "min", "max", "percentile", "count_distinct"])
@pytest.mark.parametrize("place", ["열", "나눌 값", "개체마다 모은 값"])
def test_a_column_without_a_unit_is_rejected_instead_of_failing(aggregate: str, place: str) -> None:
    accepted = 0
    for id_ in ONTOLOGY.dimensions:
        value = {"aggregate": aggregate, "per": "order", "of": {"id": id_}} | (
            {"at": 90} if aggregate == "percentile" else {}
        )
        metric = {
            "열": value,
            "나눌 값": {"id": "product_amount", "calc": [{"type": "divide", "metric": value}]},
            "개체마다 모은 값": {"aggregate": "avg", "per": "order", "of": {"metric": value}},
        }[place]
        for display in ({}, {"display": {"unit": "percent"}}):
            ir = _ir(metric | display)
            if not validate(ir, ONTOLOGY).rejected:
                accepted += 1
                assert unit_of(ir.metrics[0], ONTOLOGY).name
    assert accepted


def test_every_metric_has_a_unit() -> None:
    assert all(metric_unit(id_, ONTOLOGY).name for id_ in ONTOLOGY.metrics)


def test_every_answer_column_has_a_unit() -> None:
    columns = [metric for pair in PAIRS for metric in pair.model(ONTOLOGY).shown_metrics]
    assert columns and all(unit_of(metric, ONTOLOGY).name for metric in columns)


def _ir(metric: dict[str, Any]) -> IR:
    row = {"id": "purchase_number"}
    return IR.model_validate({"metrics": [{"name": "값", **metric}], "dimensions": [row], "filters": [YEAR]})


class FullMarks(NamedTuple):
    metric: dict[str, Any]
    full: int | None


@pytest.mark.parametrize("case", [
    FullMarks({"id": "average_review_score"}, 5),
    FullMarks({"aggregate": "median", "per": "order", "of": {"id": "review_score"}, "name": "middle"}, 5),
    FullMarks({"id": "product_amount"}, None),
    FullMarks({"id": "average_review_score", "calc": [YEAR_AGO | {"output": "previous"}]}, 5),
    FullMarks({"id": "average_review_score", "calc": [YEAR_AGO | {"output": "difference"}]}, None),
    FullMarks({"id": "average_review_score", "calc": [YEAR_AGO | {"output": "pct_change"}]}, None),
    FullMarks({"id": "average_review_score", "calc": [{"type": "moving_average", "along": "purchase_date", "n": 3}]}, 5),
    FullMarks({"id": "average_review_score", "calc": [{"type": "rank"}]}, None),
])
def test_only_scores_have_full_marks(case: FullMarks) -> None:
    ir = IR.model_validate({"metrics": [case.metric], "dimensions": [{"id": "purchase_date", "grain": "month"}], "filters": [YEAR]})
    assert unit_of(ir.metrics[0], ONTOLOGY).full_marks == case.full
