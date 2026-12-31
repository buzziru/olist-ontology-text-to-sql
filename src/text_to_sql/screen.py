"""답을 그릴 A2UI 1.0 메시지를 결과의 모양에 따라 만든다. 컴포넌트는 `web/src/catalog/catalog.tsx`에 있다."""

import json
import logging
import re
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import date
from itertools import accumulate, pairwise
from math import ceil, floor, isclose
from typing import Any

from text_to_sql.row_order import is_numeral
from text_to_sql.service import (
    NOT_RUN,
    Across,
    Answered,
    Cell,
    Clarified,
    Column,
    Failed,
    Handled,
    Reaction,
    Rejected,
    Table,
)
from text_to_sql.values import NO_DATA, Grain

_log = logging.getLogger(__name__)
CATALOG = "https://github.com/buzziru/olist-ontology-text-to-sql/web/catalog/v1"
MAX_LINES = 6
MAX_BARS = 20
MAX_AGAINST = 30
MAX_TOP = 15
MAX_PARTS = 8
MAX_SLICES = 6
MAX_RINGS = 6
MIN_RING = 20
MAX_STEPS = 6
MAX_FIGURES = 4
MAX_TRENDS = 6
MAX_COLUMNS = 12
MAX_WIDE = 3
MAX_HEATMAP = (31, 24)

type Component = dict[str, Any]
type Row = list[Cell]

_ORDERED = {Grain.DAY, Grain.WEEK, Grain.MONTH, Grain.QUARTER, Grain.YEAR}
_NUMBERED = {Grain.HOUR, Grain.MONTH_OF_YEAR}
_WEEK = "월화수목금토일"
_BEFORE = {
    Grain.DAY: "전일", Grain.WEEK: "전주", Grain.MONTH: "전월", Grain.QUARTER: "전분기", Grain.YEAR: "전년",
}
_MEAN = {Grain.DAY: "일", Grain.WEEK: "주", Grain.MONTH: "월", Grain.QUARTER: "분기 ", Grain.YEAR: "연"}
_ELAPSED = {"hour": "시간", "day": "일", "week": "주", "month": "개월", "full_month": "개월"}
TONES = {
    "order_status": {
        "delivered": "positive",
        "canceled": "negative",
        "unavailable": "negative",
        "created": "neutral",
        "approved": "neutral",
        "invoiced": "neutral",
        "processing": "neutral",
        "shipped": "neutral",
    },
    "late_delivery_status": {"정시 도착": "positive", "지연": "negative"},
}


def drawn(handled: Handled, surface: str) -> tuple[Handled, list[dict[str, Any]]]:
    """화면에 그릴 메시지. 그리다가 코드가 멈추면 답을 실패로 바꾸고 그 안내를 그린다."""
    try:
        return handled, messages(handled.reaction, surface)
    except Exception:
        _log.exception("화면을 만들다가 코드가 멈춤")
        failed = replace(handled, reaction=Failed(cause="bug", message=NOT_RUN))
        return failed, messages(failed.reaction, surface)


def messages(reaction: Reaction, surface: str) -> list[dict[str, Any]]:
    """`surface`는 한 화면에서 답마다 달라야 한다."""
    parts = [{"id": f"part_{place}", **part} for place, part in enumerate(_parts(reaction))]
    inner = {item["child"] for part in parts for item in part.get("items", []) if "child" in item}
    inner |= {child for part in parts for child in part.get("children", [])}
    shown = [part["id"] for part in parts if part["id"] not in inner]
    components = [{"id": "root", "component": "Stack", "children": shown}, *parts]
    created = {"surfaceId": surface, "catalogId": CATALOG, "components": components, "dataModel": {}}
    return [{"version": "1.0", "createSurface": created}]


def _parts(reaction: Reaction) -> Iterator[Component]:
    match reaction:
        case Answered():
            yield from _answer(reaction)
        case Clarified():
            terms = [term.model_dump() for term in reaction.terms]
            answer = {"event": {"name": "ask", "context": {"question": {"@path": "/answer"}}}}
            yield {"component": "Clarify", "terms": terms, "answer": {"@path": "/answer"}, "onAnswer": answer}
        case Rejected():
            yield _alert("info", "이 데이터로는 답할 수 없습니다", reaction.reason)
        case Failed():
            yield _alert("warning", "답을 만들지 못했습니다", reaction.message)


def _answer(reply: Answered) -> Iterator[Component]:
    table = _in_percent(reply.table)
    table = _without_leading_zeros(_with_empty_periods_named(table))
    yield {"component": "Scope", "basis": reply.basis, "conditions": reply.conditions}
    if table.rows:
        yield from _picture(table)
        if len(table.rows) > 1 or _keys(table) or len(table.columns) > MAX_FIGURES:
            yield from _wide_tables(table, reply.ir) or [_shown_table(table)]
    else:
        yield _alert("info", "결과가 없습니다", "조건에 맞는 데이터가 없습니다.")
    if reply.notes:
        yield {"component": "Notes", "items": reply.notes}
    ir = json.dumps(reply.ir, ensure_ascii=False, indent=2)
    yield {
        "component": "Accordion",
        "items": [{"title": "실행한 SQL", "child": "sql"}, {"title": "LLM이 고른 조회 내용(IR)", "child": "ir"}],
    }
    yield {"id": "sql", "component": "CodeBlock", "language": "SQL", "code": reply.sql}
    yield {"id": "ir", "component": "CodeBlock", "language": "JSON", "code": ir}


def _alert(tone: str, title: str, message: str) -> Component:
    return {"component": "Alert", "tone": tone, "title": title, "message": message}


def _with_empty_periods_named(table: Table) -> Table:
    """데이터가 없는 기간의 행에서 수나 시간대인 차원의 빈 값도 `NO_DATA`로 적은 표."""
    keys = _keys(table)
    if len(keys) != 2 or table.across or [key.grain in _ORDERED for key in keys].count(True) != 1:
        return table
    time = 0 if keys[0].grain in _ORDERED else 1
    counts = Counter(row[time] for row in table.rows)

    def named(row: list[Cell]) -> list[Cell]:
        is_empty = row[1 - time] is None and counts[row[time]] == 1 and not any(row[2:])
        return [NO_DATA if is_empty and place == 1 - time else value for place, value in enumerate(row)]

    return table.model_copy(update={"rows": [named(row) for row in table.rows]})


def _without_leading_zeros(table: Table) -> Table:
    """달력 기간을 열로 펼친 표에서 행마다 값이 처음 나온 칸 앞의 0을 비운다. 결과에 없는 칸을 0으로 채운 것이다."""
    keys = _keys(table)
    if table.across is None or len(keys) != 1 or table.across.metric.zero_within is None:
        return table
    if keys[0].grain not in _ORDERED or table.across.by.grain not in _ORDERED:
        return table
    first = 1 + sum(column.is_added for column in table.columns)
    periods = [str(column.title) for column in table.columns[first:]]

    def blanked(row: list[Cell]) -> list[Cell]:
        start = min((period for period, value in zip(periods, row[first:], strict=True) if value), default="")
        values = zip(periods, row[first:], strict=True)
        return [*row[:first], *(None if period < start else value for period, value in values)]

    return table.model_copy(update={"rows": [blanked(row) for row in table.rows]})


def _picture(table: Table) -> Iterator[Component]:
    """결과의 모양에 맞는 그림. 맞는 것이 없으면 표로만 보인다.

    한 행은 큰 숫자, 기간별은 선, 범주별은 막대다. 더하면 전체가 되는 범주가 적으면 도넛이다. 범주별 점수는 별과 점으로,
    전체의 부분인 비율은 고리나 원값 막대 옆의 점으로 그린다. 지표가 여럿인 기간별은 지표마다 작은 추이를 더한다. 증감, 누적,
    범주가 많은 몫은 폭포로, 두 차원으로 나눈 값은 히트맵으로 그린다.
    """
    if len(table.rows) == 1 and table.across is None:
        yield _figures(table, len(_keys(table)))
        return
    full = _without_fixed(table := _with_ranked_values(table))
    table = _without_added(table)
    keys = _keys(table)
    if table.row_count > len(table.rows) or len(table.rows) < 2:
        return
    if table.across is not None:
        if len(keys) == 1:
            across = table.across
            rows = [
                [row[0], _named(column)[0], value]
                for row in table.rows
                for column, value in zip(table.columns[1:], row[1:], strict=True)
            ]
            columns = [keys[0], across.by, across.metric]
            crossed = Table(columns=columns, rows=rows, row_count=len(rows), total=None)
            yield from _paired(crossed, crossed)
        return
    table = _without_fixed(table)
    keys = _keys(table)
    waterfall = _waterfall(table, full)
    if waterfall is not None:
        yield waterfall
        return
    metric = len(keys)
    match keys:
        case [time] if time.grain in _ORDERED:
            rows = _in_time(table.rows, 0)
            heatmap = _alike(table, time)
            if heatmap is not None:
                yield heatmap
                return
            if len(table.columns) > 2 and len(rows) > 1:
                yield from _trends(table, [*rows])
            yield from _line(table.columns[metric], time, {"": [(row[0], row[metric]) for row in rows]})
        case [key] if table.columns[1].makes_whole and _is_in_parts(table, key, 1) and _adds_up(table, 1):
            yield _donut(table, key, 1)
        case [_]:
            yield from _ranked(table, full)
        case [_, _]:
            yield from _paired(table, full)
        case _:
            return


def _figures(table: Table, keys: int) -> Component:
    """행 하나의 지표마다 큰 숫자와 그 행의 이름. 질문이 물은 값이 앞이다. 참, 거짓은 이름이 되지 않아 적지 않는다."""
    [row] = table.rows
    names = [_label(value, key) for value, key in zip(row[:keys], table.columns, strict=False)
             if not isinstance(value, bool)]
    return {"component": "StatGroup", "items": [
        {"label": " · ".join([_named(column)[0], *names]), "unit": _named(column)[1], "value": value,
         "signed": column.is_signed}
        for column, value in sorted(zip(table.columns[keys:], row[keys:], strict=True), key=lambda item: item[0].is_added)
    ]}


def _paired(table: Table, full: Table) -> Iterator[Component]:
    """차원 둘로 나눈 값. 늘 함께 나누는 두 열과, 선이나 히트맵으로 그리기에 맞지 않는 두 차원은 이름을 이은 막대다.

    두 차원이 모두 기간이거나 경과 기간이 있으면 잇지 않는다.
    """
    one, other = _keys(table)
    if not _is_tied(one, other):
        crossed = [*_crossed(one, other, table.columns[2], [row[:3] for row in table.rows])]
        if crossed or one.elapsed or other.elapsed or (one.grain in _ORDERED and other.grain in _ORDERED):
            yield from crossed
            return
        table, full = _without_empty(table), _without_empty(full)
    yield from _ranked(table, full)


def _without_empty(table: Table) -> Table:
    return table.model_copy(update={"rows": [row for row in table.rows if any(value is not None for value in row[2:])]})


def _ranked(table: Table, full: Table) -> Iterator[Component]:
    """범주별 막대. 질문이 정렬한 지표가 있으면 그 지표를, 없으면 첫 지표를 그린다. 견줄 값이나 구성이 있으면 함께 그린다.

    값이 모두 빈 지표는 없는 것으로 본다. 남는 지표가 없으면 그리지 않는다.
    `full`은 서버가 더한 원값까지 있는 표다.
    """
    keys = len(_keys(table))
    filled = [place for place in range(keys, len(table.columns)) if _has_value(table.rows, place)]
    if not filled:
        return
    lead = next((place for place in filled if table.columns[place].asked), filled[0])
    metric = table.columns[lead]
    is_long = len(table.rows) > MAX_BARS and keys == 1 and _is_in_order(table.columns[0], [row[0] for row in table.rows])
    if not is_long and _is_number(table.rows, lead):
        pair = metric.compared
        if pair is not None and all(place in filled and _is_number(table.rows, place) for place in pair):
            yield _side_by_side(table, lead, pair)
            return
        at = [place for place, column in enumerate(full.columns) if not column.is_added][lead]
        pair = full.columns[at].compared
        if pair is not None and all(_has_value(full.rows, place) and _is_number(full.rows, place) for place in pair):
            yield _side_by_side(full, at, pair)
            return
        stacked = _stacked(table, lead, metric.parts) if metric.parts else None
        if stacked is not None:
            yield stacked
            return
        ratio = _ratio_with(full, [at for at, column in enumerate(full.columns) if not column.is_added][lead])
        if ratio is not None:
            yield _within(full, *ratio)
            return
    yield from _bars(table, lead)


def _names(table: Table, row: Row) -> str:
    keys = _keys(table)
    return " · ".join(_label(value, key) for value, key in zip(row, keys, strict=False))


def _first(rows: list[Row], place: int, asked: str | None, most: int = MAX_BARS) -> tuple[list[Row], str]:
    """막대가 `most`개보다 많으면 `place` 열의 값이 큰(질문이 오름차순이면 작은) `MAX_TOP`개와 그 말."""
    if len(rows) <= most:
        return rows, ""
    found: list[list[Any]] = [row for row in rows if row[place] is not None]
    found.sort(key=lambda row: row[place] if asked == "asc" else -row[place])
    top = found[:MAX_TOP]
    return [*top], f"{'하위' if asked == 'asc' else '상위'} {len(top)}개"


def _side_by_side(table: Table, lead: int, pair: tuple[int, int]) -> Component:
    """항목마다 견줄 두 값을 나란히 놓은 막대. `lead`는 항목을 고르는 열이다. 한 값이 모든 행에서 같으면 막대 대신 선이다."""
    metric = table.columns[lead]
    if len(lines := [place for place in pair if table.columns[place].is_repeated]) == 1:
        return _against(table, lead, next(place for place in pair if place not in lines), lines[0])
    rows, cut = _first(table.rows, lead if metric.asked else pair[0], metric.asked)
    chosen = _named(metric if metric.asked else table.columns[pair[0]])[0]
    subtitle = f"{len(table.rows)}개 가운데 {chosen} {cut}" if cut else ""
    shown = [table.columns[place] for place in sorted(pair)]
    if shown[0].full_marks is not None:
        return _rated(table, rows, sorted(pair), subtitle, sorted(pair).index(pair[1]))
    unit = _named(shown[0])[1]
    title = " · ".join(_named(column)[0] for column in shown)
    return {
        "component": "PairedBars",
        "title": f"{title} ({unit})" if unit else title,
        "subtitle": subtitle,
        "unit": unit,
        "series": [_named(column)[0] for column in shown],
        "base": sorted(pair).index(pair[1]),
        "data": [{"x": _names(table, row), "values": [row[place] for place in sorted(pair)]} for row in rows],
    }


def _against(table: Table, lead: int, place: int, line: int) -> Component:
    """`place` 열의 막대와, 모든 행에서 같은 `line` 열의 기준선. 선의 양쪽이 모두 보이게 다른 막대보다 많이 그린다."""
    asked, column = table.columns[lead], table.columns[place]
    rows, cut = _first(table.rows, lead if asked.asked else place, asked.asked, MAX_AGAINST)
    chosen = _named(asked if asked.asked else column)[0]
    subtitle = f"{len(table.rows)}개 가운데 {chosen} {cut}" if cut else ""
    value: Any = next(row[line] for row in table.rows if row[line] is not None)
    mean = {"mean": {"label": _named(table.columns[line])[0], "value": value}}
    if column.full_marks is not None:
        return {**_rated(table, rows, [place], subtitle, also=[value]), **mean}
    data: list[Component] = [{"x": _names(table, row), "y": row[place]} for row in rows]
    return {**_chart("BarChart", column, data), **({"subtitle": subtitle} if subtitle else {}), **mean}


def _ratio_with(table: Table, lead: int) -> tuple[int, tuple[int, int]] | None:
    """`lead` 열이 들어 있는 비율, 부분, 전체의 위치."""
    for place, column in enumerate(table.columns):
        drawn_with = (place, *(column.made_of or ()))
        if column.made_of and lead in drawn_with and all(
            _is_number(table.rows, at) and _has_value(table.rows, at) for at in drawn_with
        ):
            return place, column.made_of
    return None


def _within(table: Table, ratio: int, made_of: tuple[int, int]) -> Component:
    """부분과 전체, 둘의 비율. 고리로 견줄 만하면 고리로, 아니면 전체 막대 안에 부분을 겹치고 옆에 비율을 점으로 그린다.

    질문이 순서를 정하지 않았으면 전체가 큰 것부터 고른다.
    """
    metric, part, whole = (table.columns[place] for place in (ratio, *made_of))
    chosen = next((place for place in (ratio, *made_of) if table.columns[place].asked), made_of[1])
    rows, cut = _first(table.rows, chosen, table.columns[chosen].asked)
    if _fits_rings([row[ratio] for row in rows]):
        return _rings(table, ratio, made_of)
    return {
        "component": "PartBars",
        "title": _named(metric)[0],
        "subtitle": f"{len(table.rows)}개 가운데 {_named(table.columns[chosen])[0]} {cut}" if cut else "",
        "unit": _named(whole)[1],
        "series": [_named(column)[0] for column in (whole, part, metric)],
        "data": [
            {"x": _names(table, row), "whole": row[made_of[1]], "part": row[made_of[0]], "ratio": row[ratio]}
            for row in rows
        ],
    }


def _fits_rings(ratios: Sequence[Any]) -> bool:
    """비율(%)이 적고 큰 값이 있어 고리의 길이로 견줄 수 있는지. 모두 작으면 고리가 거의 비어 서로 비슷해 보인다."""
    return len(ratios) <= MAX_RINGS and None not in ratios and min(ratios) >= 0 and MIN_RING < max(ratios) <= 100


def _rings(table: Table, ratio: int, made_of: tuple[int, int] | None) -> Component:
    """항목마다 비율만큼 채운 고리. 부분과 전체를 알면 그 아래에 적는다."""
    names = [_named(table.columns[place]) for place in made_of or ()]
    return {
        "component": "Rings",
        "title": _named(table.columns[ratio])[0],
        "subtitle": " / ".join(name for name, _ in names) or f"{' · '.join(key.title for key in _keys(table))}별",
        "unit": names[0][1] if names else "",
        "data": [
            {"x": _names(table, row), "ratio": row[ratio], "parts": [row[place] for place in made_of or ()]}
            for row in table.rows
        ],
    }


def _rated(
    table: Table, rows: list[Row], places: list[int], subtitle: str, base: int | None = None, also: Sequence[Any] = (),
) -> Component:
    """만점이 있는 점수. 별은 만점에서의 수준을, 좁힌 축의 점은 차이를 보인다. 점수가 둘이면 `base`가 견줄 기준이다.

    축은 `also`의 값까지 든다.
    """
    columns = [table.columns[place] for place in places]
    full = columns[0].full_marks
    assert full is not None
    scores: list[Any] = [row[place] for row in rows for place in places if row[place] is not None] + [*also]
    low, high = _narrowed(min(scores), max(scores), full)
    return {
        "component": "Ratings",
        "title": " · ".join(_named(column)[0] for column in columns),
        "subtitle": " · ".join(part for part in (f"{full}점 만점, 점의 축은 {low:g}점부터 {high:g}점까지", subtitle) if part),
        "unit": "",
        "full": full,
        "low": low,
        "high": high,
        "series": [_named(column)[0] for column in columns],
        "base": base,
        "data": [{"x": _names(table, row), "values": [row[place] for place in places]} for row in rows],
    }


def _narrowed(lowest: float, highest: float, full: int) -> tuple[float, float]:
    """점수가 모두 드는 0.5점 간격의 범위. 작은 차이가 커 보이지 않게 1점보다 좁히지 않는다."""
    low, high = floor(lowest * 2) / 2, ceil(highest * 2) / 2
    while high - low < 1:
        if high >= full or (low > 0 and lowest - low < high - highest):
            low -= 0.5
        else:
            high += 0.5
    return low, high


def _stacked(table: Table, lead: int, parts: tuple[int, ...]) -> Component | None:
    """행마다 부분을 더한 값을 100%로 본 누적 막대. 0보다 작은 값이 있거나 부분이 많으면 그리지 않는다."""
    if len(parts) > MAX_SLICES or not all(_is_number(table.rows, place) for place in parts):
        return None
    amounts: list[list[Any]] = [[row[place] or 0 for place in parts] for row in table.rows]
    if min(map(min, amounts)) < 0:
        return None
    rows: list[Row] = [[*row, sum(own)] for row, own in zip(table.rows, amounts, strict=True) if sum(own) > 0]
    if len(rows) < 2:
        return None
    metric = table.columns[lead]
    chosen, cut = _first(rows, lead if metric.asked else -1, metric.asked)
    by = _named(metric)[0] if metric.asked else "합"
    columns = [table.columns[place] for place in parts]
    unit = _named(columns[0])[1]
    title = " · ".join(_named(column)[0] for column in columns)
    return {
        "component": "StackedBars",
        "title": f"{title} 구성",
        "subtitle": "행마다 합을 100%로 봄" + (f" · {len(table.rows)}개 가운데 {by} {cut}" if cut else ""),
        "unit": unit,
        "series": [_named(column)[0] for column in columns],
        "data": [{"x": _names(table, row), "values": [row[place] or 0 for place in parts]} for row in chosen],
    }


def _bars(table: Table, place: int) -> Iterator[Component]:
    """`place` 열의 막대. 차원이 둘이면 이름을 잇는다.

    많으면 `_first`가 고른 것만 그린다. 수나 구간처럼 순서가 있는 값은 자르지 않고 그 순서로 세운 막대로 그리고,
    그래도 너무 많으면 그리지 않는다. 만점이 있는 점수는 막대 자리에 별과 점으로 그린다.
    질문이 이 열로 정렬했고 행이 그 순서로 놓였으며 첫째가 하나면 `lead`로 알려 첫째만 진하게 칠하게 한다.
    값이 모두 같으면 막대로 견줄 것이 없어 그 값을 글로 알린다.
    """
    keys, metric, rows = _keys(table), table.columns[place], table.rows
    if not _is_number(rows, place):
        return
    values: list[Any] = [row[place] for row in rows]
    if len(rows) > 1 and None not in values and all(isclose(value, values[0], abs_tol=1e-12) for value in values):
        name, unit = _named(metric)
        told = f"{name}: {len(rows)}개 모두 {_written(values[0])}{unit}"
        yield _alert("info", told, "값이 모두 같아 막대를 그리지 않았습니다.")
        return
    more: Component = {}
    if len(rows) > MAX_BARS and len(keys) == 1 and _is_in_order(keys[0], [row[0] for row in rows]):
        if len(rows) > MAX_HEATMAP[0]:
            return
        places = {value: at for at, value in enumerate(_values(rows, 0, keys[0]))}
        rows, cut = sorted(rows, key=lambda row: places[row[0]]), ""
        more = {"upright": True}
    else:
        rows, cut = _first(rows, place, metric.asked)
    if metric.full_marks is not None:
        yield _rated(table, rows, [place], f"{len(table.rows)}개 가운데 {cut}" if cut else "")
        return
    if not more:
        if metric.is_step and _named(metric)[1] == "%" and _fits_rings(values):
            yield _rings(table, place, None)
            return
        if cut:
            more = {"subtitle": f"{len(table.rows)}개 가운데 {cut}"}
        if metric.asked and _has_one_leader([row[place] for row in rows], metric.asked):
            more["lead"] = True
    yield {**_chart("BarChart", metric, [{"x": _names(table, row), "y": row[place]} for row in rows]), **more}


def _has_one_leader(values: Sequence[Any], asked: str) -> bool:
    """값이 `asked` 순서로 놓였고 첫째와 같은 값이 없는지. 묶음마다 상위를 물은 결과는 묶음 안에서만 순서대로다."""
    shown = [value for value in values if value is not None]
    ordered = shown == sorted(shown, reverse=asked == "desc")
    return ordered and values[0] is not None and values.count(values[0]) == 1


def _written(value: float) -> str:
    """소수 둘째 자리까지 적는다. 그러면 0이 되는 값은 유효숫자 두 자리로 적는다."""
    return f"{value:.2g}" if value and not round(value, 2) else f"{round(value, 2):,}".removesuffix(".0")


def _is_in_order(key: Column, values: Sequence[Cell]) -> bool:
    """값에 정해진 순서가 있는지 본다. 기간, 구간, 수(할부 횟수)가 그렇다."""
    ordered = key.grain or key.elapsed or key.names
    return bool(ordered) or all(value in (None, NO_DATA) or is_numeral(value) for value in values)


def _adds_up(table: Table, place: int) -> bool:
    """합계를 함께 물었으면 행을 더한 값이 그 합계인지 본다."""
    total: Any = table.total[place] if table.total else None
    values: list[Any] = [row[place] or 0 for row in table.rows]
    return total is None or isclose(sum(values), total, rel_tol=1e-3)


def _is_in_parts(table: Table, key: Column, place: int) -> bool:
    if not (_is_named(key, table.rows) and _is_number(table.rows, place)):
        return False
    values: list[Any] = [row[place] or 0 for row in table.rows]
    return len(values) <= MAX_PARTS and min(values) >= 0 and sum(value > 0 for value in values) > 1


def _donut(table: Table, key: Column, place: int) -> Component:
    """값이 큰 조각부터 놓고, 조각이 많으면 작은 것을 모은다. 모은 것의 값은 아래 표에 있다."""
    values: list[tuple[str, Any]] = [(_label(row[0], key), row[place] or 0) for row in table.rows]
    values.sort(key=lambda part: -part[1])
    kept = len(values) if len(values) <= MAX_SLICES else MAX_SLICES - 1
    slices = [{"label": label, "value": value, "rest": False} for label, value in values[:kept]]
    if rest := values[kept:]:
        slices.append({"label": f"그 밖 {len(rest)}개", "value": sum(value for _, value in rest), "rest": True})
    metric = table.columns[place]
    total = sum(value for _, value in values)
    return {"component": "Donut", "title": _headed(metric), "unit": _named(metric)[1], "slices": slices, "total": total}


def _with_ranked_values(table: Table) -> Table:
    """순위 하나만 물은 결과에서, 순위 대신 순위를 매긴 값을 그릴 표. 순위를 막대로 그리면 꼴찌가 가장 길다."""
    asked = [column for column in table.columns if column.kind == "metric" and not column.is_added]
    if len(asked) != 1 or (value := asked[0].ranked) is None:
        return table
    columns = [
        column.model_copy(update={"is_added": place != value}) if column.kind == "metric" else column
        for place, column in enumerate(table.columns)
    ]
    return table.model_copy(update={"columns": columns})


def _without_added(table: Table) -> Table:
    """질문에 없어 서버가 더한 원값을 뺀 표. 그림이 그 값을 물은 값처럼 그리지 않게 한다."""
    kept = [place for place, column in enumerate(table.columns) if not column.is_added]
    if len(kept) == len(table.columns):
        return table
    moved = {place: at for at, place in enumerate(kept)}

    def pair(column: Column) -> tuple[int, int] | None:
        places = [moved[place] for place in column.compared or () if place in moved]
        return (places[0], places[1]) if len(places) == 2 else None

    columns = [
        column.model_copy(update={
            "of": moved.get(column.of) if column.of is not None else None, "compared": pair(column), "made_of": None,
            "parts": tuple(moved[place] for place in column.parts if place in moved),
        })
        for column in (table.columns[place] for place in kept)
    ]
    return table.model_copy(update={
        "columns": columns, "rows": [[row[place] for place in kept] for row in table.rows],
        "total": table.total and [table.total[place] for place in kept],
    })


def _without_fixed(table: Table) -> Table:
    """차원이 둘 이상이면 모든 행에서 값이 같은 차원을 뺀다. 그림에서는 구분하는 것이 없다."""
    keys = len(_keys(table))
    fixed = {place for place in range(keys) if len({row[place] for row in table.rows}) == 1}
    if keys < 2 or len(fixed) == keys:
        return table

    def kept[T](items: Sequence[T]) -> list[T]:
        return [item for place, item in enumerate(items) if place not in fixed]

    def moved(column: Column) -> Column:
        pair = column.compared
        return column.model_copy(update={
            "compared": pair and (pair[0] - len(fixed), pair[1] - len(fixed)),
            "of": None if column.of is None else column.of - len(fixed),
            "parts": tuple(place - len(fixed) for place in column.parts),
            "made_of": column.made_of and (column.made_of[0] - len(fixed), column.made_of[1] - len(fixed)),
        })

    return table.model_copy(update={
        "columns": [*map(moved, kept(table.columns))], "rows": [kept(row) for row in table.rows],
        "total": table.total and kept(table.total),
    })


def _crossed(one: Column, other: Column, metric: Column, rows: list[Row]) -> Iterator[Component]:
    """범주가 적은 기간별이면 선이고, 아니면 히트맵이다."""
    if (one.grain in _ORDERED) != (other.grain in _ORDERED) and not (one.elapsed or other.elapsed):
        time, group = (0, 1) if one.grain in _ORDERED else (1, 0)
        rows = _with_zeros(metric, rows)
        keys = (one, other)
        lines: dict[str, list[tuple[Cell, Any]]] = {}
        for row in _in_time(rows, time, keys[time].empty):
            lines.setdefault(_label(row[group], keys[group]), []).append((row[time], row[2]))
        if len(lines.keys() - {NO_DATA}) <= MAX_LINES:
            yield from _line(metric, keys[time], lines)
            return
    filled = _with_zeros(metric, rows)
    if one.grain in _ORDERED and other.grain in _ORDERED:
        starts = _starts(rows)
        filled = [row for row in filled if row[0] in starts and str(row[1]) >= starts[row[0]]]
    heatmap = _heatmap(one, other, metric, rows) and _heatmap(one, other, metric, filled)
    if heatmap is not None:
        yield heatmap


def _starts(rows: list[Row]) -> dict[Cell, str]:
    """기간 둘로 나눈 값에서 앞 기간마다 값이 처음 나온 뒤 기간. 코호트는 첫 구매 전의 칸이 있을 수 없다."""
    starts: dict[Cell, str] = {}
    for one, other, value in rows:
        if value is not None and other is not None:
            starts[one] = min(starts.get(one, str(other)), str(other))
    return starts


def _is_tied(one: Column, other: Column) -> bool:
    return one.tied is not None and one.tied == other.tied


def _heatmap(
    one: Column, other: Column, metric: Column, rows: list[list[Any]], *, is_turnable: bool = True,
) -> Component | None:
    """경과 기간, 날짜, 값이 많은 차원 순으로 가로에 둔다. 경과 기간이 아니고 가로에 다 들어가지 않으면 세로에 둔다.

    절반 넘게 빈 표는 그리지 않는다. 두 차원이 모두 날짜면 앞 차원을 세로에 두고, 행마다 값이 처음 나온 칸부터 센다.
    세로의 범주가 많으면 값이 큰 `MAX_TOP`줄만 남긴다. 시작한 기간의 값은 훨씬 커서 색의 범위를 정할 때 뺀다.
    """
    if not _is_number(rows, 2):
        return None
    rows = [row for row in rows if NO_DATA not in (row[0], row[1])]
    sizes = [len({row[place] for row in rows}) for place in (0, 1)]
    ranks = [(bool(column.elapsed), size <= MAX_HEATMAP[1], column.grain in _ORDERED, size)
             for column, size in zip((one, other), sizes, strict=True)]
    is_calendar = one.grain in _ORDERED and other.grain in _ORDERED
    if is_turnable and not is_calendar and ranks[0] > ranks[1]:
        one, other, rows = other, one, [[row[1], row[0], row[2]] for row in rows]
    ys, xs = (_values(rows, place, column) for place, column in ((0, one), (1, other)))
    if min(len(ys), len(xs)) < 2 or len(xs) > MAX_HEATMAP[1]:
        return None
    found = {(row[0], row[1]): row[2] for row in rows}
    starts = _starts(rows) if is_calendar else {}
    places = sum(str(x) >= starts.get(y, "") for y in ys for x in xs)
    if 2 * sum(value is not None for value in found.values()) < places:
        return None
    cut = ""
    if len(ys) > MAX_HEATMAP[0]:
        if _is_in_order(one, ys):
            return None
        way, weights = _weights(metric, rows)
        cut = f" · {len(ys)}개 가운데 {way} 큰 {MAX_TOP}개"
        ys = sorted(ys, key=lambda y: -weights[y])[:MAX_TOP]
        found = {pair: value for pair, value in found.items() if pair[0] in ys}
    filled = [value for value in found.values() if value is not None]
    scaled = [
        value for (y, x), value in found.items()
        if value is not None and not (other.elapsed and _is_zero(x)) and not (one.is_start and starts.get(y) == str(x))
    ]
    if not scaled:
        return None
    name, unit = _named(metric)
    return {
        "component": "Heatmap",
        "title": _headed(metric),
        "subtitle": f"{_named(one)[0]} × {_named(other)[0]}{cut}",
        "label": name,
        "unit": unit,
        "xs": [_label(x, other) for x in xs],
        "ys": [_label(y, one) for y in ys],
        "values": [[found.get((y, x)) for x in xs] for y in ys],
        "low": min(scaled),
        "high": max(scaled),
        "clipped": max(filled) > max(scaled),
    }


def _weights(metric: Column, rows: list[Row]) -> tuple[str, dict[Cell, float]]:
    """세로 차원의 값마다 그 줄의 크기. 개수나 합이면 줄의 합이고, 비율이나 평균처럼 더하지 못하면 평균이다."""
    values: dict[Cell, list[Any]] = {}
    for y, _, value in rows:
        values.setdefault(y, []).extend([] if value is None else [value])
    if metric.zero_within is not None and not metric.is_ratio and _named(metric)[1] != "%":
        return "합이", {y: sum(own) for y, own in values.items()}
    return "평균이", {y: sum(own) / len(own) if own else float("-inf") for y, own in values.items()}


def _is_named(key: Column, rows: Sequence[Row]) -> bool:
    """값에 정해진 순서가 없는 범주인지 본다. 기간, 구간, 수(할부 횟수)는 순서가 있다."""
    ordered = key.grain or key.elapsed or not key.dimension
    return not ordered and not all(row[0] in (None, NO_DATA) or is_numeral(row[0]) for row in rows)


def _values(rows: list[Row], place: int, column: Column) -> list[Cell]:
    values = list(dict.fromkeys(row[place] for row in rows))
    if column.elapsed or column.grain in _NUMBERED:
        return sorted(values, key=lambda value: (not is_numeral(value), float(str(value)) if is_numeral(value) else 0))
    if column.grain is Grain.DAY_OF_WEEK:
        return sorted(values, key=lambda value: _WEEK.find(str(value)[:1]) % 8)
    if column.grain in _ORDERED:
        return sorted(values, key=lambda value: (value is None, str(value)))
    if column.names:
        places = {name: place for place, name in enumerate(column.names)}
        return sorted(values, key=lambda value: places.get(str(value), len(places)))
    if any(map(is_numeral, values)) and not _is_named(column, [[value] for value in values]):
        return sorted(values, key=lambda value: (not is_numeral(value), float(str(value)) if is_numeral(value) else 0))
    return values


def _is_zero(value: Cell) -> bool:
    return is_numeral(value) and float(str(value)) == 0


def _is_date(value: Cell) -> bool:
    return re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(value)) is not None


def _alike(table: Table, time: Column) -> Component | None:
    """이름의 마지막 낱말과 단위가 같은 지표가 많으면(n개월 내 재구매율) 기간을 세로에, 지표를 가로에 둔 히트맵으로 모은다."""
    names, units = zip(*(_named(column) for column in table.columns[1:]), strict=True)
    labels, lasts = zip(*(name.rpartition(" ")[::2] for name in names), strict=True)
    if len(names) <= MAX_TRENDS or not all(labels) or len(set(lasts)) > 1 or len(set(units)) > 1:
        return None
    metric = table.columns[1].model_copy(update={"title": f"{lasts[0]}(단위: {units[0]})" if units[0] else lasts[0]})
    rows = [
        [row[0], label, value] for row in table.rows for label, value in zip(labels, row[1:], strict=True)
    ]
    return _heatmap(time, Column(title="지표", kind="dimension"), metric, rows, is_turnable=False)


def _trends(table: Table, rows: list[list[Any]]) -> Iterator[Component]:
    """지표마다의 작은 추이와 마지막 기간의 값."""
    time = table.columns[0]
    is_next = _is_next(rows[-2][0], rows[-1][0], time)
    sparks = []
    for place, column in enumerate(table.columns[1:MAX_TRENDS + 1], start=1):
        values = [row[place] for row in rows]
        if not _is_number(rows, place) or values[-1] is None:
            continue
        name, unit = _named(column)
        delta = _delta(values[-2], values[-1], unit) if is_next and not column.is_signed else None
        sparks.append({
            "id": f"trend_{place}", "component": "Sparkline",
            "label": f"{name} · {_label(rows[-1][0], time)}", "unit": unit, "value": values[-1],
            "signed": column.is_signed,
            "values": [value for value in values if value is not None],
            "delta": delta, "deltaUnit": "%p" if unit == "%" else "%",
            "against": f"{_BEFORE[time.grain]} 대비" if time.grain and delta is not None else "",
        })
    if len(sparks) > 1:
        yield {"id": "trends", "component": "Grid", "children": [spark["id"] for spark in sparks]}
        yield from sparks


def _is_next(before: Cell, after: Cell, time: Column) -> bool:
    if not (_is_date(before) and _is_date(after)):
        return False
    first, second = date.fromisoformat(str(before)), date.fromisoformat(str(after))
    months = (second.year - first.year) * 12 + second.month - first.month
    match time.grain:
        case Grain.DAY:
            return (second - first).days == 1
        case Grain.WEEK:
            return (second - first).days == 7
        case Grain.MONTH:
            return months == 1
        case Grain.QUARTER:
            return months == 3
        case _:
            return months == 12


def _delta(before: float | None, after: float, unit: str) -> float | None:
    if before is None or (unit != "%" and before <= 0):
        return None
    return round(after - before if unit == "%" else (after / before - 1) * 100, 1)


def _waterfall(table: Table, full: Table) -> Component | None:
    """질문이 물은 증감이나 누적을 쌓은 폭포. 두 기간의 값은 서버가 더한 것까지 있는 `full`에서 찾는다."""
    whole, table = table, full
    keys = _keys(table)
    if len(keys) != 1:
        return None
    [key] = keys
    in_time = key.grain in _ORDERED
    rows: list[list[Any]] = [*(_in_time(table.rows, 0) if in_time else table.rows)]
    is_named = _is_named(key, rows)
    for place, column in enumerate(table.columns):
        if column.of is None or column.is_added or (not column.is_change and full.columns[column.of].is_added):
            continue
        base = [row[column.of] or 0 for row in rows]
        related = [row[place] for row in rows]
        name = table.columns[column.of]
        match column.role:
            case "difference" | "previous":
                deltas: list[Any] = related if column.role == "difference" else [
                    None if value is None else now - value for now, value in zip(base, related, strict=True)
                ]
                if in_time:
                    return _by_period(name, key, rows, base, deltas)
                if name.makes_whole and None not in deltas:
                    start = sum(base) - sum(deltas)
                    parts = [(_label(row[0], key), delta) for row, delta in zip(rows, deltas, strict=True)]
                    before, now = column.periods or ("비교 기간", "이번 기간")
                    return _steps(_without_period(name, now), before, start, parts, now, is_named=is_named)
            case "running_total":
                if all(isclose(a, b or 0, rel_tol=1e-6, abs_tol=0.01) for a, b in
                       zip(accumulate(base), related, strict=True)):
                    parts = [(_label(row[0], key), value) for row, value in zip(rows, base, strict=True)]
                    return _steps(name, None, 0, parts, "누적", is_named=is_named)
    if in_time:
        return None
    if any(column.compared and not column.is_added for column in full.columns):
        return None
    return _whole(whole, key)


def _without_period(metric: Column, period: str) -> Column:
    """제목에서 기간을 뺀 열. 폭포는 두 기간의 값을 함께 그린다."""
    return metric.model_copy(update={"title": metric.title.removeprefix(f"{period} ")})


def _by_period(
    name: Column, key: Column, rows: list[list[Any]], values: list[Any], deltas: list[Any],
) -> Component | None:
    """바로 앞 기간과 견준 증감만 이어 그린다. 지난해 같은 달과 견준 값은 이어지지 않는다."""
    joined = all(
        delta is not None and isclose(now - delta, before, rel_tol=1e-6, abs_tol=0.01)
        for (before, now), delta in zip(pairwise(values), deltas[1:], strict=True)
    )
    if not joined:
        return None
    parts = [(_label(row[0], key), delta) for row, delta in zip(rows[1:], deltas[1:], strict=True)]
    return _steps(name, _label(rows[0][0], key), values[0], parts, f"{_label(rows[-1][0], key)} 값", is_named=False)


def _whole(table: Table, key: Column) -> Component | None:
    """합계나 비중을 함께 물었으면 행마다 전체에서 차지하는 몫을, 증감을 물었으면 행마다의 증감을 쌓는다.

    몫은 범주가 적으면 도넛으로 그린다.
    """
    wholes = [place for place, column in enumerate(table.columns) if column.makes_whole]
    shares = [place for place in wholes if _named(table.columns[place])[1] == "%"]
    if not wholes or len(shares) > 1 or not _is_number(table.rows, wholes[0]):
        return None
    rows: list[list[Any]] = [*table.rows]
    values = [row[wholes[0]] or 0 for row in rows]
    if table.columns[wholes[0]].is_change:
        parts = [(_label(row[0], key), value) for row, value in zip(rows, values, strict=True)]
        return _steps(table.columns[wholes[0]], None, 0, parts, "전체 증감", is_named=_is_named(key, rows))
    total: Any = table.total[wholes[0]] if table.total else None
    adds = total is not None and isclose(sum(values), total, rel_tol=1e-3)
    adds = adds or any(isclose(sum(row[place] or 0 for row in rows), 100, abs_tol=0.5) for place in shares)
    if not adds or min(values) < 0:
        return None
    if _is_in_parts(table, key, wholes[0]):
        return _donut(table, key, wholes[0])
    parts = [(_label(row[0], key), value) for row, value in zip(rows, values, strict=True)]
    return _steps(table.columns[wholes[0]], None, 0, parts, "전체", is_named=_is_named(key, rows), kind="part")


def _steps(
    metric: Column, first: str | None, start: float, parts: list[tuple[str, Any]], last: str, *,
    is_named: bool, kind: str | None = None,
) -> Component | None:
    """`first`에서 `parts`를 차례로 더해 `last`에 닿는 폭포. `parts`가 많으면 이름 붙은 범주(`is_named`)는 큰 것만 남기고
    나머지를 한 칸으로 더하고, 순서가 있는 기간과 구간은 그리지 않는다.
    """
    if len(parts) < 2:
        return None
    if len(parts) > MAX_STEPS:
        if not is_named:
            return None
        kept = sorted(range(len(parts)), key=lambda i: -abs(parts[i][1]))[:MAX_STEPS - 1]
        rest = [value for i, (_, value) in enumerate(parts) if i not in kept]
        parts = [parts[i] for i in sorted(kept)] + [(f"그 밖 {len(rest)}개", sum(rest))]
    steps: list[Component] = []
    if first is not None:
        steps.append({"label": first, "from": 0, "to": round(start, 6), "kind": "total"})
    at = start
    for label, value in parts:
        steps.append({
            "label": label, "from": round(at, 6), "to": round(at + value, 6),
            "kind": kind or ("down" if value < 0 else "up"),
        })
        at += value
    steps.append({"label": last, "from": 0, "to": round(at, 6), "kind": "total"})
    return {"component": "Waterfall", "title": _headed(metric), "unit": _named(metric)[1], "steps": steps}


def _in_time(rows: list[Row], place: int, empty: str | None = None) -> list[Row]:
    return sorted((row for row in rows if row[place] not in (None, empty)), key=lambda row: str(row[place]))


def _in_percent(table: Table) -> Table:
    """비율을 %로 바꾼 표."""
    ratios = {place for place, column in enumerate(table.columns) if column.is_ratio}
    if not ratios:
        return table

    def shown(row: Row) -> Row:
        return [
            round(value * 100, 10) if place in ratios and isinstance(value, int | float) else value
            for place, value in enumerate(row)
        ]

    def titled(column: Column) -> Column:
        title = f"{column.title}(단위: %)" if column.is_ratio else column.title
        return column.model_copy(update={"title": title, "is_ratio": False})

    across = table.across and table.across.model_copy(update={"metric": titled(table.across.metric)})
    return table.model_copy(update={
        "columns": [titled(column) for column in table.columns],
        "rows": [shown(row) for row in table.rows],
        "total": table.total and shown(table.total),
        "across": across,
    })


def _line(metric: Column, time: Column, lines: dict[str, list[tuple[Cell, Any]]]) -> Iterator[Component]:
    dates = sorted({str(date) for points in lines.values() for date, _ in points})
    if len(dates) < 2:
        return
    found = {name: {str(date): value for date, value in points} for name, points in lines.items() if name != NO_DATA}
    names = sorted(found, key=lambda name: -sum(value or 0 for value in found[name].values()))
    data = [
        {"x": _label(date, time), "y": found[name].get(date), **({"series": name} if name else {})}
        for name in names
        for date in dates
    ]
    values: list[Any] = [point["y"] for point in data if point["y"] is not None]
    mean: Component = {}
    if metric.has_mean and names == [""] and time.grain and len(values) > 2:
        mean = {"mean": {"label": f"{_MEAN[time.grain]}평균", "value": sum(values) / len(values)}}
    yield {**_chart("LineChart", metric, data), **mean}


def _chart(component: str, metric: Column, data: list[Component]) -> Component:
    return {"component": component, "title": _headed(metric), "unit": _named(metric)[1], "data": data}


def _missing(metric: Column, rows: list[Row], pair: tuple[Cell, Cell], at: int = 2) -> int | None:
    """차원 둘로 나눈 결과에 없는 조합의 값. 개수나 합이면 0이다. `at`은 행에서 `metric`의 위치다."""
    within = metric.zero_within
    if within is None or not any(
        row[at] is not None and all(row[place] == pair[place] for place in within) for row in rows
    ):
        return None
    return 0


def _with_zeros(metric: Column, rows: list[Row]) -> list[Row]:
    """`rows`는 차원 둘과 `metric`이다. 결과에 없는 조합의 값이 0이면 그 행도 넣는다."""
    if metric.zero_within is None:
        return rows
    ones, others = (dict.fromkeys(row[place] for row in rows if row[place] != NO_DATA) for place in (0, 1))
    found = {(row[0], row[1]) for row in rows}
    pairs = ((one, other) for one in ones for other in others if (one, other) not in found)
    return [*rows, *([*pair, _missing(metric, rows, pair)] for pair in pairs)]


def _wide_tables(table: Table, ir: dict[str, Any]) -> list[Component]:
    """차원 둘로 나눈 결과를 지표마다 가로세로 표로 만든다. 맞지 않으면 비어 있고, 이때는 조회한 모양대로 보인다.

    늘 함께 나누는 두 열(도시와 그 주, 카테고리 짝)은 바꾸지 않는다.
    기간은 행에, 경과 기간과 값이 적은 쪽은 열에 둔다. 그래서 열이 너무 많으면 둘을 바꾼다. 두 차원이 모두 날짜면
    히트맵처럼 앞 차원을 행에 두고, 행마다 값이 처음 나온 칸부터 센다. 그 앞의 칸은 0이 아니라 빈칸이다.
    결과의 행을 지표나 개수로 골랐으면 바꾸지 않는다. 빠진 칸이 데이터가 없는 칸처럼 보인다.
    """
    if ir.get("limit") or any("dimension" not in item for item in ir.get("having") or []):
        return []
    keys = _keys(table)
    metrics = range(len(keys), len(table.columns))
    if len(keys) != 2 or _is_tied(*keys) or table.across or table.row_count > len(table.rows) or len(metrics) > MAX_WIDE:
        return []
    found = {(row[0], row[1]): row for row in table.rows}
    values = [
        [value for value in _ordered(table.rows, place, key, ir) if value != NO_DATA] for place, key in enumerate(keys)
    ]
    ranks = [(bool(key.elapsed), key.grain not in _ORDERED, -len(own)) for key, own in zip(keys, values, strict=True)]
    is_calendar = all(key.grain in _ORDERED for key in keys)
    starts = _starts([row[:3] for row in table.rows]) if is_calendar else {}
    side = 0 if ranks[0] > ranks[1] and not is_calendar else 1
    is_long = is_calendar or bool(keys[side].elapsed)
    if len(values[side]) > (MAX_HEATMAP[1] if is_long else MAX_COLUMNS) and not is_calendar:
        side = 1 - side
        is_long = bool(keys[side].elapsed)
    down, across = values[1 - side], values[side]
    if len(found) < len(table.rows) or not 2 <= len(across) <= MAX_HEATMAP[1] or len(down) < 2:
        return []
    places = sum(str(x) >= starts.get(y, "") for y in down for x in across)
    if len(across) > MAX_COLUMNS and not is_long or 2 * len(found) < places:
        return []

    def cell(y: Cell, x: Cell, place: int) -> Cell:
        pair = (x, y) if side == 0 else (y, x)
        row = found.get(pair)
        if row is None and str(x) < starts.get(y, ""):
            return None
        return row[place] if row else _missing(table.columns[place], table.rows, pair, place)

    headings = [Column(title=_label(x, keys[side]), kind="metric") for x in across]
    return [
        _shown_table(Table(
            columns=[keys[1 - side], *headings],
            rows=[[y, *(cell(y, x, place) for x in across)] for y in down],
            row_count=len(down), total=None, total_name=table.total_name,
            across=Across(by=Column(title=keys[side].title, kind="dimension"), metric=table.columns[place]),
        ), total=table.total[place] if table.total else None, file=_file(table))
        for place in metrics
    ]


def _file(table: Table) -> Component:
    """내려받을 조회 결과. 합계는 마지막 행이다."""
    shown = _shown_table(table)
    rows = [[*row.values()] for row in [*shown["rows"], *([shown["total"]] if shown["total"] else [])]]
    return {"columns": [column["label"] for column in shown["columns"]], "rows": rows}


def _ordered(rows: list[Row], place: int, column: Column, ir: dict[str, Any]) -> list[Cell]:
    """차원의 값. 시간이나 수처럼 순서가 있는 차원을 질문이 내림차순으로 정했으면 뒤집는다."""
    values = _values(rows, place, column)
    ref = (ir.get("dimensions") or [{}, {}])[place]
    is_descending = any(
        item["by"] in (ref.get("name"), ref.get("id")) and item.get("direction") == "desc"
        for item in ir.get("order_by") or []
    )
    if not is_descending or _is_named(column, [[value] for value in values]):
        return values
    return [*(value for value in reversed(values) if value is not None), *(value for value in values if value is None)]


def _total_name(table: Table) -> str:
    """앞부분만 보이는 표의 합계는 보이는 행의 합이 아니다."""
    is_cut = table.row_count > len(table.rows)
    return "전체 합계" if is_cut and table.total_name == "합계" else table.total_name


def _shown_table(table: Table, total: Cell = None, file: Component | None = None) -> Component:
    """`total`은 열로 펼친 표에서 행이 아니라 제목 옆에 보이는 전체 값이다. `file`은 조회 결과와 모양이 다른 표에서
    내려받을 조회 결과다.
    """
    by = table.across.by if table.across else None
    title = f"{_headed(table.across.metric)} · {_named(table.across.by)[0]}별" if table.across else ""
    is_cut = table.row_count > len(table.rows)
    sums = _labelled(table.total, table.columns, total=True) if table.total else None
    if sums:
        names = [f"c{place}" for place in range(len(_keys(table)))]
        sums |= dict.fromkeys(names) | dict.fromkeys(names[:1], _total_name(table))
    return {
        "component": "DataTable",
        "title": title,
        "saveAs": (title if title and not file else "조회 결과") + (f"(앞 {len(table.rows):,}행)" if is_cut else ""),
        "whole": total,
        **({"wholeName": table.total_name} if total is not None and table.total_name != "합계" else {}),
        "file": file,
        "columns": [
            {
                "key": f"c{place}",
                "label": _label(_named(column)[0], by) if by and column.kind == "metric" else _headed(column),
                "format": "number" if column.kind == "metric" else "badge" if column.dimension in TONES else "text",
                "tones": TONES.get(column.dimension or "", {}),
            }
            for place, column in enumerate(table.columns)
        ],
        "rows": [_labelled(row, table.columns) for row in table.rows],
        "total": sums,
    }


def _labelled(row: Row, columns: Sequence[Column], *, total: bool = False) -> dict[str, Cell]:
    return {
        f"c{place}": value if column.kind == "metric" or (total and value is None) else _label(value, column)
        for place, (value, column) in enumerate(zip(row, columns, strict=True))
    }


def _label(value: Cell, column: Column) -> str:
    if value is None:
        return column.empty or "값 없음"
    text = str(value)
    if column.elapsed and is_numeral(value):
        return f"{float(text):g}{_ELAPSED[column.elapsed]}"
    if not _is_date(value):
        return text
    match column.grain:
        case Grain.MONTH:
            return text[:7]
        case Grain.QUARTER:
            return f"{text[:4]} {(int(text[5:7]) + 2) // 3}분기"
        case Grain.YEAR:
            return text[:4]
        case _:
            return text


def _named(column: Column) -> tuple[str, str]:
    """`주문 수(단위: 건)`을 이름과 단위로 나눈다."""
    found = re.fullmatch(r"(.+)\(단위: (.+)\)", column.title)
    return (found[1], found[2]) if found else (column.title, "")


def _headed(column: Column) -> str:
    name, unit = _named(column)
    return f"{name} ({unit})" if unit else name


def _keys(table: Table) -> list[Column]:
    return [column for column in table.columns if column.kind == "dimension"]


def _has_value(rows: Sequence[Row], place: int) -> bool:
    return any(row[place] is not None for row in rows)


def _is_number(rows: Sequence[Row], place: int) -> bool:
    return all(isinstance(row[place], int | float | None) for row in rows)
