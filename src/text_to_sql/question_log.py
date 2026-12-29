"""받은 질문과 LLM의 응답을 나중에 검토하도록 남긴다. 방문자가 누구인지와 조회 결과는 남기지 않는다."""

from datetime import datetime, timedelta
from typing import Literal, Protocol

from google.cloud import firestore
from pydantic import BaseModel

from text_to_sql.service import Cause, Failed, Handled
from text_to_sql.signed import Said

KEPT = timedelta(days=90)
COLLECTION = "asked"
_SECONDS_TO_WAIT = 3


class Entry(BaseModel):
    """질문 하나의 기록. `commit`의 코드로 `before`와 `response`를 다시 읽으면 그때의 답이 나온다.

    `response`는 LLM이 적은 글의 JSON이고, 응답을 받지 못했거나 JSON이 없었으면 비어 있다. JSON 앞뒤의 글에는 LLM이 받은 앞 결과의 값이
    있을 수 있어 남기지 않는다. `problems`는 그 글이 검증에 걸린 까닭이다.
    """

    at: datetime
    commit: str
    seconds: float
    question: str
    before: list[Said]
    kind: Literal["answer", "clarify", "reject", "failed"]
    cause: Cause | None
    response: str
    problems: list[str]


def entry_of(question: str, handled: Handled, at: datetime, seconds: float, commit: str) -> Entry:
    reaction, reply = handled.reaction, handled.reply
    last = reply.attempts[-1] if reply else None
    accepted = reply.raw if reply else ""
    return Entry(
        at=at, commit=commit, seconds=round(seconds, 1), question=question,
        before=[Said(question=said.question, text=_json_in(said.text)) for said in handled.before],
        kind=reaction.kind, cause=reaction.cause if isinstance(reaction, Failed) else None,
        response=_json_in(accepted or (last.raw if last else "")), problems=last.problems if last and not accepted else [],
    )


def _json_in(text: str) -> str:
    """`llm.parse`가 읽는 부분."""
    return text[text.find("{"):text.rfind("}") + 1] if "{" in text else ""


class QuestionLog(Protocol):
    def keep(self, entry: Entry) -> None: ...


class MemoryLog:
    """프로세스가 끝나면 사라지는 기록. 로컬에서 띄울 때 쓴다."""

    def __init__(self) -> None:
        self.entries: list[Entry] = []

    def keep(self, entry: Entry) -> None:
        self.entries.append(entry)


class FirestoreLog:
    """질문마다 문서 하나. `expires_at`이 지나면 지우는 설정은 `deploy/setup.sh`가 켠다."""

    def __init__(self, client: firestore.Client) -> None:
        self._client = client

    def keep(self, entry: Entry) -> None:
        self._client.collection(COLLECTION).document().create(
            {"at": entry.at, "expires_at": entry.at + KEPT, "body": entry.model_dump_json()},
            retry=None, timeout=_SECONDS_TO_WAIT,
        )
