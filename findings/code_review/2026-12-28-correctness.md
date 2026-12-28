# src/ 코드 리뷰: 정확성 (2026-12-28)

대상은 `feat/table-shape`의 `5ae42ab`이고, 지시문은 `brief-2026-12-28-correctness.md`다. 지시문의 열세 파일을 처음부터 끝까지 읽었다. 호출 관계를 보려고 `values.py`, `ask.py`, `ontology.py`의 메서드 몇 개를 더 읽었다.

작업 중에 받은 기준을 따랐다. 정확성 지적에는 그 IR이 나오는 업무 질문을 한 문장 적었고, 질문을 적지 못했거나 흔하지 않은 거절은 끝에 한 줄씩 모았다. 고칠 방향은 기능을 넓히는 것보다 거절하거나 판단을 한 자리로 모으는 것을 먼저 적었다.

모든 지적은 코드를 읽어 따라간 것이다. SQL을 실행하지 못했으므로 "지금 나올 결과"는 코드 경로에서 뽑은 예측이다.

고칠 것은 많지 않다. 오류 없이 값이 틀리는 경로가 셋(1\~3번), 예외로 멈추는 경로가 하나(4번)다. 나머지는 `confirm`의 권고가 IR 검사와 어긋나는 것과, 같은 판단이 여러 자리에 있는 것이다.

| 우선순위 | 수 | 번호 |
| --- | --- | --- |
| 높음 | 3 | 1\~3 |
| 보통 | 3 | 4\~6 |
| 낮음 | 2 | 7\~8 |

## 높음

### 1. 앞 결과로 고른 날짜(`FromResult`)가 `change`의 비교 기간까지 좁힌다

- 기준: 1(정확성), 2(같은 판단이 여러 자리)
- 질문: (매출이 큰 달 세 개를 본 뒤) "그 달들은 전월보다 매출이 얼마나 늘었어?"
- 위치: `src/text_to_sql/ir.py:1028`, `src/text_to_sql/ir.py:1854`, `src/text_to_sql/validate.py:563`, `src/text_to_sql/confirm.py:267`, `src/text_to_sql/compiler.py:519`, `src/text_to_sql/compiler.py:1009`
- 문제(코드로 확인): `ResultFilter`는 값 없이 `op: in`인 `DimensionFilter`다. 날짜 조건을 가리는 네 자리가 모두 `value is None`을 "빈 값 조건이라 기간을 고르지 않는다"로 읽어서, 비교할 시간 차원에 건 `ResultFilter`가 검사를 통과한다. 컴파일러의 `_moved`는 `TimeRangeFilter`만 옮기므로 비교 기간의 집계에도 "앞 결과에 나온 달"이라는 조건이 그대로 걸린다. 전월이 앞 결과에 없으면 비교 값이 없고, 합과 개수 지표는 `_filled`가 0으로 채운다.
- 돌려 볼 IR: 질문 1을 먼저 답하고, 질문 2를 `dialog.resolve`로 붙여 컴파일한다.

```json
{"metrics": [{"id": "product_amount"}],
 "dimensions": [{"id": "purchase_date", "grain": "month"}],
 "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2019-01-01"}],
 "order_by": [{"by": "product_amount", "direction": "desc"}], "limit": {"n": 3}}
```

```json
{"metrics": [{"id": "product_amount", "name": "전월 대비 증감액",
              "calc": [{"type": "change", "time_dimension": "purchase_date", "shift": 1, "unit": "month", "output": "difference"}]}],
 "dimensions": [{"id": "purchase_date", "grain": "month"}],
 "filters": [{"kind": "from_result", "turn": 1, "column": "purchase_date"}]}
```

- 기대하는 결과: 세 달마다 그달 매출에서 전월 매출을 뺀 값.
- 지금 나올 결과: 전월이 세 달 안에 없는 행은 전월 값이 0이라 증감액이 그달 매출 전체로 나온다. `output`이 `previous`면 0, `pct_change`면 빈 값이다. 오류는 없다.
- 같은 원인(코드로 확인): `moving_average`는 연속한 `n`달이 모두 앞 결과에 있을 때만 값이 나오고 나머지는 빈다(`compiler.py:841`, `857`). `confirm._dated`는 이 조건을 날짜 조건으로 보지 않아 `split_by`로 날짜를 바꾼 지표를 되짚지 않는다.
- 고칠 방향: 거절한다. `DimensionFilter`에 "빈 값만 보는 조건인지"를 답하는 속성 하나(`op`가 `is_null`이나 `is_not_null`인지)를 두고 네 자리의 `value is None`을 그것으로 바꾼다. 그러면 `_check_change`가 이 IR을 "보일 행은 having으로 적는다"로 거절하고, LLM은 앞 결과에 보인 달을 `DimensionHaving`에 옮겨 적는다. 이동평균에도 같은 거절을 건다. 비교 기간의 집계에서만 조건을 빼는 방법은 기능을 넓히는 쪽이고 이동평균과 되짚기를 따로 고쳐야 해서 고르지 않았다.
- 영향: `ir.py`, `validate.py`, `confirm.py`, `dialog.py`의 `_GUIDE`(날짜 열을 이어받아 비교할 때의 안내 한 줄), `tests/test_ir.py`, `tests/test_confirm.py`, 다중 턴 테스트.

### 2. `spread.n`으로 열을 고른 결과를 이어받으면 표에 보인 행의 대상이 빠진다

- 기준: 1
- 질문: ("판매자별 주문 수를 주문이 많은 고객 주 3곳을 열로 보여줘" 뒤에) "그 판매자들은 모두 몇 곳이야?"
- 위치: `src/text_to_sql/compiler.py:406`, `src/text_to_sql/compiler.py:190`, `src/text_to_sql/aggregate.py:798`
- 문제(코드로 확인): `_results_before`는 펼친 결과에서 `__column`이 빈 행을 모두 뺀다. 열로 고르지 않은 값의 행이 여기에 든다. 그런데 `Compiled.shown`은 그 행의 행 차원값을 표의 행으로 남긴다(`ontology/CLAUDE.md`의 "열을 몇 개만 골라도 행은 모두 남긴다"). 그래서 `from_result`가 행 차원을 가리키면, 표에는 보였지만 고른 열에 값이 없는 대상이 빠진다. `FromResult`의 설명은 "결과에 나온 대상을 모두 고른다"다.
- 돌려 볼 IR:

```json
{"metrics": [{"id": "order_count"}],
 "dimensions": [{"id": "seller"}, {"id": "customer_state"}],
 "spread": {"dimension": "customer_state", "n": 3}}
```

```json
{"metrics": [{"id": "seller_count"}],
 "filters": [{"kind": "from_result", "turn": 1, "column": "seller"}]}
```

- 기대하는 결과: 질문 1의 표에 나온 행 수와 같은 판매자 수. 지금: 고른 고객 주 세 곳에 판 적이 있는 판매자만 센 더 작은 수.
- 고칠 방향: 판단을 한 자리로 모은다. "앞 결과에서 대상이 되는 행"을 `_results_before`와 `_in_result` 두 곳이 나눠 정하고 있다. 앞 결과의 CTE에는 `__column`을 남기고, `_in_result`에서 `condition.column`이 그 결과의 `spread.dimension`일 때만 `__column IS NOT NULL`을 건다.
- 영향: `compiler.py`, `aggregate.py`, 다중 턴 테스트.

### 3. 일부 차원으로 나누지 않은 지표(`split_by`의 `null`)의 누적이 결과 행의 빈자리만큼 작게 나온다

- 기준: 1
- 질문: "2017년 카테고리별 월 매출을 보여주고, 옆에 그 달까지의 전체 누적 매출도 놓아줘."
- 위치: `src/text_to_sql/compiler.py:909`, `src/text_to_sql/compiler.py:927`, `src/text_to_sql/ir.py:1861`
- 문제(코드로 확인): 창 함수는 지표 자신의 집계가 아니라 결합한 결과 행 위에서 돈다. `_window`는 `along`을 뺀 모든 결과 열로 구획을 나눈다. 지표를 카테고리로 나누지 않았어도 구획은 카테고리마다 생기고, 어떤 카테고리에 어느 달의 행이 없으면 그달의 전체 값이 그 카테고리의 누적에서 빠진다. `_check_calc`는 `along`이 나누지 않은 차원일 때만 거절한다.
- 돌려 볼 IR:

```json
{"metrics": [{"id": "product_amount"},
             {"id": "product_amount", "name": "전체 누적 매출", "split_by": {"product_category": null},
              "calc": [{"type": "running_total", "along": "purchase_date"}]}],
 "dimensions": [{"id": "purchase_date", "grain": "month"}, {"id": "product_category"}],
 "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2017-01-01", "end": "2018-01-01"}]}
```

- 기대하는 결과: 같은 달의 모든 카테고리 행에서 `전체 누적 매출`이 같다. 지금: 앞 달에 판매가 없던 카테고리의 행은 그 달들의 전체 매출이 빠진 작은 값이 나온다. `moving_average`는 같은 까닭으로 값이 있어야 할 행이 빈다.
- 추측인 것: LLM이 이 질문을 이 IR로 적는 빈도는 모른다.
- 고칠 방향: 거절한다. `_check_calc`에서 나누지 않은 차원이 있는 지표의 `running_total`, `moving_average`, `step`을 모두 거절하고, 메시지에 그 차원을 `dimensions`에서 뺀 질문으로 나눠 묻게 한다. 지표의 집계 안에서 창 함수를 계산하게 넓히는 방법은 이 질문이 평가셋이나 역량 질문에 실제로 있을 때 본다.
- 영향: `ir.py`의 `_check_calc`와 `Measure`의 `split_by` 설명, `tests/test_ir.py`.

## 보통

### 4. 이동평균과 구간으로 묶은 개체별 차원을 함께 쓰면 예외로 멈춘다

- 기준: 4(예외)
- 질문: "2018년 상반기에 주문 10건 이상인 판매자와 그 미만인 판매자로 나눠 월 매출의 3개월 이동평균을 보여줘."
- 위치: `src/text_to_sql/compiler.py:808`, `src/text_to_sql/compiler.py:893`, `src/text_to_sql/compiler.py:266`, `src/text_to_sql/compiler.py:356`, `src/text_to_sql/conditions.py:155`
- 문제(코드로 확인): `_widened`는 `_without_blank_groups`를 거친 `self._ir`로 넓힌 IR을 만든다. 이 IR의 `filters`에는 컴파일러가 넣은 `HasGroup`이 들어 있다. 안쪽 `compile_ir`는 받은 IR을 `asked`로 삼아 `conditions_of`를 부르고, `_filter`는 `HasGroup`을 만나면 `ValueError(UNRESOLVED)`를 낸다. 메시지도 `from_result`를 붙이지 않았다는 엉뚱한 말이다.
- 돌려 볼 IR:

```json
{"metrics": [{"id": "product_amount", "name": "3개월 이동평균",
              "calc": [{"type": "moving_average", "along": "purchase_date", "n": 3}]}],
 "dimensions": [{"id": "purchase_date", "grain": "month"},
                {"per": "seller", "metric": "order_count", "bins": [10], "name": "판매자 규모", "filters": []}],
 "filters": [{"kind": "time_range", "dimension": "purchase_date", "start": "2018-01-01", "end": "2018-07-01"}]}
```

- 기대하는 결과: 월과 판매자 규모마다의 이동평균. 지금: `ValueError`.
- 조건: 개체별 차원이 `bins`, `ntile`, `top_percent`, `cumulative_share` 가운데 하나로 묶였고 `with_empty`가 없으며, 시간 범위의 시작이 분석 시작일 이후다.
- 고칠 방향: 한 자리로 모은다. `compile_ir`를 질의를 만드는 부분과 안내(`basis`, `conditions`, `notes`, `left_out`)를 붙이는 부분으로 나누고, `_widened`의 결과는 질의만 만든다. 안쪽에서 버리는 안내를 만들지 않게 되어 같은 문제가 다시 생길 자리가 없어진다.
- 영향: `compiler.py`, `tests/test_compiler_results_db.py`에 이 조합의 입력.

### 5. `confirm`이 권한 대로 적으면 IR 검사가 거절하거나 다른 값의 열이 놓인다

- 기준: 3
- 질문: "첫 구매월별로 경과 개월마다 재구매한 고객 수를 보여줘."(코호트 표), "고객 주별·리뷰 점수 구간별 주문 수를 합계와 함께 보여줘.", "주문 상태별 취소 주문 비중과 건수를 보여줘."
- 위치와 입력(모두 코드로 확인):
  - `src/text_to_sql/confirm.py:229`\~`239`, `210`\~`226`과 `src/text_to_sql/ir.py:1563`, `1574`: 코호트 표나 구간 표를 `spread`로 옮기라고 권하면서 `order_by`와 `totals`를 보지 않는다. `dimensions`가 첫 구매월과 경과월이고 `order_by`가 두 차원인 IR에 `spread`만 더한 답은 "행에 남은 차원으로만 정렬한다"로 거절된다. 열 차원의 오름차순 정렬은 열의 기본 순서와 같은 뜻인데도 걸린다. `totals`가 있어도 거절된다.
  - `src/text_to_sql/confirm.py:136`, `147`: 값의 열을 더하라는 권고가 더할 지표의 `filters`, `orders`, `params`, `split_by`, `each`를 말하지 않고, `plain`은 조건을 보지 않고 `id`만 견준다. 취소 주문 비중(`orders: all`, 상태 조건, `share`) 옆에 조건 없는 `order_count`를 더하면 되짚기는 멈추고, 비중의 바탕이 아닌 배송 완료 주문 수가 옆 열에 놓인다. LLM이 그렇게 적는지는 추측이다.
  - `src/text_to_sql/confirm.py:133`\~`150`과 `src/text_to_sql/ir.py:1559`: `spread`가 있는 IR에도 값의 열을 더하라고 권하고, 더하면 "칸에는 지표 하나만 넣는다"로 거절된다.
- 생기는 일: `ask_checked`는 통과한 답을 되짚은 뒤에는 다시 받지 않는다(`src/text_to_sql/ask.py:111`). 되짚은 답이 거절되면 첫 답으로 돌아가 표 모양을 고칠 기회와 호출 한 번을 잃는다. LLM이 거절을 피하려고 `totals`를 지우면 질문이 물은 합계가 빠진다. r3의 F1도 같은 꼴이다.
- 고칠 방향: 권고마다 조건을 덧대지 않고 한 자리에서 막는다. 고칠 꼴이 하나로 정해지는 권고는 `confirm`이 그 꼴로 고친 IR을 만들어 `IR.model_validate`와 `validate`에 넣어 보고, 걸리면 권고를 내지 않는다. 함께 지워야 통과하는 것(`spread`로 옮길 때의 열 차원 `order_by`)은 고친 IR에 넣고 문장에도 적는다. `totals`가 있으면 `spread`를 권하지 않는다. 값 열 권고는 `spread`가 있으면 내지 않고, 문장에 "같은 조건으로"를 넣고 `plain`도 조건까지 견준다.
- 영향: `confirm.py`, `tests/test_confirm.py`(권고마다 "권한 대로 고친 IR이 검증을 통과한다"), r3 F1\~F3의 수정과 같은 자리라 함께 한다.

### 6. "시간 차원에 날짜 조건이 걸렸는가"를 다섯 자리가 다른 기준으로 판정한다

- 기준: 2
- 위치: `src/text_to_sql/ir.py:1021`(`_picks_period`), `src/text_to_sql/confirm.py:263`(`_dated`), `src/text_to_sql/notes.py:300`(`_time_conditions`), `src/text_to_sql/aggregate.py:829`(`days_between`)와 `848`(`_met_within_a_day`), `src/text_to_sql/compiler.py:857`(`_in_its_periods`)와 `841`(`_first_period`)
- 문제: 자리마다 빈 값 조건, 뽑은 단위(요일, 시간대), `ResultFilter`, `elapsed`, 부정 조건을 다르게 넣고 뺀다. `_first_period`는 `TimeRangeFilter`만, `_in_its_periods`는 `DimensionFilter`도, `_dated`는 값이 있는 `DimensionFilter`만 본다. 1번, r3의 F3, 지시문이 이미 아는 이동평균 문제가 모두 이 차이에서 나왔다. 조건의 종류를 하나 더하면 다섯 자리를 모두 고쳐야 한다.
- 고칠 방향: 조건 하나를 받아 "어느 시간 차원의 기간을 고르는가(기간 목록, 고르지 않음, 기간으로 옮기지 못함)"를 답하는 함수를 `periods.py`에 하나 둔다. `periods_of`와 `time_bounds`가 이미 절반을 한다. 다섯 자리는 그 답만 읽는다.
- 영향: 위 다섯 파일과 그 테스트. 1번의 속성을 먼저 넣고 그 위에서 모은다.

## 낮음

### 7. 지표 열의 피연산자를 도는 손으로 쓴 반복이 `operands_of`와 다르다

- 기준: 2
- 위치: `src/text_to_sql/ir.py:1672`, `1846`, `src/text_to_sql/validate.py:553`, `src/text_to_sql/confirm.py:252`, `307`, `src/text_to_sql/compiler.py:268`\~`271`
- 문제: 여섯 자리가 `(metric, *(calc가 Minus나 Divide인 것))`을 따로 돈다. `divide` 뒤 `minus`의 뺄 쪽 분모(`divisor_of`)는 `operands_of`에만 있다. r3의 F2가 이 차이다.
- 고칠 방향: 반복을 `operands_of`로 바꾸거나, 지표 열이 집계하는 자리와 그 역할(나누어질, 나눌, 뺄, 뺄 쪽 분모)을 함께 내는 함수 하나로 모은다. F2를 고칠 때 함께 한다.
- 함께 본 작은 중복: 빈 값의 이름 `"값 없음"`이 `aggregate.py:74`, `compiler.py:580`, `conditions.py:241`에 따로 있다. 개념의 별칭을 `conditions.py:204`는 `aliases[0]`으로, `compiler.py:392`는 `next(iter(...), item)`으로 읽는다.

### 8. `month_of_year` 단위를 SQL로 옮기는 갈래가 없다

- 기준: 4(다음 작업에서 생길 일)
- 질문: "연도와 상관없이 1월부터 12월까지 월별 주문 수를 보여줘."(`docs/ir_questions.md`의 Q15)
- 위치: `src/text_to_sql/aggregate.py:616`\~`622`
- 문제(코드로 확인): `grouped_time`은 요일과 시간대만 따로 옮기고 나머지는 `DATE_TRUNC('<단위>')`로 보낸다. `Grain.MONTH_OF_YEAR`는 `values.py`, `ir.py`의 `_COARSER_GRAINS`, `conditions.py`의 `_GRAINS`에 있지만 여기에는 없다. 지금은 온톨로지의 `time_grains`에 이 단위가 없어 검증이 막는다. 온톨로지에 더하는 날 SQL 오류가 난다. DuckDB가 그 단위 이름을 받지 않는다는 것은 추측이다.
- 고칠 방향: 온톨로지에 단위를 더하는 작업에서 `grouped_time`에 갈래를 더하고 Q15의 IR로 테스트한다. 지금은 고치지 않는다.

## 그대로 두는 것

- `Having`의 지표가 결과 행을 더한다(`compiler.py:529`). 한쪽에만 있는 차원값도 남긴다는 규칙과 같고, 조건이 곧바로 그 행을 거른다.
- `split_by`로 다른 차원을 쓴 지표의 누적과 이동평균을 결과 행 위에서 계산한다. 그 지표도 행을 만들고 빈 값은 0으로 채우거나 건너뛰므로 3번과 달리 값이 맞다.
- `bins`로 묶은 차원에 `DimensionHaving`을 거절한다(`ir.py:1540`). 구간을 고르는 일은 `filters`의 범위 조건으로 적게 한 설계이고 설명에 있다.
- 나눌 지표가 열에 있는 같은 지표의 `split_by`를 따른다(`ir.py:1389`). `Divide` 설명에 있고 `split_by: {}`로 끌 수 있다.
- 개체마다 집계한 값(`EntityMetric`, `EntityDimension`)에 결과의 차원과 IR의 `filters`가 걸리지 않는다. 설명에 있고 `_ranges_left_out`이 기간을 되짚는다.

## 질문을 적지 못했거나 흔하지 않아 뺀 것

- 순위 열에 `having`을 건 IR에서 다른 순위 열에 `after_having`을 권하면 `_check_rows_chosen_first`가 거절한다(`confirm.py:166`, `ir.py:1805`). "매출 10위 안에서 주문 수 순위"는 드문 질문이다.
- 열로 놓은 차원에 `split_by`를 권하면 거절된다(`confirm.py:304`, `ir.py:1561`).
- 겹치지 않는 `last`와 날짜 범위를 함께 건 `change`에서 `notes.py:326`이 `IndexError`를 낸다. 결과가 비어야 할 입력이다.
- 서로 다른 개체의 개수끼리 나눈 값은 `percent`로 보이지 못하고, 메시지가 이미 적은 계산을 적으라고 한다(`units.py:36`, `validate.py:532`).
- `divide` 뒤 `minus`에서 뺄 쪽 분모에 대신 쓴 구간 차원의 빈 값 조건이 들어가지 않는다(`compiler.py:268`).
- `ResultFilter`가 `split_by`로 다른 날짜의 행이 섞인 열을 원래 차원으로 읽는다.

## 확인하지 못한 것

- SQL을 실행하지 못했다. 1\~4번의 "지금 나올 결과"는 코드 경로를 따라간 것이고, 메인이 위 IR로 돌려 확인해야 한다. 1번과 2번은 `dialog.resolve`를 거쳐야 한다.
- 예시 IR의 id(`product_amount`, `order_count`, `seller_count`, `seller`, `customer_state`, `product_category`)는 `ir.py`의 설명에서 가져왔다. 온톨로지 YAML과 대조하지 않았다.
- 적은 질문을 LLM이 실제로 그 IR로 옮기는지는 측정 기록을 보지 않아 모른다. 3번과 5번의 값 열 권고가 그렇다.
- DuckDB의 동작에 걸린 것: `INTERVAL … QUARTER`의 `RANGE` 창, 스칼라 서브쿼리 안 파생 테이블의 바깥 참조(`aggregate.py:241`\~`248`에 `entity_of`가 있을 때), `DATE_TRUNC`가 받는 단위 이름.
- `linked_tests`, `_is_chosen`, `_unlinked_names`, `_accepts_unlinked`가 다루는 이어진 행이 없는 값의 조합은 읽었지만 틀린 입력을 만들지 못했다. 맞다고 확인한 것도 아니다.
- `notes._cut_week_notes`가 기준일을 데이터의 끝으로 보는 것이 구매 시점이 아닌 시간 차원(배송, 리뷰)에도 맞는지 보지 않았다.
- `ontology.py`, `catalog.py`, `response.py`, `compare.py`, `evaluate.py`는 범위 밖이라 부른 메서드만 읽었다.
