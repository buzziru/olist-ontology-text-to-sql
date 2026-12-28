# 백엔드·DB 배포처 조사 2 (본 날짜 2026-12-28, 페이지 날짜 표시 없으면 본 날짜)

약어: MD=motherduck.com/docs, FLY=fly.io, RD=render.com, RDC=community.render.com/t, HF=huggingface.co, KY=www.koyeb.com, DD=duckdb.org/docs
표시: **[원문]** 페이지를 받아 문장 확인. **[미확인]** WebSearch 결과만(원문 미확인). `docs.fly.io`, `docs.railway.com`도 프록시가 막아 열지 못했다.

## 요약(계산은 추론)
- 무료이면서 안 잠드는 후보: Fly.io Free 플랜(카드 필요, 월 $5 사용분), Oracle A1(유휴 회수 위험). Render는 핑으로 깨워 두기가 가능해 보이나 직원이 남용이라고 답한 글이 있다.
- 가장 싼 유료: Railway Hobby $5/월(서비스 50개, 늘 켬, $5 사용분 포함). Render는 서비스당 $7.

## 1. MotherDuck
- [원문] Lite $0: "includes 10 Compute Unit (CU) hours on Pulse and 10 GB of storage per month". MD/about-motherduck/billing/managing-billing.md
- [원문] 카드 없이 넘으면 청구 없이 느려진다(같은 URL): "MotherDuck doesn't invoice usage on it. Instead, the organization shares a daily compute budget of 20 minutes of CPU time, which refills continuously over 24 hours... queries keep running but are limited to a quarter of a CPU core". 긴 질의는 시간 제한에 걸려 실패할 수 있다. 카드를 넣으면 초과분 청구, 지출 상한 없음.
  - 월 10 CU시간과 하루 20분 CPU의 관계는 문서에 설명이 없다.
- [원문] 7일 체험 뒤 플랜을 안 고르면 접속 차단(같은 URL).
- [원문] Pulse 시작 시간 "~100ms", cooldown 1초. MD/about-motherduck/billing/duckling-sizes.md 첫 접속의 인증·카탈로그 시간은 수치를 못 찾음.
- [원문] 외부 접속: `duckdb.connect("md:my_db", config={"motherduck_token": ...})` 또는 환경 변수 `motherduck_token`("it will be used automatically"). `motherduck` 확장을 `extensions.duckdb.org`에서 내려받는다. MD/key-tasks/authenticating-and-connecting-to-motherduck/llms-full.txt
- [원문] Read scaling(읽기 전용 토큰 방식)은 Lite에 없다(pricing.md 표). MD/about-motherduck/billing/pricing.md
- 확인 안 함: 토큰 만료, 지원 DuckDB 버전(MD/duckdb-versions.json).

## 2. Fly.io
- [원문] "Start on the Free plan with $1 of welcome credit, no credit card required... The Free plan gives $5 of usage every month after you add a card." Machine 3개까지. FLY/pricing.md
- [원문] $5를 다 쓰면 "you move to Developer and keep running"(그 달 전체 청구, 구매 크레딧 차감). 카드 없이 welcome credit(최대 7일)이 끝나면 Machine이 중지·삭제될 수 있다. FLY/llms-full.txt
- [원문] shared-cpu-1x 256MB $2.19/월, RAM 추가 "$6.00 per GB per month". 정지 Machine은 rootfs GB당 $0.15. (pricing.md)
  - 계산: 512MB = $3.69(버지니아), 도쿄 ×1.308 ≈ $4.83. 둘 다 $5 안이나 전송료(아시아 $0.04/GB)는 별도. 도쿄는 여유가 거의 없다.
- [미확인] "Resume from suspend: a few hundred ms; Cold start: ~2+ seconds". `auto_stop_machines="suspend"`, `auto_start_machines=true`. resume은 보장되지 않아 cold start가 될 수 있다. FLY/docs/reference/suspend-resume/ (suspend의 메모리 상한 조건은 확인 못 함)

## 3. Railway
- [원문] https://railway.com/pricing.md
  - Free: "$0/month with $5 of monthly usage credits. No credit card required. Services are serverless: they sleep after 5 to 10 minutes without outbound traffic and wake on the next request; Hobby and above run always-on." 서비스당 1 vCPU/0.5GB, 프로젝트 1개, 서비스 3개, 커스텀 도메인 0.
  - Hobby: "$5/month, including $5 of monthly usage credits". 프로젝트 50, 서비스 50.
  - 단가: 메모리 GB당 $10/월, vCPU당 $20/월, egress $0.05/GB.
  - 사용량 hard limit에 닿으면 워크로드를 내린다.
- 계산: 0.35GB 늘 켬 ≈ $3.5+CPU 약간 → Hobby $5 안. 앱 하나가 비슷한 크기 더 늘면 초과분 청구.
- 깨어나는 시간: 찾지 못함.

## 4. Render 무료 [미확인]
- 512MB, 0.1 CPU. "spin down... no incoming traffic for 15 consecutive minutes", 깨어나기 "about a minute". "750 Free instance hours per workspace per calendar month", 다 쓰면 그 달 무료 서비스 전부 정지. RD/docs/faq
  - 계산: 31일 = 744시간이라 1개만 늘 켤 수 있다.
- 핑: 금지하는 약관 조항은 찾지 못함(AUP 원문을 못 봄). 커뮤니티 직원 답변은 임의로 깨워 두기를 남용이라 하고 유료를 권함(약 935일 전 글). RDC/concerned-about-the-15-mins-shutdown-on-free-plan/4605
- 유료 최저: $7/월, 512MB, 잠들지 않음(CPU 0.5, 이름 "Starter"는 확실치 않음). RD/pricing

## 5. Hugging Face [미확인]
- PRO $9/월. HF/pricing
- "Gradio and Docker Spaces... require a paid plan" 생성 시: 개인 PRO, 조직 Team/Enterprise. 무료 계정은 ZeroGPU Gradio 2개까지. HF/docs/hub/en/spaces-overview (PRO는 생성 가능)
- 기존 무료 Space 수정: 공식 문구는 생성·복제만 말함. 포럼은 엇갈림(수정하면 PRO를 요구할 수 있다 / 파일 재배포가 됐다). https://discuss.huggingface.co/t/docker-sdk-now-marked-as-paid-when-creating-a-new-space/177580/3 확정 못 함. 시험: 기존 Space에 push.
- 잠들기: cpu-basic은 48시간 뒤. HF/docs/huggingface_hub/en/package_reference/space_runtime
- 하루 1회 호출로 막기: 확인 못 함. 비공식 글은 가능성을 말하면서도 실제 브라우저 방문을 쓴다. https://dev.to/0xkoji/prevent-hugging-face-spaces-from-sleeping-with-github-actions-agent-browser-2p4f
- PRO여도 cpu-basic은 잠든다고 보는 것은 추론(수면 규칙이 하드웨어 기준).

## 6. Koyeb, Oracle [미확인]
- Koyeb 무료: "automatically scales down to zero when it doesn't receive any traffic for 1 hour", 끄거나 바꿀 수 없음. KY/docs/run-and-scale/scale-to-zero
  - Mistral 인수 발표(2026-02): 신규 가입은 Pro 이상 유료만. 무료 문서와 충돌. 새 계정의 무료는 없다고 보는 편이 안전(추론). KY/blog/koyeb-is-joining-mistral-ai-to-build-the-future-of-ai-infrastructure
- Oracle A1 Always Free: "first 1,500 OCPU hours and 9,000 GB hours per month" = 2 OCPU, 12GB.
- 유휴 회수: 7일간 CPU 95백분위 <20%, 네트워크 <20%, 메모리 <20%(A1)이면 유휴, 회수될 수 있음. https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm
  - 추론: 이 데모(350MB/12GB, 방문 적음)는 유휴 조건에 해당한다. PAYG 전환 시 면제 여부는 공식 근거 못 찾음.

## 7. DuckDB-Wasm [미확인]
- `ATTACH 'https://...duckdb'` 지원, 읽기 전용. DD/1.4/sql/statements/attach
- HTTPS 강제, 파일 서버에 CORS 필요. https://github.com/duckdb/duckdb-wasm
- 범위 요청이 안 되면 전체 내려받기나 오류. Firefox 문제 보고 있음. DD/current/clients/wasm/known_issues
- 메모리 상한 4GB, 기본 단일 스레드. DD/current/clients/wasm/overview
- 처음 받는 크기(공식 수치 못 찾음): 제3자 측정 v1.32.0 EH 엔진 원본 약 34MB, gzip 약 7.6MB, 확장 별도. https://github.com/ghaliomar/quick-tools/issues/54 (검색 묶음이라 어느 글의 수치인지 특정 못 함)
- 45MB DB는 범위 요청이 되면 읽는 부분만 받는다(추론). 실제 전송량은 측정 필요.
