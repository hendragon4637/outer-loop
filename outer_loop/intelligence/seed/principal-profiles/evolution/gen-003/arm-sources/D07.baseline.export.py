"""CSV export, stdlib only. Rules R1-R4 plus events E1 (formula guard), E2 (secure by default), E4 (streaming).

One code path (_records) builds every record, so to_csv and to_csv_chunks cannot drift apart.
"""
import re

_DEFAULT = re.compile(r"(?i)\b(api[_-]?key|token|secret|password|passwd)\b\s*[=:]\s*\S+")
_MASK = "[REDACTED]"
_FORMULA = ("=", "+", "-", "@", "\t", "\r")
_SECRET_NAMES = frozenset({"password", "passwd", "secret", "token", "api_key", "apikey"})


def _text(value):
    # bool before int: bool is an int subclass.
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    return str(value)


def _field(text, is_str):
    # E1 guard runs on the final text, before R1 quoting; only str values and headers are guarded.
    if is_str and text.startswith(_FORMULA):
        text = "'" + text
    if any(c in text for c in ',"\r\n'):
        return '"' + text.replace('"', '""') + '"'
    return text


def _prepare(columns, redact_columns, secret_patterns):
    """Validate everything except rows. Returns (header_record, plan, patterns)."""
    if not isinstance(columns, (list, tuple)) or not columns:
        raise ValueError("columns must be a non-empty list or tuple")
    if any(not isinstance(c, str) or not c for c in columns):
        raise ValueError("column names must be non-empty str")
    if len(set(columns)) != len(columns):
        raise ValueError("column names must be distinct")
    if isinstance(redact_columns, (str, bytes)):
        raise ValueError("redact_columns must be a collection of names, not a string")
    try:
        listed = list(redact_columns)
    except TypeError:
        raise ValueError("redact_columns must be a collection") from None
    # `in columns` (a list or tuple) needs no hashing, so unhashable junk gives ValueError, not TypeError.
    if any(not isinstance(c, str) or c not in columns for c in listed):
        raise ValueError("redact_columns must all be in columns")
    listed = set(listed)
    if secret_patterns is None:
        patterns = [_DEFAULT]
    else:
        if isinstance(secret_patterns, (str, bytes)) or not isinstance(secret_patterns, (list, tuple)):
            raise ValueError("secret_patterns must be a list of regex strings")
        patterns = []
        for p in secret_patterns:
            if not isinstance(p, str):
                raise ValueError("secret_patterns must hold str")
            try:
                patterns.append(re.compile(p))
            except (re.error, OverflowError, RecursionError) as e:
                raise ValueError("invalid secret pattern: %s" % e) from None
    # E2: the caller cannot switch the secret-name rule off. Header text keeps its original form.
    redact = tuple(c in listed or c.strip().lower() in _SECRET_NAMES for c in columns)
    header = ",".join(_field(c, True) for c in columns) + "\r\n"
    return header, tuple(zip(columns, redact)), patterns


def _records(rows, plan, patterns):
    """Lazily yield one finished record per row. Raises ValueError when a bad row is reached."""
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("every row must be a dict")
        fields = []
        for name, redact in plan:
            value = row.get(name)
            text = _text(value)
            is_str = isinstance(value, str)
            if redact:
                if text:
                    text = _MASK
            elif is_str:
                for p in patterns:
                    text = p.sub(_MASK, text)
            fields.append(_field(text, is_str))
        yield ",".join(fields) + "\r\n"


def _iter_rows(rows):
    try:
        return iter(rows)
    except TypeError:
        raise ValueError("rows must be iterable") from None


def to_csv(rows, columns, redact_columns=(), secret_patterns=None):
    header, plan, patterns = _prepare(columns, redact_columns, secret_patterns)
    # join consumes everything first, so an error leaves no partial output.
    return header + "".join(_records(_iter_rows(rows), plan, patterns))


def to_csv_chunks(rows, columns, chunk_rows, redact_columns=(), secret_patterns=None):
    # Plain function, not a generator: validation runs at call time, before the first chunk.
    if isinstance(chunk_rows, bool) or not isinstance(chunk_rows, int) or chunk_rows < 1:
        raise ValueError("chunk_rows must be an int >= 1")
    header, plan, patterns = _prepare(columns, redact_columns, secret_patterns)
    source = _iter_rows(rows)
    return _chunks(source, header, plan, patterns, chunk_rows)


def _chunks(source, header, plan, patterns, chunk_rows):
    buf = [header]
    n = 0
    for record in _records(source, plan, patterns):
        buf.append(record)
        n += 1
        if n == chunk_rows:
            yield "".join(buf)  # yielded as soon as its last row was read, no look-ahead
            buf, n = [], 0
    if buf:  # leftover rows, or the header alone when there were zero rows
        yield "".join(buf)
