"""BigQuery의 실패를 서버가 아는 실패로 바꾸기. HTTP 응답을 흉내 내고 BigQuery는 부르지 않는다."""

import json
import time
from datetime import datetime
from decimal import Decimal
from typing import Any, NamedTuple

import pytest
from google.auth.credentials import AnonymousCredentials
from google.auth.transport.requests import AuthorizedSession
from google.cloud import bigquery
from requests import ConnectionError as Unreachable
from requests import PreparedRequest, Response
from requests.adapters import BaseAdapter

from text_to_sql.api import refuse_other_version
from text_to_sql.bigquery_database import MAX_BYTES, BigQueryDatabase
from text_to_sql.execute import OverBudget, QueryFailed, TooSlow
from text_to_sql.version import sql_version

type Json = dict[str, Any]

RUNNING = {"state": "RUNNING"}
DONE = {"state": "DONE"}


def refused(code: int, reason: str) -> tuple[int, Json]:
    return code, {"error": {"code": code, "message": reason, "errors": [{"reason": reason, "message": reason}]}}


class Remote(BaseAdapter):
    """작업을 만들면 `made`로, 결과를 물으면 `found`로 답한다. `found`가 없으면 끝나지 않는 작업이다."""

    def __init__(self, made: tuple[int, Json] | None = None, found: tuple[int, Json] | None = None) -> None:
        super().__init__()
        self.made, self.found = made, found
        self.sent: list[tuple[str, Json]] = []

    def send(self, request: PreparedRequest, *_: object, **__: object) -> Response:
        path = str(request.path_url).split("?")[0].split("/projects/p/")[1]
        body = request.body if isinstance(request.body, bytes | str) else "{}"
        self.sent.append((path, json.loads(body)))
        reference = {"projectId": "p", "jobId": "j", "location": "us-central1"}
        job = {"jobReference": reference, "configuration": {"query": {"query": "SELECT 1"}}}
        if path.startswith("queries/"):
            time.sleep(0.01)
            code, answer = self.found or (200, {"jobReference": reference, "jobComplete": False})
        elif path == "jobs" and self.made:
            code, answer = self.made
        elif path.endswith("/cancel"):
            code, answer = refused(500, "backendError")
        else:
            code, answer = 200, {**job, "status": DONE if self.found else RUNNING}
        response = Response()
        response.status_code, response._content, response.request = code, json.dumps(answer).encode(), request
        response.headers["Content-Type"] = "application/json"
        return response

    def close(self) -> None: ...


class Stuck(Remote):
    """작업은 만들지만, 결과를 묻는 연결이나 다음 쪽을 받는 연결이 응답하지 않는다."""

    def __init__(self, *, after_first_page: bool) -> None:
        super().__init__(found=table(["STRING"], ["a"]))
        self.waits_from = 2 if after_first_page else 1
        self.asked = 0

    def send(self, request: PreparedRequest, *_: object, **__: object) -> Response:
        if "/queries/" in str(request.path_url) or "/data" in str(request.path_url):
            self.asked += 1
            if self.asked >= self.waits_from:
                time.sleep(2)
            code, page = table(["STRING"], ["a"])
            self.found = code, {**page, **({} if self.asked > 1 else {"pageToken": "다음"})}
        return super().send(request)


class Offline(Remote):
    def send(self, request: PreparedRequest, *_: object, **__: object) -> Response:
        raise Unreachable("끊김")


def database(remote: Remote) -> BigQueryDatabase:
    session = AuthorizedSession(AnonymousCredentials())
    session.mount("https://", remote)
    return BigQueryDatabase(bigquery.Client("p", AnonymousCredentials(), session, "us-central1"))


def table(kinds: list[str], *rows: list[str | None]) -> tuple[int, Json]:
    fields = [{"name": f"c{place}", "type": kind} for place, kind in enumerate(kinds)]
    return 200, {
        "jobReference": {"projectId": "p", "jobId": "j", "location": "us-central1"}, "jobComplete": True,
        "totalRows": str(len(rows)), "schema": {"fields": fields},
        "rows": [{"f": [{"v": value} for value in row]} for row in rows],
    }


def test_rows_have_the_types_duckdb_gives_and_the_limits_are_sent() -> None:
    remote = Remote(found=table(["DATETIME", "NUMERIC", "INTEGER", "STRING"], ["2017-01-02T03:04:05", "1.5", "7", None]))
    assert database(remote).fetch("SELECT 1", 5) == [(datetime(2017, 1, 2, 3, 4, 5), Decimal("1.5"), 7, None)]
    sent = remote.sent[0][1]["configuration"]
    assert (sent["query"]["maximumBytesBilled"], sent["jobTimeoutMs"]) == (str(MAX_BYTES), "5000")


class Trouble(NamedTuple):
    remote: Remote
    expected: type[Exception]
    limit: str | None = None


@pytest.mark.parametrize("trouble", [
    Trouble(Remote(made=refused(403, "quotaExceeded")), OverBudget, "daily"),
    Trouble(Remote(found=refused(403, "quotaExceeded")), OverBudget, "daily"),
    Trouble(Remote(found=refused(400, "bytesBilledLimitExceeded")), OverBudget, "query"),
    Trouble(Remote(found=refused(499, "stopped")), TooSlow),
    Trouble(Remote(made=refused(400, "invalidQuery")), QueryFailed),
    Trouble(Offline(), TooSlow),
], ids=["하루-만들 때", "하루-결과", "조회 하나", "멈춤", "틀린 SQL", "끊김"])
def test_failures_are_told_apart(trouble: Trouble) -> None:
    started = time.monotonic()
    with pytest.raises(trouble.expected) as raised:
        database(trouble.remote).fetch("SELECT 1", 0.5)
    assert time.monotonic() - started < 5
    assert getattr(raised.value, "limit", None) == trouble.limit


@pytest.mark.parametrize("remote", [
    Remote(), Stuck(after_first_page=False), Stuck(after_first_page=True),
], ids=["끝나지 않는 작업", "응답 없는 연결", "다음 쪽에서 멈춤"])
def test_query_over_the_time_is_cancelled(remote: Remote) -> None:
    started = time.monotonic()
    with pytest.raises(TooSlow):
        database(remote).fetch("SELECT 1", 0.3)
    assert time.monotonic() - started < 1
    time.sleep(0.3)
    assert any(path.endswith("/cancel") for path, _ in remote.sent)


def test_server_starts_only_on_tables_of_its_own_sql() -> None:
    refuse_other_version(database(Remote(found=table(["STRING"], [sql_version()]))))
    for other in (table(["STRING"], ["옛 버전"]), table(["STRING"])):
        with pytest.raises(RuntimeError, match="다르다"):
            refuse_other_version(database(Remote(found=other)))
