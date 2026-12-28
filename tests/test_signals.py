import json
import os
import subprocess
from pathlib import Path
from typing import Any, NamedTuple

import pytest

SIGNALS = Path(__file__).parents[1] / ".claude/harness/scripts/signals.mjs"


def entry(kind: str, hour: int, task: str = "feat/a", **parts: object) -> dict[str, Any]:
    return {"kind": kind, "at": f"2026-01-01T{hour:02}:00:00.000Z", "task": task, **parts}


def signals(command: str, entries: list[dict[str, Any]], folder: Path) -> str:
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    path = folder / ".git/solo-harness/queue.jsonl"
    path.parent.mkdir()
    path.write_text("".join(json.dumps(item) + "\n" for item in entries), encoding="utf-8")
    return subprocess.run(
        ["node", str(SIGNALS), command], env={**os.environ, "CLAUDE_PROJECT_DIR": str(folder)},
        capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout


def test_log_shows_rounds_and_prs_after_the_last_retro_in_order(tmp_path: Path) -> None:
    out = signals("log", [
        entry("round", 1, n=1, counts=[9, 9]), entry("retro", 2),
        entry("round", 3, n=2, counts=[3, 1]), entry("eval-start", 4), entry("pr", 5, harness=False),
        entry("round", 6, n=3),
    ], tmp_path)
    rows = [line.split("\t")[2:] for line in out.splitlines()[1:]]
    assert rows == [["r2", "3", "1"], ["PR", "-", "-"], ["r3", "?", "?"]]


class Opened(NamedTuple):
    tasks: str
    due: bool


@pytest.mark.parametrize("case", [Opened("abcde", True), Opened("abcdd", False)], ids=["five_tasks", "reopened"])
def test_retro_is_due_after_five_tasks(case: Opened, tmp_path: Path) -> None:
    done = [entry("pr", 1, "feat/before", harness=False), entry("retro", 2)]
    opened = [entry("pr", 3, f"feat/{task}", harness=False) for task in case.tasks]
    skipped = entry("pr", 4, "feat/harness", harness=True)
    assert ("작업 PR이 5개 쌓였다" in signals("session", [*done, *opened, skipped], tmp_path)) is case.due
