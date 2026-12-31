"""웹 화면에 저장한 예시 답이 지금 코드의 답과 같은지."""

import base64
import json
from pathlib import Path
from typing import Any

import duckdb
import pytest
from rule_sql import LOADED
from scripted import Scripted

from text_to_sql.config import DB_PATH
from text_to_sql.screen import messages
from text_to_sql.service import local_service

SAVED = Path(__file__).parents[1] / "web" / "src" / "examples" / "saved.json"
EXAMPLES: list[dict[str, Any]] = json.loads(SAVED.read_text())


def parts(screen: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return json.loads(json.dumps(screen[0]["createSurface"]["components"]), parse_float=lambda text: round(float(text), 8))


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda example: example["question"])
def test_saved_answer_is_what_the_code_answers_now(example: dict[str, Any]) -> None:
    [said] = json.loads(base64.urlsafe_b64decode(example["reply"]["dialog"].partition(".")[0] + "=="))
    with duckdb.connect(DB_PATH, read_only=True) as connection:
        service = local_service(connection, LOADED, Scripted(said["text"], said["text"]), b"key")
        redrawn = messages(service.react(example["question"], None).reaction, "s")
    assert parts(example["reply"]["screen"]) == parts(redrawn), "scripts/redraw_examples.py로 예시 답을 다시 그린다"
