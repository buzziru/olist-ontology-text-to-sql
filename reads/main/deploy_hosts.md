# 배포처 조사 (본 날짜 2026-12-28)

**원문 미확인**: `docs.databricks.com`, `huggingface.co`가 네트워크 허용 목록에 없어 WebFetch가 실패했고 다른 사이트 열기도 멈췄다. 인용은 모두 WebSearch가 전한 문구이며 원문 대조와 페이지 날짜 확인을 못 했다. 원문이 필요하면 두 도메인을 허용해야 한다.

URL 약어: DB=https://docs.databricks.com/aws/en , HF=https://huggingface.co/docs , F=https://discuss.huggingface.co/t , GH=https://github.com

## 1. PAT 생성: 될 가능성 높음, 공식 확인하지 못함
- 공식 제한 요약에 PAT 금지는 없다. 막힌 것은 "no access to the account console or account-level APIs". DB/getting-started/free-edition-limitations
- 비공식: Settings > Developer > Access tokens에서 `dapi` 토큰 생성. https://community.databricks.com/t5/administration-architecture/dbt-databrics/td-p/133803
- 공식 PAT 규칙(DB/dev-tools/auth/pat): "automatically revokes personal access tokens that haven't been used in 90 or more days". 최대 730일, 2027-03-15부터 1년. 수명을 안 적으면 2026-12-17 이후 생성 계정은 14일.
- 확실한 정도: 중
- 시험: Generate new token이 눌리는지 본다.

## 2. 외부 접속: 확인하지 못함(막는 근거도 못 찾음)
- connector는 hostname, HTTP path, token으로 접속하고 OAuth를 권장. DB/dev-tools/python-sql-connector
- 비공식: Free Edition warehouse에 접속해 `samples.nyctaxi.trips` 조회 성공. GH/tripl-io/tripl/pull/410
- 제한 문구는 나가는 통신이다: "outbound internet access is restricted to a limited set of trusted domains". LinkedIn 인증 시 풀리는지는 판마다 다름(AWS/GCP와 Azure).
- 확실한 정도: 중하
- 시험: 외부 PC에서 `sql.connect(...)`로 `SELECT 1`. REST는 Statement Execution API(`/api/2.0/sql/statements`).

## 3. 할당량과 조건
- SQL warehouse 1개, 2X-Small. 기본 제공 warehouse만 쓰고 새로 못 만든다(후자는 커뮤니티).
- 할당량 초과 시 그날(심하면 그 달) compute 중단, 데이터와 설정은 유지.
- 상업 용도 금지("may not be used for commercial purposes"). SLA·지원 없음.
- 비활성: "may delete Free Edition accounts that are inactive for a prolonged period". 기간과 compute 할당 수치는 확인하지 못함.
- DB/getting-started/free-edition-limitations
- 확실한 정도: 중
- 시험: 위 페이지를 직접 연다.

## 4. ZeroGPU 계정 조건: 무료 계정 가능, PRO 불필요
- "free personal accounts in good standing (verified email, account older than 30 days) can host up to 2 ZeroGPU Spaces for free". PRO 10개. Gradio SDK 전용. HF/hub/spaces-zerogpu
- 비공식 반례: 31일 지난 계정에 Gradio가 "Paid"로 표시(해결 못 찾음). F/free-account-31-days-old-email-verified-0-spaces-not-offered-zerogpu-gradio-sdk-gated-as-paid/190930
- 확실한 정도: 중
- 시험: 새 Space 화면에서 Gradio + ZeroGPU가 선택되는지 본다.

## 5. 밖에서 부를 API
**5a. Gradio API: 가능**(확실한 정도 중)
- 비로그인 호출은 더 엄격한 공유 풀. HF/hub/spaces-api-endpoints
- GPU 일일 할당: 비로그인 2분, 무료 5분, PRO 40분. HF/hub/spaces-zerogpu (포럼의 3.5분/25분은 옛값으로 보임)
- 내 추론: GPU를 안 쓰면 이 할당은 안 닳는다. CPU 호출의 요청 수 제한은 확인하지 못함.

**5b. 직접 붙인 FastAPI: 방법은 있으나 ZeroGPU에서 확인하지 못함**(낮음)
- 공식 Server mode: `gradio.Server`는 FastAPI 하위 클래스라 `@app.get` 경로를 더할 수 있다. https://gradio.app/guides/server-mode
- 비공식: 순수 FastAPI+uvicorn은 ZeroGPU가 시작되지 않아 `gr.mount_gradio_app()`이나 `spaces.zero.startup()`이 필요. GH/huggingface/hub-docs/pull/3199 (병합 미확인), F/fast-api-zero-gpu-problem/159053
- Vercel 브라우저 호출의 CORS는 조사하지 않음.
- 시험: `gradio.Server`에 `@app.get("/health")`를 두고 배포해 curl.

## 6. `@spaces.GPU` 없는 CPU 앱: 시작 오류가 난다고 봐야 함(비공식)
- 오류 "No @spaces.GPU function detected during startup". GH/huggingface/agents-course/issues/733
- 우회: 부르지 않는 더미 `@spaces.GPU(duration=1)` 함수. F/hf-agents-course-error-in-duplicating-my-first-agent/178636
- 출처가 갈림: 더미를 Gradio 이벤트에 연결해야 인식된다는 PR도 있음(검색 묶음의 내용, 어느 PR인지 특정 못 함. 후보 GH/PabloG55/MoMask-Team2/pull/2).
- 확실한 정도: 오류 중, 우회 낮음. 더미 우회의 약관 적합성은 확인하지 못함.
- 시험: 더미 없음, 더미, 더미+이벤트 순으로 배포해 로그를 본다.

## 7. 잠드는 조건과 CPU Basic
- CPU Basic: "it will go to sleep if inactive for more than a set time (currently, 48 hours)". 방문하면 재시작, 시간 변경 불가. HF/hub/spaces-gpus , HF/huggingface_hub/en/guides/manage-spaces (중상)
- ZeroGPU의 잠드는 조건: 확인하지 못함. 시험: 48시간 넘게 두고 상태를 본다.
- CPU Basic 새 생성: 무료 계정은 불가로 보임(중). manage-spaces 가이드 요약상 Gradio/Docker의 cpu-basic 생성·복제·이동은 PRO(개인)나 Team/Enterprise 없이는 HTTP 402, Static만 무료. 위 manage-spaces, GH/huggingface/huggingface_hub/pull/5037
- 문서 일부에는 여전히 무료로 적혀 있다는 불일치 보고. 시행 시점(2026년 7월 추정)은 불확실. F/official-community-complaint-revert-free-cpu-basic-spaces-and-remove-anti-developer-sdk-restrictions/177703
- 시험: 새 Space에서 Docker + CPU Basic이 결제 없이 선택되는지 본다.

## 결정에 걸리는 점(내 추론)
- 무료로 HF를 쓰려면 ZeroGPU Gradio Space가 남는 길이고, CPU 전용 앱에는 더미 우회가 필요해 보인다.
- MotherDuck, DuckDB 파일, Render 조건은 질문에 없어 조사하지 않았다.

## 조사 뒤의 판단과 사용자 결정(2026-12-28, 메인이 덧붙임)
- 메인의 제안: 백엔드는 ZeroGPU 대신 Render, DB는 Databricks 접속부터 시험. 사용자는 채택하지 않았다.
- 사용자 결정: 처음에 준 선택지가 좁았을 수 있으므로, 콜드 스타트 없이 백엔드와 DB를 쓰는 방식을 다음 세션에서 처음부터 조사한다.
- 이 문서의 한계: 두 배포처만 보았고, 콜드 스타트를 기준으로 견주지 않았다. Databricks warehouse가 멈춘 뒤 다시 켜지는 시간도 보지 않았다.
