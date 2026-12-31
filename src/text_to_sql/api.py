"""데모의 질문 API.

    uv run uvicorn text_to_sql.api:from_environment --factory

환경 변수: `ANTHROPIC_API_KEY`, `SIGNING_KEY`(앞 대화의 서명과 방문자를 가리는 값에 쓴다),
`ALLOWED_ORIGINS`(부를 수 있는 웹 주소, 쉼표로 구분), `ALLOWED_ORIGIN_PATTERN`(더 허용할
웹 주소의 정규식. 없어도 된다), `COMMIT`(배포한 커밋. 질문 기록에 남긴다. 없어도 된다),
`BIGQUERY_PROJECT`(답을 조회할 BigQuery의 프로젝트. 적지 않으면 로컬 DuckDB에서 조회한다),
`QUESTION_COUNTER`(`memory`면 질문 수와 질문을 저장하지 않는다. 적지 않으면 Firestore에 저장한다).
"""

import hashlib
import hmac
import json
import logging
import os
import time
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta, timezone
from ipaddress import IPv6Address, IPv6Network, ip_address
from typing import Annotated, Any
from uuid import uuid4

import duckdb
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from google.cloud import bigquery, firestore
from pydantic import BaseModel, StringConstraints

from text_to_sql.bigquery_database import BigQueryDatabase
from text_to_sql.config import DB_PATH, VALUES_PATH
from text_to_sql.execute import Database
from text_to_sql.limits import DAILY_LIMIT, VISITOR_LIMIT, Counter, FirestoreCounter, MemoryCounter
from text_to_sql.llm import HAIKU, connect
from text_to_sql.ontology import load_ontology
from text_to_sql.question_log import FirestoreLog, MemoryLog, QuestionLog, entry_of
from text_to_sql.screen import drawn
from text_to_sql.service import Failed, Service, local_service
from text_to_sql.upload import LOCATION
from text_to_sql.version import MARKER, sql_version

_log = logging.getLogger(__name__)
_KOREA = timezone(timedelta(hours=9))
_REFUSED = {
    "visitor": f"한 사람이 하루에 물을 수 있는 {VISITOR_LIMIT}번을 모두 썼습니다. 예시 질문은 계속 볼 수 있습니다.",
    "daily": f"오늘 받을 수 있는 질문 {DAILY_LIMIT}개를 모두 받았습니다. 예시 질문은 계속 볼 수 있습니다.",
}


class Asked(BaseModel):
    """`dialog`는 이어서 물을 때 앞 답에서 받은 것이다."""

    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    dialog: Annotated[str, StringConstraints(max_length=200_000)] | None = None


def create_app(
    service: Service, counter: Counter, log: QuestionLog, origins: list[str], origin_pattern: str | None = None,
    commit: str = "",
) -> FastAPI:
    """`origin_pattern`은 `origins` 말고도 부를 수 있는 웹 주소의 정규식이다. 주소 전체와 맞아야 한다."""
    app = FastAPI(title="Olist text-to-SQL")
    app.add_middleware(
        CORSMiddleware, allow_origins=origins, allow_origin_regex=origin_pattern, allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/questions")
    def answer(asked: Asked, request: Request) -> dict[str, Any]:
        day = _today()
        if refusal := counter.admit(_visitor(request, service.key, day), day):
            raise HTTPException(429, _REFUSED[refusal])
        at, started = datetime.now(UTC), time.monotonic()

        handled, screen = drawn(service.react(asked.question, asked.dialog), f"answer_{uuid4().hex}")
        try:
            log.keep(entry_of(asked.question, handled, at, time.monotonic() - started, commit))
        except Exception:
            _log.exception("질문을 저장하지 못함")
        reaction = handled.reaction
        if isinstance(reaction, Failed) and reaction.cause == "dialog":
            raise HTTPException(400, reaction.message)
        return {**reaction.model_dump(mode="json"), "screen": screen}

    return app


def from_environment() -> FastAPI:
    ontology, llm, key = load_ontology(), connect(HAIKU), os.environ["SIGNING_KEY"].encode()
    if project := os.environ.get("BIGQUERY_PROJECT"):
        db = BigQueryDatabase(bigquery.Client(project=project, location=LOCATION))
        refuse_other_version(db)
        service = Service(db, ontology, llm, key, json.loads(VALUES_PATH.read_text(encoding="utf-8")))
    else:
        con = duckdb.connect(str(DB_PATH), read_only=True, config={"enable_external_access": "false"})
        service = local_service(con, ontology, llm, key)
    in_memory = os.environ.get("QUESTION_COUNTER") == "memory"
    if in_memory:
        counter, log = MemoryCounter(), MemoryLog()
    else:
        client = firestore.Client()
        counter, log = FirestoreCounter(client), FirestoreLog(client)
    origins = os.environ["ALLOWED_ORIGINS"].split(",")
    return create_app(
        service, counter, log, origins, os.environ.get("ALLOWED_ORIGIN_PATTERN"), os.environ.get("COMMIT", ""))


def refuse_other_version(db: Database) -> None:
    """`db`의 테이블이 이 코드의 `sql/`로 만든 것이 아니면 `RuntimeError`를 낸다."""
    found = db.fetch(f"SELECT version FROM {MARKER}", 30)
    if found != [(sql_version(),)]:
        raise RuntimeError(f"테이블의 버전 {found}이 sql/의 버전 {sql_version()}과 다르다. text_to_sql.upload로 다시 올린다.")


def _today() -> date:
    return datetime.now(UTC).astimezone(_KOREA).date()


def _visitor(request: Request, key: bytes, day: date) -> str:
    """방문자의 IP를 되돌릴 수 없게 바꾼 값. 날짜가 다르면 값도 다르다. Cloud Run은 접속한 IP를 `X-Forwarded-For`의 끝에 붙인다.

    IPv6는 한 회선이 /64 안의 주소를 마음대로 바꿔 쓸 수 있어 /64로 묶는다.
    """
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
    address = forwarded or (request.client.host if request.client else "")
    with suppress(ValueError):
        ip = ip_address(address)
        if isinstance(ip, IPv6Address):
            address = str(ip.ipv4_mapped or IPv6Network((ip, 64), strict=False))
    return hmac.new(key, f"{day}|{address}".encode(), hashlib.sha256).hexdigest()[:32]
