"""개체의 조합마다 하나인 속성(`one_per`)이 데이터와 맞는지, 그 조합마다 한 번만 세는지 본다."""

from collections.abc import Iterator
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
