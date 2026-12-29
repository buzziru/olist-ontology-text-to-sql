"""질문이 순서를 정하지 않은 결과의 행을 놓는 순서. 화면과 다음 질문의 LLM이 같은 순서로 본다."""

import re
from collections.abc import Sequence
from decimal import Decimal
from typing import NamedTuple

from text_to_sql.values import NO_DATA

type Row = tuple[object, ...]


class Place(NamedTuple):
    """차원 열 하나의 순서. `names`는 정해진 순서로 적은 값의 이름이다. `is_named`면 값에 순서가 없는 이름이다."""

    names: Sequence[str] = ()
    is_named: bool = False


def in_order(
    rows: Sequence[Row], places: Sequence[Place], *, sums_all: bool = False, smallest_first: bool = False
) -> list[Row]:
    """앞의 차원부터 차례로 놓은 행. 기간과 수는 작은 것부터, 이름은 지표를 더한 값이 큰 것부터 놓는다.

    `rows`는 차원 열이 앞에 있고 나머지는 지표다. `sums_all`이면 지표 열을 모두 더하고(열로 펼친 표), 아니면 첫 지표만
    본다. `smallest_first`면 더한 값이 작은 이름부터 놓는다(순위). 값이 없는 것은 뒤에 놓는다.
    """
    summed = slice(len(places), None if sums_all else len(places) + 1)
    keys = [
        _ranks(rows, number, place, summed=summed, smallest_first=smallest_first) for number, place in enumerate(places)
    ]
    return sorted(rows, key=lambda row: [ranks[value] for ranks, value in zip(keys, row, strict=False)])


def _ranks(
    rows: Sequence[Row], number: int, place: Place, *, summed: slice, smallest_first: bool
) -> dict[object, int]:
    values = dict.fromkeys(row[number] for row in rows)
    if place.names:
        known = {name: rank for rank, name in enumerate(place.names)}
        ordered = sorted(values, key=lambda value: (known.get(str(value), len(known)), str(value)))
    elif place.is_named and not all(value in (None, NO_DATA) or is_numeral(value) for value in values):
        ordered = _by_size(rows, number, values, summed=summed, smallest_first=smallest_first)
    else:
        ordered = sorted(values, key=lambda value: (value is None, *_natural(value)))
    return {value: rank for rank, value in enumerate(ordered)}


def _by_size(
    rows: Sequence[Row], number: int, values: dict[object, None], *, summed: slice, smallest_first: bool
) -> list[object]:
    sums: dict[object, float] = {}
    for row in rows:
        for amount in row[summed]:
            if isinstance(amount, int | float | Decimal):
                sums[row[number]] = sums.get(row[number], 0) + float(amount)
    sign = 1 if smallest_first else -1
    return sorted(values, key=lambda value: (value not in sums, sign * sums.get(value, 0), str(value)))


def _natural(value: object) -> tuple[bool, float, str]:
    return (False, float(str(value)), "") if is_numeral(value) else (True, 0, str(value))


def is_numeral(value: object) -> bool:
    return re.fullmatch(r"-?\d+(\.\d+)?", str(value)) is not None
