"""시간 조건이 고르는 기간을 날짜로 구한다."""

from calendar import monthrange
from datetime import date, datetime, time, timedelta

from text_to_sql.ir import IR, Change, DimensionRef, Measure, PeriodUnit, TimeRangeFilter
from text_to_sql.ontology import AS_OF_DATE, Ontology
from text_to_sql.values import Grain, Op, Scalar

Period = tuple[date, date]


def time_bounds(condition: TimeRangeFilter, ontology: Ontology) -> tuple[date | None, date | None]:
    """범위의 시작과 끝(끝은 포함하지 않는다). 최근 기간은 기준일부터 거꾸로 센다. 주는 기준일이 든 주부터 센다."""
    if condition.last is None:
        return condition.start, condition.end
    as_of = ontology.reference_dates[AS_OF_DATE].value
    if condition.last.unit is PeriodUnit.WEEK:
        return moved_back(week_start(as_of), condition.last.n - 1, PeriodUnit.WEEK), as_of
    return moved_back(as_of, condition.last.n, condition.last.unit), as_of


def range_before(condition: TimeRangeFilter, change: Change, ontology: Ontology) -> TimeRangeFilter:
    """범위를 `change`의 비교 기간으로 옮긴 것. 끝날이 비교할 달에 없으면 그 달의 말일까지 넣는다."""
    start, end = time_bounds(condition, ontology)
    if start is not None:
        start = moved_back(start, change.shift, change.unit)
    if end is not None:
        last = moved_back(end - timedelta(days=1), change.shift, change.unit)
        end = max(moved_back(end, change.shift, change.unit), last + timedelta(days=1))
    return condition.model_copy(update={"start": start, "end": end, "last": None})


def compared_periods(
    metric: Measure, change: Change, ir: IR, ontology: Ontology
) -> tuple[Period, Period] | None:
    """`change`가 견주는 비교 기간과 이번 기간(끝은 포함하지 않는다). 행마다 기간이 다르면 없다."""
    if change.compared_in(metric.split(ir.dimensions)):
        return None
    ranges = [
        item for item in (*ir.filters, *metric.filters)
        if isinstance(item, TimeRangeFilter) and item.dimension == change.time_dimension
    ]
    if len(ranges) != 1:
        return None
    before, now = (time_bounds(item, ontology) for item in (range_before(ranges[0], change, ontology), ranges[0]))
    if before[0] is None or before[1] is None or now[0] is None or now[1] is None:
        return None
    return (before[0], before[1]), (now[0], now[1])


def period_name(period: Period) -> str:
    """기간을 달이나 해로 줄여 적은 이름. 달의 중간에서 시작하거나 끝나면 날짜로 적는다."""
    start, end = period
    last = end - timedelta(days=1)
    if start.day != 1 or end.day != 1:
        return f"{start}" if start == last else f"{start}~{last}"
    if start.month == 1 and last.month == 12:
        return f"{start.year}년" if start.year == last.year else f"{start.year}~{last.year}년"
    if start.year != last.year:
        return f"{start.year}년 {start.month}월~{last.year}년 {last.month}월"
    return f"{start.year}년 {start.month}월" if start.month == last.month else f"{start.year}년 {start.month}~{last.month}월"


def week_start(day: date) -> date:
    """`day`가 든 주의 월요일."""
    return day - timedelta(days=day.weekday())


def period_start(day: date, unit: PeriodUnit) -> date:
    """`day`가 든 기간의 첫날."""
    match unit:
        case PeriodUnit.DAY:
            return day
        case PeriodUnit.WEEK:
            return week_start(day)
        case PeriodUnit.MONTH:
            return day.replace(day=1)
        case PeriodUnit.QUARTER:
            return day.replace(month=(day.month - 1) // 3 * 3 + 1, day=1)
        case PeriodUnit.YEAR:
            return day.replace(month=1, day=1)


def moved_back(day: date, count: int, unit: PeriodUnit) -> date:
    """`count` 단위 앞의 날. 그 달에 같은 날이 없으면 말일이고, 날짜로 적을 수 있는 범위를 벗어나면 그 끝날이다."""
    if unit in (PeriodUnit.DAY, PeriodUnit.WEEK):
        moved = day.toordinal() - count * (7 if unit is PeriodUnit.WEEK else 1)
        return date.fromordinal(min(max(moved, date.min.toordinal()), date.max.toordinal()))
    months = count * {PeriodUnit.MONTH: 1, PeriodUnit.QUARTER: 3, PeriodUnit.YEAR: 12}[unit]
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    if not date.min.year <= year <= date.max.year:
        return date.min if year < date.min.year else date.max
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def periods_of(
    ref: DimensionRef, op: Op, value: Scalar | list[Scalar] | None
) -> list[Period] | None:
    """조건이 고르는 기간들. 끝은 포함하지 않고, 맞닿은 기간은 하나로 잇는다. 기간으로 옮기지 못하면 `None`이다."""
    if ref.id is None or ref.grain is None or ref.grain.is_extracted or value is None:
        return None
    periods = sorted(_period_at(str(item), ref.grain) for item in (value if isinstance(value, list) else [value]))
    match op:
        case Op.GTE:
            return [(_from(str(value), ref.grain), date.max)]
        case Op.LT:
            return [(date.min, _from(str(value), ref.grain))]
        case Op.GT:
            return [(periods[0][1], date.max)]
        case Op.LTE:
            return [(date.min, periods[0][1])]
        case Op.BETWEEN if isinstance(value, list):
            return common([(_from(str(value[0]), ref.grain), date.max)], [(date.min, periods[-1][1])])
    joined = periods[:1]
    for start, end in periods[1:]:
        if start <= joined[-1][1]:
            joined[-1] = (joined[-1][0], end)
        else:
            joined.append((start, end))
    if op.is_negative:
        edges = [date.min, *(edge for period in joined for edge in period), date.max]
        return list(zip(edges[::2], edges[1::2], strict=True))
    return joined


def is_in(day: date, periods: list[Period]) -> bool:
    return any(start <= day < end for start, end in periods)


def common(some: list[Period], others: list[Period]) -> list[Period]:
    """두 기간 목록에 모두 드는 기간들."""
    pairs = [(max(a, c), min(b, d)) for a, b in some for c, d in others]
    return [(start, end) for start, end in pairs if start < end]


def _period_at(moment: str, grain: Grain) -> Period:
    """시각이 든 단위의 시작과, 다음 단위의 시작."""
    start = datetime.fromisoformat(moment).date()
    while not grain.has_start(start):
        start -= timedelta(days=1)
    return start, moved_back(start, -1, PeriodUnit(grain.value))


def _from(moment: str, grain: Grain) -> date:
    """시작 시각이 `moment`와 같거나 뒤인 첫 단위의 시작."""
    start, following = _period_at(moment, grain)
    return start if datetime.fromisoformat(moment) == datetime.combine(start, time.min) else following
