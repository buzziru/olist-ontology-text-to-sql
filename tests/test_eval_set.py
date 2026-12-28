import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from typing import NamedTuple

import duckdb
import pytest
from eval_rows import gold_ir, turns
from eval_set import CORRECTIONS, DIALOGS, PAIRS, QUESTIONS, ROWS, SETS, Item, Pair, Rows
from ir_checks import NO_MISMATCH, listed_forms, month_end_ranges, needs_mismatch
from pydantic import BaseModel, create_model
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.compare import ir_key
from text_to_sql.compiler import compile_ir
from text_to_sql.config import DB_PATH
from text_to_sql.grouped import with_grouped
from text_to_sql.ir import IR, Dimension, DimensionRef, MetricRef, PairDimension, Share
from text_to_sql.ir_forms import ir_forms
from text_to_sql.ontology import BaseMetric
from text_to_sql.validate import validate
from text_to_sql.values import Aggregation


def source_tables(node: object) -> set[str]:
    if isinstance(node, BaseModel):
        node = dict(node)
    if isinstance(node, dict):
        found = {node["table"]} if isinstance(node.get("table"), str) else set()
        return found.union(*(source_tables(v) for v in node.values()))
    if isinstance(node, list):
        return set().union(*(source_tables(v) for v in node))
    return set()


ONTOLOGY_TABLES = source_tables(vars(ONTOLOGY))


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


def match_key(ir: Item) -> str:
    return ir_key(IR.model_validate(ir))


def result(con: duckdb.DuckDBPyConnection, sql: str) -> tuple[list[str], Rows]:
    rel = con.sql(sql)
    return rel.columns, rel.fetchall()


def shown_dimensions(ir: IR) -> list[Dimension]:
    """`group_with`로 붙는 차원까지 넣은 결과의 차원 열. 온톨로지에 없는 id가 있으면 IR에 적힌 것만 준다."""
    found = ir.dimensions if validate(ir, ONTOLOGY).missing else with_grouped(ir.dimensions, ONTOLOGY)
    return [ref for ref in found if ir.spread is None or ref.ref != ir.spread.dimension]


OPEN_READING = "되묻는다"


def body(ir: IR, rows: Rows) -> Rows:
    return rows[:-1] if ir.totals else rows


def test_ids_are_unique() -> None:
    assert len(ROWS) == len({row["id"] for row in ROWS})


@pytest.mark.parametrize("row", ROWS, ids=[row["id"] for row in ROWS])
def test_gold_matches_kind(row: Item) -> None:
    assert ("readings" in row) == (row["kind"] == "ambiguous")
    assert ("terms" in row) == (row["kind"] == "ambiguous")
    assert ("reason" in row) == (row["kind"] == "reject")
    if row["kind"] == "reject":
        assert not row["ir"] and not row["sql"] and "ir_pending" not in row
        return
    if row["kind"] == "ambiguous" and all(OPEN_READING in reading for reading in row["readings"]):
        assert not row["ir"] and not row["sql"] and "ir_pending" not in row
        return
    assert row["sql"]
    assert bool(row["ir"]) != bool(row.get("ir_pending"))
    if row["ir"]:
        assert len(row["ir"]) == len(row["sql"])


@pytest.mark.parametrize("row", ROWS, ids=[row["id"] for row in ROWS])
def test_needs_list_exactly_the_missing_ids(row: Item) -> None:
    assert needs_mismatch([IR.model_validate(ir) for ir in row["ir"]], row["needs"]) == NO_MISMATCH


SQL_ONLY = [row for row in ROWS if row["sql"] and not row["ir"]]


@pytest.mark.parametrize("row", SQL_ONLY, ids=[row["id"] for row in SQL_ONLY])
def test_gold_sql_without_ir_runs(row: Item, con: duckdb.DuckDBPyConnection) -> None:
    for sql in row["sql"]:
        con.sql(sql).fetchall()


@pytest.mark.parametrize("row", ROWS, ids=[row["id"] for row in ROWS])
def test_gold_sql_reads_ontology_sources(row: Item) -> None:
    used = {t for sql in row["sql"] for t in re.findall(r"\b(?:bronze|silver|gold)\.\w+", sql)}
    assert used <= ONTOLOGY_TABLES


@pytest.mark.parametrize("pair", PAIRS, ids=[f"{p.id}-{p.position}" for p in PAIRS])
def test_sql_columns_follow_ir(pair: Pair, con: duckdb.DuckDBPyConnection) -> None:
    sql, model = pair.sql, pair.model(ONTOLOGY)
    columns, rows = result(con, sql)
    dimensions = shown_dimensions(model)
    if model.spread is not None:
        spread_columns = len(columns) - len(dimensions)
        assert spread_columns == model.spread.n if model.spread.n else spread_columns > 0
    else:
        assert len(columns) == len(dimensions) + len(model.shown_metrics)
    if model.dimensions:
        keys = [row[: len(dimensions)] for row in body(model, rows)]
        assert len(keys) == len(set(keys)), "차원 값 조합이 겹친다"


@pytest.mark.parametrize("pair", PAIRS, ids=[f"{p.id}-{p.position}" for p in PAIRS])
def test_partitions_add_up_to_total(pair: Pair, con: duckdb.DuckDBPyConnection) -> None:
    sql, model = pair.sql, pair.model(ONTOLOGY)
    if not model.dimensions or model.having or model.limit or model.totals or model.spread:
        pytest.skip("전체와 비교할 수 없는 정답")
    if validate(model, ONTOLOGY).missing:
        pytest.skip("온톨로지에 없는 id를 쓴다")
    added: list[tuple[int, MetricRef, Aggregation]] = []
    for i, metric in enumerate(model.shown_metrics, start=len(shown_dimensions(model))):
        if not isinstance(metric, MetricRef):
            continue
        item = ONTOLOGY.metrics.get(metric.id)
        changed = metric.calc or metric.filters or metric.split_by or metric.each
        if changed or not isinstance(item, BaseMetric) or not item.aggregation.adds_up:
            continue
        added.append((i, metric, item.aggregation))
    if not added:
        pytest.skip("나눠 더할 수 있는 지표가 없다")
    _, rows = result(con, sql)
    for i, metric, aggregation in added:
        whole = IR(metrics=[metric], filters=model.filters)
        total = float(con.sql(compile_ir(whole, ONTOLOGY).sql()).fetchall()[0][0])
        parts = sum(float(row[i]) for row in rows if row[i] is not None)
        if aggregation.counts_every_row:
            assert math.isclose(parts, total, rel_tol=1e-9), metric.id
        else:
            assert parts >= total, metric.id


@pytest.mark.parametrize("pair", PAIRS, ids=[f"{p.id}-{p.position}" for p in PAIRS])
def test_shares_add_up_to_one(pair: Pair, con: duckdb.DuckDBPyConnection) -> None:
    sql, model = pair.sql, pair.model(ONTOLOGY)
    shares = [(i, m.calc[0]) for i, m in enumerate(model.shown_metrics, start=len(shown_dimensions(model)))
              if len(m.calc) == 1 and isinstance(m.calc[0], Share)]
    is_overlapping = any(isinstance(ref, PairDimension) for ref in model.dimensions)
    if not shares or model.limit or model.having or model.spread or is_overlapping:
        pytest.skip("비중이 없거나 일부 행만 남는 정답")
    _, rows = result(con, sql)
    refs = [d.ref for d in shown_dimensions(model)]
    for i, share in shares:
        groups = defaultdict(float)
        for row in body(model, rows):
            groups[tuple(row[refs.index(r)] for r in share.within)] += float(row[i])
        assert all(math.isclose(v, 1, rel_tol=1e-9) for v in groups.values())


def test_questions_share_no_gold_ir() -> None:
    owners: dict[str, set[str]] = defaultdict(set)
    for row in QUESTIONS:
        for ir in row["ir"]:
            owners[match_key(ir)].add(row["id"])
    assert [ids for ids in owners.values() if len(ids) > 1] == []


def test_dialog_sets_share_no_gold_ir() -> None:
    keys = [
        {ir_key(gold_ir(ir, turn["before"], ONTOLOGY)) for turn in turns(dialogs, QUESTIONS) for ir in turn["ir"]}
        for dialogs in DIALOGS.values()
    ]
    assert len(keys) == 2
    assert not keys[0] & keys[1]


def test_match_key_tells_which_earlier_result_is_meant() -> None:
    [row] = [item for item in turns(DIALOGS["dev"], QUESTIONS) if item["id"] == "MD09-3"]
    [gold] = row["ir"]
    swapped = json.loads(json.dumps(gold).replace('"turn": 2', '"turn": 1'))
    assert swapped != gold
    keys = {ir_key(gold_ir(ir, row["before"], ONTOLOGY)) for ir in (gold, swapped)}
    assert len(keys) == 2


def test_match_key_ignores_names() -> None:
    named = {"metrics": [{"id": "order_count"}],
             "dimensions": [{"id": "purchase_date", "grain": "month", "name": "m"}, {"id": "product_category"}],
             "order_by": [{"by": "order_count"}], "limit": {"n": 1, "per": ["m"]}}
    plain = {"metrics": [{"id": "order_count"}],
             "dimensions": [{"id": "purchase_date", "grain": "month"}, {"id": "product_category"}],
             "order_by": [{"by": "order_count"}], "limit": {"n": 1, "per": ["purchase_date"]}}
    assert match_key(named) == match_key(plain)
    swapped = dict(plain, dimensions=plain["dimensions"][::-1])
    assert match_key(swapped) == match_key(plain)


class KeyCase(NamedTuple):
    label: str
    left: Item
    right: Item


MONTH: Item = {"id": "purchase_date", "grain": "month"}
YEAR: Item = {"id": "purchase_date", "grain": "year"}
CATEGORY: Item = {"id": "product_category"}
STATE: Item = {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "=", "value": "SP"}
REPEAT: Item = {"kind": "segment", "rule": "repeat_customer"}
SHARE: Item = {"type": "share"}
BY_MONTH: Item = {"metrics": [{"id": "product_amount"}], "dimensions": [MONTH, CATEGORY]}


def two_windows(first: str, second: str, by: str) -> Item:
    return {"metrics": [{"id": "repeat_rate_within", "params": {"days": 30}, "name": first},
                        {"id": "repeat_rate_within", "params": {"days": 90}, "name": second}],
            "dimensions": [CATEGORY], "order_by": [{"by": by}], "limit": {"n": 5}}


def two_grains(month: str, year: str, changes: Item) -> Item:
    return {"metrics": [{"id": "product_amount"}],
            "dimensions": [dict(MONTH, name=month), dict(YEAR, name=year)]} | changes


def calc(*steps: Item, dimensions: list[Item] | None = None) -> Item:
    return {"metrics": [{"id": "product_amount", "calc": list(steps)}], "dimensions": dimensions or [MONTH, CATEGORY]}


def month_condition(name: str, year: str, reference: str, value: str) -> Item:
    return two_grains(name, year, {"having": [{"dimension": reference, "op": ">=", "value": value}]})


def metric_condition(changes: Item) -> Item:
    condition = {"kind": "metric", "metric": "payment_amount", "per": "order", "op": ">", "value": 1}
    return {"metrics": [{"id": "order_count"}], "filters": [condition | changes]}


def top(order_by: list[Item], n: int = 5) -> Item:
    return BY_MONTH | {"order_by": order_by, "limit": {"n": n}}


REVENUE_DESC: Item = {"by": "product_amount", "direction": "desc"}
REVENUE_OVER: Item = {"metric": "product_amount", "op": ">", "value": 1}
MONTH_FROM: Item = {"dimension": "purchase_date", "op": ">=", "value": "2018-01-01"}
RUNNING: Item = {"type": "running_total", "along": "purchase_date"}
CHANGE: Item = {"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month",
                "output": "difference"}
MINUS: Item = {"type": "minus", "metric": "freight_amount"}

SAME_MEANING = [
    KeyCase("지표 이름", BY_MONTH, BY_MONTH | {"metrics": [{"id": "product_amount", "name": "매출"}]}),
    KeyCase("지표 순서", {"metrics": [{"id": "order_count"}, {"id": "customer_count"}]},
            {"metrics": [{"id": "customer_count"}, {"id": "order_count"}]}),
    KeyCase("차원 순서", BY_MONTH, BY_MONTH | {"dimensions": [CATEGORY, MONTH]}),
    KeyCase("필터 순서", BY_MONTH | {"filters": [STATE, REPEAT]}, BY_MONTH | {"filters": [REPEAT, STATE]}),
    KeyCase("지표 조건 안의 필터 순서", metric_condition({"filters": [STATE, REPEAT]}),
            metric_condition({"filters": [REPEAT, STATE]})),
    KeyCase("in 값의 순서", BY_MONTH | {"filters": [STATE | {"op": "in", "value": ["SP", "RJ"]}]},
            BY_MONTH | {"filters": [STATE | {"op": "in", "value": ["RJ", "SP"]}]}),
    KeyCase("having 순서", BY_MONTH | {"having": [REVENUE_OVER, MONTH_FROM]},
            BY_MONTH | {"having": [MONTH_FROM, REVENUE_OVER]}),
    KeyCase("limit 없는 order_by", BY_MONTH, BY_MONTH | {"order_by": [REVENUE_DESC]}),
    KeyCase("order_by가 가리킨 이름", two_windows("a", "b", "a"), two_windows("b", "a", "b")),
    KeyCase("limit.per가 가리킨 이름",
            two_grains("a", "b", {"order_by": [REVENUE_DESC], "limit": {"n": 1, "per": ["a"]}}),
            two_grains("b", "a", {"order_by": [REVENUE_DESC], "limit": {"n": 1, "per": ["b"]}})),
    KeyCase("having이 가리킨 이름", month_condition("a", "b", "a", "2018-01-01"),
            month_condition("b", "a", "b", "2018-01-01")),
    KeyCase("share.within이 가리킨 이름",
            calc(SHARE | {"within": ["a"]}, dimensions=[dict(MONTH, name="a"), dict(YEAR, name="b")]),
            calc(SHARE | {"within": ["b"]}, dimensions=[dict(MONTH, name="b"), dict(YEAR, name="a")])),
    KeyCase("running_total.along이 가리킨 이름",
            calc(RUNNING | {"along": "a"}, dimensions=[dict(MONTH, name="a"), dict(YEAR, name="b")]),
            calc(RUNNING | {"along": "b"}, dimensions=[dict(MONTH, name="b"), dict(YEAR, name="a")])),
]

DIFFERENT_MEANING = [
    KeyCase("지표 params", {"metrics": [{"id": "repeat_rate_within", "params": {"days": 30}}]},
            {"metrics": [{"id": "repeat_rate_within", "params": {"days": 90}}]}),
    KeyCase("totals 방식", BY_MONTH | {"totals": "all"}, BY_MONTH | {"totals": "shown"}),
    KeyCase("totals 유무", BY_MONTH, BY_MONTH | {"totals": "all"}),
    KeyCase("limit.n", top([REVENUE_DESC], n=5), top([REVENUE_DESC], n=10)),
    KeyCase("calc 유무", calc(), calc(SHARE)),
    KeyCase("이은 calc 유무", calc(SHARE), calc(SHARE, RUNNING)),
    KeyCase("이은 calc 종류", calc(SHARE, RUNNING), calc(SHARE, CHANGE)),
    KeyCase("calc 내용", calc(CHANGE), calc(CHANGE | {"output": "pct_change"})),
    KeyCase("share.within이 가리킨 차원",
            calc(SHARE | {"within": ["a"]}, dimensions=[dict(MONTH, name="a"), dict(YEAR, name="b")]),
            calc(SHARE | {"within": ["b"]}, dimensions=[dict(MONTH, name="a"), dict(YEAR, name="b")])),
    KeyCase("calc의 minus 지표", calc(MINUS), calc(MINUS | {"metric": "payment_amount"})),
    KeyCase("calc의 minus 절댓값", calc(MINUS), calc(MINUS | {"absolute": True})),
    KeyCase("in 값", BY_MONTH | {"filters": [STATE | {"op": "in", "value": ["SP", "RJ"]}]},
            BY_MONTH | {"filters": [STATE | {"op": "in", "value": ["SP", "MG"]}]}),
    KeyCase("지표 필터의 minus 유무", metric_condition({}),
            metric_condition({"minus": {"metric": "order_total_amount"}})),
    KeyCase("지표 필터의 minus 지표", metric_condition({"minus": {"metric": "order_total_amount"}}),
            metric_condition({"minus": {"metric": "product_amount"}})),
    KeyCase("차원 조건 유무", two_grains("a", "b", {}), month_condition("a", "b", "a", "2018-01-01")),
    KeyCase("차원 조건의 값", month_condition("a", "b", "a", "2018-01-01"),
            month_condition("a", "b", "a", "2018-02-01")),
    KeyCase("차원 조건이 가리킨 차원", month_condition("a", "b", "a", "2018-01-01"),
            month_condition("a", "b", "b", "2018-01-01")),
    KeyCase("limit의 order_by 방향", top([REVENUE_DESC]), top([REVENUE_DESC | {"direction": "asc"}])),
    KeyCase("limit의 order_by 순서", top([REVENUE_DESC, {"by": "purchase_date"}]),
            top([{"by": "purchase_date"}, REVENUE_DESC])),
    KeyCase("limit의 order_by가 가리킨 지표", two_windows("a", "b", "a"), two_windows("a", "b", "b")),
]


@pytest.mark.parametrize("case", SAME_MEANING, ids=lambda case: case.label)
def test_match_key_is_equal_for_same_meaning(case: KeyCase) -> None:
    for ir in (case.left, case.right):
        IR.model_validate(ir)
    assert match_key(case.left) == match_key(case.right)


@pytest.mark.parametrize("case", DIFFERENT_MEANING, ids=lambda case: case.label)
def test_match_key_differs_for_different_meaning(case: KeyCase) -> None:
    for ir in (case.left, case.right):
        IR.model_validate(ir)
    assert match_key(case.left) != match_key(case.right)


class ExtendedMetricRef(MetricRef):
    new_field: int = 0


class ExtendedDimensionRef(DimensionRef):
    new_field: int = 0


def test_match_key_compares_new_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    extended = create_model(
        "ExtendedIR", __base__=IR, metrics=(list[ExtendedMetricRef], ...),
        dimensions=(list[ExtendedDimensionRef], []), new_field=(int, 0),
    )
    monkeypatch.setitem(globals(), "IR", extended)
    changed: list[Item] = [
        BY_MONTH | {"new_field": 1},
        BY_MONTH | {"metrics": [{"id": "product_amount", "new_field": 1}]},
        BY_MONTH | {"dimensions": [MONTH | {"new_field": 1}, CATEGORY]},
    ]
    assert [ir for ir in changed if match_key(ir) == match_key(BY_MONTH)] == []


def forms_of(row: Item) -> set[str]:
    return set().union(*(ir_forms(IR.model_validate(ir), ONTOLOGY) for ir in row["ir"]))


@pytest.mark.parametrize("name", SETS)
def test_each_set_covers_every_ir_form_and_kind(name: str) -> None:
    rows = SETS[name]
    used = Counter(form for questions in SETS.values() for row in questions for form in forms_of(row))
    assert set().union(*listed_forms().values()) - used.keys() == set()
    assert {form for form, count in used.items() if count > 1} - set().union(*map(forms_of, rows)) == set()
    assert {row["kind"] for row in rows} == {"normal", "ambiguous", "reject"}


@pytest.mark.parametrize("pair", PAIRS, ids=[f"{p.id}-{p.position}" for p in PAIRS])
def test_gold_ranges_end_on_next_day(pair: Pair) -> None:
    assert month_end_ranges(pair.ir) == []


@pytest.mark.parametrize("pair", PAIRS, ids=[f"{p.id}-{p.position}" for p in PAIRS])
def test_gold_ir_fits_ontology(pair: Pair) -> None:
    ir = pair.model(ONTOLOGY)
    problems = validate(ir, ONTOLOGY)
    if problems.missing:
        pytest.skip("온톨로지에 없는 id를 쓴다")
    assert problems.rejected == []


LINKS = {"조건", "기간", "차원", "지표", "앞 대상", "앞 묶음", "표시"}


def dialog_problems(dialogs: list[Item]) -> list[str]:
    questions = {row["id"]: row for row in QUESTIONS}
    firsts = Counter(dialog["first"] for dialog in dialogs)
    problems = [f"{first}에서 대화가 둘 이상 시작한다" for first, n in firsts.items() if n > 1]
    for dialog in dialogs:
        if dialog["first"] not in questions:
            problems.append(f"{dialog['id']}: 첫 질문이 평가셋에 없다")
            continue
        before = questions[dialog["first"]]
        for number, turn in enumerate(dialog["turns"], start=2):
            choices = range(len(before.get("readings", [])))
            if ("chosen" in turn) != bool(choices) or turn.get("chosen", 0) not in (choices or [0]):
                problems.append(f"{dialog['id']}-{number}: 되물은 뜻을 고르지 않았거나 고를 뜻이 없다")
            before = turn
        if any(row["kind"] == "reject" for row in [questions[dialog["first"]], *dialog["turns"][:-1]]):
            problems.append(f"{dialog['id']}: 거절한 뒤에 이어진다")
        if before["kind"] == "ambiguous":
            problems.append(f"{dialog['id']}: 되묻고 끝난다")
    return problems


ALL_DIALOGS = [dialog for dialogs in DIALOGS.values() for dialog in dialogs]


def test_dialogs_are_connected() -> None:
    assert dialog_problems(ALL_DIALOGS) == []


ASK: Item = {"kind": "ambiguous", "readings": ["건수", "금액"]}
ANSWER: Item = {"kind": "normal"}
BROKEN_TURNS: dict[str, list[Item]] = {
    "asks_without_an_answer": [ASK],
    "answer_does_not_choose": [ASK, ANSWER],
    "choice_out_of_range": [ASK, {**ANSWER, "chosen": 2}],
    "goes_on_after_a_reject": [{"kind": "reject"}, ANSWER],
    "nothing_to_choose": [{**ANSWER, "chosen": 0}],
}


@pytest.mark.parametrize("turns", BROKEN_TURNS.values(), ids=BROKEN_TURNS)
def test_broken_turns_are_found(turns: list[Item]) -> None:
    assert len(dialog_problems([{"id": "M", "first": "D02", "turns": turns}])) == 1


def test_broken_first_questions_are_found() -> None:
    assert len(dialog_problems([{"id": "M", "first": "없는 문항", "turns": []}])) == 1
    assert len(dialog_problems([{"id": "M", "first": "D02", "turns": []}] * 2)) == 1
    rejected = next(row["id"] for row in QUESTIONS if row["kind"] == "reject")
    assert len(dialog_problems([{"id": "M", "first": rejected, "turns": [ANSWER]}])) == 1


def test_corrections_start_from_a_wrong_answer_and_keep_the_gold_of_the_question() -> None:
    rows = {row["id"]: row for row in ROWS}
    for dialog in [dialog for dialogs in CORRECTIONS.values() for dialog in dialogs]:
        first = rows[dialog["first"]]
        place = len(first.get("before", [])) + 1
        fixing, *later = [rows[f"{dialog['id']}-{number}"] for number in range(place + 1, place + 3)]
        given = fixing["before"][-1]
        assert dialog["noticed"] and fixing["corrects"] and not any("corrects" in turn for turn in later)
        assert all(gold in first["ir"] for gold in fixing["ir"]) and all(sql in first["sql"] for sql in fixing["sql"])
        assert given["ir"] == [dialog["given"]]
        wrong, *right = (gold_ir(ir, fixing["before"][:-1], ONTOLOGY) for ir in (dialog["given"], *first["ir"]))
        assert ir_key(wrong) not in map(ir_key, right)
        assert [turn["before"][-1]["ir"] for turn in later] == [fixing["ir"]]


@pytest.mark.parametrize("name", DIALOGS)
def test_each_dialog_set_covers_every_link_and_kind(name: str) -> None:
    turns = [turn for dialog in DIALOGS[name] for turn in dialog["turns"]]
    assert {link for turn in turns for link in turn["links"]} == LINKS
    assert {turn["kind"] for turn in turns} == {"normal", "ambiguous", "reject"}
