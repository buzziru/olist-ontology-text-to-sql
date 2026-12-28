# 핸드오프 (2026-12-28)

진행 상태와 다음 할 일만 둔다. 무엇을 어디에 두는지는 `.claude/rules/docs.md`에 있다. 끝난 작업의 기록은 `records` 브랜치의 이력과 각 PR 본문에 있다.

## 지금 상태

- PR 80까지 병합됐다. `main`은 `01c21aa`이고 작업 브랜치와 열린 PR은 없다. 다중 턴까지 마쳐 `docs/plan.md` 5단계의 완료 조건이 찼다.
- 다중 턴 테스트용은 한 번 쟀고 다시 재지 않는다. 결과와 틀린 까닭은 `docs/evaluation_notes.md`의 마지막 절에 있다.
- 저장소 이름은 `buzziru/olist-ontology-text-to-sql`이다. 이 작업을 한 클라우드 세션은 옛 이름으로 열려 `gh api`에 `buzziru/text-to-sql`을 써야 했다. 새 세션은 새 이름부터 써 본다.

## 다음 할 일: 6단계(배포) 시작

첫 PR의 범위는 아직 합의하지 않았다.

1. **콜드 스타트 없이 백엔드와 DB를 쓸 수 있는 방식을 조사한다**(사용자 결정, 2026-12-28). 사용자가 앞에서 준 선택지(Databricks, ZeroGPU, Render, MotherDuck)가 좁았을 수 있다고 했으므로 그 안에서만 고르지 않는다.
   - 이미 정해진 조건: 질문에 답할 때 LLM API를 부른다. DB는 읽기만 하고 작다. 프런트엔드는 Vercel의 Next.js다. 방문자는 인사 담당자와 면접관이다(`docs/plan.md`).
   - 사용자가 정한 우선순위(2026-12-28): (1) 무료로 되는 방식이 먼저다. (2) Databricks는 보여 줄 수 있으면 좋지만 억지로 쓰지 않는다. (3) 돈이 든다면 다른 데모 앱도 함께 올릴 수 있을 때만 고려한다. 사용자의 데모 앱들이 이미 Hugging Face Space에 있어, 유료라면 Hugging Face가 유력하다.
   - Hugging Face PRO를 볼 때: 무료 계정은 CPU Basic Space를 새로 만들 수 없고 PRO는 되는 것으로 보인다. 그러면 이 백엔드는 GPU 함수가 필요한 ZeroGPU 대신 CPU Basic의 Docker Space에 FastAPI로 올릴 수 있다. 48시간 동안 쓰지 않으면 잠들므로 하루 한 번 깨우면 되는지 본다. 확인할 것: PRO의 지금 가격, 이미 있는 무료 Space를 그대로 쓰거나 고쳐 쓸 수 있는지, 이미 있는 데모 앱의 하드웨어.
   - 방식마다 볼 것: 쓰지 않다가 처음 부를 때 걸리는 시간(백엔드와 DB를 나눠서), 늘 켜 두는 비용, 무료 한도와 넘었을 때의 동작, FastAPI와 DuckDB가 도는지, 메모리 한도.
   - 후보의 갈래: 늘 켜진 서버, 콜드 스타트가 짧은 서버리스, DB를 따로 두지 않고 백엔드에 DuckDB 파일을 함께 두기, 백엔드를 Vercel 함수로 두기, 브라우저에서 DuckDB를 돌리기. 조사하며 더 찾는다.
   - 앞 조사는 `_workspace/reads/main/deploy_hosts.md`에 있다. Databricks와 ZeroGPU만 보았고, `docs.databricks.com`과 `huggingface.co`가 네트워크 허용 목록에 없어 원문은 열지 못했다. 조사를 맡기기 전에 후보의 문서 사이트가 열리는지 먼저 본다.
2. **배포 방식을 추천하고 첫 PR의 범위와 기준을 사용자와 합의한다.** `docs/plan.md`의 배포 결정이 바뀌면 함께 고친다.
3. **고른 곳에 실제로 접속해 확인한다.** 계정과 토큰은 사용자가 만들고, 토큰은 채팅으로 받지 않는다. 외부 서비스에 키나 데이터를 올리기 전에 묻는다.

Databricks 방언을 확인할 때 경과 기간의 `month`를 본다. DuckDB의 `DATE_DIFF`는 달의 경계를 세는데, Databricks의 `DATEDIFF(MONTH, ...)`는 꽉 찬 달을 세는 것으로 안다(문서로 확인하지 않음).

## 다음 작업 PR에 함께 넣을 것

- PR 80 평가와 검토의 should 셋
  - `conditions.py`의 `_entity_group`과 `notes.py`의 `_overlap_notes`가 LLM이 이름 칸에 적은 id를 조건 줄과 안내에 그대로 보인다. `titles`를 넘겨 고친다(`_workspace/findings/fix/compared-value/r2.json` F1, F2).
  - `scripts/evaluate.py`의 `first_answer.lock`이 작업 폴더마다 따로라, 다른 worktree에서 동시에 시작한 측정과 차례를 맞추지 않는다.
- LLM이 받는 문장: `dialog.py`의 "앞 IR의 `filters`에 있던 조건은 `filters`에 둔다"에 예외를 적는다. 지표마다 다른 날짜로 나누면(`split_by`) 바꾸기 전 날짜의 조건은 지표마다 적는다. 지금은 검증에 걸려 다시 묻게 된다(같은 폴더 `r1.json` F5).

## 다음에 측정하면 볼 것

- 측정 여러 개를 동시에 시작해도 `cache_write`가 한 번인지. 순서는 테스트로만 확인했다.
- PR 80의 두 되짚기(현재 값이 없는 비교, 기간이 한쪽에만 걸린 비율)에 걸린 답을 LLM이 실제로 고치는지. 지금까지 측정에서 걸린 답이 없었다.

## 알고 있는 빈틈

- D17은 첫 구매 주문만 세라는 되짚기를 따르지 않아 세 번 가운데 두 번 틀렸다.
- `each`의 시간 차원으로 잰 `elapsed`(배송 기간, 구매 간격)로는 결과를 나누지 못한다.
- 기간을 연도 조건으로만 걸면 이동평균의 첫 달들이 빈다. 경과 기간을 구간으로 묶고 같은 경과 기간의 조건을 걸면 0건인 구간도 빈다(#69). 저장된 응답에는 없다.
- `_places_left_out`이 id의 글자로 개체를 구하고, 되짚기 테스트의 일부가 개수만 견준다.
- 하위 몇 개를 열로 두는 질문은 개발용 문항이 없다.
- `copies_in`이 `dim_customers.first_purchase_review_score`를 평균으로 계산한 값으로 볼 것이다(확인하지 않음). 고객에서 주문으로 가는 조인이 fan-out이라 지금은 쓰이지 않는다.

## 조건이 차면 볼 것

- 값을 되짚었을 때 조건까지 바꾼 답을 받는 것(D62 한 번). 또 나오면 다시 쓴 답의 결과가 빌 때 첫 답을 쓰게 하자고 제안한다.
- 같은 모양의 질문이 더 나오면 넣는 것: 카테고리마다 따로 하는 ABC 분석, `minus` 뒤의 `running_total`, T79와 T84의 모양.
- OpenRouter로 잴 때, 제공사 오류를 `finish_reason: "error"`로 돌려주면 오답으로 세는지.
- `month_of_year`를 `time_grains`에 더할 때, 1년 단위 `change`에서 다른 시각의 `month_of_year`를 받을지.
- 원천이나 정의를 옮길 때 옛 경로를 저장소 전체에서 찾지 않는 일이 또 나오면(#36, #39) `stale_terms.py`를 넓힐지 정한다.

## 사용자의 답을 받지 않은 것

- `run-evaluation` 스킬의 측정 절을 `eval/CLAUDE.md`로 옮길지.
- 이미 막힌 답에서 난 양쪽 수정을 세션을 시작할 때 알릴지(#56 남은 지적 3).
- 안내를 결과에 나온 주마다 판정할지(#50 첫 댓글).
- 질문의 숫자가 IR에 있는지 보는 검사를 넣을지.
- `workflow.md` 6행의 모호함(#76)을 고칠지.
