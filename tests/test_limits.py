import os
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime

import pytest
from google.cloud import firestore

from text_to_sql.limits import (
    DAILY_LIMIT,
    VISITOR_LIMIT,
    Counter,
    Counts,
    FirestoreCounter,
    MemoryCounter,
    counts_of,
    document_of,
)

DAY = date(2026, 12, 28)

type Restart = Callable[[], Counter]


def firestore_counter() -> Restart:
    project = f"test-{uuid.uuid4().hex[:8]}"
    return lambda: FirestoreCounter(firestore.Client(project=project))


def memory_counter() -> Restart:
    counter = MemoryCounter()
    return lambda: counter


@pytest.fixture(params=[
    pytest.param(memory_counter, id="메모리"),
    pytest.param(firestore_counter, id="Firestore", marks=pytest.mark.skipif(
        "FIRESTORE_EMULATOR_HOST" not in os.environ, reason="Firestore 에뮬레이터가 없다")),
])
def restart(request: pytest.FixtureRequest) -> Restart:
    make: Callable[[], Restart] = request.param
    return make()


def test_visitor_is_refused_after_the_limit_and_others_are_not(restart: Restart) -> None:
    counter = restart()
    assert [counter.admit("a", DAY) for _ in range(VISITOR_LIMIT + 1)] == [None] * VISITOR_LIMIT + ["visitor"]
    assert counter.admit("b", DAY) is None


def test_everyone_is_refused_after_the_daily_limit_until_the_next_day(restart: Restart) -> None:
    counter = restart()
    assert {counter.admit(f"v{number}", DAY) for number in range(DAILY_LIMIT)} == {None}
    assert counter.admit("late", DAY) == "daily"
    assert counter.admit("late", date(2026, 12, 29)) is None


def test_counts_remain_after_a_restart(restart: Restart) -> None:
    for _ in range(VISITOR_LIMIT):
        assert restart().admit("a", DAY) is None
    assert restart().admit("a", DAY) == "visitor"


def test_the_counts_are_deleted_after_a_few_days() -> None:
    saved = document_of(Counts(3, {"a": 2, "b": 1}), DAY)
    assert saved["expires_at"] == datetime(2026, 12, 31, tzinfo=UTC)
    assert counts_of(saved) == Counts(3, {"a": 2, "b": 1})
    assert counts_of({"total": 1, "visitors": {"a": 1}}) == Counts(1, {"a": 1})
    assert counts_of(None) == Counts()


def test_questions_asked_together_do_not_pass_the_limit(restart: Restart) -> None:
    servers = [restart() for _ in range(5)]
    with ThreadPoolExecutor(5) as pool:
        asked = range(VISITOR_LIMIT + 5)
        found = list(pool.map(lambda number: servers[number % 5].admit("a", DAY), asked))
    assert found.count(None) == VISITOR_LIMIT
