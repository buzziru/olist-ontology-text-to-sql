"""비율의 분자와 분모, 등급마다의 값 범위를 LLM이 적은 IR의 조회에 더한다."""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from sqlglot import exp

from text_to_sql.aggregate import grade_ends
from text_to_sql.compiler import Compiled, compile_ir
from text_to_sql.conditions import entity_name, titles_of
from text_to_sql.ir import (
    IR,
    Divide,
    EntityDimension,
    MetricRef,
    PairDimension,
    ResultMetric,
    Share,
    Step,
)
from text_to_sql.ontology import BaseMetric, Ontology, RatioMetric
from text_to_sql.units import metric_unit, unit_of
from text_to_sql.validate import Problems, validate

_MAX_TITLE = 30


@dataclass(frozen=True)
class Parts:
    """비율 열 하나의 분자와 분모. 셋 다 `ir`의 지표 이름이다. `is_within`이면 분자가 분모의 일부다.

    `is_same`이면 분모가 모든 행에서 같다. 이때 `whole`은 `asides`에 들고, 구하지 못했으면 없다.
    짝으로 나눈 비중의 분모는 짝이 있는 대상만 세므로 구하지 않는다.
    """

    ratio: str
    part: str
    whole: str | None
    is_within: bool
    is_same: bool


@dataclass(frozen=True)
class Filled:
    """분자와 분모를 더한 IR. `added`는 LLM이 결과로 내지 않은 지표의 이름이다. `ranges`는 값의 범위를 함께 구할 등급
    차원이다. `asides`개의 지표는 맨 뒤에 있고 표의 열이 되지 않는다.
    """

    ir: IR
    added: frozenset[str]
    parts: tuple[Parts, ...]
    ranges: tuple[EntityDimension, ...]
    asides: int

    def split(self, rows: Sequence[tuple[object, ...]]) -> tuple[list[tuple[object, ...]], dict[str, dict[int, tuple[float, float]]]]:
        """조회한 행을 결과의 행과, 등급 차원마다 번호로 찾는 가장 작은 값과 큰 값으로 나눈다."""
        width = len(self.ranges)
        if not width or not rows:
            return [*rows], {}
        ends: dict[str, dict[int, tuple[float, float]]] = {}
        for ref, text in zip(self.ranges, rows[0][-width:], strict=True):
            grades = [item.split() for item in str(text or "").split(",") if item]
            ends[ref.ref] = {int(number): (float(low), float(high)) for number, low, high in grades}
        return [row[:-width] for row in rows], ends


def with_originals(ir: IR, ontology: Ontology) -> Filled:
    """검증을 통과한 IR에 분자와 분모를 더한다. 열로 펼치는 결과에는 더하지 않고, 더하면 검증에 걸리는 것은 뺀다."""
    if ir.spread is not None:
        return Filled(ir, frozenset(), (), (), 0)
    filled, added, parts, asides = ir, set[str](), list[Parts](), list[ResultMetric]()
    for metric in ir.shown_metrics:
        operands = _operands(metric, ir, ontology)
        if operands is None:
            continue
        part, whole = operands
        is_same = isinstance(metric.calc[0], Share) and not metric.calc[0].within if metric.calc else False
        metrics, names = [*filled.metrics], dict[str, str]()
        for role, operand in (("whole", None if is_same else whole), ("part", part)):
            if operand is None:
                continue
            same = next((item for item in metrics if _measures(item) == _measures(operand)), None)
            if same is None or same.hidden:
                if same is None:
                    title = _title(operand, metric, ir, ontology, is_whole=role == "whole")
                    same = operand.model_copy(update={"name": _untaken(title, [*metrics, *asides], ir), "hidden": False})
                else:
                    metrics.remove(same)
                    same = same.model_copy(update={"hidden": False})
                metrics.insert(metrics.index(metric), same)
            names[role] = same.ref
        tried = filled.model_copy(update={"metrics": metrics})
        if not _is_valid(tried, ontology):
            continue
        if whole and is_same and not any(isinstance(ref, PairDimension) for ref in ir.dimensions):
            aside = whole.model_copy(update={"name": _untaken(f"{metric.ref}_whole", [*metrics, *asides], ir), "hidden": False})
            if _is_valid(tried.model_copy(update={"metrics": [*metrics, *asides, aside]}), ontology):
                asides.append(aside)
                names["whole"] = aside.ref
        shown = {item.ref for item in filled.shown_metrics}
        added |= {item.ref for item in tried.shown_metrics} - shown
        filled = tried
        parts.append(Parts(metric.ref, names["part"], names.get("whole"), _is_within(part, whole, ontology), is_same))
    ranges = tuple(
        ref for ref in ir.dimensions if isinstance(ref, EntityDimension) and ref.ntile is not None and not ref.labels
    )
    filled = filled.model_copy(update={"metrics": [*filled.metrics, *asides]})
    return Filled(filled, frozenset(added), tuple(parts), ranges, len(asides))


def _is_valid(ir: IR, ontology: Ontology) -> bool:
    return validate(ir, ontology) == Problems(missing=[], rejected=[])


def compiled_with(filled: Filled, ir: IR, ontology: Ontology) -> Compiled:
    """분자와 분모를 더한 IR의 SQL. 기준과 조건, 안내는 LLM이 적은 `ir`의 것이다. 등급의 값 범위는 `ranges`의
    차례대로 마지막 열들에 있고 `columns`에는 없다.

    질문이 순서를 정하지 않은 행은 첫 지표가 큰 순이다. 첫 지표가 행마다 분모가 다른 비율이면 분모가 큰 순이다.
    비율이 큰 순이면 분모가 아주 작은 행이 앞에 온다.
    """
    own, whole = compile_ir(ir, ontology), compile_ir(filled.ir, ontology)
    first = ir.shown_metrics[0].ref
    of_first = next((parts.whole for parts in filled.parts if parts.ratio == first), None)
    denominator = next((item for item in filled.ir.shown_metrics if item.ref == of_first), None)
    leads = denominator.ref if denominator is not None and denominator.split(ir.dimensions) else first
    ends = [exp.alias_(grade_ends(ref, ontology).subquery(), f"__ends_{place}") for place, ref in enumerate(filled.ranges)]
    return replace(
        whole, query=whole.query.select(*ends), basis=own.basis, conditions=own.conditions, notes=own.notes, without_values=own.without_values,
        left_out=own.left_out, leads=[item.ref for item in filled.ir.shown_metrics].index(leads),
    )


def _title(metric: MetricRef, ratio: ResultMetric, ir: IR, ontology: Ontology, *, is_whole: bool) -> str:
    """더한 열의 제목. 조건까지 적어 길어지면 어느 비율의 분자나 분모인지로 적는다."""

    def titled(update: dict[str, object]) -> str:
        plain = metric.model_copy(update=update)
        return titles_of(ir.model_copy(update={"metrics": [plain]}), ontology)[plain.ref]

    title = titled({"top": None})
    if metric.top:
        title = f"상위 {entity_name(metric.top.per, ontology)} {metric.top.n}개의 {title}"
    if len(title) <= _MAX_TITLE:
        return title
    of = f"{titles_of(ir, ontology)[ratio.ref]}의 {'분모' if is_whole else '분자'}"
    return f"{titled({'top': None, 'filters': [], 'each': None})} ({of})"


def _operands(metric: ResultMetric, ir: IR, ontology: Ontology) -> tuple[MetricRef, MetricRef | None] | None:
    """비율인 열의 분자와 분모. 평균처럼 단위가 남는 나눗셈과, 비율에 다른 계산을 더한 열에는 없다.

    이웃한 단계와의 비율은 단계마다의 값 하나면 분자와 분모가 모두 보인다.
    """
    if not isinstance(metric, MetricRef) or not unit_of(metric, ontology).is_ratio:
        return None
    plain = metric.model_copy(update={"name": None, "display": None, "calc": []})
    match metric.calc:
        case [] if metric.each is None and isinstance(item := ontology.metrics[metric.id], RatioMetric):
            part, whole = (
                plain.model_copy(update={
                    "id": id_,
                    "params": {key: value for key, value in metric.params.items() if key in ontology.metric_parameters(id_)},
                })
                for id_ in (item.numerator, item.denominator)
            )
            return part, whole
        case [Step()]:
            return plain, None
        case [Share(within=within)]:
            others: dict[str, str | None] = {ref.ref: None for ref in ir.dimensions if ref.ref not in within}
            return plain, plain.model_copy(update={"split_by": plain.split_by | others})
        case [Divide(metric=str() as id_) as by]:
            return plain, plain.model_copy(update={
                "id": id_, "orders": by.orders, "params": by.params, "filters": by.filters, "each": by.each,
                "top": by.top, "split_by": by.split_by,
            })
        case _:
            return None


def _is_within(part: MetricRef, whole: MetricRef | None, ontology: Ontology) -> bool:
    """분자가 분모로 센 것의 일부인지. 단위가 남지 않는 온톨로지 비율은 분자가 분모의 일부로 정의돼 있다."""
    if whole is None or part.each or whole.each:
        return False
    item = ontology.metrics[part.id]
    is_defined = any(
        isinstance(ratio, RatioMetric) and (ratio.numerator, ratio.denominator) == (part.id, whole.id)
        and metric_unit(ratio.id, ontology).is_ratio
        for ratio in ontology.metrics.values()
    )
    is_same = part.id == whole.id and part.params == whole.params
    return (
        (is_defined or is_same) and isinstance(item, BaseMetric) and item.aggregation.adds_up
        and whole.top in (None, part.top) and whole.orders in (part.orders, "all")
        and all(one in part.filters for one in whole.filters)
        and all(target is None or target == part.split_by.get(ref) for ref, target in whole.split_by.items())
        and all(ref in whole.split_by for ref in part.split_by)
    )


def _measures(metric: ResultMetric) -> ResultMetric:
    return metric.model_copy(update={"name": None, "display": None, "hidden": False})


def _untaken(name: str, metrics: Sequence[ResultMetric], ir: IR) -> str:
    taken = {ref.ref for ref in (*ir.dimensions, *metrics)}
    while name in taken:
        name += "_2"
    return name
