"""LLM API의 답과 실패를 다루는 방법."""

from collections.abc import Callable, Iterator

import httpx2
import pytest
from pydantic import BaseModel

from text_to_sql.llm_http import APIFailed, Endpoint


class Reply(BaseModel):
    a: int


OK = httpx2.Response(200, json={"a": 1})


def endpoint(answers: list[httpx2.Response | Exception], slept: list[float]) -> tuple[Endpoint, Callable[[], int]]:
    left: Iterator[httpx2.Response | Exception] = iter(answers)
    sent: list[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        found = next(left)
        if isinstance(found, Exception):
            raise found
        return found

    client = httpx2.Client(transport=httpx2.MockTransport(answer))
    return Endpoint("http://test", "key-in-test", client=client, sleep=slept.append), lambda: len(sent)


TEMPORARY = {
    "408": httpx2.Response(408),
    "409": httpx2.Response(409),
    "429": httpx2.Response(429),
    "500": httpx2.Response(500),
    "529": httpx2.Response(529),
    "서버가 다시 보내라고 함": httpx2.Response(400, headers={"x-should-retry": "true"}),
    "끊김": httpx2.ConnectError("끊김"),
    "시간 초과": httpx2.ReadTimeout("시간 초과"),
}


@pytest.mark.parametrize("failure", TEMPORARY.values(), ids=TEMPORARY.keys())
def test_temporary_failure_is_sent_again(failure: httpx2.Response | Exception) -> None:
    slept: list[float] = []
    server, sent = endpoint([failure, OK], slept)
    assert server.post({}, Reply) == Reply(a=1)
    assert sent() == 2
    assert 0.375 <= slept[0] <= 0.5


LASTING = {
    "400": httpx2.Response(400, text="잘못된 요청"),
    "401": httpx2.Response(401),
    "서버가 다시 보내지 말라고 함": httpx2.Response(500, headers={"x-should-retry": "false"}),
    "모양이 다른 답": httpx2.Response(200, json={"error": "없음"}),
    "JSON이 아닌 답": httpx2.Response(200, text="<html>"),
}


@pytest.mark.parametrize("failure", LASTING.values(), ids=LASTING.keys())
def test_lasting_failure_is_not_sent_again(failure: httpx2.Response) -> None:
    server, sent = endpoint([failure, OK], [])
    with pytest.raises(APIFailed):
        server.post({}, Reply)
    assert sent() == 1


def test_gives_up_after_five_more_tries() -> None:
    slept: list[float] = []
    server, sent = endpoint([httpx2.Response(503)] * 7, slept)
    with pytest.raises(APIFailed, match="503"):
        server.post({}, Reply)
    assert sent() == 6
    assert len(slept) == 5
    assert max(slept) <= 8


def test_waits_as_long_as_the_server_says() -> None:
    slept: list[float] = []
    server, _ = endpoint([httpx2.Response(429, headers={"retry-after": "7"}), OK], slept)
    server.post({}, Reply)
    assert slept == [7]


def test_key_is_not_shown() -> None:
    server, _ = endpoint([], [])
    assert server.key not in repr(server)
