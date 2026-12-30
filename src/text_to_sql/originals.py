"""비율의 분자와 분모, 등급의 값 범위를 IR에 더한다. 한 번의 조회로 함께 받으려는 것이다."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace

from text_to_sql.compiler import Compiled, compile_ir
from text_to_sql.conditions import entity_name, titles_of
from text_to_sql.ir import (
    IR,
    Divide,
    EntityDimension,
    EntityMetric,
    MetricRef,
    PairDimension,
    ResultMetric,
    Share,
    Step,
    ValueAggregate,
)
from text_to_sql.ontology import Ontology, RatioMetric
from text_to_sql.units import unit_of
from text_to_sql.validate import Problems, validate

MAX_TITLE = 30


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
    """원값을 더한 IR. `added`는 LLM이 결과로 내지 않은 지표의 이름이다. `ranges`는 등급 차원마다 가장 작은 값과 큰 값을
    낸 지표의 이름이다. `asides`개의 지표는 맨 뒤에 있고 표의 열이 되지 않는다.
    """

    ir: IR
    added: frozenset[str]
    parts: tuple[Parts, ...]
    ranges: dict[str, tuple[str, str]]
    asides: int


def with_originals(ir: IR, ontology: Ontology) -> Filled:
    """검증을 통과한 IR에 원값을 더한다. 열로 펼치는 결과에는 더하지 않고, 더하면 검증에 걸리는 것은 뺀다."""
    if ir.spread is not None:
        return Filled(ir, frozenset(), (), {}, 0)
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
        parts.append(Parts(metric.ref, names["part"], names.get("whole"), _is_within(metric, ontology), is_same))
    ranges: dict[str, tuple[str, str]] = {}
    for dimension in ir.dimensions:
        if isinstance(dimension, EntityDimension) and dimension.ntile is not None and not dimension.labels:
            ends = [*_ends(dimension, [*filled.metrics, *asides], ir)]
            if _is_valid(filled.model_copy(update={"metrics": [*filled.metrics, *asides, *ends]}), ontology):
                asides += ends
                ranges[dimension.ref] = ends[0].ref, ends[1].ref
    filled = filled.model_copy(update={"metrics": [*filled.metrics, *asides]})
    return Filled(filled, frozenset(added), tuple(parts), ranges, len(asides))


def _is_valid(ir: IR, ontology: Ontology) -> bool:
    return validate(ir, ontology) == Problems(missing=[], rejected=[])


def compiled_with(filled: Filled, ir: IR, ontology: Ontology) -> Compiled:
    """원값을 더한 IR의 SQL. 기준과 조건, 안내는 LLM이 적은 `ir`의 것이다.

    질문이 순서를 정하지 않은 행은 첫 지표가 큰 순이다. 첫 지표가 비율이면 분모가 큰 순이다. 비율이 큰 순이면
    분모가 아주 작은 행이 앞에 온다.
    """
    own, whole = compile_ir(ir, ontology), compile_ir(filled.ir, ontology)
    first = ir.shown_metrics[0].ref
    of_first = next((parts for parts in filled.parts if parts.ratio == first and parts.is_within and not parts.is_same), None)
    leads = of_first.whole if of_first and of_first.whole else first
    return replace(
        whole, basis=own.basis, conditions=own.conditions, notes=own.notes, without_values=own.without_values,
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
    if len(title) <= MAX_TITLE:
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
        case [] if isinstance(item := ontology.metrics[metric.id], RatioMetric):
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
                "top": by.top, "split_by": by.split_by or plain.split_by,
            })
        case _:
            return None


def _is_within(metric: ResultMetric, ontology: Ontology) -> bool:
    match metric.calc:
        case [Divide(metric=str() as id_)]:
            return isinstance(metric, MetricRef) and id_ == metric.id
        case _:
            return True


def _measures(metric: ResultMetric) -> ResultMetric:
    return metric.model_copy(update={"name": None, "display": None, "hidden": False})


def _ends(grade: EntityDimension, metrics: Sequence[ResultMetric], ir: IR) -> Iterator[ValueAggregate]:
    """등급을 매긴 값의 최솟값과 최댓값. 등급에 쓴 조건 가운데 개체를 고른 것은 결과의 행을 이미 골랐으므로 뺀다."""
    value = EntityMetric(
        orders=grade.orders, metric=grade.metric, params=grade.params, minus=grade.minus, divide=grade.divide,
        filters=[item for item in grade.filters if item.kind != "metric"],
    )
    for aggregate in ("min", "max"):
        name = _untaken(f"{grade.ref}_{aggregate}", metrics, ir)
        yield ValueAggregate(orders=grade.orders, aggregate=aggregate, per=grade.per, of=value, name=name)


def _untaken(name: str, metrics: Sequence[ResultMetric], ir: IR) -> str:
    taken = {ref.ref for ref in (*ir.dimensions, *metrics)}
    while name in taken:
        name += "_2"
    return name
