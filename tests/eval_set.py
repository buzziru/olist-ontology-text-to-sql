from pathlib import Path
from typing import Any, NamedTuple

from eval_rows import eval_rows, read_sets

type Item = dict[str, Any]
type Rows = list[tuple[Any, ...]]


class Pair(NamedTuple):
    id: str
    position: int
    ir: Item
    sql: str


EVAL = Path(__file__).resolve().parent.parent / "eval"
SETS = read_sets(EVAL)
DIALOGS = read_sets(EVAL / "dialogs")
QUESTIONS = [row for rows in SETS.values() for row in rows]
ROWS = [row for _, row in eval_rows(EVAL)]
PAIRS = [Pair(row["id"], i, ir, row["sql"][i]) for row in ROWS for i, ir in enumerate(row["ir"])]
