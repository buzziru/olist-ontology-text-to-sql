"""웹 화면에 저장한 예시 답이 지금 코드의 답과 같은지."""

import json
from typing import Any

import duckdb
import pytest
from redraw_examples import redrawn
from rule_sql import LOADED
from save_examples import SAVED

from text_to_sql.config import DB_PATH

EXAMPLES: list[dict[str, Any]] = json.loads(SAVED.read_text())


def rounded(components: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return json.loads(json.dumps(components), parse_float=lambda text: round(float(text), 8))


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda example: example["question"])
def test_saved_answer_is_what_the_code_answers_now(example: dict[str, Any]) -> None:
    with duckdb.connect(DB_PATH, read_only=True) as connection:
        now = redrawn(example, connection, LOADED)
    saved = example["reply"]["screen"][0]["createSurface"]["components"]
    assert rounded(saved) == rounded(now), "scripts/redraw_examples.py로 예시 답을 다시 그린다"
