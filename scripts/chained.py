"""LLM이 자기 답을 이어 가며 대화를 끝까지 묻는 측정."""

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field

from eval_rows import Row

from text_to_sql.dialog import Turn, turn_of
from text_to_sql.evaluate import Question, Run
from text_to_sql.ontology import Ontology
from text_to_sql.response import Response

type Record = dict[str, object]
type Place = tuple[int, str, int]


def dialog_of(id_: str) -> str:
    return id_.partition("-")[0]


def first_questions(turn_rows: list[Row]) -> list[Question]:
    """대화마다의 첫 질문. 문항은 단일 턴 평가셋의 것이고 id는 `MD01-1` 꼴이다."""
    firsts = {dialog_of(row["id"]): row["before"][0] for row in turn_rows}
    return [
        Question.model_validate({**first, "id": f"{dialog}-1", "difficulty": "1번째 질문"})
        for dialog, first in firsts.items()
    ]


@dataclass
class Dialogs:
    """회차와 대화마다 LLM의 답으로 이어 온 앞 대화."""

    _turns: dict[Place, Turn | None] = field(default_factory=dict)

    def before(self, round_: int, id_: str) -> list[Turn] | None:
        """이 턴의 앞 대화. 앞 턴에 넘겨줄 답이 없으면 None이고, 아직 받지 못한 앞 턴이 있으면 오류를 낸다."""
        dialog, _, number = id_.partition("-")
        places = [(round_, dialog, earlier) for earlier in range(1, int(number))]
        if any(place not in self._turns for place in places):
            raise LookupError("앞 턴의 답을 받지 못했다")
        turns = [self._turns[place] for place in places]
        found = [turn for turn in turns if turn is not None]
        return found if len(found) == len(turns) else None

    def add(
        self, round_: int, id_: str, sentence: str, text: str, response: Response | None, run: Run, ontology: Ontology
    ) -> None:
        """채택한 응답을 앞 대화에 더한다. 응답이 없거나 실행하지 못하면 넘겨줄 답이 없는 것으로 적는다."""
        dialog, _, number = id_.partition("-")
        turn = None
        if response is not None:
            try:
                turn = turn_of(sentence, text, response, run, ontology)
            except Exception as error:
                print(f"  {round_}회 {id_}의 답을 실행하지 못해 대화를 멈춘다: {type(error).__name__}: {error}")
        self._turns[round_, dialog, int(number)] = turn


def whole_dialogs(received: list[Record], asked: Sequence[tuple[int, str]]) -> list[Record]:
    """받은 답 가운데 턴을 모두 받은 대화의 것. 도중에 멈춘 대화는 앞 대화가 남아 있지 않아 처음부터 다시 묻는다."""
    needed: Counter[tuple[object, str]] = Counter((round_, dialog_of(id_)) for round_, id_ in asked)
    got = Counter(_dialog_run(row) for row in received)
    return [row for row in received if got[_dialog_run(row)] == needed[_dialog_run(row)]]


def dialog_summary(records: list[Record]) -> str:
    """끝까지 맞힌 대화의 수와, 대화마다 처음 틀린 턴."""
    dialogs: dict[tuple[object, str], list[Record]] = defaultdict(list)
    for row in sorted(records, key=lambda row: str(row["id"])):
        dialogs[_dialog_run(row)].append(row)
    whole: dict[object, int] = defaultdict(int)
    first_wrong: Counter[str] = Counter()
    after: list[Record] = []
    for (round_, _), rows in dialogs.items():
        wrong = next((i for i, row in enumerate(rows) if not row["right"]), None)
        whole[round_] += wrong is None
        if wrong is not None:
            first_wrong[str(rows[wrong]["id"])] += 1
            after += rows[wrong + 1 :]
    count = len({dialog for _, dialog in dialogs})
    return "\n".join([
        f"끝까지 맞힌 대화: {', '.join(str(whole[round_]) for round_ in sorted(whole, key=str))} / {count}",
        f"  처음 틀린 턴: {', '.join(f'{id_} {times}번' for id_, times in sorted(first_wrong.items()))}",
        f"  앞에서 틀린 뒤의 턴: {sum(row['right'] is True for row in after)}/{len(after)} 맞음",
    ])


def _dialog_run(row: Record) -> tuple[object, str]:
    return row["round"], dialog_of(str(row["id"]))
