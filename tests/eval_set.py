from pathlib import Path
from typing import Any, NamedTuple

from eval_rows import eval_rows, gold_ir, read_sets

from text_to_sql.ir import IR
from text_to_sql.ontology import Ontology

type Item = dict[str, Any]
type Rows = list[tuple[Any, ...]]


class Pair(NamedTuple):
    id: str
    position: int
    ir: Item
    sql: str
    before: list[Item]

    def model(self, ontology: Ontology) -> IR:
        return gold_ir(self.ir, self.before, ontology)


EVAL = Path(__file__).resolve().parent.parent / "eval"
SETS = read_sets(EVAL)
CORRECTIONS = {name: rows for name, rows in read_sets(EVAL / "dialogs").items() if name.endswith("_correction")}
DIALOGS = {name: rows for name, rows in read_sets(EVAL / "dialogs").items() if name not in CORRECTIONS}
QUESTIONS = [row for rows in SETS.values() for row in rows]
ROWS = [row for _, row in eval_rows(EVAL)]
PAIRS = [Pair(row["id"], i, ir, row["sql"][i], row.get("before", [])) for row in ROWS for i, ir in enumerate(row["ir"])]
