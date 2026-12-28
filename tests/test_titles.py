from typing import Any, NamedTuple

import pytest
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.compiler import compile_ir
from text_to_sql.conditions import titles_of
from text_to_sql.ir import IR

type Item = dict[str, Any]

STATE: Item = {"id": "customer_state"}
MONTH: Item = {"id": "purchase_date", "grain": "month"}
IN_2017: Item = {"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}
CANCELED: Item = {"kind": "dimension", "dimension": {"id": "order_status"}, "op": "=", "value": "canceled"}
YEAR_AGO: Item = {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year"}
BY_ORDERS: Item = {"type": "divide", "metric": "order_count"}
SHARE: Item = {"type": "share"}
SHOWN_2017 = "구매 시점: 2017-01-01부터 2017-12-31까지"


class Titled(NamedTuple):
    metric: Item
    title: str
    dimensions: list[Item] = [STATE]
    filters: list[Item] = []


def amount(*calc: Item, **rest: object) -> Item:
    return {"id": "product_amount", "calc": list(calc), **rest}


METRICS = {
    "지표 그대로": Titled({"id": "product_amount"}, "상품 매출"),
    "LLM이 적은 이름": Titled(amount(SHARE, name="매출 비중"), "매출 비중"),
    "이름 칸에 적은 id": Titled(amount(SHARE, name="product_amount"), "상품 매출 비중"),
    "이름 칸에 적은 다른 지표의 id": Titled(
        {"id": "order_count", "filters": [IN_2017], "name": "late_order_count"}, f"주문 수 ({SHOWN_2017})"),
    "조건": Titled({"id": "order_count", "filters": [IN_2017]}, f"주문 수 ({SHOWN_2017})"),
    "결과 전체에 걸린 조건": Titled({"id": "order_count"}, "주문 수", filters=[IN_2017]),
    "정한 일수": Titled({"id": "repeat_rate_within", "params": {"days": 90}}, "90일 내 재구매율"),
    "나누기": Titled(amount(BY_ORDERS), "상품 매출 ÷ 주문 수"),
    "양쪽에 같은 조건": Titled(
        amount({**BY_ORDERS, "filters": [IN_2017]}, filters=[IN_2017]), f"상품 매출 ÷ 주문 수 ({SHOWN_2017})"),
    "한쪽에만 걸린 조건": Titled(
        {"id": "order_count", "orders": "all", "filters": [CANCELED], "calc": [{**BY_ORDERS, "orders": "all"}]},
        "주문 수 (주문 상태: canceled) ÷ 주문 수"),
    "세는 주문이 다른 빼기": Titled(
        {"id": "order_count", "orders": "all", "calc": [{"type": "minus", "metric": "order_count"}]},
        "주문 수 (모든 상태의 주문) - 주문 수"),
    "나눈 뒤 빼기": Titled(
        amount(BY_ORDERS, {"type": "minus", "metric": "freight_amount"}), "상품 매출 ÷ 주문 수 - 배송비 ÷ 주문 수"),
    "비중끼리 빼기": Titled(
        amount(SHARE, {"type": "minus", "metric": "freight_amount"}), "상품 매출 비중 - 배송비 비중"),
    "절댓값": Titled(
        amount({"type": "minus", "metric": "freight_amount", "absolute": True}), "절댓값(상품 매출 - 배송비)"),
    "비교 기간의 값": Titled(
        amount(BY_ORDERS, {**YEAR_AGO, "output": "previous"}), "(상품 매출 ÷ 주문 수) 1년 전 값", filters=[IN_2017]),
    "증감률": Titled(amount({**YEAR_AGO, "output": "pct_change"}), "상품 매출 1년 전 대비 증감률", filters=[IN_2017]),
    "묶음마다의 비중": Titled(
        amount({**SHARE, "within": ["customer_state"]}), "상품 매출 비중 (고객 주(State)마다)", [STATE, MONTH]),
    "누적": Titled(amount({"type": "running_total", "along": "purchase_date"}), "상품 매출 누적", [MONTH]),
    "이동평균": Titled(
        amount({"type": "moving_average", "along": "purchase_date", "n": 3}), "상품 매출 3개월 이동평균", [MONTH]),
    "순위": Titled(amount({"type": "rank"}), "상품 매출 순위"),
    "다음 단계의 비율": Titled(
        {"id": "customer_count", "calc": [{"type": "step", "along": "차수", "to": "next"}]},
        "고객 수 대비 다음 차수의 비율", [{"id": "purchase_number", "name": "차수"}]),
    "다른 차원으로 나눈 값": Titled(
        {"id": "seller_count", "split_by": {"customer_state": "seller_state"}}, "판매자 수 (판매자 주(State) 기준)"),
    "상위 개체": Titled(amount(top={"per": "seller", "n": 3}), "상품 매출 (행마다 값이 큰 판매자 3개만)"),
    "이름 칸에 id를 적은 값의 평균": Titled(
        {"aggregate": "avg", "of": {"id": "item_price"}, "per": "order_item", "name": "item_price"}, "상품 가격의 평균"),
    "이름 칸에 id를 적은 개체마다의 평균": Titled(
        {"aggregate": "avg", "of": {"metric": "order_count"}, "per": "customer", "name": "order_count"},
        "고객마다 구한 주문 수의 평균"),
    "기간마다의 평균": Titled(
        {"id": "order_count", "each": {"dimension": "purchase_date", "grain": "month", "stat": "avg"}},
        "주문 수의 월별 평균", filters=[IN_2017]),
}


@pytest.mark.parametrize("case", METRICS.values(), ids=METRICS.keys())
def test_metric_without_a_name_gets_a_title(case: Titled) -> None:
    ir = IR.model_validate({"metrics": [case.metric], "dimensions": case.dimensions, "filters": case.filters})
    assert titles_of(ir, ONTOLOGY)[ir.metrics[0].ref] == case.title


class Together(NamedTuple):
    metrics: list[Item]
    titles: list[str]


SAME_TITLE = {
    "LLM이 적은 이름과 같음": Together(
        [{"id": "order_count", "orders": "all", "name": "주문 수"}, {"id": "order_count"}],
        ["주문 수", "주문 수 (배송 완료 주문)"]),
    "지은 쪽이 모든 상태의 주문": Together(
        [{"id": "order_count", "name": "주문 수"}, {"id": "order_count", "orders": "all"}],
        ["주문 수", "주문 수 (모든 상태의 주문)"]),
    "세는 주문을 붙여도 같음": Together(
        [{"id": "order_count", "filters": [IN_2017], "name": "주문 수"},
         {"id": "order_count", "filters": [CANCELED], "orders": "all", "name": "주문 수 (배송 완료 주문)"},
         {"id": "order_count"}],
        ["주문 수", "주문 수 (배송 완료 주문)", "주문 수 2"]),
}


@pytest.mark.parametrize("case", SAME_TITLE.values(), ids=SAME_TITLE.keys())
def test_titles_of_one_result_differ(case: Together) -> None:
    ir = IR.model_validate({"metrics": case.metrics, "dimensions": [{**STATE, "name": "주"}]})
    assert list(titles_of(ir, ONTOLOGY).values()) == ["주", *case.titles]


def test_value_that_is_not_split_says_so() -> None:
    whole = {"id": "order_count", "split_by": {"customer_state": None}}
    ir = IR.model_validate({"metrics": [whole, {"id": "customer_count"}], "dimensions": [STATE]})
    assert titles_of(ir, ONTOLOGY)["order_count"] == "주문 수 (고객 주(State) 구분 없이)"


class Grouped(NamedTuple):
    dimension: Item
    titles: list[str]


DIMENSIONS = {
    "차원 그대로": Grouped(STATE, ["고객 주(State)"]),
    "LLM이 적은 이름": Grouped({**MONTH, "name": "월"}, ["월"]),
    "별칭이 있는 단위": Grouped({"id": "purchase_date", "grain": "day"}, ["주문일"]),
    "별칭이 없는 단위": Grouped({"id": "purchase_date", "grain": "year"}, ["구매 시점(연도)"]),
    "구간": Grouped({"id": "payment_installments", "bins": [2, 6]}, ["할부 횟수 구간"]),
    "함께 나누는 차원": Grouped({"id": "customer_city"}, ["고객 도시", "고객 주(State)"]),
    "이름을 적고 함께 나누는 차원": Grouped({"id": "seller_city", "name": "도시"}, ["도시", "판매자 주(State)"]),
    "이름 칸에 id를 적은 개체 묶음": Grouped(
        {"metric": "order_count", "per": "customer", "name": "order_count"}, ["고객별 주문 수"]),
    "이름 칸에 id를 적은 개체 구간": Grouped(
        {"metric": "product_amount", "per": "customer", "bins": [100], "name": "product_amount"}, ["고객별 상품 매출 구간"]),
    "이름을 적은 짝": Grouped({"pair": "product", "name": "상품"}, ["상품", "상품_2"]),
    "이름 칸에 id를 적은 짝": Grouped({"pair": "product", "name": "product"}, ["상품 1", "상품 2"]),
}


@pytest.mark.parametrize("case", DIMENSIONS.values(), ids=DIMENSIONS.keys())
def test_dimension_without_a_name_gets_a_title(case: Grouped) -> None:
    ir = IR.model_validate({"metrics": [{"id": "customer_count"}], "dimensions": [case.dimension]})
    assert list(titles_of(ir, ONTOLOGY).values()) == [*case.titles, "고객 수"]


class Named(NamedTuple):
    ir: Item
    id: str


@pytest.mark.parametrize("case", [
    Named({"metrics": [{"id": "customer_count"}],
           "dimensions": [{"metric": "order_count", "per": "customer", "name": "order_count"}]}, "order_count"),
    Named({"metrics": [{"aggregate": "count_distinct", "of": {"id": "product_category"}, "per": "order_item",
                        "name": "product_category"}],
           "dimensions": [MONTH]}, "product_category"),
], ids=["개체 묶음", "가짓수"])
def test_id_written_as_a_name_is_not_shown_around_the_result(case: Named) -> None:
    compiled = compile_ir(IR.model_validate(case.ir), ONTOLOGY)
    shown = [*compiled.conditions, *compiled.notes]
    assert shown
    assert not [text for text in shown if case.id in text]
