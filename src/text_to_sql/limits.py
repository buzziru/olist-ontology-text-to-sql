"""데모의 하루 질문 수를 세고 상한을 넘으면 받지 않는다."""

import threading
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal, Protocol

from google.cloud import firestore

VISITOR_LIMIT = 10
DAILY_LIMIT = 150
_ATTEMPTS = 30
COLLECTION = "questions"
_KEPT = timedelta(days=3)

type Refusal = Literal["visitor", "daily"]


@dataclass(frozen=True)
class Counts:
    """하루에 받은 질문 수. `visitors`는 방문자마다의 수다."""

    total: int = 0
    visitors: dict[str, int] = field(default_factory=dict)

    def refusal(self, visitor: str) -> Refusal | None:
        """`visitor`의 질문을 더 받지 못하는 까닭."""
        if self.visitors.get(visitor, 0) >= VISITOR_LIMIT:
            return "visitor"
        return "daily" if self.total >= DAILY_LIMIT else None

    def added(self, visitor: str) -> "Counts":
        return Counts(self.total + 1, {**self.visitors, visitor: self.visitors.get(visitor, 0) + 1})


class Counter(Protocol):
    def admit(self, visitor: str, day: date) -> Refusal | None:
        """질문 하나를 세고 None을 낸다. 상한에 닿았으면 세지 않고 그 까닭을 낸다."""
        ...


class MemoryCounter:
    """프로세스가 끝나면 사라지는 수. 로컬에서 띄울 때 쓴다."""

    def __init__(self) -> None:
        self._days: dict[date, Counts] = {}
        self._lock = threading.Lock()

    def admit(self, visitor: str, day: date) -> Refusal | None:
        with self._lock:
            counts = self._days.get(day, Counts())
            if (refusal := counts.refusal(visitor)) is None:
                self._days = {day: counts.added(visitor)}
            return refusal


def document_of(counts: Counts, day: date) -> dict[str, Any]:
    """하루의 수를 적은 문서. `expires_at`이 지나면 지우는 설정은 `deploy/setup.sh`가 켠다."""
    expires_at = datetime.combine(day, time(), UTC) + _KEPT
    return {"total": counts.total, "visitors": counts.visitors, "expires_at": expires_at}


def counts_of(document: dict[str, Any] | None) -> Counts:
    return Counts(document["total"], document["visitors"]) if document else Counts()


class FirestoreCounter:
    """Firestore의 `questions/<날짜>` 문서에 둔 수. 서버가 꺼져도 남고 여러 서버가 함께 센다."""

    def __init__(self, client: firestore.Client) -> None:
        self._client = client

    def admit(self, visitor: str, day: date) -> Refusal | None:
        document = self._client.collection(COLLECTION).document(day.isoformat())

        @firestore.transactional
        def count(transaction: firestore.Transaction) -> Refusal | None:
            counts = counts_of(document.get(transaction=transaction).to_dict())
            if (refusal := counts.refusal(visitor)) is None:
                transaction.set(document, document_of(counts.added(visitor), day))
            return refusal

        return count(self._client.transaction(max_attempts=_ATTEMPTS))
