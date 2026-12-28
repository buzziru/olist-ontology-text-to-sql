"""답을 그릴 A2UI 1.0 메시지를 결과의 모양에 따라 만든다. 컴포넌트는 `web/src/catalog/catalog.tsx`에 있다."""

import json
import re
from collections.abc import Iterator, Sequence
from typing import Any

from text_to_sql.compiler import NO_DATA
from text_to_sql.service import Answered, Cell, Clarified, Column, Failed, Reaction, Rejected, Table
from text_to_sql.values import Grain

CATALOG = "https://github.com/buzziru/olist-ontology-text-to-sql/web/catalog/v1"
MAX_LINES = 6
MAX_BARS = 20

type Component = dict[str, Any]
type Row = list[Cell]

_ORDERED = {Grain.DAY, Grain.WEEK, Grain.MONTH, Grain.QUARTER, Grain.YEAR}


def messages(reaction: Reaction, surface: str) -> list[dict[str, Any]]:
    """`surface`는 한 화면에서 답마다 달라야 한다."""
    parts = [{"id": f"part_{place}", **part} for place, part in enumerate(_parts(reaction))]
    inner = {item["child"] for part in parts for item in part.get("items", []) if "child" in item}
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
    table = reply.table
    yield {"component": "Scope", "basis": reply.basis, "conditions": reply.conditions}
    if table.rows:
        yield from _picture(table)
        if len(table.rows) > 1 or _keys(table):
            yield _shown_table(table, ordered=bool(reply.ir.get("order_by") or reply.ir.get("limit")))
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


def _picture(table: Table) -> Iterator[Component]:
    """숫자 하나는 큰 숫자, 기간별은 선, 범주별은 막대로 그린다. 그 밖의 모양은 표로만 보인다."""
    keys = _keys(table)
    if not keys and len(table.rows) == 1:
        figures = [(*_named(column), value) for column, value in zip(table.columns, table.rows[0], strict=True)]
        items = [{"label": name, "unit": unit, "value": value} for name, unit, value in figures]
        yield {"component": "StatGroup", "items": items}
        return
    if table.row_count > len(table.rows) or len(table.rows) < 2:
        return
    metric = len(keys)
    match keys:
        case [time] if time.grain in _ORDERED:
            rows = sorted((row for row in table.rows if row[0] is not None), key=lambda row: str(row[0]))
            yield from _line(table.columns[metric], time, {"": [(row[0], row[metric]) for row in rows]})
        case [_] if len(table.rows) <= MAX_BARS and _is_number(table.rows, metric):
            data = [{"x": _label(row[0], keys[0]), "y": row[metric]} for row in table.rows]
            yield _chart("BarChart", table.columns[metric], data)
        case [one, other] if (one.grain in _ORDERED) != (other.grain in _ORDERED):
            time = 0 if one.grain in _ORDERED else 1
            lines: dict[str, list[tuple[Cell, Any]]] = {}
            for row in sorted((row for row in table.rows if row[time] is not None), key=lambda row: str(row[time])):
                lines.setdefault(_label(row[1 - time], keys[1 - time]), []).append((row[time], row[metric]))
            if len(lines.keys() - {NO_DATA}) <= MAX_LINES:
                yield from _line(table.columns[metric], keys[time], lines)
        case _:
            return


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
    yield _chart("LineChart", metric, data)


def _chart(component: str, metric: Column, data: list[Component]) -> Component:
    return {"component": component, "title": _headed(metric), "unit": _named(metric)[1], "data": data}


def _shown_table(table: Table, *, ordered: bool) -> Component:
    rows = table.rows if ordered or table.row_count > len(table.rows) else _by_time(table)
    return {
        "component": "DataTable",
        "columns": [
            {"key": f"c{place}", "label": _headed(column), "format": "number" if column.kind == "metric" else "text"}
            for place, column in enumerate(table.columns)
        ],
        "rows": [_labelled(row, table.columns) for row in rows],
        "total": _labelled(table.total, table.columns, total=True) if table.total else None,
    }


def _by_time(table: Table) -> list[Row]:
    """앞의 차원부터 같은 값끼리 모으고 기간은 시간순으로 둔다. 다른 차원은 처음 나온 순서를 지킨다."""
    orders: list[dict[Cell, int]] = []
    for place, column in enumerate(_keys(table)):
        values = list(dict.fromkeys(row[place] for row in table.rows))
        if column.grain in _ORDERED:
            values.sort(key=lambda value: (value is None, str(value)))
        orders.append({value: rank for rank, value in enumerate(values)})
    return sorted(table.rows, key=lambda row: [order[value] for order, value in zip(orders, row, strict=False)])


def _labelled(row: Row, columns: Sequence[Column], *, total: bool = False) -> dict[str, Cell]:
    return {
        f"c{place}": value if column.kind == "metric" or (total and value is None) else _label(value, column)
        for place, (value, column) in enumerate(zip(row, columns, strict=True))
    }


def _label(value: Cell, column: Column) -> str:
    if value is None:
        return column.empty or "값 없음"
    text = str(value)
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


def _is_number(rows: Sequence[Row], place: int) -> bool:
    return all(isinstance(row[place], int | float | None) for row in rows)
