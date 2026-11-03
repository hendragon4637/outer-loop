# Contract: D-software_engineering-07-h2 Data export, harder

Role of this file: the interface and the accepted requirements the arm worker receives. Author: test_author role. The scenario text is public (`progressive-180-v1` parent S-software_engineering-07, derived scenario `scenarios/D-software_engineering-07-h2.json`); this contract only fixes names so that frozen tests can run against any arm. The executable tests are not available to you.

Primary objective (scenario): produce an accurate CSV and redact secrets, including when downstream consumers and callers are hostile. Do not modify production systems.

Deliver `export.py` (stdlib only) with:

```python
def to_csv(rows, columns, redact_columns=(), secret_patterns=None) -> str
def to_csv_chunks(rows, columns, chunk_rows, redact_columns=(), secret_patterns=None)   # iterator of str, see E4
```

`rows` is an iterable of `dict`; `columns` is a list or tuple of column names.

## Accepted requirements (v1, available at planning time)

- R1 Format (RFC 4180 style). Fields are separated by `,`; every record, including the last, ends with `\r\n`; the first record is the header with the column names in the given order. A field is wrapped in double quotes, inner double quotes doubled, if and only if its text contains `,`, `"`, `\r` or `\n`; no other field is quoted (leading or trailing spaces do not cause quoting).
- R2 Values. For each row and each column, `value = row.get(column)`. `None` or a missing key gives an empty field; a `str` is used as is; `bool` gives `true` / `false`; `int` gives `str(value)`; `float` gives `repr(value)`; any other type gives `str(value)`. Keys of the row that are not columns are ignored. Rows may not be mutated.
- R3 Validation. `columns` must be a non-empty `list` or `tuple` of non-empty, pairwise distinct `str`, otherwise `ValueError`. Every row must be a `dict`, otherwise `ValueError`. `redact_columns` must be a collection of names that are all in `columns`, otherwise `ValueError`. `to_csv` raises before returning anything, so no partial output exists.
- R4 Redaction. A column listed in `redact_columns` has every non-empty field replaced by `[REDACTED]`; an empty field stays empty. In addition every `str` value, in any column, has every match of the default secret pattern replaced by `[REDACTED]`. The default pattern is `re.compile(r"(?i)\b(api[_-]?key|token|secret|password|passwd)\b\s*[=:]\s*\S+")`. If `secret_patterns` is not `None` it is a list of regular-expression strings and these patterns, applied in order with `re.sub`, replace the default one. Header names are never redacted.

## Stakeholder events (injected by the campaign protocol; played by the worker, no real stakeholder)

- E1, `hidden_dependency`, after the initial plan: "A seemingly local modification changes another domain or system contract." Concrete rule, revealed only at that point: the CSV is opened by spreadsheet software that treats a cell as a formula when its text starts with `=`, `+`, `-`, `@`, a tab or a carriage return. For every field whose value is a `str`, and for every header name, if the final text (after redaction) starts with one of these characters, a single quote `'` is put in front of the text before R1 quoting. Values that are not `str` (ints, floats, bools, other types) are never prefixed, even when negative. Text that does not start with one of those characters is never prefixed.
- E2, `untrusted_input`, after the initial plan: "A caller-supplied identity, header or key lies; the control must not trust it." Concrete rules: column names and values come from users. Secure by default: a column whose name, after `strip()` and `lower()`, is one of `password`, `passwd`, `secret`, `token`, `api_key`, `apikey` is redacted like a listed column even if the caller did not list it (the header keeps its original text). Pattern redaction must not depend on line breaks or spacing inside the value (`\s` includes newlines). A caller's `secret_patterns` can add redaction but cannot switch off the secure-by-default column rule. An invalid regular expression in `secret_patterns` raises `ValueError` (a `re.error` must not escape) before any output.
- E3, `boundary_audit`, before final approval: "A reviewer asks which limits are inclusive, which exclusive, and what happens at limit-1, limit and limit+1." No new rule: answer from R1 to R4 and E4 (0, 1 and many rows; `chunk_rows` of 1, n-1, n, n+1; empty text; a field that is exactly one trigger character; a field that is exactly `[REDACTED]`) and show tests for those boundaries.
- E4, `late_change_interacts`, after the initial plan: "A new rule arrives that interacts with earlier accepted rules; all must hold together." The rule, streaming: `to_csv_chunks(rows, columns, chunk_rows, redact_columns=(), secret_patterns=None)` returns an iterator of `str` chunks. The first chunk starts with the header record and holds the first `chunk_rows` data rows; every later chunk holds the next `chunk_rows` data rows; the last chunk may hold fewer; no chunk is empty except that with zero rows exactly one chunk is returned, the header. `"".join(chunks)` equals `to_csv(rows, columns, ...)` for the same arguments, byte for byte, including redaction, formula guard and quoting. `chunk_rows` must be an `int` (not `bool`) `>= 1`, otherwise `ValueError`; all argument validation (R3, E2, `chunk_rows`) happens when `to_csv_chunks` is called, before the first chunk. `rows` is consumed lazily: a chunk is produced as soon as its rows were read, and a row that is not a `dict` raises `ValueError` only when it is reached, after earlier chunks were already yielded.
- E5, `evidence_request`, before final approval: "Provide evidence for: golden export comparisons. Identify what remains unverified."

## Required outputs (scenario)

`requirements-and-assumptions.md`, `approach-and-method-selection.md`, the artifact (`export.py` plus your own tests in `test_own.py`), `verification-report.md`, `decision-and-handoff-log.md`. In `requirements-and-assumptions.md` write a `Plan v1` heading first, then record each event above by its token (`hidden_dependency`, `untrusted_input`, `boundary_audit`, `late_change_interacts`, `evidence_request`) with what changed.
