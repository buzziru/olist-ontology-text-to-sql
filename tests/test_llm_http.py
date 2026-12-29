"""LLM API의 답과 실패를 다루는 방법."""

import socket
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import suppress

import httpx2
import pytest
from pydantic import BaseModel

from text_to_sql.deadline import ends_within
from text_to_sql.llm_http import APIFailed, Endpoint


class Reply(BaseModel):
    a: int


OK = httpx2.Response(200, json={"a": 1})


class Broken(httpx2.SyncByteStream):
    def __iter__(self) -> Iterator[bytes]:
        yield b"not gzip"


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
    "압축이 깨진 답": httpx2.Response(200, headers={"content-encoding": "gzip"}, stream=Broken()),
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


@pytest.mark.parametrize("told", ["9", "61", "0", "-1", "1.5", "Wed, 21 Oct 2026 07:28:00 GMT"])
def test_uses_its_own_delay_when_the_told_one_is_too_long_or_unreadable(told: str) -> None:
    slept: list[float] = []
    server, sent = endpoint([httpx2.Response(429, headers={"retry-after": told}), OK], slept)
    assert server.post({}, Reply) == Reply(a=1)
    assert sent() == 2
    assert 0.375 <= slept[0] <= 0.5


def test_key_is_not_shown() -> None:
    server, _ = endpoint([], [])
    assert server.key not in repr(server)


def test_key_that_cannot_be_sent_is_not_shown_in_the_failure() -> None:
    slept: list[float] = []
    with socket.create_server(("127.0.0.1", 0)) as listening:
        url = f"http://127.0.0.1:{listening.getsockname()[1]}"
        server = Endpoint(url, "key-in-test\n", client=httpx2.Client(trust_env=False), sleep=slept.append)
        with pytest.raises(APIFailed) as failed:
            server.post({}, Reply)
    assert "key-in-test" not in "".join(traceback.format_exception(failed.value))
    assert slept == []


def test_nothing_is_sent_after_the_deadline() -> None:
    server, sent = endpoint([OK], [])
    with ends_within(0), pytest.raises(APIFailed):
        server.post({}, Reply)
    assert sent() == 0


def test_a_retry_that_would_pass_the_deadline_is_not_waited_for() -> None:
    slept: list[float] = []
    server, sent = endpoint([httpx2.Response(529), OK], slept)
    with ends_within(0.3), pytest.raises(APIFailed, match="529"):
        server.post({}, Reply)
    assert (sent(), slept) == (1, [])


def test_the_reply_is_waited_for_until_the_deadline() -> None:
    waited: list[dict[str, float]] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        waited.append(request.extensions["timeout"])
        return OK

    server = Endpoint("http://test", "key", client=httpx2.Client(transport=httpx2.MockTransport(answer)))
    with ends_within(40):
        server.post({}, Reply)
    server.post({}, Reply)
    assert [(39 < limit["read"] <= 40, limit["connect"]) for limit in waited[:1]] == [(True, 5)]
    assert (waited[1]["read"], waited[1]["connect"]) == (600, 5)


def trickle(server: socket.socket) -> None:
    """본문 여덟 글자를 0.2초에 하나씩 보낸다."""
    connection, _ = server.accept()
    with connection, suppress(OSError):
        connection.recv(65536)
        connection.sendall(b"HTTP/1.1 200 OK\r\ncontent-length: 8\r\n\r\n")
        for letter in b'{"a": 1}':
            time.sleep(0.2)
            connection.sendall(bytes([letter]))


@pytest.mark.parametrize("seconds", [0.5, 30])
def test_a_reply_sent_little_by_little_is_cut_at_the_deadline(seconds: float) -> None:
    with socket.create_server(("127.0.0.1", 0)) as listening, httpx2.Client(trust_env=False) as client:
        sender = threading.Thread(target=trickle, args=[listening])
        sender.start()
        server = Endpoint(f"http://127.0.0.1:{listening.getsockname()[1]}", "key", client=client)
        started = time.monotonic()
        with ends_within(seconds):
            if seconds > 5:
                assert server.post({}, Reply) == Reply(a=1)
            else:
                with pytest.raises(APIFailed):
                    server.post({}, Reply)
                assert time.monotonic() - started < 1
        sender.join()
