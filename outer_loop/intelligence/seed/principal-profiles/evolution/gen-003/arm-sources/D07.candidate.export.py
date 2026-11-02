"""CSV export with secret redaction (stdlib only). Plan v1: R1-R4."""
import re

REDACTED = "[REDACTED]"
DEFAULT_SECRET_PATTERN = re.compile(
    r"(?i)\b(api[_-]?key|token|secret|password|passwd)\b\s*[=:]\s*\S+")


def _text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(value)
    return str(value)


_SECRET_COLUMNS = frozenset(("password", "passwd", "secret", "token", "api_key", "apikey"))
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _guard(text):
    return "'" + text if text.startswith(_FORMULA_START) else text


def _quote(text):
    if any(c in text for c in (",", '"', "\r", "\n")):
        return '"' + text.replace('"', '""') + '"'
    return text


def _prepare(columns, redact_columns, secret_patterns):
    if (not isinstance(columns, (list, tuple)) or not columns
            or not all(isinstance(c, str) and c for c in columns)
            or len(set(columns)) != len(columns)):
        raise ValueError("columns must be a non-empty list/tuple of distinct non-empty str")
    if isinstance(redact_columns, (str, bytes)):
        raise ValueError("redact_columns must be a collection of column names")
    try:
        redact = list(redact_columns)
    except TypeError:
        raise ValueError("redact_columns must be a collection of column names") from None
    if any(r not in columns for r in redact):
        raise ValueError("redact_columns must all be in columns")
    if secret_patterns is None:
        pats = [DEFAULT_SECRET_PATTERN]
    else:
        if not isinstance(secret_patterns, (list, tuple)):
            raise ValueError("secret_patterns must be a list of regex strings")
        pats = []
        for p in secret_patterns:
            if not isinstance(p, str):
                raise ValueError("secret_patterns must be regex strings")
            try:
                pats.append(re.compile(p))
            except Exception as exc:  # re.error, but also OverflowError / RecursionError
                raise ValueError("invalid secret pattern: %s" % exc) from None
    # untrusted names: the secure-by-default rule is not switchable by the caller
    flags = [c in redact or c.strip().lower() in _SECRET_COLUMNS for c in columns]
    return tuple(columns), flags, pats


def _record(row, cols, flags, pats):
    if not isinstance(row, dict):
        raise ValueError("every row must be a dict")
    out = []
    for c, red in zip(cols, flags):
        v = row.get(c)
        t = "" if v is None else _text(v)
        if t and red:
            t = REDACTED
        elif isinstance(v, str):
            for p in pats:
                t = p.sub(REDACTED, t)
            t = _guard(t)
        out.append(_quote(t))
    return ",".join(out) + "\r\n"


def _rows_iter(rows):
    try:
        return iter(rows)
    except TypeError:
        raise ValueError("rows must be an iterable of dict") from None


def _chunks(it, n, cols, flags, pats):
    buf, count = [",".join(_quote(_guard(c)) for c in cols) + "\r\n"], 0
    for row in it:
        buf.append(_record(row, cols, flags, pats))
        count += 1
        if n and count == n:
            yield "".join(buf)
            buf, count = [], 0
    if buf:
        yield "".join(buf)


def to_csv(rows, columns, redact_columns=(), secret_patterns=None):
    cols, flags, pats = _prepare(columns, redact_columns, secret_patterns)
    return "".join(_chunks(_rows_iter(rows), None, cols, flags, pats))


def to_csv_chunks(rows, columns, chunk_rows, redact_columns=(), secret_patterns=None):
    if not isinstance(chunk_rows, int) or isinstance(chunk_rows, bool) or chunk_rows < 1:
        raise ValueError("chunk_rows must be an int >= 1")
    cols, flags, pats = _prepare(columns, redact_columns, secret_patterns)
    return _chunks(_rows_iter(rows), chunk_rows, cols, flags, pats)
