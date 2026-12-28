# 핸드오프 (2026-12-28)

진행 상태와 다음 할 일만 둔다. 무엇을 어디에 두는지는 `.claude/rules/docs.md`에 있다. 끝난 작업의 기록은 `records` 브랜치의 이력과 각 PR 본문에 있다.

## 지금 상태

- PR 82(6단계 PR 2, Cloud Run 배포)까지 병합됐다(`main`은 `2e0b007`). 공개 주소는 `https://demo-api-845319709726.us-central1.run.app`이다. 사용자가 `deploy/setup.sh`를 다시 돌려 배포가 `main`으로 제한됐다.
- Google Cloud 프로젝트 id는 `olist-ontology`, 데모의 Claude 키는 개발에 쓰는 키와 같은 것(둘 다 사용자 결정).
- 저장소 이름은 `buzziru/olist-ontology-text-to-sql`이지만 이 클라우드 세션의 `gh api`는 `buzziru/text-to-sql`을 쓴다.

## 배포 계획(사용자 승인 2026-12-28)

구성은 Vercel(Next.js) → Cloud Run(FastAPI, 최소 인스턴스 0) → LLM API다. DB는 처음에 gold만 담은 DuckDB 파일을 함께 싣고 PR 4에서 BigQuery로 바꾼다. 주기적으로 깨우지 않고 콜드 스타트를 화면에 안내한다. Databricks는 뺀다.

1. PR 1 백엔드(GitHub PR 81, 병합됨)
2. PR 2 Cloud Run 배포(GitHub PR 82, 병합됨)
3. PR 3 프런트엔드: 화면 앞부분을 먼저 보이고 피드백을 받는다. 기준과 조건을 둘 곳, 데이터가 없는 기간의 행을 보일 방법, 요약을 어떻게 만들지 정한다.
4. PR 4 BigQuery: bronze, silver, gold를 모두 올리고 서버 계정에는 gold 읽기 권한만 준다. 하루 조회량 상한을 건다. 평가셋 SQL의 결과가 DuckDB와 같아야 한다.
   - 개발용 정답 IR 124개를 sqlglot으로 바꿔 본 결과 고칠 곳: 날짜 목록의 `GENERATE_ARRAY`(19), 창 함수의 `NULLS LAST`(9), 집계로 쓴 `PERCENTILE_CONT`(1), 날짜 간격의 `RANGE`(1). `IS NOT DISTINCT FROM`으로 한 조인(88)이 되는지는 실행해 본다.
   - 조회는 참조한 테이블마다 최소 10MB로 세고 월 1TiB까지 무료다.

조사 기록: `_workspace/reads/main/deploy_vercel_gcp.md`, `deploy_others.md`, `deploy_hosts.md`.

## 콜드 스타트 작업(브랜치 `claude/funny-lovelace-ui1o45`)

사용자 결정(2026-12-28): 서버를 늘 켜 두지 않고 페이지를 열 때 `/health`로 깨운다. 콜드 스타트는 한 번만 조사하고 프런트엔드로 넘어간다. `deploy/setup.sh`는 병합 뒤 돌렸다(배포는 `main`에서만 된다).

원인: gVisor에서 캐시를 비우고 재면 시작에 약 10초이고, 그 가운데 `anthropic` 5.2초, `openai` 1초가 모듈 파일을 읽는 시간이다.

GitHub PR 83으로 열었고 병합을 기다린다. 병합하면 자동 배포가 끝난 뒤 16분 넘게 부르지 않고 `/health`를 두 번 이상 잰다. 결과가 어떻든 다음은 PR 3 프런트엔드다.

기준
- 서버가 `anthropic`과 `openai` 패키지를 불러오지 않는다. gVisor에서 잰 시작 시간이 줄어든다.
- 두 제공자에 보내는 요청 본문과 센 토큰이 SDK를 쓸 때와 같다.
- 408, 409, 429, 5xx와 연결 실패는 다시 부르고, 그 밖의 오류와 끝내 실패한 것은 지금처럼 안내로 답한다.
- 배포한 뒤 꺼진 상태의 첫 응답을 다시 재서 9.3초, 38.7초와 비교한다. 목표는 10초 안쪽이다.

## 다음에 측정하면 볼 것

- 이어지는 질문의 안내문에 더한 `split_by`의 예외를 LLM이 따르는지. 문장만 더했고 재지 않았다.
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
