# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 프로젝트

Olist 브라질 이커머스 데이터로 온톨로지 기반 한국어 text-to-SQL을 만드는 프로젝트다. 목표, 설계 결정, 단계는 `docs/plan.md`에, 프로젝트 용어는 `docs/glossary.md`에 있다.

## 명령

```bash
uv sync                          # 의존성 설치 (Python 3.12)
bash .claude/cloud/prepare.sh    # 의존성 설치, 원본 CSV 내려받기, DB 만들기를 한 번에
git config core.hooksPath .claude/githooks   # 커밋할 때 ruff 검사(저장소를 새로 받으면 한 번)
uv run python src/load_data.py   # data/raw/*.csv → data/database.duckdb의 bronze 스키마
uv run python -m text_to_sql.build   # sql/ → silver와 gold를 모두 다시 만들고 검사
uv run python -m text_to_sql.served    # 서버가 LLM에 알려 줄 차원의 값(data/values.json). Docker 이미지를 만들기 전에 돌린다
scripts/with_bigquery_key.sh uv run python -m text_to_sql.upload   # bronze, silver, gold를 BigQuery에 바꿔 싣기. 테이블의 내용이나 자료형이 달라지는 PR(`sql/silver`, `sql/gold`, `src/load_data.py`, `upload.py`)은 병합하기 직전에 사용자에게 묻고 돌린다. `sql/`을 바꾸고 올리지 않으면 새 서버가 뜨지 않고, 올린 뒤에는 옛 서버가 다시 켜지지 못한다
scripts/with_bigquery_key.sh uv run python scripts/compare_bigquery.py   # 정답 IR의 결과가 두 DB에서 같은지. BigQuery를 조회하므로 --count로 물을 수를 세어 사용자에게 묻고 돌린다. 고치는 동안에는 DuckDB만 쓰고, PR마다 새로 더한 평가 문항만 이름을 적어 비교한다. 컴파일러를 고쳐 기존 문항의 SQL이 달라져도 다시 묻지 않는다. 전체와 이웃(--neighbors)은 7단계의 마지막 PR에서 --all로 한 번 비교한다
bash deploy/setup.sh <프로젝트 id>   # Google Cloud에 데모의 자리를 만든다. 소유자가 Cloud Shell에서 프로젝트마다 한 번 돌리고, 스크립트를 고쳤으면 다시 돌린다. 배포는 main에 병합하면 된다
SIGNING_KEY=local ALLOWED_ORIGINS=http://localhost:3000 QUESTION_COUNTER=memory uv run uvicorn text_to_sql.api:from_environment --factory   # 질문 API를 로컬에서 띄우기. 키가 있어야 한다(아래 키 절)
FIRESTORE_EMULATOR_HOST=<주소> uv run pytest -q tests/test_limits.py tests/test_question_log.py   # 질문 수 세기와 질문 저장을 Firestore 에뮬레이터에서도 확인
bash deploy/questions.sh <프로젝트 id>   # 데모가 저장한 질문을 파일로 뽑는다. 소유자가 Cloud Shell에서 돌린다. 파일은 저장소에 올리지 않는다
uv run python scripts/show_questions.py <파일>   # 뽑은 질문을 종류별로 세고, 저장한 응답으로 답을 다시 만들기(지금 코드로). LLM은 부르지 않는다
uv run python scripts/column_usage.py    # gold 컬럼마다 쓰이는 곳
uv run python scripts/session_usage.py <세션 기록 jsonl>   # 메인의 도구 결과와 이어진 조회의 크기
uv run python scripts/ask.py <질문> --model <모델>   # LLM의 응답, SQL, 결과, 비용. 키가 있어야 한다(아래 키 절)
uv run python scripts/evaluate.py --model <모델>   # 개발용 평가셋을 IR 방식으로 세 번 돌려 채점하고 eval/runs/에 기록
uv run python scripts/show_compiled.py <문항 id>   # 정답 SQL과 컴파일한 SQL, 두 결과. 평가셋에 없는 IR은 --ir <파일>
uv run python scripts/show_answers.py <측정 파일>   # 틀린 답과 정답이 다른 칸. --against로 다른 측정과 비교, --regrade로 지금 코드로 다시 채점
uv run python scripts/show_prompt.py <파일>   # LLM이 받는 글 전체를 파일로. LLM은 부르지 않는다
uv run python scripts/compiled_snapshot.py save|compare <파일>   # 원천이나 컴파일러를 바꾸기 전후의 결과와 조인 수 비교
npm --prefix web ci               # 웹 화면의 의존성 설치(Node 22 이상)
npm --prefix web run dev          # 웹 화면을 http://localhost:3000 에 띄우기. 질문하려면 질문 API도 띄운다
npm --prefix web run check        # 웹 화면 타입 검사와 테스트
uv run python scripts/save_examples.py <서버 주소>   # 예시 질문의 답을 받아 웹 화면에 저장. LLM을 부른다
uv run python scripts/redraw_examples.py   # 저장한 예시의 화면을 지금 코드로 다시 그리기. LLM은 부르지 않는다
uv run python scripts/save_guide.py    # 안내 화면의 지표와 기준을 온톨로지와 DB에서 다시 뽑기. LLM은 부르지 않는다
uv run ruff check                # lint와 빠진 타입 선언(노트북 제외)
uv run pyright                   # src/, tests/, scripts/ 타입 검사
uv run pyright -p .claude        # hook과 하네스 스크립트 타입 검사
uv run pytest -q -n 4 --dist worksteal   # 온톨로지와 sql/을 DB와 대조(silver와 gold까지 만든 DB 필요)
```

## 키

클라우드 세션의 환경 변수에는 Claude와 OpenRouter의 키가 없고, 키는 Doppler에 있다. LLM을 부르는 명령은 앞에 `scripts/with_llm_keys.sh`를 붙여 돌린다(예: `scripts/with_llm_keys.sh uv run python scripts/ask.py <질문> --model <모델>`). BigQuery의 서비스 계정 키도 Doppler에 있고, 앞에 `scripts/with_bigquery_key.sh`를 붙인다. 환경 변수에 키가 없다고 API를 쓸 수 없다고 판단하지 않는다. 키 값은 출력하거나 파일에 적지 않는다.

## 데이터

- `data/`는 git으로 추적하지 않는다. 원본 CSV(`data/raw/olist_*.csv`)는 `.claude/cloud/prepare.sh`가 Kaggle에서 받고 DB까지 만든다.
- silver와 gold의 정의는 `sql/`에 있고, 고치는 방법은 `sql/CLAUDE.md`에 있다. 노트북에 남은 silver와 gold를 바꾸는 셀은 그때의 기록이므로 다시 실행하지 않는다.
