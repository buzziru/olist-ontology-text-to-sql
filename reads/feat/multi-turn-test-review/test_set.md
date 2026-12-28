# 테스트용 다중 턴 평가셋 점검 (MT05-3 제외, 24턴)

의심 4턴: MT02-2(뜻, 약함), MT03-2, MT07-3, MT08-3(이어받기를 IR에 적는 꼴). 정답의 행과 값이 틀린 턴은 찾지 못했다. 고칠지는 메인 판단.

## 1. 빈 값
어긋난 턴을 찾지 못했다(기준 `src/text_to_sql/catalog.py:43-44`).
- MT05-2: 구간이라 도착한 날짜가 없는 주문이 빠진다. note와 SQL(`k < 4`)이 같다. `eval/dialogs/test.jsonl:5`
- MT03-2, MT08-4: 카테고리로 나누라고만 했고 '카테고리 없음'을 남긴다. `eval/dialogs/test.jsonl:3`, `:8`

## 2. 표시(display)
빠진 턴을 찾지 못했다(`eval/CLAUDE.md:81`). 후속 질문의 퍼센트는 MT09-3의 조건, MT07-2의 조건, MT05-3(제외)뿐이다. MT05-2의 "평균 며칠"은 지표의 원래 단위(일)라 문제없다고 봤다.

## 3. 열
빠지거나 더 든 지표를 찾지 못했다.
- 참고(채점 영향 없음): MT06-4 "리뷰 수도 같이"는 정답이 평균 리뷰 점수와 리뷰 수만 둔다. 앞의 매출·주문 수까지 붙여 읽어도 열이 더 있는 답은 맞다(`eval/CLAUDE.md:72`). `eval/dialogs/test.jsonl:6`

## 4. 이어받기
기간, 조건, 개수에서 정답 IR과 정답 SQL이 서로 다른 것을 이어받는 턴은 찾지 못했다. 아래 셋은 앞 결과의 대상 여럿을 이어받으면서 `from_result`를 쓰지 않고 다시 계산한다. 규칙은 "앞 결과의 대상을 여럿 이어받는 정답 IR은 `from_result`로 적고"(`eval/CLAUDE.md:62`)이다. 실행 결과 채점에는 영향이 없다. IR 일치(`eval/CLAUDE.md:77`)에서는 LLM이 `from_result`를 쓰면 다르게 나온다.

- **MT03-2** `eval/dialogs/test.jsonl:3`
  - 질문: "카테고리 10개는 그대로 두고 … 순서도 아까 그대로"
  - 정답: IR은 `from_result` 없이 `product_amount`(hidden) 정렬과 `limit 10`으로 다시 뽑는다. SQL도 CTE `c`로 다시 뽑는다. 사진 조건은 숨긴 지표에 걸지 않아 10개는 같다.
- **MT07-3** `eval/dialogs/test.jsonl:7`
  - 질문: "여기서 배송 완료 주문이 200건 이상인 곳만 추려서"
  - 정답: note는 "누적 비중 50% 이하인 판매자를 다시 구하지 않고 이어받아"인데 IR은 `cumulative_share` 차원과 `having half = A`로 다시 구한다. note와 IR의 글자가 어긋난다. 2턴 결과에 판매자 열이 있어 `from_result turn 2`를 쓸 자리다.
  - MT07-2의 재계산은 첫 결과에 판매자 열이 없어(D52는 순번만, `eval/dev.jsonl:46`) 해당하지 않는다.
- **MT08-3** `eval/dialogs/test.jsonl:8`
  - 질문: "이 주들에서"
  - 정답: IR은 숨긴 `customer_count`와 `having >= 500`으로 주를 다시 고른다. 기간이 같아 주 목록은 같다.

참고: MT06-2도 "이 10곳"을 `limit 10`으로 다시 뽑는다. 전체 합계(`totals: all`)를 지켜야 해서 `from_result`를 쓸 수 없는 경우로 판단했다(내 추론). `eval/dialogs/test.jsonl:6`
확인하지 못한 것: 위 셋을 `from_result`로 바꾼 IR이 컴파일되고 결과가 같은지는 돌리지 않았다.

## 5. 뜻
- **MT02-2**(약함) `eval/dialogs/test.jsonl:2`
  - 질문: "상품 매출 기준으로. 판매자별 상품 매출이랑 주문 수를 …"
  - 정답: note "2017년과 상위 20곳을 이어받는다", IR `limit 20`.
  - 뜻 A(정답): 되물음에 대한 답이라 첫 질문의 상위 20곳을 유지한다. 뜻 B: "판매자별"을 전체 판매자로 읽는다. B면 행 수가 20에서 2017년 판매자 전체로 늘어난다(값은 같음).
  - 첫 질문이 20곳을 말해(`eval/dev.jsonl:36`) A가 자연스럽다고 본다(내 판단).

그 밖에 행이나 값이 달라지는 두 뜻은 찾지 못했다. MT08-3의 "주문 금액"은 `order_total_amount`의 별칭이라 하나로 읽힌다(`ontology/metrics/order_total_amount.yaml:4-5`). MT05-2의 "오래 걸린 구간부터"는 정렬 기준이 차원(구간)이라 행 순서를 채점하지 않는다(`eval/CLAUDE.md:73`).

## 문제 없는 턴
MT01-2, MT01-3, MT02-3, MT02-4, MT03-3, MT04-2, MT04-3, MT04-4, MT05-2, MT06-2, MT06-3, MT06-4, MT07-2, MT08-2, MT08-4, MT09-2, MT09-3, MT10-2, MT10-3, MT10-4
