"""개체의 조합마다 하나인 속성(`one_per`)이 데이터와 맞는지, 그 조합마다 한 번만 세는지 본다."""

from collections.abc import Iterator
from itertools import combinations
from typing import Any, NamedTuple

import duckdb
import pytest
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.compare import same_result
from text_to_sql.compiler import compile_ir
from text_to_sql.config import DB_PATH
from text_to_sql.ir import IR
from text_to_sql.validate import Problems, validate

DECLARED = [
    (concept, attribute.id) for concept, item in ONTOLOGY.concepts.items() for attribute in item.attributes
    if attribute.one_per
]
PAIR = ["order", "seller"]
LATE = {"elapsed": {"start": "shipping_limit_date", "end": "carrier_date", "unit": "day"}}
ONLY_LATE = {"kind": "dimension", "dimension": LATE, "op": ">", "value": 0}
PAIRS = """
WITH p AS (
    SELECT i.seller_id AS s, i.order_id AS o, ANY_VALUE(o.customer_state) AS state, ANY_VALUE(
        DATE_DIFF('day', CAST(i.shipping_limit_at AS DATE), CAST(o.handed_to_carrier_at AS DATE))) AS late
    FROM gold.fact_order_items i JOIN gold.fact_orders o USING (order_id)
    WHERE o.order_status = 'delivered' GROUP BY 1, 2)
"""


MEAN = {"aggregate": "avg", "of": LATE, "per": PAIR, "name": "late"}


def rows_of(con: duckdb.DuckDBPyConnection, ir: dict[str, Any]) -> tuple[list[tuple[Any, ...]], int]:
    parsed = IR.model_validate(ir)
    assert validate(parsed, ONTOLOGY) == Problems(missing=[], rejected=[])
    compiled = compile_ir(parsed, ONTOLOGY)
    return con.sql(compiled.sql()).fetchall(), compiled.dimensions


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


@pytest.mark.parametrize(("concept", "attribute"), DECLARED, ids=lambda value: str(value))
def test_value_is_single_per_declared_entities(con: duckdb.DuckDBPyConnection, concept: str, attribute: str) -> None:
    found = ONTOLOGY.concepts[concept].attribute(attribute)
    keys = ", ".join(column for one in found.one_per or [] for column in ONTOLOGY.concepts[one].identity_columns)
    value = found.source.column
    several = con.execute(
        f"SELECT {keys} FROM {found.source.table} GROUP BY {keys}"
        f" HAVING COUNT(DISTINCT {value}) + CAST(COUNT({value}) < COUNT(*) AND COUNT({value}) > 0 AS INT) > 1 LIMIT 5"
    ).fetchall()
    assert several == []


class Case(NamedTuple):
    name: str
    ir: dict[str, Any]
    sql: str


CASES = [
    Case("by_seller", {"metrics": [MEAN], "dimensions": ["seller"]}, "SELECT s, AVG(late) FROM p GROUP BY 1"),
    Case("overall", {"metrics": [MEAN]}, "SELECT AVG(late) FROM p"),
    Case("median_by_state", {"metrics": [MEAN | {"aggregate": "median"}], "dimensions": ["customer_state"]},
         "SELECT state, MEDIAN(late) FROM p GROUP BY 1"),
    Case("only_late", {"metrics": [MEAN | {"filters": [ONLY_LATE]}], "dimensions": ["seller"]},
         "SELECT s, AVG(late) FILTER (late > 0) FROM p GROUP BY 1 HAVING COUNT(*) FILTER (late > 0) > 0"),
]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_each_combination_is_counted_once(con: duckdb.DuckDBPyConnection, case: Case) -> None:
    actual, dimensions = rows_of(con, case.ir)
    assert same_result(con.execute(PAIRS + case.sql).fetchall(), actual, dimensions)


def test_counting_items_gives_another_average(con: duckdb.DuckDBPyConnection) -> None:
    [(items,)], _ = rows_of(con, {"metrics": [MEAN | {"per": "order_item"}]})
    [(pairs,)] = con.execute(PAIRS + "SELECT AVG(late) FROM p").fetchall()
    assert items != pytest.approx(pairs)


def test_other_item_values_stay_rejected() -> None:
    price = {"aggregate": "avg", "of": "item_price", "per": PAIR, "name": "price"}
    [problem] = validate(IR.model_validate({"metrics": [price]}), ONTOLOGY).rejected
    assert "값이 여럿" in problem


REVIEWS = """
WITH r AS (
    SELECT review_id, ANY_VALUE(review_score) AS score,
        ANY_VALUE(DATE_DIFF('second', review_created_date, review_answered_at)) / 3600 AS hours
    FROM gold.fact_reviews WHERE order_status = 'delivered' GROUP BY 1),
by_state AS (
    SELECT DISTINCT o.customer_state AS state, r.review_id, r.review_score AS score
    FROM gold.fact_reviews r JOIN gold.fact_orders o USING (order_id) WHERE r.order_status = 'delivered'),
waits AS (
    SELECT DATE_DIFF('day', CAST(o.purchased_at AS DATE), r.review_created_date) AS days
    FROM gold.fact_reviews r JOIN gold.fact_orders o USING (order_id) WHERE r.order_status = 'delivered')
"""
DISTANCES = """
WITH d AS (
    SELECT DISTINCT i.order_id, i.seller_id, i.distance_km AS km, p.product_category_name_english AS category
    FROM gold.fact_order_items i LEFT JOIN gold.dim_products p USING (product_id)
    WHERE i.order_status = 'delivered'),
whole AS (SELECT DISTINCT order_id, seller_id, km FROM d)
"""
SCORE = {"aggregate": "avg", "of": "review_record_score", "per": "review", "name": "score"}
WAIT = {"elapsed": {"start": "purchase_date", "end": "review_created_date", "unit": "day"}}
SLOWEST = {"metric": "average_answer_hours", "per": "review", "top_percent": 10, "name": "slowest"}
SEVERAL_ORDERS = {"kind": "metric", "metric": "order_count", "per": "review", "op": ">=", "value": 2}
ONCE = [
    Case("review_scores", {"metrics": [SCORE]}, REVIEWS + "SELECT AVG(score) FROM r"),
    Case("median_review_scores", {"metrics": [SCORE | {"aggregate": "median"}]}, REVIEWS + "SELECT MEDIAN(score) FROM r"),
    Case("review_scores_by_state", {"metrics": [SCORE], "dimensions": ["customer_state"]},
         REVIEWS + "SELECT state, AVG(score) FROM by_state GROUP BY 1"),
    Case("days_from_each_order", {"metrics": [SCORE | {"of": WAIT}]}, REVIEWS + "SELECT AVG(days) FROM waits"),
    Case("days_from_each_order_of_a_customer", {"metrics": [SCORE | {"of": WAIT, "per": ["review", "customer"]}]},
         REVIEWS + "SELECT AVG(days) FROM waits"),
    Case("answer_hours", {"metrics": [{"id": "average_answer_hours"}]}, REVIEWS + "SELECT AVG(hours) FROM r"),
    Case("answer_hours_by_score", {"metrics": [{"id": "average_answer_hours"}], "dimensions": ["review_record_score"]},
         REVIEWS + "SELECT score, AVG(hours) FROM r GROUP BY 1"),
    Case("median_of_a_metric_per_review", {"metrics": [SCORE | {"aggregate": "median", "of": {"metric": "average_answer_hours"}}]},
         REVIEWS + "SELECT MEDIAN(hours) FROM r"),
    Case("top_reviews", {"metrics": [{"id": "review_count"}], "dimensions": [SLOWEST]},
         REVIEWS + """SELECT top, COUNT(*) FROM (
             SELECT ROW_NUMBER() OVER (ORDER BY hours DESC, review_id) <= CEIL(0.1 * COUNT(*) OVER ()) AS top FROM r) GROUP BY 1"""),
    Case("reviews_of_several_orders", {"metrics": [{"id": "review_count"}], "filters": [SEVERAL_ORDERS]},
         "SELECT COUNT(*) FROM (SELECT review_id FROM gold.fact_reviews WHERE order_status = 'delivered'"
         " GROUP BY 1 HAVING COUNT(DISTINCT order_id) >= 2)"),
    Case("distance", {"metrics": [{"id": "average_distance_km"}]}, DISTANCES + "SELECT AVG(km) FROM whole"),
    Case("distance_by_category", {"metrics": [{"id": "average_distance_km"}], "dimensions": ["product_category"]},
         DISTANCES + "SELECT COALESCE(category, '카테고리 없음'), AVG(km) FROM d GROUP BY 1"),
    Case("distance_per_item", {"metrics": [{"aggregate": "avg", "of": "shipping_distance", "per": "order_item", "name": "km"}]},
         "SELECT AVG(distance_km) FROM gold.fact_order_items WHERE order_status = 'delivered'"),
    Case("freight_adds_every_item", {"metrics": [{"id": "freight_amount"}]},
         "SELECT SUM(freight_value) FROM gold.fact_order_items WHERE order_status = 'delivered'"),
]


@pytest.mark.parametrize("case", ONCE, ids=lambda case: case.name)
def test_repeated_values_are_counted_once(con: duckdb.DuckDBPyConnection, case: Case) -> None:
    actual, dimensions = rows_of(con, case.ir)
    assert same_result(con.execute(case.sql).fetchall(), actual, dimensions)


COINCIDENTAL = {
    ("order_item", "price"),
    ("order_item", "freight_value"),
    ("order_item", "seller_id"),
}


def coarser_keys(concept: str) -> Iterator[tuple[str, ...]]:
    """식별자보다 굵은 단위가 될 수 있는 컬럼의 조합. 식별자와, 다른 개념의 식별자를 가리키는 컬럼으로 만든다."""
    item = ONTOLOGY.concepts[concept]
    foreign = {name for other in ONTOLOGY.concepts.values() for name in other.identity_columns}
    names = sorted({a.source.column for a in item.attributes} & foreign | set(item.identity_columns))
    for size in (1, 2):
        for keys in combinations(names, size):
            if not set(item.identity_columns) <= set(keys):
                yield keys


def test_undeclared_coarser_units_are_known(con: duckdb.DuckDBPyConnection) -> None:
    found = set()
    for id_, item in ONTOLOGY.concepts.items():
        if item.identity.counted_by:
            continue
        values = [
            a for a in item.attributes
            if a.source.table == item.identity_table and not a.one_per and a.source.column not in item.identity_columns
        ]
        for keys in coarser_keys(id_):
            tested = [a for a in values if a.source.column not in keys]
            if not tested:
                continue
            columns = ", ".join(f"COUNT(DISTINCT {a.source.column})" for a in tested)
            [most] = con.execute(
                f"SELECT {', '.join(f'MAX(c{i})' for i in range(len(tested)))} FROM (SELECT {columns}"
                f" FROM {item.identity_table} GROUP BY {', '.join(keys)}) t({', '.join(f'c{i}' for i in range(len(tested)))})"
            ).fetchall()
            found |= {(id_, a.id) for a, several in zip(tested, most, strict=True) if several == 1}
    assert found == COINCIDENTAL


def test_counted_identity_fixes_every_value(con: duckdb.DuckDBPyConnection) -> None:
    for item in ONTOLOGY.concepts.values():
        if not item.identity.counted_by:
            continue
        for attribute in item.attributes:
            column = attribute.source.column
            if column in item.identity_columns:
                continue
            assert con.execute(
                f"SELECT {', '.join(item.counted_columns)} FROM {attribute.source.table} GROUP BY ALL"
                f" HAVING COUNT(DISTINCT {column}) > 1 LIMIT 5"
            ).fetchall() == [], attribute.id
