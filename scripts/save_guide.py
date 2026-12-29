"""물어볼 수 있는 지표와 기준을 온톨로지와 DB에서 뽑아 `web/src/guide/guide.json`에 적는다.

사용법: uv run python scripts/save_guide.py
LLM은 부르지 않는다. 온톨로지나 DB의 값을 바꾼 뒤 다시 돌린다.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import duckdb

from text_to_sql.aggregate import DIALECT
from text_to_sql.compiler import compile_ir
from text_to_sql.config import DB_PATH
from text_to_sql.ir import IR
from text_to_sql.ontology import GrainAlias, NumberDimension, Ontology, ParameterAlias, TimeDimension, load_ontology
from text_to_sql.validate import validate

SAVED = Path(__file__).parents[1] / "web" / "src" / "guide" / "guide.json"
QUESTIONS = 3
VALUES = 4


@dataclass(frozen=True)
class Card:
    """`metrics`와 `dimensions`는 보일 순서로 적는다. 앞의 것이 질문에 먼저 쓰인다."""

    title: str
    metrics: list[str]
    dimensions: list[str]


CARDS = [
    Card(
        "매출과 결제",
        [
            "product_amount", "payment_amount", "average_order_value", "order_total_amount", "freight_amount",
            "payment_count",
        ],
        ["purchase_date", "product_category", "payment_type", "customer_state", "payment_installments"],
    ),
    Card(
        "배송",
        [
            "late_delivery_rate", "average_delivery_days", "average_delay_days", "late_order_count",
            "average_distance_km",
        ],
        [
            "purchase_date", "customer_state", "seller_state", "same_state_shipping", "delivered_date",
            "estimated_date", "carrier_date",
        ],
    ),
]


class Guide:
    def __init__(self, ontology: Ontology, con: duckdb.DuckDBPyConnection) -> None:
        self._ontology = ontology
        self._con = con

    def cards(self) -> list[dict[str, object]]:
        return [
            {
                "title": card.title,
                "metrics": [self._metric(metric, card) for metric in card.metrics],
                "dimensions": [self._dimension(dimension, card) for dimension in card.dimensions],
            }
            for card in CARDS
        ]

    def size(self) -> dict[str, object]:
        """배송된 주문의 기간과 주문, 고객, 판매자의 수."""
        months = [row[0] for row in self._rows("order_count", "purchase_date")]
        return {
            "from": f"{min(months):%Y-%m}",
            "to": f"{max(months):%Y-%m}",
            "counts": [
                {"name": name, "value": self._rows(metric)[0][0]}
                for name, metric in [("주문", "order_count"), ("고객", "customer_count"), ("판매자", "seller_count")]
            ],
        }

    def _metric(self, metric: str, card: Card) -> dict[str, object]:
        paired = [dimension for dimension in card.dimensions if self._ir(metric, dimension)]
        return {
            "name": self._name(self._ontology.metrics[metric].aliases),
            "meaning": readable(self._ontology.metrics[metric].description or ""),
            "questions": [self._question(metric, dimension) for dimension in paired[:QUESTIONS]],
        }

    def _dimension(self, dimension: str, card: Card) -> dict[str, object]:
        paired = [metric for metric in card.metrics if self._ir(metric, dimension)]
        return {
            "name": self._name(self._ontology.dimensions[dimension].aliases),
            "meaning": self._values(paired[0], dimension),
            "questions": [self._question(metric, dimension) for metric in paired[:QUESTIONS]],
        }

    def _values(self, metric: str, dimension: str) -> str:
        """기간과 수는 처음과 끝을, 나머지는 주문이 많은 값부터 보인다."""
        rows = self._rows("order_count" if self._ir("order_count", dimension) else metric, dimension)
        found = self._ontology.dimensions[dimension]
        values = [row[0] for row in sorted(rows, key=lambda row: row[1] or 0, reverse=True) if row[0] is not None]
        if isinstance(found, TimeDimension):
            return f"{min(values):%Y-%m}부터 {max(values):%Y-%m}까지"
        if isinstance(found, NumberDimension):
            return f"{min(values)}부터 {max(values)}까지"
        shown = ", ".join(map(str, values[:VALUES]))
        return shown if len(values) <= VALUES else f"{shown} 등 {len(values)}가지"

    def _question(self, metric: str, dimension: str) -> str:
        said = spoken(self._name(self._ontology.metrics[metric].aliases))
        return f"{spoken(self._grouped_by(dimension))}별 {said}{object_particle(said)} 보여줘"

    def _grouped_by(self, dimension: str) -> str:
        aliases = self._ontology.dimensions[dimension].aliases
        months = [alias.text for alias in aliases if not isinstance(alias, str) and getattr(alias, "grain", "") == "month"]
        return months[0] if months else self._name(aliases)

    @staticmethod
    def _name(aliases: Sequence[str | GrainAlias | ParameterAlias]) -> str:
        """첫 별칭. `고객 주(State)`처럼 괄호로 끝나면 `고객 주별`이 주마다로 읽히지 않게 마지막 별칭(`고객 지역`)을 쓴다."""
        names = [alias if isinstance(alias, str) else alias.text for alias in aliases]
        return names[-1] if names[0].endswith(")") else names[0]

    def _ir(self, metric: str, dimension: str | None = None) -> IR | None:
        """검증을 지나지 못하면 `None`이다."""
        by: list[dict[str, str]] = []
        if dimension is not None:
            is_time = isinstance(self._ontology.dimensions[dimension], TimeDimension)
            by = [{"id": dimension, "grain": "month"} if is_time else {"id": dimension}]
        ir = IR.model_validate({"metrics": [{"id": metric}], "dimensions": by})
        problems = validate(ir, self._ontology)
        return None if problems.missing or problems.rejected else ir

    def _rows(self, metric: str, dimension: str | None = None) -> list[tuple]:
        ir = self._ir(metric, dimension)
        if ir is None:
            raise ValueError(f"{metric}과 {dimension}은 함께 조회하지 못한다")
        return self._con.execute(compile_ir(ir, self._ontology).query.sql(DIALECT)).fetchall()


def readable(description: str) -> str:
    """설명에 든 id를 뺀다."""
    return re.sub(r"\([a-z_]+\)", "", description).strip()


def spoken(name: str) -> str:
    """`고객 주(State)`에서 괄호를 뺀다."""
    return re.sub(r"\([^)]*\)", "", name)


def object_particle(word: str) -> str:
    """받침이 있으면 `을`이다."""
    last = ord(word[-1]) - ord("가")
    return "을" if 0 <= last <= ord("힣") - ord("가") and last % 28 else "를"


def make() -> dict[str, object]:
    with duckdb.connect(DB_PATH, read_only=True) as con:
        guide = Guide(load_ontology(), con)
        return {"size": guide.size(), "cards": guide.cards()}


if __name__ == "__main__":
    SAVED.parent.mkdir(exist_ok=True)
    SAVED.write_text(json.dumps(make(), ensure_ascii=False, indent=1) + "\n")
