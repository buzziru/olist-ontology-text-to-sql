"""LLM API에 JSON을 보내고 받는다."""

import math
import random
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import httpx2
from pydantic import BaseModel, ValidationError

from text_to_sql.deadline import seconds_left

_RETRIES = 5
_FIRST_DELAY, _MAX_DELAY = 0.5, 8.0
_READ_SECONDS, _CONNECT_SECONDS = 600, 5


class APIFailed(Exception):
    """API가 오류나 모양이 다른 답을 보냈거나, 보내고 받지 못했다."""


@dataclass
class Endpoint:
    """한 제공사의 API. 잠시 뒤에 될 수 있는 실패는 다섯 번까지 다시 보낸다.

    서버가 알려 준 시간이 8초를 넘으면 따르지 않고 자체 간격으로 보낸다. `deadline.ends_within` 안에서는
    정한 시각까지만 기다리고 다시 보낸다.
    """

    url: str
    key: str = field(repr=False)
    headers: dict[str, str] = field(default_factory=dict)
    client: httpx2.Client = field(default_factory=httpx2.Client)
    sleep: Callable[[float], None] = time.sleep

    def post[T: BaseModel](self, body: dict[str, object], reply: type[T]) -> T:
        """답을 `reply`로 읽는다. 끝내 실패하면 `APIFailed`를 낸다."""
        headers = {**self.headers, "Authorization": f"Bearer {self.key}"}
        attempt = 0
        while True:
            if (left := seconds_left()) <= 0:
                raise APIFailed("정한 시간이 지났다")
            try:
                response = self._sent(body, headers, left)
            except TimeoutError as error:
                raise APIFailed("정한 시간 안에 답이 끝나지 않았다") from error
            except httpx2.RequestError as error:
                failure, delay = APIFailed(type(error).__name__), _backoff(attempt)
                again = not isinstance(error, httpx2.LocalProtocolError)
            else:
                if response.is_success:
                    return _read(response, reply)
                failure = APIFailed(f"{response.status_code}: {response.text[:500]}")
                delay = _told_delay(response) or _backoff(attempt)
                again = _temporary(response)
            if attempt == _RETRIES or not again or delay >= seconds_left():
                raise failure
            self.sleep(delay)
            attempt += 1

    def _sent(self, body: dict[str, object], headers: dict[str, str], left: float) -> httpx2.Response:
        """`left`초 안에 받은 답. httpx2의 시간 상한은 읽기 한 번마다 새로 재므로 전체 시간은 따로 잰다."""
        timeout = httpx2.Timeout(min(_READ_SECONDS, left), connect=min(_CONNECT_SECONDS, left))
        if left == math.inf:
            return self.client.post(self.url, json=body, headers=headers, timeout=timeout)
        sender = ThreadPoolExecutor(1)
        try:
            return sender.submit(
                self.client.post, self.url, json=body, headers=headers, timeout=timeout).result(left)
        finally:
            sender.shutdown(wait=False)


def _read[T: BaseModel](response: httpx2.Response, reply: type[T]) -> T:
    try:
        return reply.model_validate_json(response.content)
    except ValidationError as error:
        raise APIFailed(f"답의 모양이 다르다: {response.text[:500]}") from error


def _temporary(response: httpx2.Response) -> bool:
    told = response.headers.get("x-should-retry")
    if told in ("true", "false"):
        return told == "true"
    return response.status_code in (408, 409, 429) or response.status_code >= 500


def _told_delay(response: httpx2.Response) -> int:
    told = response.headers.get("retry-after", "")
    return int(told) if told.isdecimal() and int(told) <= _MAX_DELAY else 0


def _backoff(attempt: int) -> float:
    return min(_FIRST_DELAY * 2**attempt, _MAX_DELAY) * random.uniform(0.75, 1)
