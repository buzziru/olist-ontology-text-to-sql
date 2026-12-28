# src/ 코드 리뷰 지시문: 정확성 (2026-12-28)

정할 것: 검증을 통과한 IR이 오류 없이 틀린 값이나 틀린 안내를 내는 경로 가운데 지금 고칠 것.

`/home/user/text-to-sql`의 브랜치 `feat/table-shape`(커밋 `5ae42ab`)의 코드 전체를 본다. diff만 보지 않는다. 한국어 질문을 LLM이 IR로 옮기고, `validate`가 거절하고, `confirm`이 한 번 되짚고, 컴파일러가 온톨로지(`ontology/`)로 IR을 SQL로 바꾼다. 규약은 `src/CLAUDE.md`와 `ontology/CLAUDE.md`에 있다.

## 처음부터 끝까지 읽을 파일

`src/text_to_sql/`의 `ir.py`, `validate.py`, `compiler.py`, `aggregate.py`, `joins.py`, `conditions.py`, `confirm.py`, `notes.py`, `grouped.py`, `periods.py`, `units.py`, `display.py`, `dialog.py`

## 왜 다시 보는가

최근 세 평가에서 나온 틀린 값은 대부분 기능 하나는 맞고 둘을 함께 쓰면 틀린 것이었다. 한 곳의 값이나 단위를 바꾸면서 그 값을 읽는 다른 자리를 놓쳤다. 그런 자리가 더 있는지 찾는다.

## 기준

1. 정확성. 다음 기능을 둘 이상 함께 쓸 때를 본다: `split_by`(다른 시간 차원, `null`), `divide`, `minus`, `change`, `moving_average`, `running_total`, `share`, `rank`, `each`, `top`, `ValueAggregate`와 `EntityMetric`, `EntityDimension`, `SecondOfPair`와 `PairDimension`, `spread`, `having` 세 가지, `limit`, `totals`, 지표별 `filters`, `counted_by`와 `one_per`로 한 번만 세는 값, 앞 결과를 쓰는 `FromResult`.
2. 같은 판단이 여러 자리에 따로 적혀, 한쪽만 고치면 어긋나는 곳. 자리를 모두 적는다.
3. `validate`나 IR의 검사가 뜻이 분명한 IR을 거절하는 곳, `confirm`이 따를 수 없거나 따르면 틀리는 것을 권하는 곳, `notes`의 안내가 결과와 다른 곳.
4. 처리하지 못하고 예외로 멈추는 입력.

## 이미 아는 것(다시 적지 않는다)

- `_workspace/findings/feat/table-shape/r3.json`의 네 지적
- `split_by`로 시간 차원을 바꾼 이동평균에 두 날짜의 기간을 모두 적으면, 비어야 할 첫 기간들이 낮은 값으로 나온다.
- `each` 지표를 구매 간격이나 배송 기간으로 나누지 못한다. 하위 N을 열로 펴지 못한다.
- 미루거나 접은 것은 `docs/ideas.md`에 까닭과 함께 있다.

## 결과

`_workspace/findings/code_review/2026-12-28-correctness.md`에 쓴다. 정확성 지적마다 메인이 돌려 볼 IR(JSON)과 기대하는 결과, 지금 나올 것으로 보는 결과를 적는다. 추측과 코드로 확인한 것을 구분한다. 같은 원인인 것은 묶고, 원인마다 한 번에 없애는 방법을 적는다. 끝에 확인하지 못한 것을 둔다. 고칠 것이 적으면 적다고 쓴다. 같은 파일을 다시 읽지 않는다.
