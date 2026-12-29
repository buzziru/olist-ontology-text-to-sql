"""안내 화면의 지표와 기준이 지금 온톨로지, DB와 맞는지 본다."""

import json

import pytest
from save_guide import CARDS, OMITTED, SAVED, make, object_particle, spoken

from text_to_sql.ontology import load_ontology


def test_saved_guide_is_current() -> None:
    assert json.loads(SAVED.read_text()) == make(), "uv run python scripts/save_guide.py를 다시 돌린다"


def test_cards_hold_every_metric_and_dimension() -> None:
    ontology = load_ontology()
    shown = {name for card in CARDS for name in [*card.metrics, *card.dimensions]}
    assert not shown & OMITTED.keys()
    assert shown | OMITTED.keys() == ontology.metrics.keys() | ontology.dimensions.keys()


def test_every_item_has_a_question() -> None:
    items = [item for card in json.loads(SAVED.read_text())["cards"] for item in [*card["metrics"], *card["dimensions"]]]
    assert [item["name"] for item in items if not item["questions"]] == []


@pytest.mark.parametrize(("word", "particle"), [("상품 매출", "을"), ("평균 배송 일수", "를"), ("결제 금액", "을")])
def test_object_particle(word: str, particle: str) -> None:
    assert object_particle(word) == particle


def test_spoken_drops_parentheses() -> None:
    assert spoken("같은 주(State) 판매 여부") == "같은 주 판매 여부"
