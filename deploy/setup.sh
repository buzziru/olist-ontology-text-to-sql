#!/bin/bash
# Google Cloud 프로젝트에 데모 백엔드의 자리를 만든다. 다시 돌려도 있는 것은 그대로 둔다.
# Cloud Shell에서 프로젝트 소유자가 돌린다: bash setup.sh <프로젝트 id>
set -euo pipefail

PROJECT=${1:?프로젝트 id를 적는다: bash setup.sh <프로젝트 id>}
REGION=us-central1
REPOSITORY_ID=1495730135 # buzziru/olist-ontology-text-to-sql. 이름과 달리 바뀌지 않는다.
SERVER=demo-server@$PROJECT.iam.gserviceaccount.com
DEPLOYER=github-deployer@$PROJECT.iam.gserviceaccount.com
LOADER=olist-bigquery-worker@$PROJECT.iam.gserviceaccount.com

step() { printf '\n== %s\n' "$1"; }
exists() { "$@" >/dev/null 2>&1; }

gcloud config set project "$PROJECT" --quiet
NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
POOL=projects/$NUMBER/locations/global/workloadIdentityPools/github

step "API 켜기"
gcloud services enable run.googleapis.com artifactregistry.googleapis.com firestore.googleapis.com \
  secretmanager.googleapis.com iamcredentials.googleapis.com sts.googleapis.com bigquery.googleapis.com

step "질문 수를 세고 질문을 저장할 Firestore"
exists gcloud firestore databases describe --database='(default)' ||
  gcloud firestore databases create --location="$REGION" --type=firestore-native

step "저장한 질문은 90일, 방문자마다의 질문 수는 3일 뒤에 지우고, 질문 본문은 색인하지 않기"
[ -n "$(gcloud firestore fields ttls list --collection-group=asked --format='value(name)')" ] ||
  gcloud firestore fields ttls update expires_at --collection-group=asked --enable-ttl --quiet
[ -n "$(gcloud firestore fields ttls list --collection-group=questions --format='value(name)')" ] ||
  gcloud firestore fields ttls update expires_at --collection-group=questions --enable-ttl --quiet
gcloud firestore indexes fields update body --collection-group=asked --disable-indexes --quiet

step "이미지 저장소. 최근 이미지 둘만 남긴다"
exists gcloud artifacts repositories describe demo --location="$REGION" ||
  gcloud artifacts repositories create demo --location="$REGION" --repository-format=docker
policy=$(mktemp)
cat >"$policy" <<'JSON'
[
  {"name": "delete-old", "action": {"type": "Delete"}, "condition": {"tagState": "any", "olderThan": "1d"}},
  {"name": "keep-two", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 2}}
]
JSON
gcloud artifacts repositories set-cleanup-policies demo --location="$REGION" --policy="$policy" --no-dry-run
rm "$policy"

step "서버 계정, 배포 계정, 데이터를 올리는 계정"
for name in demo-server github-deployer olist-bigquery-worker; do
  exists gcloud iam service-accounts describe "$name@$PROJECT.iam.gserviceaccount.com" ||
    gcloud iam service-accounts create "$name"
done
# 새 계정은 권한을 줄 수 있을 때까지 시간이 걸린다.
grant() {
  for _ in 1 2 3 4 5 6; do
    "$@" --quiet >/dev/null && return
    sleep 10
  done
  return 1
}
grant gcloud projects add-iam-policy-binding "$PROJECT" --condition=None \
  --member="serviceAccount:$SERVER" --role=roles/datastore.user
grant gcloud projects add-iam-policy-binding "$PROJECT" --condition=None \
  --member="serviceAccount:$SERVER" --role=roles/bigquery.jobUser
grant gcloud projects add-iam-policy-binding "$PROJECT" --condition=None \
  --member="serviceAccount:$DEPLOYER" --role=roles/run.admin
# 조회를 돌리고 자기가 만든 dataset만 다룬다. 키는 콘솔에서 만들어 Doppler에 BIGQUERY_KEY로 둔다.
grant gcloud projects add-iam-policy-binding "$PROJECT" --condition=None \
  --member="serviceAccount:$LOADER" --role=roles/bigquery.user
# 서버는 gold만 읽는다. gold는 text_to_sql.upload가 만든다.
bigquery() { bq --quiet --project_id="$PROJECT" --location="$REGION" "$@"; }
if exists bigquery show --dataset gold; then
  bigquery query --use_legacy_sql=false \
    "GRANT \`roles/bigquery.dataViewer\` ON SCHEMA gold TO 'serviceAccount:$SERVER'"
else
  echo "gold가 아직 없다. text_to_sql.upload로 올린 뒤 이 스크립트를 다시 돌린다."
fi
grant gcloud artifacts repositories add-iam-policy-binding demo --location="$REGION" \
  --member="serviceAccount:$DEPLOYER" --role=roles/artifactregistry.writer
grant gcloud iam service-accounts add-iam-policy-binding "$SERVER" \
  --member="serviceAccount:$DEPLOYER" --role=roles/iam.serviceAccountUser

step "GitHub Actions가 main에서만 키 파일 없이 배포 계정을 쓰게 하기"
exists gcloud iam workload-identity-pools describe github --location=global ||
  gcloud iam workload-identity-pools create github --location=global
provider=(actions --location=global --workload-identity-pool=github)
action=create-oidc
exists gcloud iam workload-identity-pools providers describe "${provider[@]}" && action=update-oidc
gcloud iam workload-identity-pools providers "$action" "${provider[@]}" \
  --issuer-uri=https://token.actions.githubusercontent.com \
  --attribute-mapping=google.subject=assertion.sub,attribute.repository_id=assertion.repository_id \
  --attribute-condition="assertion.repository_id == '$REPOSITORY_ID' && assertion.ref == 'refs/heads/main'"
grant gcloud iam service-accounts add-iam-policy-binding "$DEPLOYER" \
  --member="principalSet://iam.googleapis.com/$POOL/attribute.repository_id/$REPOSITORY_ID" \
  --role=roles/iam.workloadIdentityUser

step "비밀 값"
for name in anthropic-api-key signing-key; do
  exists gcloud secrets describe "$name" || gcloud secrets create "$name" --replication-policy=automatic
  grant gcloud secrets add-iam-policy-binding "$name" \
    --member="serviceAccount:$SERVER" --role=roles/secretmanager.secretAccessor
done
signing_key=$(gcloud secrets versions list signing-key --format='value(name)')
[ -n "$signing_key" ] ||
  openssl rand -hex 32 | tr -d '\n' | gcloud secrets versions add signing-key --data-file=-
api_key=$(gcloud secrets versions list anthropic-api-key --format='value(name)')
if [ -z "$api_key" ]; then
  read -rsp "Anthropic API 키를 붙여 넣고 Enter(화면에 보이지 않는다): " key
  echo
  [[ $key == sk-ant-* ]] || { echo "sk-ant-로 시작하지 않는다. 다시 돌린다." >&2; exit 1; }
  printf %s "$key" | gcloud secrets versions add anthropic-api-key --data-file=-
fi

step "끝. .github/workflows/deploy.yml에 아래 두 값을 적는다(비밀 값이 아니다)"
echo "PROJECT: $PROJECT"
echo "PROJECT_NUMBER: \"$NUMBER\""
