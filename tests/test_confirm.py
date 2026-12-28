from typing import Any, NamedTuple

import pytest
from eval_set import PAIRS
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.confirm import points_to_confirm
from text_to_sql.ir import IR
from text_to_sql.response import Answer
from text_to_sql.validate import Problems, validate

YEAR = {"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}
TOP = {"metric": "product_amount", "per": "seller", "top_percent": 10, "name": "top"}
REPEAT = {"kind": "metric", "metric": "order_count", "per": "customer", "op": ">=", "value": 2}
STATE = [{"id": "customer_state"}]
CUSTOMERS = [{"id": "customer_count"}]
RATE = [{"id": "late_delivery_rate"}]
BY_ORDERS = {"type": "divide", "metric": "order_count"}
PER_ORDER = {"id": "freight_amount", "name": "주문당 배송비", "calc": [BY_ORDERS]}
BY_YEAR = {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "year"}
LAST_YEAR = {**RATE[0], "name": "작년", "calc": [{**BY_YEAR, "output": "previous"}]}
LAST_SHARE = {"id": "product_amount", "name": "작년 비중", "calc": [{"type": "share"}, {**BY_YEAR, "output": "previous"}]}
GROWTH = {**RATE[0], "name": "증감률", "calc": [{**BY_YEAR, "output": "pct_change"}]}
PER_SELLER = {"id": "order_count", "name": "ratio", "calc": [{"type": "divide", "metric": "seller_count"}]}


class Asked(NamedTuple):
    ir: dict[str, Any]
    points: int


CHOSEN = {"dimension": "top", "op": "=", "value": True}
DROP = {"id": "product_amount", "name": "drop", "calc": [
    {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month", "output": "pct_change"}]}
SHARE = {"id": "customer_count", "name": "share", "calc": [{"type": "share"}]}
MONTHS = [{"id": "purchase_date", "grain": "month"}]
PRODUCTS = [{"id": "order_item_count"}]
COHORT = {"id": "first_purchase_date", "grain": "month"}
MONTHS_LATER = {"elapsed": {"start": "first_purchase_date", "end": "purchase_date", "unit": "month"}, "name": "months"}
SELLER_COHORT = {"id": "seller_first_sale_date", "grain": "quarter"}
PHOTOS = {"id": "product_photo_count", "bins": [2, 4, 6]}
SELLER_GRADE = {"metric": "order_count", "per": "seller", "bins": [10, 50], "name": "grade"}
ORDERS = {"id": "order_count"}
CITY_GRADE = {"metric": "order_count", "per": "customer_city", "bins": [10, 50], "name": "grade"}
CATEGORY_GRADE = {"metric": "product_amount", "per": "product_category", "bins": [1000, 5000], "name": "grade"}
DELIVERY_DAYS = {"elapsed": {"start": "purchase_date", "end": "delivered_date", "unit": "day"}, "bins": [7, 14], "name": "days"}
WEIGHTS = {"id": "product_weight", "bins": [500, 1000]}
CUMULATIVE = {"id": "order_count", "name": "cumulative", "calc": [{"type": "running_total", "along": "purchase_date"}]}
SMOOTHED = {"id": "order_count", "name": "smoothed", "calc": [
    {"type": "moving_average", "along": "purchase_date", "n": 3}]}

GRADES = {"metric": "product_amount", "per": "seller", "ntile": 4, "name": "grade"}
BUSY = {"kind": "metric", "metric": "order_count", "per": "seller", "op": ">=", "value": 50}
PLACE = {"id": "order_count", "name": "place"}
RANKED = {"dimensions": STATE, "having": [{"metric": "order_count", "op": ">=", "value": 300}]}
NEW = YEAR | {"dimension": "first_purchase_date"}
FIRST_ORDER = {"kind": "dimension", "dimension": {"id": "purchase_number"}, "op": "=", "value": 1}

CASES = {
    "바깥 기간이 걸리지 않는 상위 비율": Asked(
        {"metrics": [{"id": "product_amount"}], "dimensions": [TOP], "filters": [YEAR], "having": [CHOSEN]}, 1),
    "작년 값만 나옴": Asked({"metrics": [LAST_YEAR], "dimensions": STATE, "filters": [YEAR]}, 1),
    "작년 값과 증감률만 나옴": Asked({"metrics": [LAST_YEAR, GROWTH], "dimensions": STATE, "filters": [YEAR]}, 1),
    "올해 값도 나옴": Asked({"metrics": [*RATE, LAST_YEAR, GROWTH], "dimensions": STATE, "filters": [YEAR]}, 0),
    "올해 값은 숨김": Asked(
        {"metrics": [{**RATE[0], "hidden": True}, LAST_YEAR], "dimensions": STATE, "filters": [YEAR],
         "order_by": [{"by": "late_delivery_rate"}]}, 1),
    "다른 지표의 올해 값만 나옴": Asked(
        {"metrics": [*CUSTOMERS, LAST_YEAR], "dimensions": STATE, "filters": [YEAR]}, 1),
    "작년 비중과 올해 금액만 나옴": Asked(
        {"metrics": [{"id": "product_amount"}, LAST_SHARE], "dimensions": STATE, "filters": [YEAR]}, 1),
    "작년 비중과 올해 비중이 나옴": Asked({"metrics": [
        {"id": "product_amount"}, {**LAST_SHARE, "name": "올해 비중", "calc": [{"type": "share"}]}, LAST_SHARE],
        "dimensions": STATE, "filters": [YEAR]}, 0),
    "증감률만 나옴": Asked({"metrics": [GROWTH], "dimensions": STATE, "filters": [YEAR]}, 0),
    "나누어질 지표에만 기간을 검": Asked({"metrics": [{**PER_ORDER, "filters": [YEAR]}], "dimensions": STATE}, 1),
    "나눌 지표에도 기간을 검": Asked({"metrics": [
        {**PER_ORDER, "filters": [YEAR], "calc": [{**BY_ORDERS, "filters": [YEAR]}]}], "dimensions": STATE}, 0),
    "나누는 두 지표에 표의 기간이 걸림": Asked({"metrics": [PER_ORDER], "dimensions": STATE, "filters": [YEAR]}, 0),
    "기간을 건 날짜의 요일로 결과를 나눔": Asked({"metrics": [{**PER_ORDER, "filters": [YEAR]}],
                                     "dimensions": [{"id": "purchase_date", "grain": "day_of_week"}]}, 1),
    "요일로 나눈 두 지표에 기간을 검": Asked({"metrics": [
        {**PER_ORDER, "filters": [YEAR], "calc": [{**BY_ORDERS, "filters": [YEAR]}]}],
        "dimensions": [{"id": "purchase_date", "grain": "day_of_week"}]}, 0),
    "기간을 건 날짜로 결과를 나눔": Asked({"metrics": [{**PER_ORDER, "filters": [YEAR]}],
                                "dimensions": [{"id": "purchase_date", "grain": "month"}]}, 0),
    "바깥 기간이 걸리지 않는 개체 조건": Asked({"metrics": CUSTOMERS, "filters": [YEAR, REPEAT]}, 1),
    "바깥 기간이 걸리지 않는 차원값 조건": Asked({"metrics": CUSTOMERS, "filters": [
        YEAR, {**REPEAT, "per": "customer_state"}]}, 1),
    "차원값 조건에도 기간을 적음": Asked({"metrics": CUSTOMERS, "filters": [
        YEAR, {**REPEAT, "per": "customer_state", "filters": [YEAR]}]}, 0),
    "주문 안에서 세는 조건": Asked({"metrics": CUSTOMERS, "filters": [
        YEAR, {**REPEAT, "metric": "order_item_count", "per": ["order", "product"]}]}, 0),
    "지표에 건 기간": Asked({"metrics": [{"id": "customer_count", "filters": [YEAR, REPEAT]}]}, 1),
    "기간을 적음": Asked({"metrics": CUSTOMERS, "filters": [YEAR, {**REPEAT, "filters": [YEAR]}]}, 0),
    "전체 기간이라고 적음": Asked({"metrics": CUSTOMERS, "filters": [YEAR, {**REPEAT, "filters": []}]}, 0),
    "바깥에 기간이 없음": Asked({"metrics": CUSTOMERS, "filters": [REPEAT]}, 0),
    "판매자 수를 고객의 주로 나눔": Asked({"metrics": [{"id": "seller_count"}], "dimensions": STATE}, 1),
    "분모의 판매자 수를 고객의 주로 나눔": Asked({"metrics": [PER_SELLER], "dimensions": STATE}, 1),
    "고르기 전의 판매자에서 매긴 등급": Asked(
        {"metrics": CUSTOMERS, "dimensions": [GRADES], "filters": [BUSY]}, 1),
    "고른 판매자끼리 매긴 등급": Asked(
        {"metrics": CUSTOMERS, "dimensions": [{**GRADES, "filters": [BUSY]}]}, 0),
    "다른 개체를 고른 등급": Asked(
        {"metrics": CUSTOMERS, "dimensions": [GRADES], "filters": [REPEAT]}, 0),
    "빠지는 행까지 넣은 순위": Asked({**RANKED, "metrics": [{**PLACE, "calc": [{"type": "rank"}]}]}, 1),
    "빠지는 행까지 넣는다고 적은 순위": Asked(
        {**RANKED, "metrics": [{**PLACE, "calc": [{"type": "rank", "after_having": False}]}]}, 0),
    "꼴찌부터 놓은 순위": Asked({"metrics": [{**PLACE, "calc": [{"type": "rank"}]}], "dimensions": STATE,
        "order_by": [{"by": "place", "direction": "desc"}]}, 1),
    "1위부터 놓은 순위": Asked({"metrics": [{**PLACE, "calc": [{"type": "rank"}]}], "dimensions": STATE,
        "order_by": [{"by": "place"}]}, 0),
    "순위 옆의 값으로 정렬함": Asked({"metrics": [{"id": "order_count"}, {**PLACE, "calc": [{"type": "rank"}]}],
        "dimensions": STATE, "order_by": [{"by": "order_count", "direction": "desc"}]}, 0),
    "판매자의 주로 나눔": Asked(
        {"metrics": [{"id": "seller_count", "split_by": {"customer_state": "seller_state"}}], "dimensions": STATE}, 0),
    "고객의 주가 맞다고 적음": Asked({"metrics": [{"id": "seller_count", "split_by": {}}], "dimensions": STATE}, 0),
    "분자만 나누지 않은 비율": Asked(
        {"metrics": [*CUSTOMERS, {**PER_SELLER, "split_by": {"product_category": None}}],
         "dimensions": [{"id": "product_category"}]}, 1),
    "분모만 나누지 않은 비율": Asked(
        {"metrics": [{**PER_SELLER, "calc": [{**PER_SELLER["calc"][0], "split_by": {"product_category": None}}]}],
         "dimensions": [{"id": "product_category"}]}, 0),
    "이름으로 적은 분모의 판매자 수를 고객의 주로 나눔": Asked(
        {"metrics": [{"id": "order_count", "calc": [{"type": "divide", "metric": "sellers"}]},
                     {"id": "seller_count", "name": "sellers", "hidden": True}],
         "dimensions": STATE}, 1),
    "상위와 나머지 가운데 고르지 않음": Asked({"metrics": [{"id": "product_amount"}], "dimensions": [TOP]}, 1),
    "상위만 고름": Asked({"metrics": [{"id": "product_amount"}], "dimensions": [TOP], "having": [CHOSEN]}, 0),
    "증감률을 퍼센트로 적음": Asked(
        {"metrics": [DROP], "dimensions": STATE, "filters": [YEAR],
         "having": [{"column": "drop", "op": "<", "value": -30}]}, 1),
    "증감률을 비율로 적음": Asked(
        {"metrics": [DROP], "dimensions": STATE, "filters": [YEAR],
         "having": [{"column": "drop", "op": "<", "value": -0.3}]}, 0),
    "나눌 값만 보임": Asked(
        {"metrics": [{"id": "product_count"}, {"id": "order_item_count", "name": "each", "calc": [
            {"type": "divide", "metric": "product_count"}]}]}, 1),
    "비율만 있음": Asked(
        {"metrics": [{"id": "order_item_count", "calc": [{"type": "divide", "metric": "product_count"}]}]}, 0),
    "비중만 있고 값이 없음": Asked({"metrics": [SHARE], "dimensions": STATE}, 1),
    "누적만 있고 값이 없음": Asked(
        {"metrics": [CUMULATIVE], "dimensions": MONTHS, "filters": [YEAR]}, 1),
    "이동평균만 있고 값이 없음": Asked(
        {"metrics": [SMOOTHED], "dimensions": MONTHS, "filters": [YEAR]}, 1),
    "누적과 이동평균 옆에 값이 있음": Asked(
        {"metrics": [CUMULATIVE, SMOOTHED, {"id": "order_count"}], "dimensions": MONTHS, "filters": [YEAR]}, 0),
    "비중 옆에 값이 있음": Asked({"metrics": [SHARE, *CUSTOMERS], "dimensions": STATE}, 0),
    "비중 옆의 값을 숨김": Asked(
        {"metrics": [SHARE, {"id": "customer_count", "hidden": True}], "dimensions": STATE,
         "order_by": [{"by": "customer_count"}]}, 1),
    "등급의 매출에 개체 조건만 있고 기간이 없음": Asked(
        {"metrics": [{"id": "seller_count"}], "filters": [YEAR, BUSY | {"filters": [YEAR]}],
         "dimensions": [GRADES | {"filters": [BUSY | {"filters": [YEAR]}]}]}, 1),
    "등급의 매출에 개체 조건과 기간이 있음": Asked(
        {"metrics": [{"id": "seller_count"}], "filters": [YEAR, BUSY | {"filters": [YEAR]}],
         "dimensions": [GRADES | {"filters": [YEAR, BUSY | {"filters": [YEAR]}]}]}, 0),
    "지연 일수의 기간을 수령일에 걺": Asked(
        {"metrics": [{"id": "average_delay_days"}], "filters": [YEAR | {"dimension": "delivered_date"}]}, 1),
    "지연 일수의 기간을 주문일에 걺": Asked({"metrics": [{"id": "average_delay_days"}], "filters": [YEAR]}, 0),
    "기준 날짜와 다른 날짜에 함께 걺": Asked(
        {"metrics": CUSTOMERS, "filters": [YEAR, YEAR | {"dimension": "first_purchase_date"}]}, 0),
    "고객 수의 기간을 고객의 첫 구매일에 걺": Asked(
        {"metrics": CUSTOMERS, "filters": [YEAR | {"dimension": "first_purchase_date"}]}, 0),
    "판매자 수의 기간을 판매자의 첫 판매일에 걺": Asked(
        {"metrics": [{"id": "seller_count"}], "filters": [YEAR | {"dimension": "seller_first_sale_date"}]}, 0),
    "매출의 기간을 수령일에 걺": Asked(
        {"metrics": [{"id": "product_amount"}], "filters": [YEAR | {"dimension": "delivered_date"}]}, 1),
    "리뷰 수의 기간을 작성일에 걺": Asked(
        {"metrics": [{"id": "review_count"}], "filters": [YEAR | {"dimension": "review_created_date"}]}, 1),
    "첫 구매 고객을 모든 주문의 주로 셈": Asked({"metrics": CUSTOMERS, "dimensions": STATE, "filters": [NEW]}, 1),
    "첫 구매 고객을 첫 주문의 주로 셈": Asked(
        {"metrics": CUSTOMERS, "dimensions": STATE, "filters": [NEW, FIRST_ORDER]}, 0),
    "첫 구매 고객을 지역으로 나누지 않음": Asked({"metrics": CUSTOMERS, "filters": [NEW]}, 0),
    "첫 구매 고객의 매출을 주로 나눔": Asked(
        {"metrics": [{"id": "product_amount"}], "dimensions": STATE, "filters": [NEW]}, 0),
    "기준 날짜가 없는 지표": Asked({"metrics": [{"id": "product_count"}], "filters": [YEAR]}, 0),
    "비율 지표의 기간을 분모의 기준이 아닌 날짜에 걺": Asked(
        {"metrics": [{"id": "late_delivery_rate"}], "filters": [YEAR | {"dimension": "delivered_date"}]}, 1),
    "순위 열 자신으로 고름": Asked(
        {"metrics": [PLACE | {"calc": [{"type": "rank"}]}], "dimensions": STATE,
         "having": [{"column": "place", "op": "<=", "value": 3}]}, 0),
    "비율 구간을 고르지 않음": Asked(
        {"metrics": [{"id": "seller_count"}], "dimensions": [TOP | {"top_percent": [5, 20]}]}, 0),
    "minus에만 기간이 없음": Asked(
        {"metrics": CUSTOMERS, "filters": [YEAR, REPEAT | {
            "filters": [YEAR], "minus": {"metric": "order_count", "filters": [FIRST_ORDER]}}]}, 1),
    "divide에만 기간이 없음": Asked(
        {"metrics": CUSTOMERS, "filters": [YEAR, REPEAT | {
            "filters": [YEAR], "divide": {"metric": "order_count", "filters": [FIRST_ORDER]}}]}, 1),
    "첫 구매 고객을 지표의 조건으로 고름": Asked(
        {"metrics": [{"id": "customer_count", "filters": [NEW]}], "dimensions": STATE}, 1),
    "두 기준 가운데 구간을 짚은 것이 행으로 나옴": Asked({"metrics": PRODUCTS, "dimensions": [*MONTHS, PHOTOS]}, 1),
    "두 기준에 모두 구간을 짚음": Asked({"metrics": PRODUCTS, "dimensions": [PHOTOS, WEIGHTS]}, 1),
    "구간을 짚은 기준을 열로 둠": Asked(
        {"metrics": PRODUCTS, "dimensions": [*MONTHS, PHOTOS], "spread": {"dimension": "product_photo_count"}}, 0),
    "행의 판매자마다 하나인 등급": Asked({"metrics": PRODUCTS, "dimensions": [{"id": "seller"}, SELLER_GRADE]}, 0),
    "행의 상품마다 하나인 구간": Asked({"metrics": PRODUCTS, "dimensions": [PHOTOS, {"id": "product"}]}, 0),
    "판매자 등급을 월로 나눔": Asked({"metrics": PRODUCTS, "dimensions": [*MONTHS, SELLER_GRADE]}, 1),
    "행의 판매자가 파는 상품의 구간": Asked({"metrics": PRODUCTS, "dimensions": [{"id": "seller"}, PHOTOS]}, 1),
    "행의 상품이 속한 카테고리의 등급": Asked(
        {"metrics": PRODUCTS, "dimensions": [{"id": "product"}, CATEGORY_GRADE]}, 0),
    "행의 도시마다 하나인 등급": Asked({"metrics": PRODUCTS, "dimensions": [{"id": "customer_city"}, CITY_GRADE]}, 0),
    "도시 등급을 고객 주로 나눔": Asked({"metrics": PRODUCTS, "dimensions": [*STATE, CITY_GRADE]}, 1),
    "행의 카테고리마다 하나인 등급": Asked(
        {"metrics": PRODUCTS, "dimensions": [{"id": "product_category"}, CATEGORY_GRADE]}, 0),
    "카테고리 등급을 고객 주로 나눔": Asked({"metrics": PRODUCTS, "dimensions": [*STATE, CATEGORY_GRADE]}, 1),
    "행의 주문마다 하나인 기간 구간": Asked({"metrics": PRODUCTS, "dimensions": [{"id": "order"}, DELIVERY_DAYS]}, 0),
    "기간 구간을 고객 주로 나눔": Asked({"metrics": PRODUCTS, "dimensions": [*STATE, DELIVERY_DAYS]}, 1),
    "코호트와 구매 월이 모두 행": Asked({"metrics": CUSTOMERS, "dimensions": [COHORT, *MONTHS]}, 1),
    "구매 월을 먼저 적은 코호트": Asked({"metrics": CUSTOMERS, "dimensions": [*MONTHS, COHORT]}, 1),
    "이름을 붙인 코호트와 지난 기간": Asked(
        {"metrics": CUSTOMERS, "dimensions": [{**COHORT, "name": "cohort"}, MONTHS_LATER]}, 1),
    "코호트 하나만 남긴 기간": Asked({"metrics": CUSTOMERS, "dimensions": [COHORT, MONTHS_LATER], "filters": [
        {**YEAR, "dimension": "first_purchase_date", "end": "2017-02-01"}]}, 0),
    "코호트 하나를 고른 값": Asked({"metrics": CUSTOMERS, "dimensions": [COHORT, *MONTHS], "filters": [
        {"kind": "dimension", "dimension": COHORT, "op": "=", "value": "2017-01-01"}]}, 0),
    "이름을 붙인 코호트 하나를 고른 값": Asked({
        "metrics": CUSTOMERS, "dimensions": [{**COHORT, "name": "cohort"}, *MONTHS],
        "filters": [{"kind": "dimension", "dimension": COHORT, "op": "=", "value": "2017-01-01"}]}, 0),
    "코호트 여럿을 남긴 기간": Asked({"metrics": CUSTOMERS, "dimensions": [COHORT, MONTHS_LATER], "filters": [
        {**YEAR, "dimension": "first_purchase_date"}]}, 1),
    "판매자 코호트": Asked({"metrics": PRODUCTS, "dimensions": [SELLER_COHORT, *MONTHS]}, 1),
    "구매 월을 열로 편 코호트": Asked(
        {"metrics": CUSTOMERS, "dimensions": [COHORT, *MONTHS], "spread": {"dimension": "purchase_date"}}, 0),
    "재는 값이 둘인 코호트": Asked({"metrics": [*CUSTOMERS, *PRODUCTS], "dimensions": [COHORT, *MONTHS]}, 0),
    "코호트를 주로 나눔": Asked({"metrics": CUSTOMERS, "dimensions": [COHORT, *STATE]}, 0),
    "코호트를 요일로 나눔": Asked(
        {"metrics": CUSTOMERS, "dimensions": [COHORT, {"id": "purchase_date", "grain": "day_of_week"}]}, 0),
    "시작 시점이 아닌 두 날짜": Asked(
        {"metrics": PRODUCTS, "dimensions": [*MONTHS, {"id": "delivered_date", "grain": "month"}]}, 0),
    "기준이 구간 하나뿐": Asked({"metrics": PRODUCTS, "dimensions": [PHOTOS]}, 0),
    "구간 없는 두 기준": Asked({"metrics": PRODUCTS, "dimensions": [*MONTHS, {"id": "product_category"}]}, 0),
    "구간을 짚었지만 지표가 둘": Asked(
        {"metrics": [*PRODUCTS, {"id": "product_amount"}], "dimensions": [*MONTHS, PHOTOS]}, 0),
    "구간의 조합에서 상위만 고름": Asked(
        {"metrics": PRODUCTS, "dimensions": [*MONTHS, PHOTOS], "limit": {"n": 3},
         "order_by": [{"by": "order_item_count", "direction": "desc"}]}, 0),
    "고객 수를 고객의 주로 나눔": Asked({"metrics": CUSTOMERS, "dimensions": STATE}, 0),
}


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_choices_left_out_are_found(case: Asked) -> None:
    answer = Answer(kind="answer", ir=IR.model_validate(case.ir))
    assert len(points_to_confirm(answer, ONTOLOGY)) == case.points


class Advised(NamedTuple):
    dimensions: list[dict[str, Any]]
    column: str
    ordered: list[str]


@pytest.mark.parametrize("case", [
    Advised([COHORT, *MONTHS], "purchase_date", ["first_purchase_date", "purchase_date"]),
    Advised([COHORT, *MONTHS], "purchase_date", []),
    Advised([{"id": "customer_state"}, {"id": "review_score", "bins": [2, 4]}], "review_score", ["review_score"]),
])
def test_advised_table_shape_is_accepted(case: Advised) -> None:
    dimensions, column, ordered = case
    raw = {"metrics": CUSTOMERS, "dimensions": dimensions, "order_by": [{"by": by} for by in ordered]}
    [point] = points_to_confirm(Answer(kind="answer", ir=IR.model_validate(raw)), ONTOLOGY)
    assert f"{column}를 spread에 적고" in point
    assert (f"order_by에서 {column}를 지우고" in point) == (column in ordered)
    kept = [order for order in raw["order_by"] if order["by"] != column]
    advised = IR.model_validate({**raw, "order_by": kept, "spread": {"dimension": column}})
    assert validate(advised, ONTOLOGY) == Problems([], [])
    assert points_to_confirm(Answer(kind="answer", ir=advised), ONTOLOGY) == []


@pytest.mark.parametrize("more", [{"totals": "all"}, {"order_by": [{"by": "customer_count", "direction": "desc"}]}])
def test_tables_that_cannot_be_spread_are_not_asked_to(more: dict[str, Any]) -> None:
    ir = IR.model_validate({"metrics": CUSTOMERS, "dimensions": [COHORT, *MONTHS], **more})
    assert points_to_confirm(Answer(kind="answer", ir=ir), ONTOLOGY) == []


def test_no_gold_ir_is_asked_to_change_its_table_shape() -> None:
    irs = {(pair.id, pair.position): pair.model(ONTOLOGY) for pair in PAIRS}
    asked = [
        key for key, ir in irs.items()
        if any("행으로 나온다" in point or "밖의 행도 나온다" in point for point in points_to_confirm(Answer(kind="answer", ir=ir), ONTOLOGY))
    ]
    assert asked == []
