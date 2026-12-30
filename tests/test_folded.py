from collections.abc import Callable
from itertools import combinations, product
from typing import Any, NamedTuple

import pytest
from pydantic import ValidationError
from rule_sql import LOADED

from text_to_sql.folded import Folded, folded
from text_to_sql.ir import IR
from text_to_sql.originals import with_originals

type Item = dict[str, Any]

LATE: Item = {"kind": "segment", "rule": "late_delivery"}
IN_TIME: Item = {**LATE, "negate": True}
AMOUNT: Item = {"id": "product_amount"}
PER_ORDER: Item = {"type": "divide", "metric": "order_count"}
LOW: Item = {"kind": "dimension", "dimension": {"id": "review_score"}, "op": "<=", "value": 2}


def year(start: int) -> Item:
    return {"kind": "time_range", "dimension": "purchase_date", "start": f"{start}-01-01", "end": f"{start + 1}-01-01"}


def count(*filters: Item, **rest: str) -> Item:
    return {"id": "order_count", "filters": [*filters], **rest}


def score(*filters: Item, **rest: str) -> Item:
    return {"id": "average_review_score", "filters": [*filters], **rest}


def low(*filters: Item, name: str) -> Item:
    return {**count(*filters, LOW), "name": name, "calc": [{"type": "divide", "metric": "order_count", "filters": [*filters]}]}


class Case(NamedTuple):
    metrics: list[Item]
    names: tuple[str, ...]
    titles: tuple[str, ...]


SCORE = "평균 리뷰 점수"
LATE_TEXT = "고객이 배송 예정일보다 늦은 날짜에 받은 주문"


@pytest.mark.parametrize("case", [
    Case([count(LATE, name="늦은 주문 수"), score(LATE, name="늦은 주문 평균 점수"), low(LATE, name="늦은 주문 1~2점 비율"),
          count(IN_TIME, name="제때 온 주문 수"), score(IN_TIME, name="제때 온 주문 평균 점수"), low(IN_TIME, name="제때 온 주문 1~2점 비율")],
         ("늦은 주문", "제때 온 주문"), ("주문 수", SCORE, "주문 수 (주문 리뷰 점수: 2 이하)", "1~2점 비율")),
    Case([count(year(2017), name="2017년 주문 수"), score(year(2018), name="2018년 점수"), score(year(2017), name="2017년 점수"),
          count(year(2018), name="2018년 주문 수")], ("2017년", "2018년"), ("주문 수", SCORE)),
    Case([count(LATE, name="주문 수(늦음)"), score(LATE, name="점수(늦음)"), count(IN_TIME, name="주문 수"), score(IN_TIME, name="점수")],
         (LATE_TEXT, f"다음이 아닌 것: {LATE_TEXT}"), ("주문 수", SCORE)),
    Case([count(), score(), count(LATE, name="늦은 주문 수"), score(LATE, name="늦은 주문 점수")], ("전체", LATE_TEXT), ("주문 수", SCORE)),
], ids=["비율이 있는 두 집단", "순서가 섞인 두 해", "함께 시작하는 말이 없는 이름", "전체와 일부"])
def test_the_same_metrics_of_each_group_become_a_row(case: Case) -> None:
    ir = IR.model_validate({"metrics": case.metrics})
    filled = with_originals(ir, LOADED)
    found = folded(filled.ir, filled.added, LOADED)
    assert found is not None
    assert (found.names, found.titles) == (case.names, case.titles)
    shown = filled.ir.shown_metrics
    assert sorted(place for places in found.rows for place in places) == [*range(len(shown))]
    assert all(shown[one].id == shown[other].id for one, other in zip(*found.rows, strict=True))


def test_conditions_are_told_once_for_each_row() -> None:
    both = {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "SP"}
    metrics = [count(both, LATE, name="늦은 주문 수"), low(both, LATE, name="늦은 주문 낮은 점수 비율"),
               count(both, IN_TIME, name="제때 온 주문 수"), low(both, IN_TIME, name="제때 온 주문 낮은 점수 비율")]
    filled = with_originals(IR.model_validate({"metrics": metrics}), LOADED)
    found = folded(filled.ir, filled.added, LOADED)
    assert found is not None
    assert found.conditions == (
        "낮은 점수 비율에만: 주문 리뷰 점수: 2 이하", "고객 주(State): SP", f"늦은 주문: {LATE_TEXT}", f"제때 온 주문: 다음이 아닌 것: {LATE_TEXT}",
    )


@pytest.mark.parametrize("raw", [
    {"metrics": [count(LATE), count(IN_TIME, name="제때")]},
    {"metrics": [count(LATE), score(LATE), count(IN_TIME, name="제때")]},
    {"metrics": [count(LATE), score(LATE)]},
    {"metrics": [count(), score()]},
    {"metrics": [count(LATE), score(LATE), count(IN_TIME, name="제때"), score(IN_TIME, name="제때 점수")], "dimensions": [{"id": "customer_state"}]},
    {"metrics": [
        {**AMOUNT, "filters": [LATE], "name": "a"}, {**AMOUNT, "filters": [LATE], "name": "b", "calc": [PER_ORDER]},
        {**AMOUNT, "filters": [IN_TIME], "name": "c"}, {**AMOUNT, "filters": [IN_TIME], "name": "d", "calc": [{**PER_ORDER, "filters": [IN_TIME]}]},
    ]},
], ids=["지표 하나", "짝이 맞지 않음", "집단 하나", "조건 없음", "차원이 있음", "나눌 지표의 조건이 다름"])
def test_other_results_stay_as_they_are(raw: Item) -> None:
    assert folded(IR.model_validate(raw), (), LOADED) is None


SP: Item = {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "SP"}
RJ: Item = {**SP, "value": "RJ"}

type Condition = Callable[[Item], list[Item]]

CONDITIONS: dict[str, Condition] = {
    "대상과 기간": lambda group: [group, year(2017)], "대상만": lambda group: [group], "기간만": lambda _: [year(2017)], "없음": lambda _: [],
}


@pytest.mark.parametrize("calc", ["divide", "minus"])
@pytest.mark.parametrize("groups", [(LATE, IN_TIME), (SP, RJ)], ids=["지연 여부", "고객 주"])
@pytest.mark.parametrize("metrics", [("product_amount", "order_count"), ("freight_amount", "order_item_count"), ("order_count", "customer_count")])
def test_a_column_holds_the_same_calculation_of_each_group(calc: str, groups: tuple[Item, Item], metrics: tuple[str, str]) -> None:
    """대상의 조건만 바꿔 넣었을 때 같은 계산인 값끼리만 한 열에 놓는다."""
    metric, other = metrics
    for one, two in product(CONDITIONS, repeat=2):
        listed: list[Item] = []
        for name, group, condition in zip(("가", "나"), groups, (one, two), strict=True):
            base: Item = {"id": metric, "filters": [group, year(2017)]}
            calcs = [{"type": calc, "metric": other, "filters": CONDITIONS[condition](group)}]
            listed += [{**base, "name": f"{name} 값"}, {**base, "name": f"{name} 계산", "calc": calcs}]
        found = folded(IR.model_validate({"metrics": listed}), (), LOADED)
        assert (found is not None) == (one == two), (one, two)
        if found is not None:
            assert found.rows == ((0, 1), (2, 3)) and len({*found.conditions}) == len(found.conditions)
            assert any("행의 조건과 다릅니다" in line for line in found.conditions) == (one != "대상과 기간"), found.conditions


def subsets(*conditions: Item) -> list[list[Item]]:
    return [[*some] for size in range(len(conditions) + 1) for some in combinations(conditions, size)]


@pytest.mark.parametrize("calc", ["divide", "minus"])
@pytest.mark.parametrize("everywhere", [[], [year(2017)]], ids=["", "기간이 결과 전체에 걸림"])
@pytest.mark.parametrize("extra", [[], [LOW]], ids=["", "지표에 조건이 더 걸림"])
def test_operands_that_do_not_follow_their_rows_are_told(calc: str, everywhere: list[Item], extra: list[Item]) -> None:
    """행과 빼거나 나눌 지표에 거는 조건의 조합마다, 어느 행에서든 둘이 다르면 한 문장으로 알린다."""
    sides = subsets(year(2017), SP), [*subsets(year(2018), RJ), *subsets(year(2017), RJ)[1:]]
    told = {True: 0, False: 0}
    for groups, operands in product(product(*sides), product(*sides)):
        listed: list[Item] = []
        for name, group, filters in zip(("가", "나"), groups, operands, strict=True):
            calcs = [{"type": calc, "metric": "freight_amount", "filters": filters}]
            listed += [{**AMOUNT, "filters": group, "name": f"{name} 값"},
                       {**AMOUNT, "filters": [*group, *extra], "name": f"{name} 계산", "calc": calcs}]
        try:
            ir = IR.model_validate({"metrics": listed, "filters": everywhere})
        except ValidationError:
            continue
        if (found := folded(ir, (), LOADED)) is None:
            continue
        differs = any(
            any(one not in [*filters, *everywhere] for one in group) or any(one not in [*group, *everywhere] for one in filters)
            for group, filters in zip(groups, operands, strict=True)
        )
        lines = [line for line in found.conditions if "행의 조건과 다릅니다" in line]
        role = "나눈" if calc == "divide" else "뺀"
        assert lines == ([f"계산: {role} 배송비의 조건이 행의 조건과 다릅니다. 실행한 SQL에서 확인하세요."] if differs else []), listed
        told[differs] += 1
    assert min(told.values()) > 0


@pytest.mark.parametrize("is_followed", [True, False])
def test_the_whole_and_its_parts_in_three_rows(is_followed: bool) -> None:
    listed: list[Item] = []
    for name, group in (("가", []), ("나", [SP]), ("다", [RJ])):
        filters = [year(2017), *group]
        calcs = [{**PER_ORDER, "filters": filters if is_followed else group}]
        listed += [{**AMOUNT, "filters": filters, "name": f"{name} 값"}, {**AMOUNT, "filters": filters, "name": f"{name} 계산", "calc": calcs}]
    found = folded(IR.model_validate({"metrics": listed}), (), LOADED)
    assert found is not None and len(found.rows) == 3
    assert any("행의 조건과 다릅니다" in line for line in found.conditions) != is_followed


def month(number: int) -> Item:
    return {**year(2018), "start": f"2018-{number:02}-01", "end": f"2018-{number + 1:02}-01"}


FEBRUARY, MARCH = "2018-02-01부터 2018-02-28까지", "2018-03-01부터 2018-03-31까지"
BEFORE: Item = {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month", "output": "pct_change"}


class Compared(NamedTuple):
    first: list[Item]
    second: list[Item]
    everywhere: list[Item]
    told: list[str]


@pytest.mark.parametrize("is_divided", [False, True], ids=["증감", "비율의 증감"])
@pytest.mark.parametrize("case", [
    Compared([month(3)], [month(4)], [], [f"가: 비교 기간: {FEBRUARY}", f"나: 비교 기간: {MARCH}"]),
    Compared([SP, month(3)], [RJ, month(3)], [], [f"비교 기간: {FEBRUARY}"]),
    Compared([SP], [RJ], [month(3)], [f"비교 기간: {FEBRUARY}"]),
], ids=["달마다", "주마다", "기간이 결과 전체에 걸림"])
def test_a_change_keeps_the_period_it_is_compared_with(case: Compared, is_divided: bool) -> None:
    listed: list[Item] = []
    for name, group in (("가", case.first), ("나", case.second)):
        divide: list[Item] = [{**PER_ORDER, "filters": group}] if is_divided else []
        listed += [{**AMOUNT, "filters": group, "name": f"{name} 값"}, {**AMOUNT, "filters": group, "name": f"{name} 증감", "calc": [*divide, BEFORE]}]
    found = folded(IR.model_validate({"metrics": listed, "filters": case.everywhere}), (), LOADED)
    assert found is not None
    assert [line for line in found.conditions if "비교 기간" in line] == case.told


def states(*names: str) -> Item:
    return {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "in", "value": [*names]}


@pytest.mark.parametrize("calc", ["divide", "minus"])
def test_the_order_in_which_a_condition_is_written_does_not_matter(calc: str) -> None:
    def table(*, is_swapped: bool) -> Folded | None:
        listed: list[Item] = []
        for name, group in (("가", LATE), ("나", IN_TIME)):
            swaps = is_swapped and group is IN_TIME
            own = [states("RJ", "SP"), group] if swaps else [group, states("SP", "RJ")]
            operand = [group, states("RJ", "SP")] if is_swapped else own
            calcs = [{"type": calc, "metric": "freight_amount", "filters": operand}]
            listed += [{**AMOUNT, "filters": own, "name": f"{name} 값"}, {**AMOUNT, "filters": own, "name": f"{name} 계산", "calc": calcs}]
        return folded(IR.model_validate({"metrics": listed}), (), LOADED)

    found = table(is_swapped=True)
    assert found is not None and found == table(is_swapped=False)
    assert not any("행의 조건과 다릅니다" in line for line in found.conditions)


def test_the_bounds_of_a_range_keep_their_order() -> None:
    def within(low: str, high: str) -> Item:
        return {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "between", "value": [low, high]}

    metrics = [count(within("AC", "RJ"), name="가 수"), score(within("AC", "RJ"), name="가 점수"),
               count(within("RJ", "AC"), name="나 수"), score(within("RJ", "AC"), name="나 점수")]
    found = folded(IR.model_validate({"metrics": metrics}), (), LOADED)
    assert found is not None and found.rows == ((0, 1), (2, 3))
