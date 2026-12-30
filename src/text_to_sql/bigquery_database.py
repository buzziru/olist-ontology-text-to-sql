"""서버가 BigQuery에서 답을 조회한다."""

from concurrent.futures import TimeoutError as NotDone
from contextlib import suppress
from dataclasses import dataclass
from time import monotonic

from google.api_core.exceptions import GoogleAPICallError, GoogleAPIError
from google.auth.exceptions import GoogleAuthError
from google.cloud import bigquery
from google.cloud.bigquery.retry import DEFAULT_RETRY
from requests import RequestException

from text_to_sql.execute import OverBudget, QueryFailed, TooSlow

MAX_BYTES = 1_000_000_000
_FAILURES = (GoogleAPIError, GoogleAuthError, RequestException)


@dataclass(frozen=True)
class BigQueryDatabase:
    """조회 하나가 `MAX_BYTES`를 넘게 읽으면 실행하지 않는다. 라이브러리가 작업을 새로 만드는 재시도는 상한이 10분이라 끈다."""

    client: bigquery.Client
    dialect: str = "bigquery"

    def fetch(self, sql: str, seconds: float) -> list[tuple[object, ...]]:
        end = monotonic() + seconds
        config = bigquery.QueryJobConfig(maximum_bytes_billed=MAX_BYTES, job_timeout_ms=int(seconds * 1000))
        retry = DEFAULT_RETRY.with_timeout(seconds)
        try:
            job = self.client.query(sql, job_config=config, retry=retry, timeout=seconds, job_retry=None)
        except _FAILURES as error:
            raise _known(error) from error
        try:
            found = job.result(retry=retry, timeout=max(end - monotonic(), 0.1), job_retry=None)
            return [tuple(row.values()) for row in found]
        except NotDone as error:
            with suppress(*_FAILURES):
                job.cancel(retry=None, timeout=2)
            raise TooSlow(f"{seconds:.0f}초를 넘김") from error
        except _FAILURES as error:
            raise _known(error) from error


def _known(error: Exception) -> Exception:
    reasons = {item.get("reason") for item in error.errors} if isinstance(error, GoogleAPICallError) else set()
    if "bytesBilledLimitExceeded" in reasons:
        return OverBudget("query")
    if "quotaExceeded" in reasons:
        return OverBudget("daily")
    return TooSlow(str(error)) if "stopped" in reasons else QueryFailed(str(error))
