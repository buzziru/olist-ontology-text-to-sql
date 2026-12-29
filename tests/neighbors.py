"""정답 IR에서 한 가지만 바꾼 IR."""

from collections.abc import Iterator, Sequence
from typing import Any, NamedTuple

from text_to_sql.ontology import CategoryDimension, Ontology, TimeDimension
from text_to_sql.service import Cell

type Json = dict[str, Any]


class Neighbor(NamedTuple):
    """`only`는 조건으로 남긴 값이다. 결과의 `place`번째 열에 다른 값이 나오면 안 된다."""

    changed: str
    ir: Json
    place: int = 0
    only: Sequence[Cell] | None = None


def neighbors(ir: Json, rows: Sequence[Sequence[Cell]], ontology: Ontology) -> Iterator[Neighbor]:
    """차원을 도시로 바꾸거나, 시간 단위를 바꾸거나, 차원의 값을 고르거나, 거꾸로 정렬하거나, 열로 펼친 IR.

    `rows`는 `ir`의 결과이고 고를 값을 여기서 뽑는다. 떨어진 값도 고르게 첫째와 셋째를 함께 고른다.
    """
    dimensions = [{"id": ref} if isinstance(ref, str) else ref for ref in ir.get("dimensions", [])]
    for place, ref in enumerate(dimensions):
        name = ref.get("name") or ref.get("id") or ref.get("pair")
        for other in _instead(ref, ontology):
            changed = [*dimensions[:place], other, *dimensions[place + 1:]]
            yield Neighbor(f"{name} 대신 {other}", _renamed(ir, name, other) | {"dimensions": changed})
        values = _values(ref, [row[place] for row in rows], ontology)
        for only in (values[:1], values[:3:2]):
            if only:
                asked = {key: value for key, value in ref.items() if key != "name"}
                condition = {"kind": "dimension", "dimension": asked, "op": "in", "value": [value for value, _ in only]}
                filters = [*ir.get("filters", []), condition]
                yield Neighbor(f"{name}: {only}", ir | {"filters": filters}, place, [shown for _, shown in only])
        if "limit" not in ir and "spread" not in ir:
            yield Neighbor(f"{name} 내림차순", ir | {"order_by": [{"by": name, "direction": "desc"}]})
        if len(dimensions) == 2 and "spread" not in ir:
            kept = {key: value for key, value in ir.items() if key not in ("order_by", "limit", "totals", "having")}
            yield Neighbor(f"{name}을 열로", kept | {"metrics": ir["metrics"][:1], "spread": {"dimension": name}})


def _instead(ref: Json, ontology: Ontology) -> Iterator[Json]:
    dimension = ontology.dimensions.get(ref.get("id", ""))
    if isinstance(dimension, TimeDimension):
        yield from (ref | {"grain": str(grain)} for grain in dimension.time_grains if str(grain) != ref.get("grain"))
    if isinstance(dimension, CategoryDimension):
        yield from ({"id": id_} for id_, other in ontology.dimensions.items() if other.group_with and id_ != ref["id"])


def _renamed(ir: Json, name: str | None, other: Json) -> Json:
    new = other.get("name") or other["id"]
    ordered = [item | {"by": new} if item.get("by") == name else item for item in ir.get("order_by", [])]
    return ir | {"order_by": ordered} if ordered else ir


def _values(ref: Json, shown: Sequence[Cell], ontology: Ontology) -> list[tuple[Cell, Cell]]:
    """조건에 적을 값과, 결과에 보이는 그 값."""
    if not ("elapsed" in ref or "id" in ref) or "bins" in ref:
        return []
    found = [value for value in dict.fromkeys(shown) if value is not None]
    dimension = ontology.dimensions.get(ref.get("id", ""))
    if isinstance(dimension, CategoryDimension) and dimension.labels:
        written = {label: value for value, label in dimension.labels.items()}
        return [(written[str(value)], value) for value in found if str(value) in written]
    return [(value, value) for value in found]
