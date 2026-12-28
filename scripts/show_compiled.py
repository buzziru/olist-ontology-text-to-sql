"""IR을 컴파일한 SQL과 결과, 안내를 보인다.

    uv run python scripts/show_compiled.py <문항이나 턴의 id> ...              # 정답 IR과 정답 SQL의 결과까지 나란히
    uv run python scripts/show_compiled.py --ir <파일> [--after <문항이나 턴의 id>]  # 평가셋에 없는 IR

`--ir`의 파일에는 IR 하나나 IR의 목록을 JSON으로 적는다. `--after`를 주면 그 질문에 이어지는 질문의 IR로 보고
`from_result`를 푼다.
"""

import argparse
import json
from pathlib import Path

import duckdb
from eval_rows import Row, eval_rows, gold_ir

from text_to_sql.aggregate import DIALECT
from text_to_sql.compiler import compile_ir
from text_to_sql.config import DB_PATH, PROJECT_ROOT
from text_to_sql.ir import IR
from text_to_sql.ontology import Ontology, load_ontology
from text_to_sql.response import Answer, response_problems

SHOWN_ROWS = 6


def show_gold(row: Row, ontology: Ontology, con: duckdb.DuckDBPyConnection) -> None:
    for raw, sql in zip(row["ir"], row["sql"], strict=True):
        print(f"== {row['id']} {json.dumps(raw, ensure_ascii=False)}")
        print(f"-- 정답 SQL\n{sql}")
        print("정답:", con.sql(sql).fetchall()[:SHOWN_ROWS])
        show(gold_ir(raw, row.get("before", []), ontology), ontology, con)


def show_written(raws: list[Row], before: list[Row], ontology: Ontology, con: duckdb.DuckDBPyConnection) -> None:
    """검증에 걸린 IR은 컴파일하지 않고 LLM에 알리는 까닭을 보인다."""
    for raw in raws:
        print(f"== {json.dumps(raw, ensure_ascii=False)}")
        try:
            ir = gold_ir(raw, before, ontology)
        except ValueError as error:
            print(f"걸린 것: {error}")
            continue
        if problems := response_problems(Answer(kind="answer", ir=ir), ontology):
            print("\n".join(f"걸린 것: {problem}" for problem in problems))
        else:
            show(ir, ontology, con)


def show(ir: IR, ontology: Ontology, con: duckdb.DuckDBPyConnection) -> None:
    result = compile_ir(ir, ontology)
    compiled = result.sql()
    print(f"-- 컴파일한 SQL\n{compiled}")
    columns, rows = result.shown(con.sql(compiled).fetchall())
    print("열:", ", ".join(columns))
    print(f"컴파일({len(rows)}행):", rows[:SHOWN_ROWS])
    print("기준:", ", ".join(result.basis))
    print("조건:", " / ".join(result.conditions))
    print("안내:", " / ".join(result.notes))
    for item in result.left_out:
        [(count,)] = con.sql(item.query.sql(dialect=DIALECT)).fetchall()
        if count:
            print(f"{item.column}: {item.caption(count)}")
    for empty in result.without_values:
        count = con.sql(empty.query.sql(dialect=DIALECT)).fetchall()
        period = "비교 기간" if empty.change else "지금 기간"
        print(f"{empty.column}, {empty.name}, {period}: {empty.label}({empty.per}):", count)


def main(ids: list[str], written: Path | None, after: str | None) -> None:
    ontology = load_ontology()
    rows = {row["id"]: row for _, row in eval_rows(PROJECT_ROOT / "eval")}
    if unknown := {*ids, *([after] if after else [])} - rows.keys():
        raise SystemExit(f"없는 문항: {', '.join(sorted(unknown))}")
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        for id_ in ids:
            show_gold(rows[id_], ontology, con)
        if written:
            raws = json.loads(written.read_text(encoding="utf-8"))
            before = [*rows[after].get("before", []), rows[after]] if after else []
            show_written(raws if isinstance(raws, list) else [raws], before, ontology, con)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--ir", type=Path)
    parser.add_argument("--after")
    args = parser.parse_args()
    main(args.ids, args.ir, args.after)
