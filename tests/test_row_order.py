"""질문이 순서를 정하지 않은 결과의 순서."""

from decimal import Decimal
from random import Random
from typing import NamedTuple

import pytest

from text_to_sql.row_order import Place, Row, in_order
from text_to_sql.values import NO_DATA

NAMED = Place(is_named=True)


class Ordered(NamedTuple):
    places: list[Place]
    rows: list[Row]
    sums_all: bool = False
    smallest_first: bool = False


CASES = {
    "기간은 이른 것부터 놓고 빈 기간은 뒤에 둔다": Ordered([Place()], [("2017-01-01", 1), ("2017-02-01", 9), (None, 5)]),
    "수는 글자가 아니라 크기로 놓는다": Ordered([Place()], [(2, 1), (9, 1), (10, 7), (None, 3)]),
    "글자로 적힌 수도 크기로 놓는다": Ordered([NAMED], [("2", 1), ("10", 7), (NO_DATA, 3)]),
    "이름은 큰 값부터 놓는다": Ordered([NAMED], [("delivered", Decimal(9)), ("shipped", 4), ("canceled", 1)]),
    "값이 같은 이름은 글자 순이다": Ordered([NAMED], [("AC", 1), ("AP", 1), ("RR", 1)]),
    "값이 빈 이름은 뒤에 놓는다": Ordered([NAMED], [("SP", 1), ("AC", None), ("AP", None)]),
    "정해진 순서가 있으면 따른다": Ordered(
        [Place(["31 미만", "31 이상 91 미만", "91 이상"], is_named=True)],
        [("31 미만", 1), ("31 이상 91 미만", 3), ("91 이상", 2), ("기록 없음", 9)]),
    "앞의 차원부터 놓는다": Ordered([NAMED, Place()], [("SP", 1, 5), ("SP", 2, 6), ("RJ", 1, 7), ("RJ", 2, 1)]),
    "순위는 1위부터 놓는다": Ordered([NAMED], [("SP", 1), ("RJ", 2), ("MG", 3)], smallest_first=True),
    "펼친 열은 모두 더한다": Ordered([NAMED], [("SP", 1, 90), ("RJ", 5, 20), ("MG", 6, None)], sums_all=True),
}


@pytest.mark.parametrize("case", CASES.values(), ids=CASES.keys())
def test_rows_have_one_order_however_they_come(case: Ordered) -> None:
    for seed in range(5):
        mixed = Random(seed).sample(case.rows, len(case.rows))
        assert in_order(mixed, case.places, sums_all=case.sums_all, smallest_first=case.smallest_first) == case.rows
