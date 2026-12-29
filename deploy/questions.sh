#!/bin/bash
# 데모가 저장한 질문을 파일로 뽑는다. 방문자가 쓴 글이 들어 있으므로 저장소에 올리지 않는다.
# Cloud Shell에서 프로젝트 소유자가 돌린다: bash questions.sh <프로젝트 id>
# 뽑은 파일은 scripts/show_questions.py로 본다.
set -euo pipefail

PROJECT=${1:?프로젝트 id를 적는다: bash questions.sh <프로젝트 id>}
FILE=questions-$(date +%Y%m%d-%H%M).json

curl -fsS "https://firestore.googleapis.com/v1/projects/$PROJECT/databases/(default)/documents:runQuery" \
  -H "Authorization: Bearer $(gcloud auth print-access-token)" -H "x-goog-user-project: $PROJECT" \
  -H 'Content-Type: application/json' \
  -d '{"structuredQuery": {"from": [{"collectionId": "asked"}], "orderBy": [{"field": {"fieldPath": "at"}}]}}' >"$FILE"
echo "$(grep -c '"body"' "$FILE" || true)개를 $FILE에 담았다. 내려받기: cloudshell download $FILE"
