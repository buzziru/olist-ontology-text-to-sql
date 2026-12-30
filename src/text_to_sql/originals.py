"""비율의 분자와 분모, 등급의 값 범위를 IR에 더한다. 한 번의 조회로 함께 받으려는 것이다."""

from collections.abc import Iterator
from dataclasses import dataclass, replace

from text_to_sql.compiler import Compiled, compile_ir
from text_to_sql.conditions import entity_name, titles_of
from text_to_sql.ir import IR, Divide, EntityDimension, EntityMetric, MetricRef, ResultMetric, Share, ValueAggregate
from text_to_sql.ontology import Ontology, RatioMetric
from text_to_sql.units import unit_of
from text_to_sql.validate import Problems, validate


@dataclass(frozen=True)
class Parts:
    """비율 열 하나의 분자와 분모. 셋 다 `ir`의 지표 이름이다. `is_within`이면 분자가 분모의 일부다."""

    ratio: str
    part: str
    whole: str
    is_within: bool


@dataclass(frozen=True)
class Filled:
    """원값을 더한 IR. `added`는 LLM이 적지 않은 지표의 이름이고, `ranges`는 등급 차원마다 가장 작은 값과 큰 값을 낸
    지표의 이름이다. 이 둘은 늘 맨 뒤에 있고 표에는 등급의 이름으로만 나온다.
    """

    ir: IR
    added: frozenset[str]
    parts: tuple[Parts, ...]
    ranges: dict[str, tuple[str, str]]


def with_originals(ir: IR, ontology: Ontology) -> Filled:
    """검증을 통과한 IR에 원값을 더한다. 열로 펼치는 결과에는 더하지 않고, 더하면 검증에 걸리는 것은 뺀다."""
    if ir.spread is not None:
        return Filled(ir, frozenset(), (), {})
    filled, added, parts = ir, set[str](), list[Parts]()
    for metric in ir.shown_metrics:
        operands = _operands(metric, ir, ontology)
        if operands is None:
            continue
        metrics = [*filled.metrics]
        names: dict[str, str] = {}
        for role, operand in zip(("whole", "part"), reversed(operands), strict=True):
            same = next((item for item in metrics if not item.hidden and _measures(item) == _measures(operand)), None)
            if same is None:
                title = _title(operand, ir, ontology)
                same = operand.model_copy(update={"name": _untaken(title, filled.model_copy(update={"metrics": metrics}))})
                metrics.insert(metrics.index(metric), same)
            names[role] = same.ref
        tried = filled.model_copy(update={"metrics": metrics})
        if validate(tried, ontology) == Problems(missing=[], rejected=[]):
            added |= {item.ref for item in metrics} - {item.ref for item in filled.metrics}
            filled = tried
            parts.append(Parts(metric.ref, names["part"], names["whole"], _is_within(metric, ontology)))
    ranges: dict[str, tuple[str, str]] = {}
    for dimension in ir.dimensions:
        if isinstance(dimension, EntityDimension) and dimension.ntile is not None and not dimension.labels:
            ends = [*_ends(dimension, filled)]
            tried = filled.model_copy(update={"metrics": [*filled.metrics, *ends]})
            if validate(tried, ontology) == Problems(missing=[], rejected=[]):
                filled = tried
                ranges[dimension.ref] = ends[0].ref, ends[1].ref
    return Filled(filled, frozenset(added), tuple(parts), ranges)


def compiled_with(filled: Filled, ir: IR, ontology: Ontology) -> Compiled:
    """원값을 더한 IR의 SQL. 기준과 조건, 안내, 행의 순서는 LLM이 적은 `ir`의 것이다."""
    own, whole = compile_ir(ir, ontology), compile_ir(filled.ir, ontology)
    return replace(
        whole, basis=own.basis, conditions=own.conditions, notes=own.notes, without_values=own.without_values,
        left_out=own.left_out, leads=[item.ref for item in filled.ir.shown_metrics].index(ir.shown_metrics[0].ref),
    )


def _title(metric: MetricRef, ir: IR, ontology: Ontology) -> str:
    plain = metric.model_copy(update={"top": None})
    title = titles_of(ir.model_copy(update={"metrics": [plain]}), ontology)[plain.ref]
    return f"상위 {entity_name(metric.top.per, ontology)} {metric.top.n}개의 {title}" if metric.top else title


def _operands(metric: ResultMetric, ir: IR, ontology: Ontology) -> tuple[MetricRef, MetricRef] | None:
    """비율인 열의 분자와 분모. 평균처럼 단위가 남는 나눗셈과, 비율에 다른 계산을 더한 열에는 없다."""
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
    return metric.model_copy(update={"name": None, "display": None})


def _ends(grade: EntityDimension, ir: IR) -> Iterator[ValueAggregate]:
    """등급을 매긴 값의 최솟값과 최댓값. 등급에 쓴 조건 가운데 개체를 고른 것은 결과의 행을 이미 골랐으므로 뺀다."""
    value = EntityMetric(
        orders=grade.orders, metric=grade.metric, params=grade.params, minus=grade.minus, divide=grade.divide,
        filters=[item for item in grade.filters if item.kind != "metric"],
    )
    for aggregate in ("min", "max"):
        name = _untaken(f"{grade.ref}_{aggregate}", ir)
        yield ValueAggregate(orders=grade.orders, aggregate=aggregate, per=grade.per, of=value, name=name)


def _untaken(name: str, ir: IR) -> str:
    taken = {ref.ref for ref in (*ir.dimensions, *ir.metrics)}
    while name in taken:
        name += "_2"
    return name
