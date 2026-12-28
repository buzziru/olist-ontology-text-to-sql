"""LLM API에 JSON을 보내고 받는다."""

import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx2
from pydantic import BaseModel, ValidationError

_RETRIES = 5
_FIRST_DELAY, _MAX_DELAY = 0.5, 8.0
_MAX_TOLD_DELAY = 60
_TIMEOUT = httpx2.Timeout(600, connect=5)


class APIFailed(Exception):
    """API가 오류나 모양이 다른 답을 보냈거나, 보내고 받지 못했다. 문구에 키가 들지 않는다."""


@dataclass
class Endpoint:
    """한 제공사의 API. 잠시 뒤에 될 수 있는 실패는 다섯 번까지 다시 보낸다.

    서버가 1분 넘게 기다리라고 하면 다시 보내지 않는다.
    """

    url: str
    key: str = field(repr=False)
    headers: dict[str, str] = field(default_factory=dict)
    client: httpx2.Client = field(default_factory=lambda: httpx2.Client(timeout=_TIMEOUT))
    sleep: Callable[[float], None] = time.sleep

    def post[T: BaseModel](self, body: dict[str, object], reply: type[T]) -> T:
        """답을 `reply`로 읽는다. 끝내 실패하면 `APIFailed`를 낸다."""
        headers = {**self.headers, "Authorization": f"Bearer {self.key}"}
        attempt = 0
        while True:
            try:
                response = self.client.post(self.url, json=body, headers=headers)
            except httpx2.RequestError as error:
                failure, delay = APIFailed(type(error).__name__), _backoff(attempt)
                again = not isinstance(error, httpx2.LocalProtocolError)
            else:
                if response.is_success:
                    return _read(response, reply)
                failure = APIFailed(f"{response.status_code}: {response.text[:500]}")
                delay = _told_delay(response) or _backoff(attempt)
                again = _temporary(response) and delay <= _MAX_TOLD_DELAY
            if attempt == _RETRIES or not again:
                raise failure
            self.sleep(delay)
            attempt += 1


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
    return int(told) if told.isdecimal() else 0


def _backoff(attempt: int) -> float:
    return min(_FIRST_DELAY * 2**attempt, _MAX_DELAY) * random.uniform(0.75, 1)
