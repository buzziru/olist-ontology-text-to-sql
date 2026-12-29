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
        "주문",
        ["order_count", "order_item_count", "average_order_value"],
        ["purchase_date", "customer_state", "order_status", "purchase_number", "customer_city", "approved_date"],
    ),
    Card(
        "매출과 결제",
        [
            "product_amount", "payment_amount", "average_order_value", "order_total_amount", "freight_amount",
            "payment_count",
        ],
        [
            "purchase_date", "product_category", "payment_type", "customer_state", "payment_installments",
            "item_freight",
        ],
    ),
    Card(
        "고객",
        [
            "customer_count", "repeat_customer_rate", "repeat_rate_within", "repeat_customer_count",
            "median_days_to_second_purchase",
        ],
        [
            "first_purchase_date", "customer_state", "first_purchase_late", "rfm_segment", "customer_purchase_type",
            "first_purchase_review_score", "purchase_date_count", "recency_days", "rfm_monetary", "r_score", "f_score",
            "m_score", "last_purchase_date", "second_purchase_date", "customer",
        ],
    ),
    Card(
        "배송",
        [
            "late_delivery_rate", "average_delivery_days", "average_delay_days", "late_order_count",
            "average_distance_km",
        ],
        [
            "purchase_date", "customer_state", "seller_state", "shipping_distance", "same_state_shipping",
            "delivered_date", "estimated_date", "carrier_date", "shipping_limit_date",
        ],
    ),
    Card(
        "상품",
        ["order_item_count", "product_amount", "sold_product_count", "product_count"],
        ["product_category", "purchase_date", "item_price", "product", "product_photo_count", "product_weight"],
    ),
    Card(
        "판매자",
        ["seller_count", "product_amount", "order_count"],
        ["seller_state", "purchase_date", "seller", "seller_first_sale_date", "seller_city", "seller_longest_streak"],
    ),
    Card(
        "리뷰",
        ["average_review_score", "review_count", "average_answer_hours"],
        [
            "late_delivery_status", "review_created_date", "product_category", "review_record_score", "review_score",
            "review_answered_date",
        ],
    ),
]

OMITTED = {
    "delivery_recorded_order_count": "배송 지연율의 분모로만 쓴다",
    "observable_customer_count": "N일 내 재구매율의 분모로만 쓴다",
    "repeat_customer_count_within": "N일 내 재구매율의 분자로만 쓴다",
    "order": "주문을 하나씩 늘어놓는 기준이라 지표를 나눠 보는 데 쓰지 않는다",
}

BANDS = {
    "item_freight": ([10, 20, 40], "헤알"),
    "item_price": ([50, 100, 200], "헤알"),
    "product_weight": ([500, 2000, 10000], "g"),
    "recency_days": ([90, 180, 365], "일"),
    "rfm_monetary": ([50, 100, 200], "헤알"),
    "shipping_distance": ([100, 500, 1000], "km"),
}
"""값이 이어지는 차원은 질문에 구간의 경계를 적는다."""

RANKED = {
    "customer": "10명을",
    "customer_city": "10곳을",
    "product": "10개를",
    "seller": "10명을",
    "seller_city": "10곳을",
}
"""값이 많은 차원은 상위 10개를 묻는다."""

NAMED_BY_ID = {"customer", "product", "seller"}

_AMOUNTS = ["product_amount", "order_count"]
_RFM = ["customer_count", "product_amount", "average_order_value"]
METRICS_FOR = {
    **dict.fromkeys(RANKED, _AMOUNTS),
    **dict.fromkeys(["rfm_segment", "r_score", "f_score", "m_score", "rfm_monetary"], _RFM),
    "customer_purchase_type": ["customer_count", "average_order_value", "average_review_score"],
    "last_purchase_date": ["customer_count"],
    "order_status": ["order_count"],
    "purchase_date_count": ["customer_count", "product_amount"],
    "recency_days": ["customer_count"],
    "review_record_score": ["review_count"],
    "review_score": ["order_count", "average_delivery_days"],
    "second_purchase_date": ["repeat_customer_count"],
}
"""카드의 앞 지표로 물으면 답이 뻔하거나 뜻이 없는 차원과, 대신 물을 지표."""

DIMENSIONS_FOR = {"product_count": ["product_category", "product_photo_count"]}

DAYS = 90
"""N일을 정해야 하는 지표를 물을 때 쓰는 날 수."""

CANNOT = {
    "free_text": "고객이 쓴 리뷰 글의 내용. 점수와 건수는 물을 수 있습니다.",
    "product_size": "상품의 크기와 부피. 무게는 물을 수 있습니다.",
    "zip_code": "우편번호 단위의 지역. 주와 도시로 물을 수 있습니다.",
}

TABLES = {
    "fact_orders": ("주문", [1, 1]),
    "fact_order_items": ("주문 상품", [2, 1]),
    "fact_payments": ("결제", [2, 2]),
    "fact_reviews": ("리뷰", [2, 0]),
    "dim_customers": ("고객", [0, 1]),
    "customer_rfm": ("고객 RFM", [0, 0]),
    "dim_products": ("상품", [3, 0]),
    "dim_sellers": ("판매자", [3, 1]),
    "dim_locations": ("우편번호 위치", [0, 2]),
}
"""테이블의 이름과 관계 그림에서의 열과 행."""

OWNERS = {
    "order_id": "fact_orders",
    "customer_unique_id": "dim_customers",
    "product_id": "dim_products",
    "seller_id": "dim_sellers",
}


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
        """배송 완료 주문을 구매한 기간과 주문, 고객, 판매자의 수."""
        months = [row[0] for row in self._rows("order_count", "purchase_date")]
        return {
            "from": f"{min(months):%Y-%m}",
            "to": f"{max(months):%Y-%m}",
            "counts": [
                {"name": name, "value": self._rows(metric)[0][0]}
                for name, metric in [("주문", "order_count"), ("고객", "customer_count"), ("판매자", "seller_count")]
            ],
        }

    def cannot(self) -> list[str]:
        if unknown := CANNOT.keys() - self._ontology.excluded_columns.keys():
            raise ValueError(f"excluded_columns.yaml에 없다: {sorted(unknown)}")
        return list(CANNOT.values())

    def tables(self) -> list[dict[str, object]]:
        """테이블마다 행 수와, 키로 이어지는 테이블."""
        found = self._con.execute(
            "SELECT table_name, list(column_name) FROM duckdb_columns() WHERE schema_name = 'gold' GROUP BY 1"
        ).fetchall()
        columns = dict(found)
        if columns.keys() != TABLES.keys():
            raise ValueError(f"TABLES와 gold가 다르다: {sorted(columns.keys() ^ TABLES.keys())}")
        return [
            {
                "id": table,
                "name": name,
                "at": at,
                "rows": self._con.table(f"gold.{table}").aggregate("count(*)").fetchall()[0][0],
                "links": sorted(self._links(table, columns[table])),
            }
            for table, (name, at) in TABLES.items()
        ]

    @staticmethod
    def _links(table: str, columns: list[str]) -> set[str]:
        """주문에 딸린 테이블의 고객 id는 주문의 것을 옮긴 값이라 주문으로만 잇는다."""
        owners = {owner for key, owner in OWNERS.items() if key in columns and owner != table}
        return owners - {"dim_customers"} if "fact_orders" in owners else owners

    def _metric(self, metric: str, card: Card) -> dict[str, object]:
        allowed = DIMENSIONS_FOR.get(metric, card.dimensions)
        paired = [name for name in allowed if metric in METRICS_FOR.get(name, [metric]) and self._ir(metric, name)]
        paired = [name for name in paired if name not in RANKED]
        return {
            "name": self._name(self._ontology.metrics[metric].aliases),
            "meaning": readable(self._ontology.metrics[metric].description or ""),
            "questions": [self._question(metric, dimension) for dimension in paired[:QUESTIONS]],
        }

    def _dimension(self, dimension: str, card: Card) -> dict[str, object]:
        paired = [name for name in METRICS_FOR.get(dimension, card.metrics) if self._ir(name, dimension)]
        return {
            "name": self._name(self._ontology.dimensions[dimension].aliases),
            "meaning": self._values(dimension),
            "questions": [self._question(metric, dimension) for metric in paired[:QUESTIONS]],
        }

    def _values(self, dimension: str) -> str:
        """기간과 수는 처음과 끝을, 나머지는 주문이 많은 값부터 보인다. 값이 없는 것은 세지 않는다."""
        rows = self._rows("order_count", dimension, banded=False)
        found = self._ontology.dimensions[dimension]
        blank = {None, *self._ontology.null_labels(dimension)}
        values = [row[0] for row in sorted(rows, key=lambda row: row[-1] or 0, reverse=True) if row[0] not in blank]
        if isinstance(found, TimeDimension):
            return f"{min(values):%Y-%m}부터 {max(values):%Y-%m}까지"
        if isinstance(found, NumberDimension):
            numbers = [value for value in values if not isinstance(value, str)]
            unit = BANDS[dimension][1] if dimension in BANDS else ""
            return f"{min(numbers):,.0f}{unit}부터 {max(numbers):,.0f}{unit}까지"
        if dimension in NAMED_BY_ID:
            return f"{len(values):,}가지. 결과에는 이름 대신 id로 나온다."
        shown = ", ".join(map(str, values[:VALUES]))
        return shown if len(values) <= VALUES else f"{shown} 등 {len(values):,}가지"

    def _question(self, metric: str, dimension: str) -> str:
        said = spoken(self._name(self._ontology.metrics[metric].aliases)).replace("N일", f"{DAYS}일")
        name = spoken(self._grouped_by(dimension))
        if dimension in RANKED:
            return f"{said} 상위 {name} {RANKED[dimension]} 보여줘"
        if dimension in BANDS:
            edges, unit = BANDS[dimension]
            at = ", ".join(f"{edge}{unit}" for edge in edges)
            return f"{name}{object_particle(name)} {at}에서 나눈 구간별 {said}{object_particle(said)} 보여줘"
        return f"{name}별 {said}{object_particle(said)} 보여줘"

    def _grouped_by(self, dimension: str) -> str:
        aliases = self._ontology.dimensions[dimension].aliases
        months = [alias.text for alias in aliases if not isinstance(alias, str) and getattr(alias, "grain", "") == "month"]
        return months[0] if months else self._name(aliases)

    @staticmethod
    def _name(aliases: Sequence[str | GrainAlias | ParameterAlias]) -> str:
        """첫 별칭. `고객 주(State)`처럼 괄호로 끝나면 `고객 주별`이 주마다로 읽히지 않게 마지막 별칭(`고객 지역`)을 쓴다."""
        names = [alias if isinstance(alias, str) else alias.text for alias in aliases]
        return names[-1] if names[0].endswith(")") else names[0]

    def _ir(self, metric: str, dimension: str | None = None, banded: bool = True) -> IR | None:
        """검증을 지나지 못하면 `None`이다."""
        measured: dict[str, object] = {"id": metric}
        if self._ontology.metric_parameters(metric):
            measured["params"] = {"days": DAYS}
        if dimension == "order_status":
            measured["orders"] = "all"
        by: dict[str, object] = {"id": dimension}
        if dimension is not None and isinstance(self._ontology.dimensions[dimension], TimeDimension):
            by["grain"] = "month"
        if banded and dimension in BANDS:
            by["bins"] = BANDS[dimension][0]
        ir = IR.model_validate({"metrics": [measured], "dimensions": [by] if dimension else []})
        problems = validate(ir, self._ontology)
        return None if problems.missing or problems.rejected else ir

    def _rows(self, metric: str, dimension: str | None = None, banded: bool = True) -> list[tuple]:
        ir = self._ir(metric, dimension, banded)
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
        return {"size": guide.size(), "cards": guide.cards(), "cannot": guide.cannot(), "tables": guide.tables()}


if __name__ == "__main__":
    SAVED.parent.mkdir(exist_ok=True)
    SAVED.write_text(json.dumps(make(), ensure_ascii=False, indent=1) + "\n")
