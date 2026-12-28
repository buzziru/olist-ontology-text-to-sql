# src/ 코드 리뷰: 구조 (2026-12-28)

대상은 브랜치 `feat/table-shape`(커밋 `5ae42ab`)의 `src/text_to_sql/` 열 파일이다(`ir.py`, `compiler.py`, `aggregate.py`, `validate.py`, `confirm.py`, `ir_forms.py`, `schema_types.py`, `compare.py`, `dialog.py`, `response.py`). 부르는 곳을 확인하려고 `ask.py`와 `joins.py`, `ontology.py`의 몇 줄을 더 보았다. 셸이 `look.py`뿐이라 코드는 돌리지 못했고, 모든 경로는 읽어서 따라갔다.

작업 중에 메인이 기준을 더했다. 구조를 바꿀 근거는 숫자나 형식이 조용히 틀어지는 일을 줄이는지를 가장 높게 두고, 개발용 평가셋과 점검 질문의 IR이 쓰지 않는 조합을 받으려고 있는 코드는 옮기거나 다듬기 전에 빼거나 거절하는 쪽을 먼저 본다. 지적 1, 2와 6절이 이 기준으로 쓴 것이다.

지적은 7건이다(높음 2, 보통 2, 낮음 3).

## 1. `ir.py`: 나누지 않는다

`ir.py`는 지금 나누지 않고, `docs/ideas.md`의 "`ir.py`를 여러 파일로 나누기"는 접은 채로 둔다. 까닭은 넷이다.

- **지난 리뷰 지적 5는 다중 턴이 다른 방법으로 피했다.** 다음 턴에 주는 앞 응답은 IR을 다시 적은 글이 아니라 LLM이 적은 글 그대로다(`ask.py:42-44`의 `Reply.raw`, `dialog.py:41-47`의 `Turn.text`, `dialog.py:55`). 그래서 코드가 고쳐 넣은 값(`ir.py:1493-1496`의 세 번 덮어쓰기)이 다음 턴의 LLM에 보이지 않고, LLM이 적은 `filters: []` 같은 표시도 글에 남는다. 앞 턴의 IR 객체는 `from_result`의 원천(`dialog.py:93-96`)으로만 쓰여 정규화한 쪽이 맞다. 지적 5에서 남은 것은 한 질문 안의 재시도뿐이고 파일을 나누지 않고 고친다(지적 4).
- **지난 리뷰가 고른 자리는 이제 한 방향으로 잘리지 않는다.** 다중 턴이 `ResultFilter`를 더했다. 이 클래스는 `IR`을 필드로 갖고(`ir.py:1932`), 부품 쪽의 `DimensionFilter._check`(`:255`)와 `_check_conflict`(`:513`)가 `isinstance(…, ResultFilter)`로 이 클래스를 안다. 부품과 `IR`을 두 파일로 가르면 서로를 가져온다. 두 `isinstance`를 먼저 없애야 자를 수 있다.
- **나눠서 줄어드는 오류를 찾지 못했다.** 이번에 찾은 문제(지적 1\~3)와 r3의 네 지적은 지표 하나가 하는 집계 여럿을 도는 코드가 서로 다른 목록을 도는 데서 나왔다. 그 코드는 `ir.py`, `compiler.py`, `confirm.py`, `validate.py`에 흩어져 있어 `ir.py`를 갈라도 그대로다. 스키마 설명과 검사가 어긋난 r3 F1(`ir.py:796-797`)은 설명과 검사가 한 클래스에 붙어 있어야 함께 고치기 쉽다.
- **남은 일이 `ir.py`를 건드리지 않는다.** 다음은 측정과 배포이고 IR에 큰 기능을 더할 계획이 없다. 옮기면 import만 바뀌는 diff가 43개 파일(`src/` 20, `tests/` 21, `scripts/` 3 가운데 `ir`를 가져오는 것과 `.claude/harness/check_irs.py`)에 생긴다.

| 안 | 파일별 줄 수 | 가져오는 방향 | 함께 바뀌는 import | 줄어드는 오류나 작업 |
| --- | --- | --- | --- | --- |
| 그대로 | `ir.py` 1,937 | 없음 | 없음 | 없음. 지적 4, 7만 그 안에서 고친다 |
| 부품과 `IR`을 가름(지난 리뷰 4절) | 부품 약 1,290(`:1-1289`), `IR`과 파생 조회 약 650(`:1291-1937`) | `IR` 파일이 부품을 가져온다. `ResultFilter` 때문에 부품도 `IR` 파일을 가져와야 해, `:255`와 `:513`을 먼저 고쳐야 한다 | 43개 파일. `ir.py`가 다시 내보내면 0이지만 `__all__`을 손으로 적은 목록이 생긴다 | 찾지 못했다 |
| `IR`의 교차 검사만 함수로 뗌 | `ir.py` 약 1,500, 검사 약 430(`:1554-1920`) | 검사가 `IR`의 타입을, `IR`의 검증 메서드가 검사를 가져온다(`docs/ideas.md`가 접은 까닭 그대로) | 없음 | 찾지 못했다 |
| 파생 조회(`metric_uses` 등)를 뗌 | 약 100줄 이동 | 한 방향 | `ir.metric_uses()`를 부르는 `validate`, `compiler`, `notes`, `conditions`, `confirm`, `ir_forms`의 호출 꼴이 바뀐다 | 찾지 못했다 |

`docs/ideas.md`의 그 절에는 다시 볼 조건을 "IR에 형태를 더할 때"로 고치고, 접은 까닭에 `ResultFilter`를 더하면 된다.

## 2. `_Table`과 `aggregate.py`: 클래스를 가르지 않고, 받는 조합을 줄인다

`_Table`(`compiler.py:447-1022`)은 여덟 가지 일을 한다(집계 모으기와 결합, 지표 값, calc 사슬, 이동평균 넓히기, 빈 값 이름과 조건, 빈 기간 채우기, 열로 펼치기, 원본 행 표시). 그런데 최근 틀린 값이 나온 세 곳(이동평균의 앞 기간, 나눈 값끼리 빼기, `split_by`)은 이 일들이 한 클래스에 있어서가 아니라, `split_by`로 차원을 바꾼 집계가 다른 기능과 만나는 자리마다 분기가 하나씩 있어서 생겼다. 클래스를 갈라도 그 분기는 그대로 남는다. 반대로 평가셋과 점검 질문은 그 조합을 거의 쓰지 않는다(지적 1, 2). 그래서 가르지 않고 조합을 거절하는 쪽을 권한다. 가르지 않는 까닭은 5절에도 적었다.

## 3. 지적

### 높음

#### 1. 시간 차원을 다른 날짜로 바꾸는 `split_by`는 평가셋과 점검 질문이 쓰지 않는데, 틀리는 경로가 여기에 모여 있다

- 기준: 메인이 더한 기준(쓰지 않는 조합은 거절부터), 볼 것 2
- 우선순위: 높음. 사용자가 정할 것이다.
- 위치
  - 받는 곳: `src/text_to_sql/ir.py:785-798`(`_SPLIT_BY` 설명이 `{"purchase_date": "delivered_date"}`를 예로 든다), `:1655-1665`(`_check_split`), `src/text_to_sql/validate.py:277-295`(`_broken_splits`는 값의 종류가 같으면 받는다)
  - 이 조합 때문에 있는 분기: `src/text_to_sql/ir.py:1038-1045`(`compared_time`), `:1845-1858`, `src/text_to_sql/validate.py:552-556`, `src/text_to_sql/compiler.py:501`, `:519-522`, `:792`, `:871-874`(`_averaged_time`), `:747-766`(`_periods`가 집계마다 다른 날짜로 기간을 만든다), `src/text_to_sql/confirm.py:242-269`(`_rows_out_of_range`, `_dated`)
- 문제
  - 개발용 평가셋과 점검 질문의 정답 IR에서 `split_by`는 30번 나오고, 값이 `null`이 아닌 것은 `eval/dev.jsonl:23`의 `{"customer_state": "seller_state"}` 한 문항뿐이다. 시간 차원을 다른 날짜로 바꾼 것은 없다.
  - r3의 F1, F2, F3이 모두 이 조합의 되짚기(`_rows_out_of_range`)에서 나왔다. F1은 되짚기가 권하는 고침을 `_check_ratio`가 거절하고, 그 안내까지 따르면 비율이 틀린 숫자로 나온다. 설명(`ir.py:796-797`)도 같은 방법을 권한다.
  - 이 조합은 기간 밖의 행을 내는 것이 정해진 동작이라(`ir.py:796`), 되짚기를 고쳐도 LLM이 한 번 잘못 고르면 오류 없이 행이 달라진다.
- 고칠 방향
  - `validate._broken_splits`가 시간 차원(`TimeDimension`)의 `split_by` 값이 `null`이 아니면 거절한다. 문구는 지표별 `filters`와 열 둘로 적게 안내한다.
  - `_SPLIT_BY`의 예시를 범주 차원(`customer_state`와 `seller_state`)으로 바꾸고 시간 차원 문장(`ir.py:796-797`)을 지운다. `confirm._rows_out_of_range`와 `_dated`를 지운다. r3 F1\~F3이 함께 없어진다.
  - 컴파일러의 분기는 이 PR에서 건드리지 않아도 된다. 검증을 통과한 IR이 그 분기에 닿지 않게 될 뿐이다. 지우는 것은 측정 뒤에 한다.
  - 되짚기를 고쳐 남기는 대안은 고르지 않았다. F1\~F3을 닫아도 `divide`, `minus`, `change`, 이동평균과 만나는 자리마다 같은 종류의 확인이 남는다.
- 사용자가 정할 것: "주문한 달로 나눈 행에 그달에 도착한 주문 수"가 업무 담당자가 물을 질문인지. 묻는 질문이면 거절하지 않고 r3 F1\~F3을 고친다.
- 영향: `validate.py`, `ir.py`(설명), `confirm.py`, `tests/test_validate.py`, `tests/test_confirm.py`, `tests/test_compiler_results_db.py`의 그 조합 사례, `docs/ir_questions.md`의 예시 IR. 동작이 바뀌는 변경이다. LLM에 보이는 글이 바뀌므로 개발용 평가셋을 다시 잰다.

#### 2. `divide` 뒤 `minus`의 나눌 지표를, 지표를 고쳐 쓰거나 살피는 코드가 보지 못한다

- 기준: 볼 것 2(같은 판단을 여러 자리에서 따로 함), 메인이 더한 기준
- 우선순위: 높음
- 위치
  - 만드는 곳: `src/text_to_sql/ir.py:1048-1050`(`divisor_of`), 부르는 곳 `:1297-1298`, `:1339`, `:1884-1885`, `src/text_to_sql/compiler.py:796`
  - 보지 못하는 곳: `src/text_to_sql/compiler.py:267-272`(`_without_blank_groups`), `src/text_to_sql/confirm.py:252`(`_rows_out_of_range`), `:307`(`_places_left_out`), `src/text_to_sql/ir.py:1672`(`_check_ratio`), `:1846`(`_check_change`), `src/text_to_sql/validate.py:553`(`_change_problems`)
- 문제
  - 뺄 지표를 나눌 지표는 IR에 적힌 것이 아니라 `divide`의 조건에 `minus`의 `split_by`를 합쳐 그때마다 만든다. `calc`를 직접 도는 여섯 곳은 `divide`와 `minus`만 보고 이 지표는 보지 않는다. `IR.operands()`(`ir.py:1600-1602`)를 도는 곳만 본다.
  - r3 F2가 이것이다(뺄 쪽의 분모가 `split_by`만 물려받아 기간 밖의 빈 행을 만든다).
  - 같은 뿌리의 다른 경로를 읽어서 찾았다. 입력: `dimensions`에 `bins`로 묶은 수치 차원 X, 지표의 `calc`가 `[divide D, minus N split_by {X: Y}]`. `_without_blank_groups`는 `minus`의 `filters`에만 "Y가 비지 않음"을 더한다(`compiler.py:246-249`, `:269`). `compiler.py:796`이 만든 나눌 지표는 Y로 나뉘는데 그 조건이 없어, Y가 빈 대상의 행을 결과에 더한다. 그 행의 지표 값은 비어 나온다. 돌려 보지 못했다.
  - 정답 IR에서 `divide` 뒤 `minus`의 `split_by`는 모두 `null`이다(`docs/question_checks/purchase-quantity/judgements.jsonl:18`, `eval/dev.jsonl:108`). 다른 차원으로 바꾼 것은 없다.
- 고칠 방향
  - `IR._check_calc`(`ir.py:1878-1882` 옆)에서 `divide` 뒤 `minus`의 `split_by`에 `null`이 아닌 값이 있으면 거절한다. 그러면 만든 나눌 지표는 차원을 빼기만 하고 새 차원이나 새 기간을 얻지 않아, 위 두 경로가 모두 없어진다.
  - `divisor_of`를 여섯 곳이 모두 돌게 하는 대안은 고르지 않았다. 지표를 고쳐 쓰는 `_without_blank_groups`는 만든 지표에 조건을 실을 자리가 없어 `_Table`에 상태를 더해야 하고, 쓰는 질문이 없는 조합에 코드가 는다.
  - 지적 1을 받아들여도 범주 차원의 바꾸기가 남으므로 이 거절은 따로 넣는다.
- 영향: `ir.py`, `Minus`의 docstring(`:945-947`), `tests/test_ir.py`. 동작이 바뀌는 변경이지만 정답 IR에는 걸리는 것이 없다. `.claude/harness/check_irs.py`로 확인한다.

### 보통

#### 3. `split_by`를 `group_with`까지 넓히지 않고 차원에 적용하는 곳이 있다

- 기준: 볼 것 2(같은 판단을 두 방식으로 함)
- 우선순위: 보통
- 위치: `src/text_to_sql/compiler.py:625`(`linked_tests`). 넓혀서 적용하는 곳은 `:513-516`(`value`), `:742`(`_is_blank_without_rows`)이고, 넓히지 않아도 결과가 같은 곳은 `:501`, `:792`, `:872`(시간 차원만 찾는다)이다.
- 문제
  - `self.dimensions`에는 `group_with`의 짝(도시의 주)이 붙어 있다. `value`는 `grouped_split`으로 짝의 `split_by`까지 만든 뒤 `measure.split`을 부르는데, `linked_tests`는 적힌 `split_by` 그대로 부른다. 값이 다른 차원이면 열 이름이 같아 차이가 없고, `null`이면 도시는 빠지고 붙인 주는 남는다.
  - 입력: `dimensions: ["seller_city"]`, 지표 둘 가운데 하나가 `split_by: {"seller_city": null}`이고 그 지표에 `ColumnHaving`을 걸거나 `limit`과 함께 정렬한 IR. 그 지표가 나누지 않는 주에 "대상이 없는 행을 뺀다"는 조건이 붙어, 상품 없는 주문의 행이 다른 지표에 값이 있어도 빠진다. 돌려 보지 못했고, `seller_state`에 관계의 `null_label`이 걸리는지는 온톨로지를 열지 않아 확인하지 못했다.
  - 정답 IR에는 `group_with`가 있는 차원을 `null`로 둔 것이 없다.
- 고칠 방향: `_Table.__init__`에서 `ir.metrics`와 그 `calc`의 `split_by`를 `grouped_split`으로 한 번 바꿔 두고, `value`와 `_is_blank_without_rows`의 `grouped_split` 호출을 지운다. `linked_tests`에만 호출을 더하는 대안은 다음에 `measure.split(self.dimensions)`를 쓰는 곳이 같은 실수를 한다. `notes_of`와 `basis_of`가 받는 `ir`은 그대로 두어 안내가 바뀌지 않게 한다.
- 영향: `compiler.py`, `tests/test_compiler_results_db.py`(위 입력). 위 입력 말고는 결과가 같아야 하므로 `scripts/compiled_snapshot.py`로 앞뒤를 견준다.

#### 4. 한 질문 안에서 다시 받을 때 LLM에 보이는 앞 응답은 코드가 고쳐 적은 IR이다

- 기준: 볼 것 1(지난 리뷰 지적 5에서 남은 것)
- 우선순위: 보통
- 위치: `src/text_to_sql/ask.py:147`(`exclude_defaults=True`로 다시 적음), `:116`(그 글을 대화에 넣음), `src/text_to_sql/confirm.py:98`, `:173`, `:309`(`model_fields_set`), `src/text_to_sql/ir.py:1493-1496`
- 문제
  - 다음 턴에는 `raw`를 주지만(`ask.py:42-44`), 같은 질문의 재시도에는 `text`를 준다. `text`는 정규화한 IR을 기본값을 빼고 적은 글이다. LLM이 골라 적은 `filters: []`, `split_by: {}`, `after_having: false`가 없어지고, 코드가 `filters`에 더한 조건과 풀어 쓴 `divide`가 LLM이 적은 것처럼 보인다.
  - 입력: 첫 응답이 개체별 집계에 `filters: []`를 적었고 다른 까닭으로 검증에 걸린 경우. LLM은 `filters`가 없는 글을 보고 다시 적는다. 그러면 `_ranges_left_out`이 되짚을 점을 내어 세 번째 호출이 생기고, LLM이 이미 고른 전체 기간을 바깥 기간으로 바꿀 수 있다. 오류는 나지 않고 숫자가 달라진다.
  - 차원 둘이 같은 개체를 등급으로 나누고 한쪽만 고르는 조건을 적으면, `_graded_before_choosing`(`confirm.py:153-163`)이 코드가 `filters`에 복사한 조건을 보고 다른 차원에 "IR의 filters로 고른 개체"라고 되짚는다. LLM은 그 조건을 `filters`에 적은 적이 없다.
- 고칠 방향: `ask.py:116`이 `last.text` 대신 `last.raw`를 보낸다. 형식이 틀린 응답은 지금도 둘이 같다(`:145`). 그러면 `Attempt.text`와 `:147`은 필요가 없어진다. `IR`에 적힌 값과 정규화한 값을 따로 두는 지난 리뷰의 안은 다중 턴이 `raw`로 풀었으므로 하지 않는다.
- 영향: `ask.py`, `tests/test_ask.py`(재시도 메시지를 견주는 사례), `Attempt`를 읽는 `scripts/evaluate.py`와 `scripts/ask.py`. LLM이 받는 글이 바뀌므로 개발용 평가셋을 다시 재야 한다. `received.text`에 JSON 밖의 글이 섞이는지는 `llm.py`를 읽지 않아 확인하지 못했다.

### 낮음

#### 5. 이동평균이 어느 기간 조건을 따르는지 세 곳이 따로 적는다

- 기준: 볼 것 2
- 우선순위: 낮음
- 위치: `src/text_to_sql/compiler.py:840-844`(`_first_period`: `filters`와 그 지표의 `filters`에서 `TimeRangeFilter`만), `:856-861`(`_in_its_periods`: `DimensionFilter`도), `:880-888`(`_widened`: 모든 지표의 `filters`를 넓히고 `calc` 안의 `filters`는 넓히지 않음), `:281-285`와 `:803`, `:752`(`widened_from`)
- 문제: 넓힐지 정하는 조건, 넓히는 대상, 넓히지 않을 때 비우는 조건이 서로 다른 식이다. 한 곳을 고치면 나머지와 어긋나도 오류가 나지 않고 앞 `n` - 1개 행의 값만 달라진다. `compile_ir`의 공개 인자 `widened_from`은 안쪽 재귀만 써야 하는 값이다.
- 고칠 방향: 지적 1을 받아들이면 `_averaged_time`이 `split_by`를 볼 일이 없어져 세 식이 `ir.filters`와 그 지표의 `filters`만 읽게 된다. 그 뒤에 "그 시간 차원에 걸린 기간 조건"을 내는 함수 하나로 모은다. 이동평균은 정답 IR에 두 번 나온다(`eval/dev.jsonl`, `eval/dialogs/dev.jsonl`). 지금 틀리는 입력은 찾지 못했으므로 측정 뒤로 미뤄도 된다.
- 영향: `compiler.py`. 옮기기만 하는 변경이다.

#### 6. 구간이 다른 차원마다 하나로 정해지는지를 차원 id와 개념 id가 같은지로 본다

- 기준: 볼 것 3
- 우선순위: 낮음
- 위치: `src/text_to_sql/confirm.py:292-301`(`_is_set_by`). 같은 사실을 묻는 온톨로지 메서드는 `src/text_to_sql/ontology.py:575-580`(`identifies_entity`)이고 `validate.py:438`이 쓴다.
- 문제: `row.id == ref.per`와 `row.id in ontology.concepts`는 차원 id를 개념 id로 읽는다. 개체를 식별하는 차원의 id가 개념 id와 다르면 판매자별 등급 표에도 "구간이 행으로 나온다. spread에 적는다"는 되짚기가 나가고, LLM이 따르면 표 모양이 달라진다. 지금 온톨로지에 그런 차원이 있는지는 열지 않아 모른다. 지난 리뷰 지적 6의 `_places_left_out`(`confirm.py:304-322`, id의 글자로 개체를 구함)도 그대로 남아 있다.
- 고칠 방향: `identifies_entity(row.id)`가 참일 때 `dimension_concept(row.id)`를 개념으로 쓴다.
- 영향: `confirm.py`, `tests/test_confirm.py`. id가 개념과 같은 지금의 차원에서는 결과가 같다.

#### 7. 값 하나로 정해지는 판정을 여러 파일이 다시 적는다

- 기준: 볼 것 3, 4. `src/CLAUDE.md`의 "항목 하나로 정해지는 것은 그 모델의 메서드로"
- 우선순위: 낮음
- 위치
  - 합계 행에서 비우는 지표: `src/text_to_sql/validate.py:527`, `src/text_to_sql/compiler.py:1175-1178`
  - 참·거짓으로 나누는 차원: `src/text_to_sql/validate.py:342`, `src/text_to_sql/confirm.py:201-203`, `src/text_to_sql/ir.py:1911`(`labels`를 보지 않는다), `src/text_to_sql/aggregate.py:494`
  - 차원의 개체를 고르는 조건: `src/text_to_sql/ir.py:690-693`(`chosen_by`), `src/text_to_sql/confirm.py:159`
- 문제: 첫째가 어긋나면 검증은 `totals: shown`을 받았는데 컴파일러는 그 열을 더하거나, 그 반대가 된다. 둘째는 `ir.py:1911`만 이름 붙인 상위와 나머지를 다르게 본다. `RunningTotal`의 설명(`ir.py:837-838`)은 `top_percent` 전체를 못 쓴다고 적는데 코드는 목록을 받는다.
- 고칠 방향: `EntityDimension.is_flag` 속성과, `ir.py`의 `BLANK_IN_TOTALS` 옆에 지표 열을 받는 함수 하나를 두고 다섯 곳이 그것을 부른다.
- 영향: `ir.py`, `validate.py`, `confirm.py`, `compiler.py`, `aggregate.py`. 옮기기만 하는 변경이다. `ir.py:1911`은 설명과 코드 가운데 어느 쪽이 맞는지 정한 뒤 맞춘다.

## 4. 고치는 순서

| 순서 | 지적 | 종류 | 까닭 |
| --- | --- | --- | --- |
| 1 | 2 | 동작이 바뀜(거절을 더함) | 정답 IR에 걸리는 것이 없고 r3 F2가 함께 닫힌다 |
| 2 | 1 | 동작이 바뀜(거절, 설명, 되짚기 삭제) | 사용자가 정한 뒤에 한다. 받아들이면 r3 F1\~F3을 따로 고치지 않는다 |
| 3 | 4 | 동작이 바뀜(LLM이 받는 글) | 1, 2와 함께 넣어 개발용 평가셋을 한 번만 다시 잰다 |
| 4 | 3 | 한 입력에서만 결과가 바뀜 | 스냅샷으로 앞뒤를 견준다 |
| 5 | 6, 7 | 옮기기만 함 | 측정 앞이든 뒤든 된다 |
| 6 | 5, 지적 1이 남긴 컴파일러 분기 지우기 | 옮기고 지우기만 함 | 측정 뒤 |

## 5. 그대로 두는 편이 나은 것

- **`_Table`을 여러 클래스로 가르기.** 여덟 가지 일이 `_parts`, `_rows_from`, `_empty_names`, `drops_empty`를 함께 읽는다. 갈라도 상태를 넘겨야 하고, 확인할 수단이 DB 테스트뿐이다. 찾은 오류는 조합을 줄이면 없어진다.
- **`IR._check`가 세 필드를 덮어쓰는 것(`ir.py:1493-1496`).** 다음 턴에 `raw`를 주므로 LLM이 보지 않는다. 정답 IR도 같은 정규화를 거쳐 `ir_key`가 맞는다.
- **calc 사슬을 걷는 코드 두 벌(`compiler.py:489-503`의 `_aggregated`, `:780-827`의 `_calculated`).** `has_rows`만 앞의 것을 쓰고, 나누는 지표를 빼는 차이가 의도다. calc를 더할 계획이 없다. `value`를 다시 불러 같은 집계를 찾는 방식은 만든 SQL이 같아야 하지만 같은 입력으로 만들므로 어긋날 길을 찾지 못했다.
- **개체별 값을 구하는 두 구현(`aggregate.py:406-431`의 `_per_entity`, `:951-968`의 `_entity_value`).** 뒤의 것은 `EXISTS` 안에서 행마다 구해야 해서 따로 있다. 개수는 0, 그 밖은 빈 값이라는 규칙은 두 곳이 같게 읽힌다.
- **빈 값을 이름으로 고르는 조건의 두 구현(`aggregate.py:874-894`, `compiler.py:583-613`).** 앞은 원본 행의 값에, 뒤는 결과 열의 값에 건다. 결과 열에서는 빈 까닭을 가릴 수 없어 합칠 수 없다.
- **검증의 집계 목록(`IR.metric_uses`)과 컴파일러의 집계(`_Table.value`)가 따로인 것.** 컴파일러는 검증한 IR을 받는다고 보고 짜여 있어 검증이 그것을 부를 수 없다. 컴파일러만 만드는 집계(비중의 분모, 열 고르기, 빈 값 조건을 더한 것)는 검증한 집계에서 차원을 줄이거나 같은 차원에 조건만 더한 것이었다.
- **`ask`가 응답마다 `resolve_response`를 서너 번 부르는 것(`ask.py:58-67`, `:77-80`).** `ask_checked`가 응답의 타입을 모르게 짜여 있어서다. 트리를 한 번 걷는 값싼 일이다.
- **`Having`과 `ColumnHaving`의 같은 검사(`ir.py:1207-1212`, `:1226-1231`), `ir_forms.py`, `schema_types.py`, `response.py`, `dialog.py`.** 고칠 것을 찾지 못했다.

## 6. 정답 IR이 쓰지 않는 형태

`eval/dev.jsonl`, `eval/dialogs/dev.jsonl`, `eval/dialogs/dev_correction.jsonl`, `docs/question_checks/*/judgements.jsonl`에서 키를 세었다. 기본값이 아닌 값은 적혀 있어야 하므로 0이면 쓰지 않는 것이다. 테스트용 평가셋은 보지 않았다. 지적 1, 2 말고는 틀리는 경로를 찾지 못해 거절을 권하지 않고, 메인이 정하도록 목록만 둔다.

| 형태 | 나온 수 | 받는 코드 |
| --- | --- | --- |
| 시간 차원을 다른 날짜로 바꾸는 `split_by` | 0 | 지적 1 |
| `divide` 뒤 `minus`의 `null`이 아닌 `split_by` | 0 | 지적 2 |
| `Elapsed.neighbor` | 0 | `ir.py:135-153`, `aggregate.py:230-231`, `:590-613`, `validate.py:248-249`, `:446-448`. `tests/test_purchase_gap_db.py`가 있다 |
| `RunningTotal.largest_first` | 0 | `ir.py:840-853`, `:1897-1905`, `compiler.py:904-907` |
| `PairDimension.same` | 0 | `ir.py:737`, `:1595`, `aggregate.py:513-518`, `validate.py:303-305` |
| `Each.skip_empty` | 0 | `compiler.py:535`, `:992` |
| `Step` | 1 | `compiler.py:913-918` |
| 이동평균 | 2 | 지적 5 |
| `top_percent` 목록 | 5 | |
| 열로 펼치기 | 9 | 지난 리뷰 지적 4(빈 칸을 결과 행에서 짐작, `compiler.py:123-133`, `:182-208`, `:568-581`)가 그대로다. 쓰는 문항이 많아 빼지 못하고, 고칠 방향은 지난 리뷰와 같다 |

## 7. 읽다가 보인 것(틀린 값을 찾는 검토에 넘긴다)

- `ir.py:479-487`의 `_filtered_dimensions`는 차원을 id로만 가른다. `filters`에 `purchase_date`의 기간이 있고 `divide`의 `filters`에만 같은 차원의 요일 조건을 걸면 `_check_ratio`(`:1678-1683`)가 받는다. `Divide`의 설명(`:1009-1010`)은 이런 IR을 거절한다고 적는다.
- `compiler.py:611-612`는 수치나 날짜 차원의 빈 값 이름 가운데 첫째만 본다. 이름이 둘인 차원에서 둘째 이름만 고른 `having`은 아무 행도 고르지 않는다. `aggregate.py:889`는 이름마다 본다.

## 8. 확인하지 못한 것

- **실행.** 지적 2, 3, 4의 입력은 읽어서 따라간 것이다. 메인이 돌린다.
- **테스트용 평가셋.** 6절의 수는 개발용과 점검 질문만 센 것이다. 처음 몇 번의 세기에는 `docs/question_checks/ir-shapes/test_*.jsonl`이 검색 범위에 들었는데, 그 파일에서 나온 것은 없었고 내용은 보지 않았다.
- **LLM이 실제로 적은 IR.** `eval/runs/`를 보지 않아, 지적 1과 2에서 거절할 조합을 LLM이 개발용 측정에서 적은 적이 있는지 모른다.
- **`conditions.py`, `notes.py`, `joins.py`, `llm.py`.** 부르는 줄만 보았다. 코드가 `filters`에 복사한 조건(`ir.py:1690-1693`)이 조건 안내에 두 번 나오는지, `received.text`가 JSON만인지는 확인하지 못했다.
- **온톨로지.** 지적 3의 `seller_state`에 걸리는 `null_label`, 지적 6의 id가 개념과 다른 식별 차원이 있는지는 YAML을 열지 않았다.
- **파일 수.** 1절의 43개는 `text_to_sql.ir`를 가져오는 줄을 센 것이고, `scripts/`와 `tests/`의 구분은 경로로 나눈 어림이다.
- **줄 번호.** 읽은 원문의 번호를 옮겼고 쓴 뒤에 다시 대조하지 않았다.
