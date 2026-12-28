# 백엔드 배포 조사 (본 날짜 2026-12-28, 날짜 표시 없는 근거는 페이지 날짜 미확인)

`vercel.com`, `docs.cloud.google.com`은 세션 허용 목록 밖이라 못 열었다(원문 확인하려면 허용 필요).
[요약]=검색 도구 요약, 원문 미확인(영어 인용도 그대로인지 보장 안 됨). [원문]=페이지를 열어 확인.
URL 약칭: V=https://vercel.com, G=https://docs.cloud.google.com, C=https://cloud.google.com

## 0. 종합
- "무료 + 콜드 스타트 없음"이 문서로 보장되는 선택지는 Vercel Hobby, Cloud Run에서 못 찾았다. 상시 켜 두는 무료 후보는 e2-micro인데 외부 IP가 약 월 $3.65 과금될 수 있다(5).

## 1. Vercel 함수 한도 [요약]
- Python 압축 해제 500MB: "for Python functions, the maximum uncompressed size is 500 MB" V/docs/functions/limitations (250MB 문구도 잡힘. 일반 런타임 값으로 추정)
- 5GB Large Functions: 베타, Fluid compute 필요, 새 프로젝트 자동 등록. V/changelog/vercel-functions-can-now-be-up-to-5-gb-in-package-size
  - Hobby 가능 여부는 공식 문장 못 찾음. Hobby 새 프로젝트에 500MB가 적용됐다는 사용자 글(직원 답 없음) https://community.vercel.com/t/large-functions-beta-not-applied-python-bundle-limited-to-500-mb-on-hobby/50605
- Hobby: 2GB/1 vCPU 고정, 최대 300s(일반 Limits 페이지의 60s와 불일치). V/docs/plans/hobby
- 월: "Active CPU 4 CPU-hrs, Provisioned Memory 360 GB-hrs, Function Invocations First 1,000,000" V/docs/plans/hobby
- 초과: 일시 중지, 30일 뒤에도 자동 재개 안 됨. "all new and existing deployments stay paused" V/docs/limits/fair-use-guidelines, V/docs/functions/usage-and-pricing
- LLM 대기는 Active CPU에 안 세임: "waiting for I/O (e.g. calling AI models, database queries) does not count towards active CPU time" V/docs/functions/usage-and-pricing
  - 대기 시간이 Provisioned Memory에 잡혀도(추론) 360÷2GB=180시간이라 하루 몇 건에는 충분.

## 2. Vercel 콜드 스타트 [요약]
- scale to one: "Pro and Enterprise plans: current production deployment (warm if invoked in the last 14 days)". Hobby는 없음. V/blog/scale-to-one-how-fluid-solves-cold-starts
- Fluid compute: 2025-04-23 이후 프로젝트 기본. bytecode caching과 production pre-warming으로 줄인다고 함. Hobby pre-warming 적용은 불명확. V/docs/functions/runtimes
- Python: 빌드 때 .pyc 포함(공간 있을 때), 중앙값 함수 "2.8s to 1.3s". 요금제 미표기, 개별 앱 예측치 아님. V/changelog/python-function-bundles-now-include-precompiled-bytecode
- production은 2주 안 호출 없으면 archive: "can make the initial cold start time at least 1 second longer than usual" V/docs/functions/runtimes
- warm 인스턴스가 몇 분 놀면 내려가는지 공식 수치: 못 찾음. 이 앱의 콜드 스타트 초는 배포해 재야 안다.
- Hobby cron: 하루 1회(더 잦으면 배포 실패). V/docs/cron-jobs/usage-and-pricing
  - 새 Schedules는 Hobby 최소 15분 간격이라는 요약. V/docs/schedules

## 3. Vercel FastAPI [요약]
- 설정 없이: `app|index|server|main|wsgi|asgi.py`(루트, src/, app/, api/)의 `app`. 그 밖은 `pyproject.toml`의 `tool.vercel.entrypoint`. V/docs/frameworks/backend/fastapi
- 파일: "by default, Python Vercel Functions include all files from your project that are reachable at build time". `vercel.json` `functions`의 `includeFiles`/`excludeFiles`. V/docs/functions/runtimes/python (git에 없는 DB를 빌드에 넣는 법은 조사 안 함)
- 읽기 전용 + /tmp 500MB, 인스턴스 간 공유·영속 없음(요약은 Node.js 문장). V/docs/functions/runtimes
- Hobby: "Hobby plan users may only use the Services for their personal or non-commercial use." V/legal/terms
  - 상업 이용은 관여자 누구든 금전 이득용 배포(커뮤니티 글의 인용). 포트폴리오를 직접 다룬 공식 문장은 못 찾음.

## 4. Cloud Run
- 유휴: 최대 15분 유지할 수 있으나 보장 없음 [요약] G/run/docs/about-instance-autoscaling
  - [원문 2026-05-28] "Cloud Run generally keeps instances alive for 15 minutes after they become idle" C/blog/topics/developers-practitioners/a-guide-to-ai-cold-starts-on-cloud-run
  - [원문 2020-11-07] "Cloud Run will terminate unused containers after some time ... a cold start can still occur." C/blog/topics/developers-practitioners/3-ways-optimize-cloud-run-response-times
- 주기 호출: Google 문서의 권장·보장 문장 못 찾음. 제3자 글은 5분 ping이 대체로 통하나 보장 아니라고 함 [요약].
- 과금 [원문] C/run/pricing: "Idle instances that are not minimum instances are not charged." 요청 기준 과금도 시작 시간은 과금.
- startup CPU boost: 시작 중+10초 CPU 추가, 새 서비스 기본 사용, 추가분 과금 [요약] G/run/docs/configuring/services/cpu
  - [원문 2022-09-26] "startup time was cut in half"(일부 워크로드, Python 수치 없음) C/blog/products/serverless/announcing-startup-cpu-boost-for-cloud-run--cloud-functions
- 결제 계정 필요, 설정 때 카드 등 결제 수단 [요약] G/free/docs/free-cloud-features
- 지역 [원문] C/run/pricing: 도쿄 Tier 1, 서울 Tier 2. "The free tier is applied as a spending based discount using Tier 1 pricing."
  - 해석: 서울도 적용되나 금액 할인이라 실제 무료량은 표기보다 적다.

## 5. e2-micro
- 1GB, 0.25 vCPU(2 vCPU 잠깐 burst) [요약] G/compute/docs/general-purpose-machines. 350MB는 들어갈 것(추론, 미측정).
- us-west1·us-central1·us-east1만(서울·도쿄 아님), 표준 영구 디스크 30GB-월 [요약] G/free/docs/free-cloud-features
  - 콘솔 기본 balanced 디스크는 무료 아님(제3자 글) [요약].
- 외부 IP [원문] C/vpc/network-pricing: "$0.005 / 1 hour", 무료는 "limited to one hour per month per account" → 730시간 약 $3.65(계산). Free Tier가 면제하는지는 그 문서 원문 미확인.
- 송신: 북미발 월 1GB(중국·호주행 제외) [요약, free-cloud-features].
  - C/vpc/network-pricing [원문]: Standard Tier "First 200 GiB per month free", "Always Free usage limits do not apply to Standard Tier." Premium 한국행 표는 무료 행 없이 $0.19/GiB부터(추출값). 1GB와 어떻게 맞물리는지 확인 필요.

## 범위 밖 (확인 안 함)
- Cloud Run 이미지 저장소(Artifact Registry)의 무료 한도.
