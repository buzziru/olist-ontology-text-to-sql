import json
import os
import subprocess
from pathlib import Path
from typing import Any, NamedTuple

import pytest

SIGNALS = Path(__file__).parents[1] / ".claude/harness/scripts/signals.mjs"


def at(hour: int) -> str:
    return f"2026-01-01T{hour:02}:00:00.000Z"


def opened(hour: int, start: int | None) -> dict[str, Any]:
    return {"kind": "pr", "at": at(hour), "task": "feat/a", "start": None if start is None else at(start),
            "harness": False}


def round_(hour: int, number: int, must: int) -> dict[str, Any]:
    return {"kind": "round", "at": at(hour), "task": "feat/a", "n": number, "counts": [must, 0]}


class Queue(NamedTuple):
    entries: list[dict[str, Any]]
    musts: list[str]


@pytest.mark.parametrize("queue", [
    Queue([round_(1, 1, 3), opened(2, 0), round_(4, 2, 1), opened(5, 3)], ["2026-01-01 3", "2026-01-01 1"]),
    Queue([round_(1, 1, 3), opened(2, 0), round_(3, 2, 2), round_(5, 3, 1), opened(6, 4)],
          ["2026-01-01 3,2", "2026-01-01 1"]),
    Queue([round_(1, 1, 3), opened(2, 0), round_(3, 2, 2), opened(4, 0)], ["2026-01-01 3,2"]),
    Queue([round_(1, 1, 3), opened(2, None), opened(3, None)], ["2026-01-01 3"]),
    Queue([round_(1, 1, 3), opened(2, 0), opened(5, 4)], ["2026-01-01 3", "2026-01-01 -"]),
    Queue([round_(1, 1, 3), opened(2, 0), round_(3, 2, 2)], ["2026-01-01 3", "PR 기록 없음 2"]),
], ids=["same_name", "round_after_the_pr", "reopened_with_rounds", "reopened", "new_pr_without_rounds", "left_over"])
def test_rounds_are_counted_per_pr(queue: Queue, tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    path = tmp_path / ".git/solo-harness/queue.jsonl"
    path.parent.mkdir()
    path.write_text("".join(json.dumps(entry) + "\n" for entry in queue.entries), encoding="utf-8")
    result = subprocess.run(
        ["node", str(SIGNALS), "prs"], env={**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path)},
        capture_output=True, text=True, encoding="utf-8", check=True,
    )
    rows = [line.split("\t") for line in result.stdout.splitlines()[1:]]
    assert [f"{date} {must}" for date, _, must, _ in rows] == queue.musts
