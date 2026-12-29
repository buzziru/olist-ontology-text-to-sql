"""요청 하나를 마쳐야 하는 시각."""

import math
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_ENDS_AT: ContextVar[float] = ContextVar("ends_at", default=math.inf)


@contextmanager
def ends_within(seconds: float) -> Iterator[None]:
    """안에서 하는 일을 `seconds`초 안에 마치게 한다. 바깥에서 정한 시각이 더 이르면 그것을 따른다."""
    token = _ENDS_AT.set(min(_ENDS_AT.get(), time.monotonic() + seconds))
    try:
        yield
    finally:
        _ENDS_AT.reset(token)


def seconds_left() -> float:
    """마칠 시각까지 남은 시간. 정한 시각이 없으면 무한대이고, 지났으면 0 이하다."""
    return _ENDS_AT.get() - time.monotonic()
