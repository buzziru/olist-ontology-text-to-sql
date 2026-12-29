#!/bin/bash
# Doppler에서 BigQuery 서비스 계정의 키를 받아 이 명령에만 넘긴다. 값은 출력하지 않는다.
BIGQUERY_KEY=$(curl -sSf 'https://api.doppler.com/v3/configs/config/secrets/download?project=text-to-sql&config=dev&format=json' |
  python3 -I -c "import json,sys;print(json.load(sys.stdin)['BIGQUERY_KEY'])") || exit 1
BIGQUERY_KEY="$BIGQUERY_KEY" exec "$@"
