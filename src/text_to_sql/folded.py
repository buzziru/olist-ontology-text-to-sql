"""한 행에 늘어선 지표를, 지표마다 건 조건을 행으로 하는 표로 바꿀 수 있는지 IR에서 본다."""

import re
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from os.path import commonprefix

from text_to_sql.conditions import conditions_of, filter_text, measured_title, titles_of
from text_to_sql.ir import IR, Calc, Divide, Filter, MetricRef, Minus
from text_to_sql.ontology import Ontology


@dataclass(frozen=True)
class Folded:
    """`rows`는 행마다 그 행에 놓을 지표 열의 위치이고, 위치의 차례가 `titles`의 차례다. `names`는 행의 이름이다.

    `conditions`는 지표마다 되풀이하지 않고 행마다 한 번씩 적은 조건이다.
    """

    names: tuple[str, ...]
    titles: tuple[str, ...]
    rows: tuple[tuple[int, ...], ...]
    conditions: tuple[str, ...]


def folded(ir: IR, added: Collection[str], ontology: Ontology) -> Folded | None:
    """차원 없이 대상 둘 이상에 같은 지표 둘 이상을 물은 결과를 대상이 행인 표로 바꾼다. 대상은 지표에 건 조건으로
    가리고, 대상의 조건만 바꿔 넣었을 때 같은 계산인 값끼리만 한 열에 놓는다.

    `added`는 서버가 더해 LLM이 지은 이름이 없는 지표의 이름이다.
    """
    metrics = [metric for metric in ir.shown_metrics if isinstance(metric, MetricRef)]
    if ir.dimensions or ir.spread is not None or len(metrics) != len(ir.shown_metrics):
        return None
    sets = _unique([metric.filters for metric in metrics])
    smallest = [one for one in sets if not any(other != one and _holds(one, other) for other in sets)]
    for groups in (sets, smallest):
        if rows := _rows(metrics, groups):
            common = _common(groups)
            told = [", ".join(filter_text(one, ontology) for one in group if one not in common) or "전체" for group in groups]
            shared = _shared_names(metrics, rows, added)
            names = shared or tuple(told)
            titles = _titles(metrics, groups[0], names, rows, ir, ontology)
            asked = [
                _without(metrics[place], groups[0]).model_copy(update={"name": title})
                for place, title in zip(rows[0], titles, strict=True) if metrics[place].name not in added
            ]
            conditions = [
                *conditions_of(ir.model_copy(update={"metrics": asked}), ontology), *(filter_text(one, ontology) for one in common),
                *(line for place, title in zip(rows[0], titles, strict=True)
                  for line in _left_open(metrics[place], title, _left(groups[0], common), common, ontology)),
                *(f"{name}: {text}" for name, text in zip(shared, told, strict=False)),
            ]
            return Folded(names, titles, rows, tuple(conditions))
    return None


def _rows(metrics: Sequence[MetricRef], groups: Sequence[list[Filter]]) -> tuple[tuple[int, ...], ...]:
    """조건의 묶음마다 거기에 든 지표의 위치. 묶음끼리 지표가 같지 않으면 비어 있다."""
    found: list[list[int]] = [[] for _ in groups]
    for place, metric in enumerate(metrics):
        exact = [at for at, group in enumerate(groups) if _holds(metric.filters, group) and _holds(group, metric.filters)]
        fits = exact or [at for at, group in enumerate(groups) if _holds(metric.filters, group)]
        if len(fits) != 1:
            return ()
        found[fits[0]].append(place)
    common = _common(groups)
    measures = [
        [_calculation(metrics[place], _left(group, common)) for place in places]
        for places, group in zip(found, groups, strict=True)
    ]
    first = measures[0]
    if len(groups) < 2 or len(first) < 2 or any(len(one) != len(first) or any(item not in one for item in first) for one in measures):
        return ()
    return tuple(tuple(places[one.index(item)] for item in first) for places, one in zip(found, measures, strict=True))


def _shared_names(metrics: Sequence[MetricRef], rows: Sequence[Sequence[int]], added: Collection[str]) -> tuple[str, ...]:
    """LLM이 한 행의 지표 이름 앞에 똑같이 적은 말. 그런 말이 없는 행이 있으면 비어 있다."""
    named = [_shared([name for place in places if (name := metrics[place].name) and name not in added]) for places in rows]
    return tuple(named) if all(named) and len({*named}) == len(named) else ()


def _titles(
    metrics: Sequence[MetricRef], group: list[Filter], names: Sequence[str], rows: Sequence[Sequence[int]], ir: IR, ontology: Ontology
) -> tuple[str, ...]:
    """행의 조건을 뺀 지표의 제목. 계산한 지표는 행의 이름을 뗀 말이 모든 행에서 같으면 그 말이다."""
    titles: list[str] = []
    for places in zip(*rows, strict=True):
        plain = _without(metrics[places[0]], group)
        rest = {(metrics[place].name or "").removeprefix(name).strip(" _") for place, name in zip(places, names, strict=True)}
        title = titles_of(ir.model_copy(update={"metrics": [plain]}), ontology)[plain.ref]
        titles.append(rest.pop() if plain.calc and len(rest) == 1 and "" not in rest else title)
    return tuple(titles)


def _shared(names: Sequence[str]) -> str:
    """이름들이 낱말 단위로 함께 시작하는 말."""
    words = [re.findall(r"[ _]*[^ _]+", name) for name in names]
    return "".join(commonprefix(words)).strip(" _") if len(words) > 1 else ""


type _Calculation = tuple[MetricRef, list[bool]]


def _calculation(metric: MetricRef, own: list[Filter]) -> _Calculation:
    """대상만의 조건 `own`을 뺀 지표와, 빼거나 나눌 지표마다 `own`이 모두 걸렸는지.

    이것이 같은 두 지표는 대상의 조건만 바꿔 넣으면 같은 계산이다.
    """
    inside = [_holds(one.filters, own) for one in metric.calc if isinstance(one, Minus | Divide)]
    calc = [
        one.model_copy(update={"filters": _left(one.filters, own)})
        if isinstance(one, Minus | Divide) and _holds(one.filters, own) else one
        for one in metric.calc
    ]
    return _unnamed(metric, own, calc), inside


def _without(metric: MetricRef, group: list[Filter]) -> MetricRef:
    """제목과 조건을 적을 때 쓰는, 대상의 조건을 뺀 지표. 빼거나 나눌 지표에 걸리지 않은 조건은 `_left_open`이 알린다."""
    calc = [
        one.model_copy(update={"filters": _left(one.filters, group)}) if isinstance(one, Minus | Divide) else one
        for one in metric.calc
    ]
    return _unnamed(metric, group, calc)


def _unnamed(metric: MetricRef, group: list[Filter], calc: Sequence[Calc]) -> MetricRef:
    return metric.model_copy(
        update={"filters": _left(metric.filters, group), "calc": [*calc], "name": None, "display": None, "hidden": False}
    )


def _left_open(metric: MetricRef, title: str, own: list[Filter], common: list[Filter], ontology: Ontology) -> Iterator[str]:
    """빼거나 나눌 지표에는 걸리지 않은 대상의 조건."""
    for one in metric.calc:
        if isinstance(one, Minus | Divide):
            missing = [*([] if _holds(one.filters, own) else ["구분"]), *(filter_text(item, ontology) for item in _left(common, one.filters))]
            if missing:
                role = "뺀" if isinstance(one, Minus) else "나눈"
                yield f"{title} 계산에서 {role} {measured_title(one.metric, ontology)}에 걸지 않은 조건: {', '.join(missing)}"


def _left(filters: list[Filter], group: list[Filter]) -> list[Filter]:
    return [one for one in filters if one not in group]


def _common(groups: Sequence[list[Filter]]) -> list[Filter]:
    return [one for one in groups[0] if all(one in group for group in groups)]


def _holds(filters: list[Filter], group: list[Filter]) -> bool:
    return all(one in filters for one in group)


def _unique(sets: Sequence[list[Filter]]) -> list[list[Filter]]:
    found: list[list[Filter]] = []
    for one in sets:
        if not any(_holds(one, other) and _holds(other, one) for other in found):
            found.append(one)
    return found
