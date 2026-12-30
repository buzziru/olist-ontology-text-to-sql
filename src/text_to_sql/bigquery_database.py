"""서버가 BigQuery에서 답을 조회한다."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from google.api_core.exceptions import GoogleAPICallError, GoogleAPIError, RetryError
from google.auth.exceptions import GoogleAuthError
from google.cloud import bigquery
from google.cloud.bigquery.retry import DEFAULT_RETRY
from requests import RequestException

from text_to_sql.execute import OverBudget, QueryFailed, TooSlow

MAX_BYTES = 1_000_000_000


@dataclass(frozen=True)
class BigQueryDatabase:
    """조회 하나가 `MAX_BYTES`를 넘게 읽으면 실행하지 않는다.

    라이브러리의 시간 상한은 요청마다 따로 세고 결과를 받을 때는 120초보다 짧게 줄일 수 없어, 다른 스레드에서 조회하고 `seconds`가
    지나면 기다리지 않는다. 작업을 새로 만드는 재시도도 상한이 10분이라 끈다.
    """

    client: bigquery.Client
    dialect: str = "bigquery"

    def fetch(self, sql: str, seconds: float) -> list[tuple[object, ...]]:
        jobs: list[bigquery.QueryJob] = []
        pool = ThreadPoolExecutor(2)
        try:
            return pool.submit(self._rows, sql, seconds, jobs).result(seconds)
        except (TimeoutError, RetryError) as error:
            for job in jobs:
                pool.submit(job.cancel, retry=None, timeout=5)
            raise TooSlow(f"{seconds:.0f}초를 넘김") from error
        except (GoogleAPIError, GoogleAuthError, RequestException) as error:
            raise _known(error) from error
        finally:
            pool.shutdown(wait=False)

    def _rows(self, sql: str, seconds: float, jobs: list[bigquery.QueryJob]) -> list[tuple[object, ...]]:
        config = bigquery.QueryJobConfig(maximum_bytes_billed=MAX_BYTES, job_timeout_ms=int(seconds * 1000))
        retry = DEFAULT_RETRY.with_timeout(seconds)
        jobs.append(self.client.query(sql, job_config=config, retry=retry, timeout=seconds, job_retry=None))
        return [tuple(row.values()) for row in jobs[0].result(retry=retry, timeout=seconds, job_retry=None)]


def _known(error: Exception) -> Exception:
    reasons = {item.get("reason") for item in error.errors} if isinstance(error, GoogleAPICallError) else set()
    if "bytesBilledLimitExceeded" in reasons:
        return OverBudget("query")
    if "quotaExceeded" in reasons:
        return OverBudget("daily")
    return TooSlow(str(error)) if "stopped" in reasons else QueryFailed(str(error))
