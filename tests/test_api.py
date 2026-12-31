import json
import re
from collections.abc import Callable, Iterator, Sequence
from datetime import date
from pathlib import Path
from typing import Any, Literal, NamedTuple

import duckdb
import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter
from rule_sql import LOADED as ONTOLOGY
from scripted import Scripted

from text_to_sql import api as api_module
from text_to_sql import service as service_module
from text_to_sql.api import create_app
from text_to_sql.config import DB_PATH
from text_to_sql.deadline import seconds_left
from text_to_sql.execute import OverBudget, QueryFailed, TooSlow
from text_to_sql.limits import VISITOR_LIMIT, MemoryCounter, Refusal
from text_to_sql.llm import LLM, Message, Received, StoppedEarly
from text_to_sql.llm_http import APIFailed
from text_to_sql.question_log import MemoryLog, QuestionLog
from text_to_sql.service import ANSWER_SECONDS, MAX_SECONDS, MAX_TURNS, Service, local_service

type Json = dict[str, Any]

STATE = {"id": "customer_state"}
IN_JULY = {"kind": "time_range", "dimension": "purchase_date", "start": "2018-07-01", "end": "2018-08-01"}
SITE = "https://demo.example"
ROOT = Path(__file__).parents[1]


class Down:
    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> Received[T]:
        raise StoppedEarly("stop_reason: max_tokens")


def ir(**parts: object) -> str:
    return json.dumps({"kind": "answer", "ir": {"metrics": [{"id": "order_count"}], **parts}})


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True, config={"enable_external_access": "false"}) as connection:
        yield connection


def client(con: duckdb.DuckDBPyConnection, llm: LLM, log: QuestionLog | None = None) -> TestClient:
    service = local_service(con, ONTOLOGY, llm, b"key")
    return TestClient(create_app(service, MemoryCounter(), log or MemoryLog(), [SITE], commit="c0ffee"))


def ask(api: TestClient, question: str = "주문 수는?", dialog: str | None = None) -> Json:
    received = api.post("/questions", json={"question": question, "dialog": dialog})
    assert received.status_code == 200, received.text
    return received.json()


def test_answer_has_what_the_page_shows(con: duckdb.DuckDBPyConnection) -> None:
    said = ask(client(con, Scripted(ir(dimensions=[STATE], filters=[IN_JULY], totals="shown"))))
    assert said["kind"] == "answer"
    assert said["ir"]["dimensions"] == [STATE]
    assert "gold.fact_orders" in said["sql"]
    assert [(column["title"], column["kind"]) for column in said["table"]["columns"]] == [
        ("고객 주(State)", "dimension"), ("주문 수(단위: 건)", "metric")]
    [(orders,)] = con.execute(
        "SELECT count(*) FROM gold.fact_orders WHERE order_status = 'delivered' "
        "AND purchased_at >= '2018-07-01' AND purchased_at < '2018-08-01'").fetchall()
    assert sum(row[1] for row in said["table"]["rows"]) == said["table"]["total"][1] == orders
    assert said["basis"] == ["배송 완료 주문"]
    assert said["conditions"] == ["구매 시점: 2018-07-01부터 2018-07-31까지"]


def test_total_is_kept_when_rows_are_cut(con: duckdb.DuckDBPyConnection, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_module, "MAX_ROWS", 3)
    table = (said := ask(client(con, Scripted(ir(dimensions=[STATE], totals="shown")))))["table"]
    assert (len(table["rows"]), table["row_count"]) == (3, 27)
    [(orders,)] = con.execute("SELECT count(*) FROM gold.fact_orders WHERE order_status = 'delivered'").fetchall()
    assert table["total"][-1] == orders
    assert said["notes"][0] == "결과가 27행이라 앞의 3행만 보인다."


def test_values_left_out_are_counted_in_the_notes(con: duckdb.DuckDBPyConnection) -> None:
    categories = {"aggregate": "count_distinct", "of": {"id": "product_category"}, "per": "order_item", "name": "종류"}
    bins = {"id": "product_weight", "bins": [500]}
    api = client(con, Scripted(ir(metrics=[categories]), ir(dimensions=[bins])))
    items = "FROM gold.fact_order_items JOIN gold.dim_products USING (product_id) WHERE order_status = 'delivered'"
    [(blank,)] = con.execute(f"SELECT count(*) {items} AND product_category_name_english IS NULL").fetchall()
    assert ask(api)["notes"][-1] == (
        "종류: 빈 값(카테고리 없음)은 세지 않았다. "
        f"조건에 맞는 전체 상품 항목 가운데 {blank:,}개가 여기에 해당한다.")
    [(products,)] = con.execute(f"SELECT count(DISTINCT product_id) {items} AND product_weight_g IS NULL").fetchall()
    assert ask(api)["notes"][-1] == f"주문 수: 제외한 상품 수: {products} (무게 기록 없음)"


def in_state(*states: str) -> Json:
    return {"kind": "dimension", "dimension": {"id": "customer_state"}, "op": "in", "value": list(states)}


class TwoColumns(NamedTuple):
    dimensions: list[Json]
    filters: list[Json]
    columns: int = 3
    spread: Json | None = None


@pytest.mark.parametrize("case", [
    TwoColumns([{"id": "customer_city"}], [in_state("RR")]),
    TwoColumns([{"id": "customer_city"}], [in_state("RR", "AP")]),
    TwoColumns([{"id": "customer_state"}, {"id": "customer_city"}], [in_state("RR", "AP")]),
    TwoColumns([{"id": "customer_state"}, {"id": "customer_city"}], [in_state("RR", "AP")],
               spread={"dimension": "customer_state"}),
    TwoColumns([{"id": "seller_city"}], []),
    TwoColumns([{"pair": "product_category", "name": "짝"}], []),
    TwoColumns([{"id": "customer_state"}, {"pair": "product_category", "name": "짝"}],
               [in_state("SP"), {"kind": "dimension", "dimension": {"id": "product_category"}, "op": "in",
                                 "value": ["bed_bath_table", "furniture_decor", "housewares"]}], columns=4),
], ids=["한 주의 도시", "두 주의 도시", "주와 도시를 따로 적음", "주를 열로 펼침", "판매자 도시", "카테고리 짝", "한 주의 카테고리 짝"])
def test_columns_that_are_not_crossed_are_shown_as_they_are(con: duckdb.DuckDBPyConnection, case: TwoColumns) -> None:
    said = ask(client(con, Scripted(*[ir(dimensions=case.dimensions, filters=case.filters, spread=case.spread)] * 2)))
    assert said["kind"] == "answer"
    parts = said["screen"][0]["createSurface"]["components"]
    assert "Heatmap" not in [part["component"] for part in parts]
    [table] = [part for part in parts if part["component"] == "DataTable"]
    assert len(table["columns"]) == len(said["table"]["columns"]) == case.columns
    assert len(table["rows"]) == said["table"]["row_count"]


def test_slow_query_ends_with_a_message(con: duckdb.DuckDBPyConnection, monkeypatch: pytest.MonkeyPatch) -> None:
    api = client(con, Scripted(ir(), ir()))
    monkeypatch.setattr(service_module, "MAX_SECONDS", 0.05)
    monkeypatch.setattr(service_module.Compiled, "sql", lambda *_: "SELECT sum(a.i * b.i) FROM range(1000000) a(i), range(1000000) b(i)")
    assert "멈췄습니다" in ask(api)["message"]
    monkeypatch.undo()
    assert ask(api)["kind"] == "answer"


LONG_AGO = {"kind": "time_range", "dimension": "purchase_date", "last": {"n": 3000, "unit": "year"}}


def test_very_long_period_is_answered_and_a_failed_query_is_told(con: duckdb.DuckDBPyConnection) -> None:
    too_many = ir(dimensions=[STATE], limit={"n": 10**30}, order_by=[{"by": "order_count"}])
    api = client(con, Scripted(ir(filters=[LONG_AGO]), too_many, ir()))
    [(orders,)] = con.execute("SELECT count(*) FROM gold.fact_orders WHERE order_status = 'delivered'").fetchall()
    assert ask(api)["table"]["rows"] == [[orders]]
    assert "조회하지 못했습니다" in ask(api)["message"]
    assert ask(api)["kind"] == "answer"


def test_clarification_and_rejection_are_shown(con: duckdb.DuckDBPyConnection) -> None:
    term, listed = next(iter(ONTOLOGY.ambiguous_terms.items()))
    clarify = {"kind": "clarify", "terms": [{"source": "glossary", "term": term}]}
    reject = {"kind": "reject", "missing": ["반품"], "reason": "반품 기록이 없다"}
    api = client(con, Scripted(json.dumps(clarify), json.dumps(reject)))
    [asked] = ask(api)["terms"]
    assert asked == {"term": term, "question": listed.question, "options": [item.label for item in listed.options]}
    assert ask(api)["reason"] == "반품 기록이 없다"


def test_next_question_carries_the_dialog(con: duckdb.DuckDBPyConnection) -> None:
    from_first = {"kind": "from_result", "turn": 1, "column": "customer_state"}
    llm = Scripted(ir(dimensions=[STATE], limit={"n": 2}, order_by=[{"by": "order_count"}]),
                   ir(dimensions=[STATE], filters=[from_first]))
    api = client(con, llm)
    first = ask(api, "주문이 많은 주 두 곳")
    second = ask(api, "그 주들의 주문 수", first["dialog"])
    assert [message.role for message in llm.received[1]] == ["system", "user", "assistant", "user"]
    assert "전체 2행" in llm.received[1][-1].content
    assert sorted(second["table"]["rows"]) == sorted(first["table"]["rows"])


def test_dialog_ends_after_the_last_turn(con: duckdb.DuckDBPyConnection) -> None:
    api, dialog = client(con, Scripted(*[ir()] * MAX_TURNS)), None
    for turn in range(MAX_TURNS):
        dialog = ask(api, dialog=dialog)["dialog"]
        assert (dialog is None) == (turn == MAX_TURNS - 1)


@pytest.mark.parametrize("spoil", [
    lambda token: "x" + token, lambda token: token[:-1], lambda token: token.partition(".")[0], lambda _: "한글",
], ids=["본문", "서명", "서명 없음", "다른 글"])
def test_changed_dialog_is_refused_before_the_llm(con: duckdb.DuckDBPyConnection, spoil: Callable[[str], str]) -> None:
    llm = Scripted(ir(), ir())
    api = client(con, llm)
    token = ask(api)["dialog"]
    assert api.post("/questions", json={"question": "다음", "dialog": spoil(token)}).status_code == 400
    assert len(llm.received) == 1


@pytest.mark.parametrize("question", ["", "   ", "가" * 301])
def test_question_out_of_length_is_not_asked(con: duckdb.DuckDBPyConnection, question: str) -> None:
    llm = Scripted()
    assert client(con, llm).post("/questions", json={"question": question}).status_code == 422
    assert llm.received == []


def failed_once(service: Service, monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    """다음 조회 하나만 `error`로 끝나게 한다."""
    run, errors = service._run, [error]

    def once(sql: str) -> list[tuple[object, ...]]:
        if errors:
            raise errors.pop()
        return run(sql)

    monkeypatch.setattr(service, "_run", once)


@pytest.mark.parametrize("error", [QueryFailed("끊김"), TooSlow("멈춤"), KeyError("옛 id")])
def test_earlier_answer_that_cannot_be_read_again_ends_the_dialog(
    con: duckdb.DuckDBPyConnection, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    log = MemoryLog()
    service = local_service(con, ONTOLOGY, llm := Scripted(ir(), ir(), ir()), b"key")
    api = TestClient(create_app(service, MemoryCounter(), log, [SITE]))
    token = ask(api)["dialog"]
    failed_once(service, monkeypatch, error)
    received = api.post("/questions", json={"question": "다음", "dialog": token})
    assert (received.status_code, received.json()["detail"]) == (400, "앞 대화를 이어갈 수 없습니다. 새로 물어봐 주세요.")
    assert (len(llm.received), log.entries[-1].cause) == (1, "dialog")
    failed_once(service, monkeypatch, QueryFailed("끊김"))
    assert "다르게" in ask(api)["message"]


@pytest.mark.parametrize("limit", ["query", "daily"])
def test_query_over_the_budget_is_told(
    con: duckdb.DuckDBPyConnection, monkeypatch: pytest.MonkeyPatch, limit: Literal["query", "daily"],
) -> None:
    log = MemoryLog()
    service = local_service(con, ONTOLOGY, Scripted(ir(), ir()), b"key")
    api = TestClient(create_app(service, MemoryCounter(), log, [SITE]))
    token = ask(api)["dialog"]
    for dialog in (None, token):
        failed_once(service, monkeypatch, OverBudget(limit))
        assert ask(api, dialog=dialog)["message"] == service_module.OVER_BUDGET[limit]
        assert log.entries[-1].cause == "budget"


class Hanging:
    """마감까지 답하지 않는 LLM. 기다리지 않고 남은 시간만 적는다."""

    def __init__(self) -> None:
        self.left: list[float] = []

    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> Received[T]:
        self.left.append(seconds_left())
        raise APIFailed("ReadTimeout")


def test_slow_llm_is_told_and_kept_before_the_server_cuts_the_request(con: duckdb.DuckDBPyConnection) -> None:
    llm, log = Hanging(), MemoryLog()
    assert "잠시 뒤" in ask(client(con, llm, log))["message"]
    [left] = llm.left
    assert left <= ANSWER_SECONDS - 2 * MAX_SECONDS
    assert log.entries[-1].cause == "llm"
    [cut] = re.findall(r"--timeout=(\d+)", (ROOT / ".github/workflows/deploy.yml").read_text())
    assert ANSWER_SECONDS + 20 <= int(cut)


def test_query_after_the_deadline_is_not_run(con: duckdb.DuckDBPyConnection, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_module, "ANSWER_SECONDS", 0)
    log = MemoryLog()
    assert "잠시 뒤" in ask(client(con, Scripted(ir()), log))["message"]
    assert log.entries[-1].cause == "slow"


def test_query_that_took_too_long_is_logged(
    con: duckdb.DuckDBPyConnection, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    service = local_service(con, ONTOLOGY, Scripted(ir()), b"key")
    failed_once(service, monkeypatch, TooSlow("15초를 넘김"))
    assert "좁혀" in ask(TestClient(create_app(service, MemoryCounter(), MemoryLog(), [SITE])))["message"]
    assert "15초를 넘김" in caplog.text


def test_visitor_over_the_limit_is_told_so(con: duckdb.DuckDBPyConnection) -> None:
    llm = Scripted(*[ir()] * (VISITOR_LIMIT + 1))
    api = client(con, llm)
    spoofed = [{"X-Forwarded-For": f"10.0.0.{number}, 1.1.1.1"} for number in range(VISITOR_LIMIT + 1)]
    codes = [api.post("/questions", json={"question": "수"}, headers=headers).status_code for headers in spoofed]
    assert codes == [200] * VISITOR_LIMIT + [429]
    assert api.post("/questions", json={"question": "수"}, headers={"X-Forwarded-For": "2.2.2.2"}).status_code == 200


def test_addresses_of_one_line_count_as_one_visitor(con: duckdb.DuckDBPyConnection) -> None:
    api = client(con, Scripted(*[ir()] * (VISITOR_LIMIT * 2 + 2)))

    def code(address: str) -> int:
        return api.post("/questions", json={"question": "수"}, headers={"X-Forwarded-For": address}).status_code

    assert [code(f"2001:db8:1:2::{number:x}") for number in range(VISITOR_LIMIT + 1)] == [200] * VISITOR_LIMIT + [429]
    assert code("2001:db8:1:3::1") == 200
    assert {code("::ffff:1.1.1.1") for _ in range(VISITOR_LIMIT)} == {200}
    assert [code("1.1.1.1"), code("::ffff:2.2.2.2")] == [429, 200]


class Visitors(MemoryCounter):
    """센 방문자의 값을 남긴다."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: list[str] = []

    def admit(self, visitor: str, day: date) -> Refusal | None:
        self.seen.append(visitor)
        return super().admit(visitor, day)


def test_visitor_is_not_followed_from_day_to_day(con: duckdb.DuckDBPyConnection, monkeypatch: pytest.MonkeyPatch) -> None:
    counter = Visitors()
    api = TestClient(create_app(local_service(con, ONTOLOGY, Scripted(*[ir()] * 3), b"key"), counter, MemoryLog(), [SITE]))
    for day in (28, 28, 29):
        monkeypatch.setattr(api_module, "_today", lambda day=day: date(2026, 12, day))
        ask(api)
    first, again, next_day = counter.seen
    assert first == again != next_day


def test_llm_failure_is_told_without_an_error(con: duckdb.DuckDBPyConnection) -> None:
    assert "잠시 뒤" in ask(client(con, Down()))["message"]


def test_health_answers_and_only_the_page_may_call(con: duckdb.DuckDBPyConnection) -> None:
    llm = Scripted()
    api = client(con, llm)
    allowed = [api.get("/health", headers={"Origin": origin}).headers.get("access-control-allow-origin")
               for origin in (SITE, "https://other.example")]
    assert allowed == [SITE, None]
    assert llm.received == []


def test_only_previews_of_this_project_may_call(con: duckdb.DuckDBPyConnection) -> None:
    workflow = (Path(__file__).parents[1] / ".github/workflows/deploy.yml").read_text(encoding="utf-8")
    [pattern] = re.findall(r"ALLOWED_ORIGIN_PATTERN=([^,'\s]+)", workflow)
    service = local_service(con, ONTOLOGY, Scripted(), b"key")
    api = TestClient(create_app(service, MemoryCounter(), MemoryLog(), [SITE], pattern))
    preview = "https://olist-ontology-git-feat-empty-months-ig-pr.vercel.app"
    build = "https://olist-ontology-a1b2c3d4e-ig-pr.vercel.app"
    others = [
        "https://olist-ontology-x-ig-pr.vercel.app", "https://olist-ontology-admin-git-main-ig-pr.vercel.app",
        "https://other-git-main-ig-pr.vercel.app", "https://olist-ontology-git-main-other.vercel.app",
        f"{preview}.other.example", "http://olist-ontology-git-main-ig-pr.vercel.app",
    ]
    allowed = [api.get("/health", headers={"Origin": origin}).headers.get("access-control-allow-origin")
               for origin in (SITE, preview, build, *others)]
    assert allowed == [SITE, preview, build, *[None] * len(others)]
