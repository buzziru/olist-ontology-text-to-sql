"""웹 화면에 저장한 예시 답이 지금 서버가 보내는 형식인지."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest
from rule_sql import LOADED
from scripted import Scripted

from text_to_sql.config import DB_PATH
from text_to_sql.screen import messages
from text_to_sql.service import Service

SAVED = Path(__file__).parents[1] / "web" / "src" / "examples" / "saved.json"
EXAMPLES: list[dict[str, Any]] = json.loads(SAVED.read_text())


def shapes(screen: list[dict[str, Any]]) -> Iterator[tuple[str, list[str]]]:
    for part in screen[0]["createSurface"]["components"]:
        yield part["component"], sorted(part)


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda example: example["question"])
def test_saved_answer_has_the_shape_the_server_sends_now(example: dict[str, Any]) -> None:
    screen = example["reply"]["screen"]
    irs = [part["code"] for part in screen[0]["createSurface"]["components"] if part.get("language") == "JSON"]
    if not irs:
        pytest.skip("IR이 없는 답이다")
    answer = json.dumps({"kind": "answer", "ir": json.loads(irs[0])})
    with duckdb.connect(DB_PATH, read_only=True) as connection:
        service = Service(connection, LOADED, Scripted(answer, answer), b"key")
        redrawn = messages(service.react(example["question"], None).reaction, "s")
    assert list(shapes(screen)) == list(shapes(redrawn))
