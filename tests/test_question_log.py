"""받은 질문이 남고, 남은 것만으로 그때의 답을 다시 만들 수 있는지."""

import json
import os
import re
import uuid
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple

import duckdb
import pytest
import show_questions
from fastapi.testclient import TestClient
from google.auth.credentials import AnonymousCredentials
from google.cloud import firestore
from pydantic import TypeAdapter
from rule_sql import LOADED as ONTOLOGY
from scripted import Scripted

from text_to_sql import screen as screen_module
from text_to_sql import service as service_module
from text_to_sql.api import create_app
from text_to_sql.config import DB_PATH
from text_to_sql.limits import COLLECTION as COUNTED
from text_to_sql.limits import VISITOR_LIMIT, MemoryCounter
from text_to_sql.llm import LLM, Message, Received, StoppedEarly
from text_to_sql.question_log import COLLECTION, KEPT, Entry, FirestoreLog, MemoryLog, QuestionLog
from text_to_sql.service import local_service
from text_to_sql.signed import Said, sign

ROOT = Path(__file__).parents[1]
STATE = {"id": "customer_state"}
TOO_MANY = {"dimensions": [STATE], "limit": {"n": 10**30}, "order_by": [{"by": "order_count"}]}
ENTRY = Entry(
    at=datetime(2026, 12, 29, 9, tzinfo=UTC), commit="c0ffee", seconds=1.2, question="주문 수는?", before=[],
    kind="failed", cause="llm", response="", problems=[],
)


class Down:
    def generate_response[T](self, messages: Sequence[Message], response_schema: TypeAdapter[T]) -> Received[T]:
        raise StoppedEarly("stop_reason: max_tokens")


class Broken:
    def keep(self, entry: Entry) -> None:
        raise ConnectionError("저장소가 꺼졌다")


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True, config={"enable_external_access": "false"}) as connection:
        yield connection


def ir(**parts: object) -> str:
    return json.dumps({"kind": "answer", "ir": {"metrics": [{"id": "order_count"}], **parts}})


def client(con: duckdb.DuckDBPyConnection, llm: LLM, log: QuestionLog) -> TestClient:
    return TestClient(create_app(local_service(con, ONTOLOGY, llm, b"key"), MemoryCounter(), log, [], commit="c0ffee"))


class Case(NamedTuple):
    llm: LLM
    kind: str
    cause: str | None
    response: str


REJECTED = json.dumps({"kind": "reject", "missing": ["반품"], "reason": "반품 기록이 없다"})
ASKED_BACK = json.dumps({"kind": "clarify", "terms": [{"source": "glossary", "term": next(iter(ONTOLOGY.ambiguous_terms))}]})
UNKNOWN = ir(dimensions=[{"id": "none"}])


@pytest.mark.parametrize("case", [
    Case(Scripted(ir()), "answer", None, ir()),
    Case(Scripted(ASKED_BACK), "clarify", None, ASKED_BACK),
    Case(Scripted(REJECTED), "reject", None, REJECTED),
    Case(Scripted(UNKNOWN, UNKNOWN), "failed", "no_ir", UNKNOWN),
    Case(Down(), "failed", "llm", ""),
    Case(Scripted(ir(**TOO_MANY)), "failed", "sql", ir(**TOO_MANY)),
], ids=lambda case: case.cause or case.kind)
def test_each_question_is_kept_with_how_it_ended(con: duckdb.DuckDBPyConnection, case: Case) -> None:
    log = MemoryLog()
    api = client(con, case.llm, log)
    said = api.post("/questions", json={"question": "주문 수는?"}, headers={"X-Forwarded-For": "203.0.113.7"}).json()
    [entry] = log.entries
    assert (entry.kind, entry.cause, entry.response) == (case.kind, case.cause, case.response)
    assert (entry.question, entry.commit, said["kind"]) == ("주문 수는?", "c0ffee", case.kind)
    assert bool(entry.problems) == (case.cause == "no_ir")
    assert "cause" not in said
    assert "203.0.113.7" not in entry.model_dump_json()


class Breakable(NamedTuple):
    module: ModuleType
    name: str


@pytest.mark.parametrize(
    "place", [Breakable(service_module, "table_of"), Breakable(screen_module, "_answer")], ids=lambda place: place.name)
def test_question_that_breaks_the_code_is_told_and_kept(
    con: duckdb.DuckDBPyConnection, monkeypatch: pytest.MonkeyPatch, place: Breakable
) -> None:
    def broken(*_: object) -> None:
        raise TypeError("코드 오류")

    log = MemoryLog()
    api = client(con, Scripted(ir()), log)
    monkeypatch.setattr(place.module, place.name, broken)
    assert "조회하지 못했습니다" in str(api.post("/questions", json={"question": "수"}).json()["screen"])
    assert [(entry.cause, entry.response) for entry in log.entries] == [("bug", ir())]


def test_refused_dialog_is_kept_and_question_over_the_limit_is_not(con: duckdb.DuckDBPyConnection) -> None:
    log = MemoryLog()
    api = client(con, Scripted(), log)
    codes = [api.post("/questions", json={"question": "수", "dialog": "x"}).status_code for _ in range(VISITOR_LIMIT + 1)]
    assert codes == [400] * VISITOR_LIMIT + [429]
    assert [entry.cause for entry in log.entries] == ["dialog"] * VISITOR_LIMIT


def test_dialog_from_an_older_ontology_is_kept(con: duckdb.DuckDBPyConnection) -> None:
    log = MemoryLog()
    dialog = sign([old := Said(question="앞 질문", text=UNKNOWN)], b"key")
    assert client(con, Scripted(), log).post("/questions", json={"question": "수", "dialog": dialog}).status_code == 400
    assert [(entry.cause, entry.before) for entry in log.entries] == [("dialog", [old])]


def test_text_around_the_response_is_not_kept(con: duckdb.DuckDBPyConnection) -> None:
    log = MemoryLog()
    api = client(con, Scripted(ir(), f"앞 결과는 SP 41,746건이다. {ir()} 끝", ir()), log)
    dialog = None
    for question in ("하나", "둘", "셋"):
        dialog = api.post("/questions", json={"question": question, "dialog": dialog}).json()["dialog"]
    assert log.entries[1].response == ir()
    assert [said.text for said in log.entries[2].before] == [ir(), ir()]


def test_answer_is_given_when_the_question_cannot_be_kept(con: duckdb.DuckDBPyConnection) -> None:
    assert client(con, Scripted(ir()), Broken()).post("/questions", json={"question": "수"}).json()["kind"] == "answer"


def exported(entries: Sequence[Entry]) -> str:
    """Firestore의 `runQuery`가 주는 꼴."""
    return json.dumps([{"document": {"fields": {"body": {"stringValue": entry.model_dump_json()}}}} for entry in entries])


def test_kept_question_gives_the_same_screen_again(
    con: duckdb.DuckDBPyConnection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    top = ir(dimensions=[STATE], limit={"n": 2}, order_by=[{"by": "order_count"}])
    following = ir(dimensions=[STATE], filters=[{"kind": "from_result", "turn": 1, "column": "customer_state"}])
    log = MemoryLog()
    api = client(con, Scripted(top, following, REJECTED), log)
    first = api.post("/questions", json={"question": "주문이 많은 주 두 곳"}).json()
    second = api.post("/questions", json={"question": "그 주들의 주문 수", "dialog": first["dialog"]}).json()
    api.post("/questions", json={"question": "반품은?"})
    file, screens = tmp_path / "questions.json", tmp_path / "screens.json"
    file.write_text(exported([*log.entries, ENTRY]))
    monkeypatch.setattr("sys.argv", ["show_questions.py", str(file), "--screens", str(screens)])
    show_questions.main()
    printed = capsys.readouterr().out
    assert "질문 4개: answer 2, reject 1, failed(llm) 1" in printed
    assert "앞 질문: 주문이 많은 주 두 곳" in printed

    def components(screen: list[dict[str, Any]]) -> object:
        return screen[0]["createSurface"]["components"]

    again = [components(item["screen"]) for item in json.loads(screens.read_text())]
    assert again[:2] == [components(first["screen"]), components(second["screen"])]


def test_question_that_breaks_the_code_does_not_stop_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(*_: object) -> None:
        raise IndexError("코드 오류")

    monkeypatch.setattr(screen_module, "_answer", broken)
    kept = [ENTRY.model_copy(update={"kind": "answer", "cause": None, "response": text}) for text in (ir(), REJECTED)]
    (file := tmp_path / "questions.json").write_text(exported(kept))
    monkeypatch.setattr("sys.argv", ["show_questions.py", str(file)])
    show_questions.main()
    printed = capsys.readouterr().out
    assert "다시 만들기: failed (bug)" in printed and "다시 만들기: reject" in printed


def test_empty_export_has_no_questions(tmp_path: Path) -> None:
    (file := tmp_path / "questions.json").write_text('[{"readTime": "2026-12-29T00:00:00Z"}]')
    assert show_questions.read(file) == []


def test_document_has_when_it_is_deleted(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(firestore.DocumentReference, "create", lambda _, data, **__: sent.append(data))
    FirestoreLog(firestore.Client(project="test", credentials=AnonymousCredentials())).keep(ENTRY)
    [document] = sent
    assert document["expires_at"] == ENTRY.at + timedelta(days=90)
    assert Entry.model_validate_json(document["body"]) == ENTRY


@pytest.mark.skipif("FIRESTORE_EMULATOR_HOST" not in os.environ, reason="Firestore 에뮬레이터가 없다")
def test_firestore_keeps_the_document() -> None:
    db = firestore.Client(project=f"test-{uuid.uuid4().hex[:8]}")
    FirestoreLog(db).keep(ENTRY)
    [saved] = [document.to_dict() or {} for document in db.collection(COLLECTION).stream()]
    assert Entry.model_validate_json(saved["body"]) == ENTRY


def test_deployment_and_page_say_the_same_as_the_code() -> None:
    setup = (ROOT / "deploy/setup.sh").read_text()
    asked = (COLLECTION, "expires_at", "--enable-ttl"), (COLLECTION, "body", "--disable-indexes")
    for collection, field, option in (*asked, (COUNTED, "expires_at", "--enable-ttl")):
        assert re.search(rf"update {field} --collection-group={collection} {option}", setup)
    assert f'"collectionId": "{COLLECTION}"' in (ROOT / "deploy/questions.sh").read_text()
    assert f"{KEPT.days}일 동안 저장합니다" in (ROOT / "web/src/chat/Chat.tsx").read_text()
