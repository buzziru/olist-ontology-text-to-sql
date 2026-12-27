"""평가셋 파일을 문항과 다중 턴의 턴으로 읽는다."""

import json
from pathlib import Path
from typing import Any

type Row = dict[str, Any]


def read_sets(folder: Path) -> dict[str, list[Row]]:
    return {
        path.stem: [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        for path in sorted(folder.glob("*.jsonl"))
    }


def turns(dialogs: list[Row]) -> list[Row]:
    """턴마다 `MD01-2` 꼴의 id를 붙인다. 첫 질문이 1이다."""
    return [
        {"id": f"{dialog['id']}-{number}", "needs": [], **turn}
        for dialog in dialogs for number, turn in enumerate(dialog["turns"], start=2)
    ]


def eval_rows(folder: Path) -> list[tuple[str, Row]]:
    """`folder`의 문항과 `dialogs/`의 턴을 읽어, 온 파일의 이름과 함께 낸다."""
    dialogs = read_sets(folder / "dialogs")
    return [
        *((name, row) for name, rows in read_sets(folder).items() for row in rows),
        *((f"dialogs/{name}", turn) for name, rows in dialogs.items() for turn in turns(rows)),
    ]
