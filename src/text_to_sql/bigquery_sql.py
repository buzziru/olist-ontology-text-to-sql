"""컴파일러가 만든 질의를 BigQuery에서 같은 값을 내는 SQL로 적는다. DuckDB와 뜻이 다른 식만 바꾼다."""

import re

from sqlglot import ErrorLevel, exp

_SAFE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_MONTHS = {"MONTH": 1, "QUARTER": 3, "YEAR": 12}
_DAYS = {"DAY": 1, "WEEK": 7}
_PERCENTILE = """CREATE TEMP FUNCTION PERCENTILE_OF(items ARRAY<FLOAT64>, share FLOAT64) AS ((
  SELECT ordered[SAFE_OFFSET(CAST(FLOOR(place) AS INT64))] * (1 - place + FLOOR(place))
    + ordered[SAFE_OFFSET(CAST(CEIL(place) AS INT64))] * (place - FLOOR(place))
  FROM (SELECT ARRAY(SELECT item FROM UNNEST(items) AS item ORDER BY item) AS ordered,
    share * (ARRAY_LENGTH(items) - 1) AS place)
));
"""


def sql_for(query: exp.Expr, dialect: str) -> str:
    return bigquery_sql(query) if dialect == "bigquery" else query.sql(dialect=dialect, pretty=True)


def bigquery_sql(query: exp.Expr) -> str:
    """옮길 수 없는 식이 있으면 `sqlglot.errors.UnsupportedError`를 낸다."""
    query = query.copy()
    percentiles = _inner_first(query, exp.Median, exp.PercentileCont)
    for node in percentiles:
        node.replace(_percentile(node))
    for node in _inner_first(query, exp.Div):
        node.set("this", _float(node.this))
        if not isinstance(node.expression, exp.Literal | exp.Nullif):
            node.set("expression", exp.Nullif(this=node.expression.copy(), expression=exp.Literal.number(0)))
    for node in _inner_first(query, exp.Avg):
        _divide_sum(node)
    for node in _inner_first(query, exp.Distinct):
        for item in list(node.find_all(exp.Tuple)):
            item.replace(_as_text(item.copy()))
    for node in _inner_first(query, exp.NullSafeEQ):
        node.replace(exp.EQ(this=_as_text(node.this), expression=_as_text(node.expression)))
    for node in _inner_first(query, exp.GenerateSeries):
        start, end, step = (node.args[key] for key in ("start", "end", "step"))
        node.replace(exp.GenerateDateArray(start=start, end=end, step=step))
    for node in _inner_first(query, exp.DateDiff):
        if node.text("unit").upper() == "WEEK":
            node.set("unit", exp.var("ISOWEEK"))
    for node in _inner_first(query, exp.Window):
        _order_window(node)
    _rename(query)
    written = query.sql(dialect="bigquery", pretty=True, unsupported_level=ErrorLevel.RAISE)
    return _PERCENTILE + written if percentiles else written


def _inner_first[T: exp.Expr](query: exp.Expr, *kinds: type[T]) -> list[T]:
    """안쪽 식부터 낸다. 식을 바꿀 때 안쪽을 복사하므로, 바깥부터 바꾸면 안쪽에서 바꾼 것이 결과에 들지 않는다."""
    return list(query.find_all(*kinds))[::-1]


def _float(value: exp.Expr) -> exp.Expr:
    """NUMERIC의 나눗셈은 소수 9자리에서 잘린다."""
    return exp.cast(value.copy(), "double")


def _divide_sum(average: exp.Avg) -> None:
    """BigQuery의 `AVG`는 끝자리가 어긋나, 평균이 4.5인 것을 4.5 이상에서 빠뜨린다. 합을 개수로 나눈다.

    금액의 합을 FLOAT64로 바꿔 나눠도 99.90 셋의 평균이 99.9에 못 미치므로, 십진수로 나눈 뒤에 바꾼다.
    """
    window = average.parent if isinstance(average.parent, exp.Window) else None
    total, count = (function(this=average.this.copy()) for function in (exp.Sum, exp.Count))
    if window is not None:
        total, count = (exp.Window(**{**window.copy().args, "this": part}) for part in (total, count))
    zero = exp.Literal.number(0)
    exact = exp.cast(total, exp.DataType.Type.BIGDECIMAL)
    (window or average).replace(_float(exp.Div(this=exact, expression=exp.Nullif(this=count, expression=zero))))


def _as_text(value: exp.Expr) -> exp.Expr:
    """값이 같으면 같은 글. 빈 값도 글이 된다.

    BigQuery는 STRUCT의 가짓수를 세지 못한다. `IS NOT DISTINCT FROM`은 EXISTS 안에서 쓰지 못하고, 조인에서는 느리다.
    """
    return exp.func("TO_JSON_STRING", value.copy())


def _percentile(node: exp.Expr) -> exp.Expr:
    """BigQuery의 `PERCENTILE_CONT`는 창 함수뿐이고 집계로 쓸 수 없어, 값을 배열로 모아 임시 함수로 센다."""
    at = node.expression if isinstance(node, exp.PercentileCont) else exp.Literal.number(0.5)
    items = exp.IgnoreNulls(this=exp.ArrayAgg(this=node.this.copy()))
    return exp.func("PERCENTILE_OF", items, at.copy())


def _order_window(window: exp.Window) -> None:
    """BigQuery의 창은 오름차순에서 빈 값을 앞에 두고, 뒤에 두라고 적을 수 없다. 기간의 범위도 수로만 적는다."""
    order, spec = window.args.get("order"), window.args.get("spec")
    if order is None:
        return
    if spec is not None and spec.args.get("kind") == "RANGE":
        [by] = order.expressions
        by.set("nulls_first", True)
        if isinstance(start := spec.args["start"], exp.Interval):
            unit, count = start.text("unit").upper(), int(start.name)
            by.set("this", _months(by.this) if unit in _MONTHS else exp.func("UNIX_DATE", by.this.copy()))
            spec.set("start", exp.Literal.number(count * (_MONTHS | _DAYS)[unit]))
        return
    ordered: list[exp.Expr] = []
    for by in order.expressions:
        if not by.args.get("desc") and not by.args.get("nulls_first"):
            ordered.append(exp.Ordered(this=exp.paren(by.this.copy()).is_(exp.null()), nulls_first=True))
            by.set("nulls_first", True)
        ordered.append(by)
    order.set("expressions", ordered)


def _months(day: exp.Expr) -> exp.Expr:
    year, month = (exp.Extract(this=exp.var(part), expression=day.copy()) for part in ("YEAR", "MONTH"))
    return year * exp.Literal.number(12) + month


def _rename(query: exp.Expr) -> None:
    """BigQuery가 이름에 받지 않는 글자가 있거나 대소문자만 다른 이름을 바꾼다. DB의 컬럼은 소문자라 그대로 남는다."""
    nodes = list(query.find_all(exp.Identifier))
    kept: dict[str, str] = {}
    for name in sorted({node.name for node in nodes}, key=lambda name: (name != name.lower(), name)):
        kept.setdefault(name.lower(), name)
    renamed: dict[str, str] = {}
    for node in nodes:
        name = node.name
        if not _SAFE_NAME.fullmatch(name) or kept[name.lower()] != name:
            node.set("this", renamed.setdefault(name, f"__name{len(renamed)}"))
