"""정답 IR에서 한 가지만 바꾼 IR."""

from collections.abc import Iterator, Sequence
from typing import Any, NamedTuple

from text_to_sql.ontology import CategoryDimension, Ontology, TimeDimension
from text_to_sql.service import Cell, Table

type Json = dict[str, Any]
type Value = dict[str, Value] | list[Value] | str | float | bool | None


class Neighbor(NamedTuple):
    """`only`는 조건으로 남긴 값이다. 결과의 `place`번째 열에는 이 값만 나와야 한다."""

    kind: str
    changed: str
    ir: Json
    place: int = 0
    only: Sequence[Cell] | None = None


def neighbors(ir: Json, table: Table, ontology: Ontology) -> Iterator[Neighbor]:
    """차원을 도시로 바꾸거나, 시간 단위를 바꾸거나, 차원의 값을 고르거나, 거꾸로 정렬하거나, 열로 펼친 IR.

    `table`은 `ir`의 결과이고 고를 값을 여기서 뽑는다. 떨어진 값도 고르게 첫째와 셋째를 함께 고른다. 열로 펼친 차원의
    값은 고르지 않는다. 정렬하지 않은 결과는 행의 순서가 그때마다 달라 값을 정렬해 뽑는다.
    """
    dimensions = [{"id": ref} if isinstance(ref, str) else ref for ref in ir.get("dimensions", [])]
    spread = ir.get("spread", {}).get("dimension")
    places = _places([_name(ref) for ref in dimensions if _name(ref) != spread], table)
    for number, ref in enumerate(dimensions):
        name = _name(ref)
        for kind, other in _instead(ref, ontology):
            changed = [*dimensions[:number], other, *dimensions[number + 1:]]
            kept = ir if name == _name(other) else _renamed(ir, name, _name(other))
            yield Neighbor(kind, f"{name} 대신 {other}", kept | {"dimensions": changed})
        if name in places:
            values = _values(ref, [row[places[name]] for row in table.rows], ontology)
            for only in filter(None, (values[:1], values[:3:2])):
                asked = {key: value for key, value in ref.items() if key != "name"}
                condition = {"kind": "dimension", "dimension": asked, "op": "in", "value": [value for value, _ in only]}
                narrowed = ir | {"filters": [*ir.get("filters", []), condition]}
                yield Neighbor("값", f"{name}: {only}", narrowed, places[name], [shown for _, shown in only])
        if "limit" not in ir and not spread:
            yield Neighbor("내림차순", name, ir | {"order_by": [{"by": name, "direction": "desc"}]})
        if len(dimensions) == 2 and not spread:
            kept = {key: value for key, value in ir.items() if key not in ("order_by", "limit", "totals", "having")}
            yield Neighbor("열로", name, kept | {"metrics": ir["metrics"][:1], "spread": {"dimension": name}})


def _name(ref: Json) -> str:
    return ref.get("name") or ref["id"]


def _places(names: list[str], table: Table) -> dict[str, int]:
    """차원의 이름과 결과 열의 자리. 늘 함께 나누느라 붙은 열은 건너뛴다."""
    columns = [column for column in table.columns if column.kind == "dimension"]
    own = [
        place for place, column in enumerate(columns)
        if len(columns) == len(names) or not column.tied or place == 0 or columns[place - 1].tied != column.tied
    ]
    return dict(zip(names, own, strict=True))


def _instead(ref: Json, ontology: Ontology) -> Iterator[tuple[str, Json]]:
    dimension = ontology.dimensions.get(ref.get("id", ""))
    if isinstance(dimension, TimeDimension):
        for grain in dimension.time_grains:
            if str(grain) != ref.get("grain"):
                yield "시간 단위", ref | {"grain": str(grain)}
    if isinstance(dimension, CategoryDimension):
        for id_, other in ontology.dimensions.items():
            if other.group_with and id_ != ref["id"]:
                yield "도시", {"id": id_}


def _renamed(ir: Json, old: str, new: str) -> Json:
    """차원의 이름을 가리키던 자리를 새 이름으로 바꾼 IR. 조건은 이름이 아니라 온톨로지의 차원을 가리키므로 둔다."""

    def changed(value: Value) -> Value:
        if isinstance(value, dict):
            return renamed(value)
        if isinstance(value, list):
            return [changed(each) for each in value]
        return new if value == old else value

    def renamed(parts: dict[str, Value]) -> dict[str, Value]:
        return {
            new if key == old else key: value if key in ("id", "name", "filters") else changed(value)
            for key, value in parts.items()
        }

    return renamed(ir)


def _values(ref: Json, shown: Sequence[Cell], ontology: Ontology) -> list[tuple[Cell, Cell]]:
    """조건에 적을 값과, 결과에 보이는 그 값."""
    if not ("elapsed" in ref or "id" in ref) or "bins" in ref:
        return []
    found = sorted({value for value in shown if value is not None}, key=str)
    dimension = ontology.dimensions.get(ref.get("id", ""))
    if isinstance(dimension, CategoryDimension) and dimension.labels:
        written = {label: value for value, label in dimension.labels.items()}
        return [(written[str(value)], value) for value in found if str(value) in written]
    return [(value, value) for value in found]
