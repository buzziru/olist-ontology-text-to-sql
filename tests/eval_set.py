import json
from pathlib import Path
from typing import Any, NamedTuple

type Item = dict[str, Any]
type Rows = list[tuple[Any, ...]]


class Pair(NamedTuple):
    id: str
    position: int
    ir: Item
    sql: str


EVAL = Path(__file__).resolve().parent.parent / "eval"


def read_sets(folder: Path) -> dict[str, list[Item]]:
    return {
        path.stem: [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        for path in sorted(folder.glob("*.jsonl"))
    }


SETS = read_sets(EVAL)
DIALOGS = read_sets(EVAL / "dialogs")
QUESTIONS = [row for rows in SETS.values() for row in rows]
TURNS = [
    {"id": f"{dialog['id']}-{number}", "needs": [], **turn}
    for dialogs in DIALOGS.values() for dialog in dialogs for number, turn in enumerate(dialog["turns"], start=2)
]
ROWS = QUESTIONS + TURNS
PAIRS = [Pair(row["id"], i, ir, row["sql"][i]) for row in ROWS for i, ir in enumerate(row["ir"])]
