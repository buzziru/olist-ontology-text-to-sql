# 핸드오프 (2026-12-28)

진행 상태와 다음 할 일만 둔다. 무엇을 어디에 두는지는 `.claude/rules/docs.md`에 있다. 끝난 작업의 기록은 `records` 브랜치의 이력과 각 PR 본문에 있다.

## 지금 상태

- PR 86(안내 화면, 도넛 예시, 이어 묻기 스크롤)까지 병합됐다(`main`은 `970f0fb`). Vercel에 배포됐고 공개 화면에서 카드 일곱 장, 입력창 채우기, 도넛을 확인했다. 서버는 `src/`가 바뀌지 않아 다시 배포되지 않았다. 열린 PR과 작업 브랜치는 없다.
- 서버의 공개 주소는 `https://demo-api-845319709726.us-central1.run.app`이다. `main`에서만 배포된다. 꺼진 상태의 첫 응답은 3.6초와 3.9초였다.
- 웹 화면은 <https://olist-ontology.vercel.app>에 공개됐다. 서버가 이 주소의 요청을 받는 것까지 확인했고, 공개 화면에서 자유 질문과 이어 묻기가 되는 것도 확인했다. Vercel의 PR 미리보기 주소에서는 자유 질문이 되지 않는다.
- Vercel은 PR이 있는 브랜치만 미리보기를 만들게 했다(Ignored Build Step, 사용자가 설정). `web/`이 없는 `records` 브랜치의 배포가 실패하던 것을 막으려는 것이다.
- Google Cloud 프로젝트 id는 `olist-ontology`, 데모의 Claude 키는 개발에 쓰는 키와 같은 것(둘 다 사용자 결정).
- 저장소 이름은 `buzziru/olist-ontology-text-to-sql`이지만 이 클라우드 세션의 `gh api`는 `buzziru/text-to-sql`을 쓴다.

## 다음에 할 일(순서대로, 사용자가 정함)

### 1. Vercel 배포

1. (끝남) Vercel에 배포했다. 공개 주소는 <https://olist-ontology.vercel.app>이다. 화면과 저장한 예시가 열리고 `NEXT_PUBLIC_API`가 서버 주소로 빌드된 것을 확인했다.
2. (끝남) `deploy.yml`의 `ALLOWED_ORIGINS`를 공개 주소로 바꿨다. PR의 기준: 공개 화면에서 보낸 `/health`와 질문이 CORS로 막히지 않는다.
   - (끝남) 표의 고정한 첫 열이 입력창을 덮던 것을 고쳤다. PR의 기준: 스크롤해도 입력창과 모바일 메뉴가 표에 가려지지 않는다.
3. (끝남) 예시 답 6개를 배포한 서버에서 다시 받았다(코호트 질문은 뺐다). PR의 기준: 예시 6개가 모두 그려지고 `dialog`가 배포한 서버의 키로 서명되어 이어 묻기가 된다. 이어 묻기는 병합 뒤 공개 화면에서 확인한다(LLM을 부르므로 먼저 묻는다).
4. (끝남) 공개 주소에서 예시와 자유 질문, 이어 묻기를 확인했다. 6단계의 완료 조건에는 BigQuery 연동도 든다(아래 4).
5. (끝남) 허용 사이트에서 `a2ui.open.bot`, `open.bot`을 빼고 `olist-ontology.vercel.app`을 더했다.

### 2. 데이터 안내 화면

(끝남, PR 86) 안내 화면의 질문에 LLM이 맞게 답하는지는 시험하지 않았다.

### 3. 재구매율 해석과 빈 달(BigQuery보다 먼저)

- 해석: "경과 개월별 재구매율"은 그 달에 구매한 고객의 비율이고, 질문이 "누적"일 때만 누적이다. 온톨로지에 적는다. 평가셋 T25의 정답 IR이 그 정의다(`customer_count`를 첫 구매 월마다 나누고 `end`는 `purchase_date`). LLM은 `repeat_customer_count`와 `second_purchase_date`에 `running_total`을 썼다.
- 빈 달: 구매가 없던 달은 결과 행이 없다. `compiler.py`의 `time_to_fill`은 달력 기간만 채운다. 그 달만의 값이면 0, 누적이면 앞 값을 잇고, 아직 오지 않은 달은 비운다. 두 경우는 데이터의 마지막 시점으로 가른다. 정답 SQL과 대조한다.
- 고친 뒤 평가셋 측정과 코호트 예시 답 받기는 LLM을 부르므로 금액을 알리고 묻는다. 코호트 예시는 그때까지 화면에 없다.
- 같은 PR에 넣을 것(공개 배포 PR의 검토): 증감 결과의 조건 표시(`screen.py`)에 비교 기준 기간도 보인다. 지금은 LLM이 지은 지표 이름에 기간이 없으면 화면에 나오지 않는다.
- 같은 PR에 넣을 should(`r8.json`): F3 수 차원이나 이름 붙인 구간을 내림차순으로 물으면 가로세로 표에서 뒤집힘, F4 이름 붙인 구간, 등급, 개체마다 센 수의 순서, F6 아주 작은 평균이 범례에 0으로 보임.
- PR 86의 검토에서 남은 should 2개: `web/CLAUDE.md`에 `guide.json`을 다시 만들 때를 별칭이나 값이 바뀔 때까지 넓혀 적는 것, `config.json`의 `no_reevaluation`에 `web/src/guide/guide.json`을 넣는 것.
- 온톨로지의 별칭이나 설명을 바꾸면 `scripts/save_guide.py`를 다시 돌린다.

### 4. BigQuery 연동


아래 배포 계획의 PR 4. 답을 단계로 나눠 보내기는 `docs/plan.md`의 '6단계에서 먼저 확인할 것'에 있다.

### 5. 탐색과 원인 추정(7단계)

여기까지 마치면 프로젝트를 완료로 본다(사용자 결정 2026-12-28). 대화가 평가한 3\~5턴보다 길어지고 IR이 크게 달라질 수 있어, 시작할 때 탐색으로 범위부터 정한다. 완료한 상태로 포트폴리오에 반영하고, Power BI 리포트는 사용자가 따로 진행해 완성하면 `README.md`만 고친다.

### 그 밖

- Power BI를 웹에 보이는 방법의 조사 기록: `_workspace/reads/main/power_bi_web.md`.
- 회고할 때가 됐다(마지막 회고 뒤 작업 PR 6개). 사용자가 원할 때 한다.
- Artifact Registry에 최근 이미지 둘만 남는지 확인하지 않았다.

## 화면 작업의 약속

- 사용자가 허락하기 전에는 LLM에 질문을 보내지 않는다. 질문 수와 예상 비용을 먼저 알린다. 화면 확인은 저장한 답이나 직접 적은 IR로 한다. 호출 한 번은 캐시를 읽으면 약 0.001달러, 읽지 못하면 약 0.006달러다.
- 화면을 바꾸면 사용자가 보는 미리보기를 갱신한다: <https://claude.ai/artifact/28vbeBeS4wGtC7zFj9db37>(비공개). 미리보기를 만드는 스크립트는 지난 세션의 임시 폴더에 있어 새로 만들어야 할 수 있다.
- 답의 형식을 바꾸면 `web/src/examples/saved.json`도 맞춘다(`tests/test_saved_examples.py`가 검사한다).
- 비중만 물은 도넛의 가운데에 금액을 보이려고 한 번 더 조회하는 일은 사용자가 뺐다.

## 배포 계획(사용자 승인 2026-12-28)

구성은 Vercel(Next.js) → Cloud Run(FastAPI, 최소 인스턴스 0) → LLM API다. DB는 처음에 gold만 담은 DuckDB 파일을 함께 싣고 PR 4에서 BigQuery로 바꾼다. 주기적으로 깨우지 않고 콜드 스타트를 화면에 안내한다. Databricks는 뺀다.

1. PR 1 백엔드(GitHub PR 81, 병합됨)
2. PR 2 Cloud Run 배포(GitHub PR 82, 병합됨)
3. PR 3 프런트엔드(콜드 스타트 줄이기는 GitHub PR 83, 화면은 PR 84, 병합됨). Vercel 배포가 남았다.
4. PR 4 BigQuery: bronze, silver, gold를 모두 올리고 서버 계정에는 gold 읽기 권한만 준다. 하루 조회량 상한을 건다. 평가셋 SQL의 결과가 DuckDB와 같아야 한다.
   - 개발용 정답 IR 124개를 sqlglot으로 바꿔 본 결과 고칠 곳: 날짜 목록의 `GENERATE_ARRAY`(19), 창 함수의 `NULLS LAST`(9), 집계로 쓴 `PERCENTILE_CONT`(1), 날짜 간격의 `RANGE`(1). `IS NOT DISTINCT FROM`으로 한 조인(88)이 되는지는 실행해 본다.
   - 조회는 참조한 테이블마다 최소 10MB로 세고 월 1TiB까지 무료다.

조사 기록: `_workspace/reads/main/deploy_vercel_gcp.md`, `deploy_others.md`, `deploy_hosts.md`.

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
