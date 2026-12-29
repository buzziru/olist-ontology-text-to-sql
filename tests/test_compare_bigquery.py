"""두 DB의 결과가 어긋난 곳 찾기."""

from datetime import datetime
from decimal import Decimal

import pytest
from compare_bigquery import Row, difference


@pytest.mark.parametrize(
    "there",
    [
        pytest.param([("a", 1.0), ("b", 2.0)], id="same"),
        pytest.param([("a", 1.0 + 1e-12), ("b", Decimal(2))], id="last_digit_and_decimal"),
    ],
)
def test_rows_that_agree(there: list[Row]) -> None:
    assert difference([("a", 1.0), ("b", 2.0)], there) is None


def test_rows_of_one_value_may_change_places() -> None:
    assert difference([("a", 1.0), ("b", 1.0 + 1e-12)], [("b", 1.0), ("a", 1.0)]) is None


@pytest.mark.parametrize("rows", [[("a", 1), ("b", 2)], [("a", Decimal(1)), ("b", Decimal(2))]], ids=["int", "decimal"])
def test_other_order_of_counts_and_amounts(rows: list[Row]) -> None:
    assert difference(rows, rows[::-1]) is not None


@pytest.mark.parametrize(
    "there",
    [
        pytest.param([("a", 1.0)], id="missing_row"),
        pytest.param([("a", 1.0), ("b", 2.1)], id="other_number"),
        pytest.param([("a", 1.0), ("b", None)], id="blank"),
        pytest.param([("a", 1.0), ("b", 2.0, 0)], id="more_columns"),
        pytest.param([("b", 2.0), ("a", 1.0)], id="other_order"),
        pytest.param([("a", 1.0), (datetime(2017, 1, 1), 2.0)], id="other_kind"),
    ],
)
def test_rows_that_differ(there: list[Row]) -> None:
    assert difference([("a", 1.0), ("b", 2.0)], there) is not None
