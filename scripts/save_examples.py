"""예시 질문의 답을 서버에서 받아 `web/src/examples/saved.json`에 적는다.

사용법: uv run python scripts/save_examples.py <서버 주소>
이어 묻기에 쓰는 `dialog`는 받은 서버에서만 통하므로, 배포할 파일은 배포한 서버에서 받는다.
"""

import json
import sys
from pathlib import Path

import httpx2

SAVED = Path(__file__).parents[1] / "web" / "src" / "examples" / "saved.json"
QUESTIONS = [
    "2017년 월별 주문 수는?",
    "2017년 상품 매출 상위 10개 상품 카테고리는?",
    "배송이 늦은 주문과 제때 도착한 주문의 평균 리뷰 점수를 비교해줘",
    "배송 지연율이 높은 고객 지역 10곳은?",
    "첫 구매부터 네 번째 구매까지, 다음 구매로 넘어간 고객 비율을 차수별로 보여줘",
    "결제 수단별 결제 금액은?",
    "2017년 상반기 대비 2018년 상반기 상품 매출 증감을 카테고리별로 보여줘",
    "첫 구매월별 재구매율에 대한 코호트를 보여줘",
    "단골 고객은 몇 명이야?",
]


def main(server: str) -> None:
    examples: list[dict[str, object]] = []
    for question in QUESTIONS:
        reply = httpx2.post(f"{server}/questions", json={"question": question}, timeout=120).raise_for_status().json()
        if reply["kind"] == "failed":
            raise SystemExit(f"{question}: {reply['message']}")
        kept = {name: reply[name] for name in ("kind", "dialog", "screen")}
        examples.append({"question": question, "reply": kept})
        print(question, reply["kind"])
    SAVED.write_text(json.dumps(examples, ensure_ascii=False, indent=1) + "\n")


if __name__ == "__main__":
    main(sys.argv[1].rstrip("/"))
