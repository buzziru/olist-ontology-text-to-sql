"""LLM API에 JSON을 보내고 받는다. 제공사의 SDK는 불러오는 데 몇 초가 걸려 서버가 켜지는 시간을 늘린다."""

import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx2
from pydantic import BaseModel, ValidationError

_RETRIES = 5
_FIRST_DELAY, _MAX_DELAY = 0.5, 8.0
_TIMEOUT = httpx2.Timeout(600, connect=5)


class APIFailed(Exception):
    """API가 오류로 답했거나 연결되지 않았다."""


@dataclass
class Endpoint:
    """한 제공사의 API. 잠시 뒤에 될 수 있는 실패는 다섯 번까지 다시 보낸다."""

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
            except httpx2.TransportError as error:
                response, failure = None, APIFailed(f"{type(error).__name__}: {error}")
            else:
                if response.is_success:
                    return _read(response, reply)
                failure = APIFailed(f"{response.status_code}: {response.text[:500]}")
            if attempt == _RETRIES or (response is not None and not _temporary(response)):
                raise failure
            self.sleep(_delay(attempt, response))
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


def _delay(attempt: int, response: httpx2.Response | None) -> float:
    told = response.headers.get("retry-after", "") if response is not None else ""
    if told.isdecimal() and int(told) > 0:
        return int(told)
    return min(_FIRST_DELAY * 2 ** attempt, _MAX_DELAY) * random.uniform(0.75, 1)
