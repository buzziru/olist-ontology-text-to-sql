"""질문을 LLM의 응답으로 옮기고, 검증에 걸리거나 되짚을 점이 있으면 다시 받는다."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace

from pydantic import TypeAdapter

from text_to_sql.confirm import changes_not_asked, points_to_confirm
from text_to_sql.dialog import Turn, dialog_messages, resolve_response
from text_to_sql.llm import API_ERRORS, LLM, InvalidResponse, Message, StoppedEarly
from text_to_sql.ontology import Ontology
from text_to_sql.response import Answer, Response, response_problems
from text_to_sql.validate import missing_ids

_RESPONSE: TypeAdapter[Response] = TypeAdapter(Response)


@dataclass(frozen=True)
class Attempt[T]:
    """한 번 받은 응답. `response`가 없으면 형식이 틀린 것이고, `problems`가 비면 검증을 통과한 것이다.
    `doubts`는 다시 받으며 되짚게 한 점이고, `raw`는 LLM이 적은 그대로의 글이다. `text`는 기본값을 뺀 응답이다. 다시 받을 때는 `raw`를 보낸다."""

    text: str
    response: T | None
    problems: list[str]
    doubts: list[str] = field(default_factory=list)
    raw: str = ""


@dataclass(frozen=True)
class Reply[T]:
    """받은 순서대로 둔 응답. 다시 받았으면 둘이나 셋이다."""

    attempts: list[Attempt[T]]

    @property
    def response(self) -> T | None:
        """검증을 통과한 마지막 응답. 다시 받아도 통과하지 못했으면 없다."""
        return self._chosen.response if self._chosen else None

    @property
    def raw(self) -> str:
        """`response`를 LLM이 적은 그대로의 글. 다음 턴에 앞 응답으로 준다."""
        return self._chosen.raw if self._chosen else ""

    @property
    def _chosen(self) -> Attempt[T] | None:
        return next((attempt for attempt in reversed(self.attempts) if not attempt.problems), None)


def ask(question: str, system: str, llm: LLM, ontology: Ontology, before: Sequence[Turn] = ()) -> Reply[Response]:
    """질문을 IR, 되묻기, 거절 가운데 하나로 받는다.

    `before`는 이 대화에서 앞에 주고받은 것이다. 여기서 저장하지 않으므로 부르는 쪽이 이어 붙여 다시 준다.
    받은 IR의 `from_result`에는 그것이 가리키는 앞 IR을 붙여 둔다.
    """

    def resolved(response: Response) -> Response:
        return resolve_response(response, before, ontology)[0]

    def check(response: Response, *, names: bool = True) -> list[str]:
        found, problems = resolve_response(response, before, ontology)
        return problems or response_problems(found, ontology, names=names)

    def confirm(response: Response) -> list[str]:
        found, problems = resolve_response(response, before, ontology)
        return [] if problems else _doubts(found, ontology)

    reply = ask_checked(
        dialog_messages(system, question, before),
        llm,
        _RESPONSE,
        check,
        lambda response: check(response, names=False),
        confirm,
        lambda first, again, doubts: changes_not_asked(resolved(first), resolved(again), doubts, ontology),
    )
    return Reply([
        attempt if attempt.response is None else replace(attempt, response=resolved(attempt.response))
        for attempt in reply.attempts
    ])


def _doubts(response: Response, ontology: Ontology) -> list[str]:
    """되짚을 점. 온톨로지에 없는 id가 있으면 그것부터 고치게 하고 보지 않는다."""
    if isinstance(response, Answer) and missing_ids([response.ir], ontology):
        return []
    return points_to_confirm(response, ontology)


def ask_checked[T](
    messages: list[Message],
    llm: LLM,
    schema: TypeAdapter[T],
    check: Callable[[T], list[str]],
    recheck: Callable[[T], list[str]] | None = None,
    confirm: Callable[[T], list[str]] = lambda _: [],
    compare: Callable[[T, T, list[str]], list[str]] = lambda *_: [],
) -> Reply[T]:
    """`check`의 문제나 `confirm`의 되짚을 점이 있으면 알려 주고 다시 받는다.

    다시 받은 응답은 `recheck`로 검증하고, 주지 않으면 `check`로 검증한다.
    검증에 걸린 응답은 한 번만 다시 받는다. 다시 받아 통과한 응답에 새로 되짚을 점이 있으면 한 번 더
    받는다.
    검증을 통과한 응답을 되짚다가 응답이 끊기거나 API 오류가 나면 통과한 응답을 쓴다. 되짚은 응답이
    `compare`에 걸려도 같다.
    """
    attempts = [_attempt(messages, llm, schema, check)]
    while True:
        last = attempts[-1]
        asked = {doubt for attempt in attempts for doubt in attempt.doubts}
        found = confirm(last.response) if last.response is not None else []
        doubts = [doubt for doubt in found if doubt not in asked]
        if len(attempts) > 2 or (len(attempts) > 1 and (last.problems or not attempts[0].problems)):
            return Reply(attempts)
        if not last.problems and not doubts:
            return Reply(attempts)
        attempts[-1] = replace(last, doubts=doubts)
        turns = [Message("assistant", last.raw)] if last.raw else []
        messages = [*messages, *turns, Message("user", _again(last.problems, doubts))]
        try:
            again = _attempt(messages, llm, schema, recheck or check)
        except (StoppedEarly, *API_ERRORS):
            if last.problems:
                raise
            return Reply(attempts)
        if not last.problems and last.response is not None and again.response is not None:
            again = replace(again, problems=[*again.problems, *compare(last.response, again.response, doubts)])
        attempts.append(again)


def _again(problems: list[str], doubts: list[str]) -> str:
    return "\n".join(
        [
            *(["응답이 검증에 걸렸다.", *(f"- {problem}" for problem in problems)] if problems else []),
            *(["질문의 뜻과 맞는지 확인한다.", *(f"- {doubt}" for doubt in doubts)] if doubts else []),
            "JSON 전체를 다시 적는다.",
        ]
    )


def _attempt[T](
    messages: list[Message], llm: LLM, schema: TypeAdapter[T], check: Callable[[T], list[str]]
) -> Attempt[T]:
    try:
        received = llm.generate_response(messages, schema)
    except InvalidResponse as error:
        return Attempt(error.text, None, error.problems, raw=error.text)
    response = received.value
    text = schema.dump_json(response, exclude_defaults=True).decode()
    return Attempt(text, response, check(response), raw=received.text)
