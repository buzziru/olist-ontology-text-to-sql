"""질문이 정한 단위와 반올림으로 지표 값을 바꿔 보인다."""

from decimal import ROUND_HALF_UP, Decimal

from text_to_sql.ir import Display
from text_to_sql.units import Unit

_UNITS = {
    "thousand": ("천", Decimal("0.001")),
    "ten_thousand": ("만", Decimal("0.0001")),
    "million": ("백만", Decimal("0.000001")),
    "percent": ("%", Decimal(100)),
}


def display_name(name: str, unit: Unit, display: Display | None) -> str:
    """단위를 붙인 열 이름."""
    said = unit.shown_with(_UNITS[display.unit][0] if display and display.unit else "")
    return f"{name}(단위: {said})" if said else name


def display_value(value: object, display: Display | None) -> object:
    """단위를 바꾸고 반올림한 값. 5는 0에서 먼 쪽으로 올린다. 수가 아닌 값은 그대로 둔다."""
    if display is None or isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return value
    number = Decimal(str(value))
    if display.unit is not None:
        number *= _UNITS[display.unit][1]
    decimals = display.rounds_to
    if decimals is None:
        return number
    rounded = number.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    return rounded if decimals >= 0 else rounded.quantize(Decimal(1))
