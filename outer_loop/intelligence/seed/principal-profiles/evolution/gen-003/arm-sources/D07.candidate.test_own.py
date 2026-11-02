import copy
import csv
import io
import random
import re
import unittest
from decimal import Decimal

from export import to_csv, to_csv_chunks

R = "[REDACTED]"


# ---------------------------------------------------------------- Plan v1 (R1-R4)
class TestR1Format(unittest.TestCase):
    def test_header_only_no_rows(self):
        self.assertEqual(to_csv([], ["a", "b"]), "a,b\r\n")

    def test_every_record_ends_crlf(self):
        self.assertEqual(to_csv([{"a": "1", "b": "2"}, {"a": "3", "b": "4"}], ["a", "b"]),
                         "a,b\r\n1,2\r\n3,4\r\n")

    def test_column_order_follows_columns(self):
        self.assertEqual(to_csv([{"a": 1, "b": 2}], ["b", "a"]), "b,a\r\n2,1\r\n")

    def test_quote_iff_special(self):
        cases = {"a,b": '"a,b"', 'say "hi"': '"say ""hi"""', "l1\nl2": '"l1\nl2"',
                 "l1\r\nl2": '"l1\r\nl2"', "x\ry": '"x\ry"', " pad ": " pad ",
                 "plain": "plain", "": ""}
        for text, field in cases.items():
            with self.subTest(text=text):
                self.assertEqual(to_csv([{"a": text, "b": "z"}], ["a", "b"]),
                                 "a,b\r\n" + field + ",z\r\n")

    def test_header_is_quoted_by_same_rule(self):
        self.assertEqual(to_csv([], ["a,b", 'c"d']), '"a,b","c""d"\r\n')

    def test_single_column_empty_field_unquoted(self):
        self.assertEqual(to_csv([{"a": None}], ["a"]), "a\r\n\r\n")


class TestR2Values(unittest.TestCase):
    def one(self, v):
        return to_csv([{"a": v}], ["a", "b"]).split("\r\n")[1]

    def test_none_and_missing_empty(self):
        self.assertEqual(self.one(None), ",")
        self.assertEqual(to_csv([{}], ["a", "b"]), "a,b\r\n,\r\n")

    def test_scalar_types(self):
        cases = [("s", "s"), (True, "true"), (False, "false"), (0, "0"), (-5, "-5"),
                 (10 ** 30, "1" + "0" * 30), (1.0, "1.0"), (0.1, "0.1"), (1e16, "1e+16"),
                 (float("nan"), "nan"), (float("inf"), "inf"), (-0.0, "-0.0"),
                 ([1, 2], '"[1, 2]"'), (Decimal("1.50"), "1.50"), (b"x", "b'x'")]
        for v, want in cases:
            with self.subTest(v=v):
                self.assertEqual(self.one(v), want + ",")

    def test_bool_is_not_int(self):
        self.assertEqual(self.one(True), "true,")

    def test_extra_keys_ignored_and_row_not_mutated(self):
        row = {"a": "1", "zzz": "2", 5: "k"}
        before = copy.deepcopy(row)
        self.assertEqual(to_csv([row], ["a"]), "a\r\n1\r\n")
        self.assertEqual(row, before)

    def test_generator_rows(self):
        self.assertEqual(to_csv(({"a": i} for i in range(2)), ["a"]), "a\r\n0\r\n1\r\n")


class TestR3Validation(unittest.TestCase):
    def bad(self, **kw):
        args = dict(rows=[{"a": 1}], columns=["a"])
        args.update(kw)
        with self.assertRaises(ValueError):
            to_csv(**args)

    def test_bad_columns(self):
        for cols in ([], (), "ab", None, {"a"}, ["a", ""], ["a", "a"], ["a", 1], [None], 5):
            with self.subTest(cols=cols):
                self.bad(columns=cols)

    def test_columns_tuple_ok(self):
        self.assertEqual(to_csv([], ("a", "b")), "a,b\r\n")

    def test_case_and_space_columns_are_distinct(self):
        self.assertEqual(to_csv([], ["a", "A", " a"]), "a,A, a\r\n")

    def test_rows_must_be_dicts(self):
        for rows in ([1], ["a"], [None], [[1]], [("a", 1)], [{"a": 1}, 5], 7, None):
            with self.subTest(rows=rows):
                self.bad(rows=rows)

    def test_redact_columns_must_be_known_collection(self):
        for rc in (["zz"], ("a", "zz"), "a", {"b"}, [1], 5, None):
            with self.subTest(rc=rc):
                self.bad(redact_columns=rc)

    def test_redact_columns_collections_accepted(self):
        for rc in (["a"], ("a",), {"a"}, frozenset({"a"}), []):
            with self.subTest(rc=rc):
                to_csv([{"a": "x"}], ["a"], redact_columns=rc)

    def test_bad_last_row_gives_no_output(self):
        with self.assertRaises(ValueError):
            to_csv(iter([{"a": 1}, {"a": 2}, "bad"]), ["a"])


class TestR4Redaction(unittest.TestCase):
    def test_listed_column(self):
        self.assertEqual(to_csv([{"a": "x", "b": "y"}], ["a", "b"], redact_columns=["a"]),
                         "a,b\r\n%s,y\r\n" % R)

    def test_listed_column_empty_stays_empty(self):
        rows = [{"a": ""}, {"a": None}, {}, {"a": 0}, {"a": False}, {"a": " "}]
        self.assertEqual(to_csv(rows, ["a", "b"], redact_columns=["a"]),
                         "a,b\r\n,\r\n,\r\n,\r\n%s,\r\n%s,\r\n%s,\r\n" % (R, R, R))

    def test_header_not_redacted(self):
        self.assertEqual(to_csv([], ["token=abc"], redact_columns=["token=abc"]), "token=abc\r\n")

    def test_default_pattern_any_column(self):
        cases = {"api_key=abc": R, "API-KEY: abc": R, "apikey:abc": R, "token = x": R,
                 "my password:hunter2 ok": "my %s ok" % R, "Passwd=1 secret:2": "%s %s" % (R, R),
                 "passwordx: 1": "passwordx: 1", "tokens: 1": "tokens: 1",
                 "secret": "secret", "token:": "token:", "xtoken=1": "xtoken=1"}
        for text, want in cases.items():
            with self.subTest(text=text):
                self.assertEqual(to_csv([{"c": text}], ["c"]), "c\r\n%s\r\n" % want)

    def test_non_str_not_pattern_redacted(self):
        self.assertEqual(to_csv([{"c": [("token=1")]}], ["c"]), "c\r\n['token=1']\r\n")

    def test_custom_replaces_default(self):
        self.assertEqual(to_csv([{"c": "token=1 foo"}], ["c"], secret_patterns=[r"foo"]),
                         "c\r\ntoken=1 %s\r\n" % R)

    def test_empty_list_disables_patterns(self):
        self.assertEqual(to_csv([{"c": "token=1"}], ["c"], secret_patterns=[]), "c\r\ntoken=1\r\n")

    def test_patterns_applied_in_order(self):
        # second pattern sees the output of the first
        self.assertEqual(to_csv([{"c": "foo"}], ["c"], secret_patterns=["foo", "RED"]),
                         "c\r\n[%s" % R + "ACTED]\r\n")

    def test_redaction_marker_literal_survives(self):
        self.assertEqual(to_csv([{"c": R}], ["c"]), "c\r\n%s\r\n" % R)

# ---------------------------------------------------------------- E1 hidden_dependency (formula guard)
class TestE1FormulaGuard(unittest.TestCase):
    def cell(self, v, cols=("a", "b"), **kw):
        return to_csv([{"a": v}], list(cols), **kw).split("\r\n", 1)[1]

    def test_each_trigger_char_gets_quote(self):  # R2/R4 touched
        for ch in "=+-@\t\r":
            with self.subTest(ch=repr(ch)):
                want = "'" + ch + "x"
                if ch == "\r":
                    want = '"' + want + '"'  # R1: \r forces quoting after the guard
                self.assertEqual(self.cell(ch + "x"), want + ",\r\n")

    def test_single_trigger_char_field(self):  # boundary
        self.assertEqual(self.cell("="), "'=,\r\n")
        self.assertEqual(self.cell("\r"), "\"'\r\",\r\n")

    def test_no_prefix_when_not_leading(self):
        self.assertEqual(self.cell(" =x"), " =x,\r\n")
        self.assertEqual(self.cell("'=x"), "'=x,\r\n")
        self.assertEqual(self.cell("x=1"), "x=1,\r\n")
        self.assertEqual(self.cell("1+1"), "1+1,\r\n")
        self.assertEqual(self.cell(""), ",\r\n")

    def test_prefix_then_quote_rule(self):  # R1 interaction
        self.assertEqual(self.cell("=a,b"), "\"'=a,b\",\r\n")
        self.assertEqual(self.cell('=say "x"'), "\"'=say \"\"x\"\"\",\r\n")
        self.assertEqual(self.cell("\tcmd"), "'\tcmd,\r\n")  # tab alone is not a quoting trigger

    def test_non_str_never_prefixed(self):  # R2 interaction
        class Eq:
            def __str__(self):
                return "=cmd"
        for v, want in [(-5, "-5"), (-1.5, "-1.5"), (-0.0, "-0.0"), (Decimal("-1"), "-1"),
                        (float("-inf"), "-inf"), (Eq(), "=cmd"), (-(10 ** 20), "-" + "1" + "0" * 20)]:
            with self.subTest(v=v):
                self.assertEqual(self.cell(v), want + ",\r\n")

    def test_header_guarded(self):  # R1 header interaction
        self.assertEqual(to_csv([], ["=x", "+y", "@z", "-w", "\tt", "ok"]),
                         "'=x,'+y,'@z,'-w,'\tt,ok\r\n")
        self.assertEqual(to_csv([], ["\ra"]), "\"'\ra\"\r\n")

    def test_guard_uses_final_text_after_redaction(self):  # R4 interaction
        self.assertEqual(self.cell("token=abc"), R + ",\r\n")
        self.assertEqual(self.cell("=token=abc"), "'=" + R + ",\r\n")
        self.assertEqual(self.cell("-password: x"), "'-" + R + ",\r\n")
        self.assertEqual(self.cell("=foo", secret_patterns=["=foo"]), R + ",\r\n")
        self.assertEqual(self.cell("=x", redact_columns=["a"]), R + ",\r\n")

    def test_golden(self):
        rows = [{"a": "=1+1", "b": -3}, {"a": "@SUM(A1)", "b": "-2"}]
        self.assertEqual(to_csv(rows, ["a", "b"]), "a,b\r\n'=1+1,-3\r\n'@SUM(A1),'-2\r\n")

# ---------------------------------------------------------------- E2 untrusted_input
class TestE2UntrustedInput(unittest.TestCase):
    def test_secure_default_column_names(self):  # R4 touched
        for name in ("password", "PASSWD", " Secret ", "Token", "API_KEY", "ApiKey", "apikey",
                     "secret", "passwd", "api_key", "token"):
            with self.subTest(name=name):
                out = to_csv([{name: "hunter2", "o": "keep"}], [name, "o"])
                self.assertEqual(out, "%s,o\r\n%s,keep\r\n" % (name, R))

    def test_header_keeps_original_text(self):
        self.assertTrue(to_csv([], [" Token "]).startswith(" Token \r\n"))

    def test_near_names_not_redacted(self):
        for name in ("api-key", "passwords", "tok en", "my_token", "pass", "api key"):
            with self.subTest(name=name):
                self.assertEqual(to_csv([{name: "v"}], [name]), name + "\r\nv\r\n")

    def test_secure_column_values(self):  # R2 interaction: empty stays empty, non-str redacted
        rows = [{"token": ""}, {"token": None}, {}, {"token": 0}, {"token": 1.5}, {"token": False}]
        self.assertEqual(to_csv(rows, ["token"]),
                         "token\r\n\r\n\r\n\r\n%s\r\n%s\r\n%s\r\n" % (R, R, R))

    def test_callers_cannot_switch_rule_off(self):
        for kw in ({"secret_patterns": []}, {"secret_patterns": ["zzz"]}, {"redact_columns": []},
                   {"redact_columns": ["x"]}):
            with self.subTest(kw=kw):
                self.assertEqual(to_csv([{"password": "p", "x": "q"}], ["password", "x"], **kw)
                                 .split("\r\n")[1].split(",")[0], R)

    def test_listed_and_secure_column_together(self):
        self.assertEqual(to_csv([{"token": "t"}], ["token"], redact_columns=["token"]),
                         "token\r\n%s\r\n" % R)

    def test_pattern_ignores_line_breaks_and_spacing(self):  # R4 interaction
        cases = {"password:\nhunter2": R, "token\n=\nabc": R, "api_key \t : \r\n x": R,
                 "a\npassword: x\nb": '"a\n%s\nb"' % R, "x\r\ntoken=1": '"x\r\n%s"' % R}
        for text, field in cases.items():
            with self.subTest(text=text):
                self.assertEqual(to_csv([{"c": text}], ["c"]), "c\r\n%s\r\n" % field)

    def test_invalid_regex_is_valueerror_before_output(self):  # R3 interaction
        bad = ["(", "[a", "*", "a**", "a{99999999999}", "(" * 3000, "\\1", "[z-a]"]
        for pat in bad:
            with self.subTest(pat=pat[:12]):
                for rows in ([{"a": 1}], []):
                    with self.assertRaises(ValueError) as cm:
                        to_csv(rows, ["a"], secret_patterns=["ok", pat])
                    self.assertNotIsInstance(cm.exception, re.error)

    def test_bad_pattern_arguments(self):
        for sp in ("token", 5, [5], [None], [b"x"], ["ok", 1]):
            with self.subTest(sp=sp):
                with self.assertRaises(ValueError):
                    to_csv([], ["a"], secret_patterns=sp)

    def test_tuple_patterns_accepted(self):
        self.assertEqual(to_csv([{"a": "foo"}], ["a"], secret_patterns=("foo",)), "a\r\n%s\r\n" % R)

# ---------------------------------------------------------------- E4 late_change_interacts (streaming)
MIXED = [
    {"id": 1, "name": "=SUM(A1)", "note": "a,b", "token": "t1"},
    {"id": -2, "name": "plain", "note": "multi\nline password:\nx", "token": ""},
    {"id": 3, "name": "@x", "note": 'q"uote', "token": 7},
    {"id": 4.5, "name": "\tTab", "note": None},
    {"id": True, "name": "+1", "note": "api_key=abc rest"},
    {"id": 6, "name": "[REDACTED]", "note": "-"},
    {"id": 7},
]
MCOLS = ["id", "name", "note", "token"]


class TestE4Chunks(unittest.TestCase):
    def test_join_equals_to_csv_for_all_chunk_sizes(self):  # R1,R2,R4,E1,E2 all hold together
        for kw in ({}, {"redact_columns": ["note"]}, {"secret_patterns": ["pl.in"]},
                   {"secret_patterns": [], "redact_columns": ["id"]}):
            want = to_csv(MIXED, MCOLS, **kw)
            for n in range(1, len(MIXED) + 3):
                with self.subTest(kw=kw, n=n):
                    self.assertEqual("".join(to_csv_chunks(MIXED, MCOLS, n, **kw)), want)

    def test_chunk_shapes_around_n(self):  # boundary audit n-1, n, n+1
        rows = [{"a": i} for i in range(5)]
        header = "a\r\n"
        def chunks(k):
            return list(to_csv_chunks(rows, ["a"], k))
        self.assertEqual(chunks(1), [header + "0\r\n"] + ["%d\r\n" % i for i in (1, 2, 3, 4)])
        self.assertEqual(chunks(4), [header + "0\r\n1\r\n2\r\n3\r\n", "4\r\n"])  # n-1
        self.assertEqual(chunks(5), [header + "0\r\n1\r\n2\r\n3\r\n4\r\n"])       # n
        self.assertEqual(chunks(6), [header + "0\r\n1\r\n2\r\n3\r\n4\r\n"])       # n+1
        self.assertEqual(chunks(2), [header + "0\r\n1\r\n", "2\r\n3\r\n", "4\r\n"])
        self.assertEqual(chunks(10 ** 9), chunks(5))

    def test_no_empty_chunk_on_exact_multiple(self):
        out = list(to_csv_chunks([{"a": 1}] * 4, ["a"], 2))
        self.assertEqual(len(out), 2)
        self.assertTrue(all(out))

    def test_zero_rows_single_header_chunk(self):
        for n in (1, 2, 100):
            for rows in ([], iter([])):
                with self.subTest(n=n):
                    self.assertEqual(list(to_csv_chunks(rows, ["a", "=b"], n)), ["a,'=b\r\n"])

    def test_one_row(self):
        for n in (1, 2):
            self.assertEqual(list(to_csv_chunks([{"a": 1}], ["a"], n)), ["a\r\n1\r\n"])

    def test_returns_iterator_of_str(self):
        it = to_csv_chunks(MIXED, MCOLS, 2)
        self.assertIs(iter(it), it)
        self.assertTrue(all(isinstance(c, str) for c in it))

    def test_chunk_rows_validation_at_call_time(self):
        for n in (0, -1, True, False, 1.0, 2.5, "1", None, [1], float("inf")):
            with self.subTest(n=n):
                with self.assertRaises(ValueError):
                    to_csv_chunks([{"a": 1}], ["a"], n)

    def test_argument_validation_at_call_time_without_consuming(self):
        consumed = []
        def gen():
            for i in range(3):
                consumed.append(i)
                yield {"a": i}
        bad = [dict(columns=[]), dict(columns=["a", "a"]), dict(columns=["a"], redact_columns=["z"]),
               dict(columns=["a"], redact_columns="a"), dict(columns=["a"], secret_patterns=["("]),
               dict(columns=["a"], secret_patterns="x")]
        for kw in bad:
            with self.subTest(kw=kw):
                with self.assertRaises(ValueError):
                    to_csv_chunks(gen(), chunk_rows=1, **kw)
        with self.assertRaises(ValueError):
            to_csv_chunks(5, ["a"], 1)
        self.assertEqual(consumed, [])

    def test_lazy_consumption(self):
        consumed = []
        def gen():
            for i in range(6):
                consumed.append(i)
                yield {"a": i}
        it = to_csv_chunks(gen(), ["a"], 2)
        self.assertEqual(consumed, [])               # nothing read at call time
        self.assertEqual(next(it), "a\r\n0\r\n1\r\n")
        self.assertEqual(consumed, [0, 1])           # no read-ahead beyond the chunk
        self.assertEqual(next(it), "2\r\n3\r\n")
        self.assertEqual(consumed, [0, 1, 2, 3])

    def test_bad_row_raises_only_when_reached(self):
        rows = [{"a": 0}, {"a": 1}, "bad", {"a": 3}]
        it = to_csv_chunks(rows, ["a"], 2)
        self.assertEqual(next(it), "a\r\n0\r\n1\r\n")  # earlier chunk already delivered
        with self.assertRaises(ValueError):
            next(it)
        it = to_csv_chunks(rows, ["a"], 3)  # bad row inside the first chunk
        with self.assertRaises(ValueError):
            next(it)

    def test_bad_row_at_chunk_boundary(self):
        it = to_csv_chunks([{"a": 0}, 5], ["a"], 1)
        self.assertEqual(next(it), "a\r\n0\r\n")
        with self.assertRaises(ValueError):
            next(it)

    def test_rows_not_mutated(self):
        before = copy.deepcopy(MIXED)
        list(to_csv_chunks(MIXED, MCOLS, 3, redact_columns=["note"]))
        self.assertEqual(MIXED, before)

# ---------------------------------------------------------------- E3 boundary_audit (limit-1 / limit / limit+1)
class TestE3Boundaries(unittest.TestCase):
    def test_columns_count_limit(self):  # 0 invalid, 1 min valid
        with self.assertRaises(ValueError):
            to_csv([], [])
        self.assertEqual(to_csv([], ["a"]), "a\r\n")

    def test_row_counts_0_1_many(self):
        self.assertEqual(to_csv([], ["a"]), "a\r\n")
        self.assertEqual(to_csv([{"a": "x"}], ["a"]), "a\r\nx\r\n")
        self.assertEqual(to_csv([{"a": "x"}] * 1000, ["a"]), "a\r\n" + "x\r\n" * 1000)

    def test_chunk_rows_limit_is_inclusive_at_1(self):  # 0 invalid, 1 valid, 2 valid
        with self.assertRaises(ValueError):
            to_csv_chunks([], ["a"], 0)
        self.assertEqual(list(to_csv_chunks([{"a": 1}, {"a": 2}], ["a"], 1)), ["a\r\n1\r\n", "2\r\n"])
        self.assertEqual(list(to_csv_chunks([{"a": 1}, {"a": 2}], ["a"], 2)), ["a\r\n1\r\n2\r\n"])

    def test_chunk_rows_n_minus1_n_plus1_for_each_n(self):
        for n in range(1, 8):
            rows = [{"a": i} for i in range(n)]
            want = to_csv(rows, ["a"])
            for k in (n - 1, n, n + 1):
                if k < 1:
                    continue
                with self.subTest(n=n, k=k):
                    parts = list(to_csv_chunks(rows, ["a"], k))
                    self.assertEqual("".join(parts), want)
                    self.assertEqual(len(parts), -(-n // k))
                    self.assertTrue(all(parts))

    def test_empty_text_everywhere(self):
        self.assertEqual(to_csv([{"a": ""}], ["a", "b"]), "a,b\r\n,\r\n")
        self.assertEqual(to_csv([{"a": ""}], ["a", "b"], redact_columns=["a"]), "a,b\r\n,\r\n")
        self.assertEqual(to_csv([{"a": ""}], ["a", "b"], secret_patterns=[]), "a,b\r\n,\r\n")

    def test_field_exactly_one_trigger_char(self):
        for ch, want in {"=": "'=", "+": "'+", "-": "'-", "@": "'@", "\t": "'\t", "\r": '"\'\r"'}.items():
            with self.subTest(ch=repr(ch)):
                self.assertEqual(to_csv([{"a": ch}], ["a", "b"]), "a,b\r\n" + want + ",\r\n")
        for ch in ",\"\n":  # quoting triggers alone, never guard triggers
            self.assertEqual(to_csv([{"a": ch}], ["a", "b"]),
                             "a,b\r\n" + '"' + ch.replace('"', '""') + '",\r\n')

    def test_field_exactly_redacted_marker(self):
        self.assertEqual(to_csv([{"a": R, "b": R}], ["a", "b"], redact_columns=["b"]),
                         "a,b\r\n%s,%s\r\n" % (R, R))
        self.assertEqual(to_csv([], [R]), R + "\r\n")  # header never redacted, '[' not a trigger

    def test_pattern_match_boundaries(self):
        cases = {"token=": "token=", "token=x": R, "token= ": "token= ", "token=\nx": R,
                 "xtoken=1": "xtoken=1", "_token=1": "_token=1", "-token=1": "'-" + R,
                 "token==": R, "token:a:b": R, "TOKEN=1": R}
        for text, want in cases.items():
            with self.subTest(text=text):
                out = to_csv([{"a": text}], ["a"]).split("\r\n", 1)[1]
                self.assertEqual(out, want + "\r\n" if "\n" not in want else want)

    def test_secure_column_name_boundaries(self):
        for name, red in {"token": True, "token ": True, "tokens": False, "oken": False,
                          "x_token": False, "api_key": True, "api_key2": False, "apikey": True}.items():
            with self.subTest(name=name):
                out = to_csv([{name: "v"}], [name]).split("\r\n")[1]
                self.assertEqual(out, R if red else "v")


# ---------------------------------------------------------------- E5 evidence: golden + differential comparisons
GOLDEN_ROWS = [
    {"id": 1, "user": "ann", "note": "hello, world", "password": "s3cret", "score": 1.5},
    {"id": -2, "user": "=cmd|' /C calc'!A0", "note": 'she said "hi"', "password": "", "score": -0.25},
    {"id": 3, "user": "@bob", "note": "line1\nline2 token: abc123", "password": None, "score": 10.0},
    {"id": True, "user": "+1", "note": " padded ", "extra": "ignored"},
]
GOLDEN_COLS = ["id", "user", "note", "password", "score", "-formula"]
GOLDEN = (
    "id,user,note,password,score,'-formula\r\n"
    '1,ann,"hello, world",[REDACTED],1.5,\r\n'
    "-2,'=cmd|' /C calc'!A0,\"she said \"\"hi\"\"\",,-0.25,\r\n"
    '3,\'@bob,"line1\nline2 [REDACTED]",,10.0,\r\n'
    "true,'+1, padded ,,,\r\n"
)


class TestE5Evidence(unittest.TestCase):
    def test_golden_export(self):
        self.assertEqual(to_csv(GOLDEN_ROWS, GOLDEN_COLS), GOLDEN)

    def test_golden_via_chunks(self):
        for n in (1, 2, 3, 4, 5):
            self.assertEqual("".join(to_csv_chunks(GOLDEN_ROWS, GOLDEN_COLS, n)), GOLDEN)

    def test_golden_with_listed_redaction(self):
        out = to_csv(GOLDEN_ROWS, GOLDEN_COLS, redact_columns=["user", "note"])
        self.assertEqual(out.split("\r\n")[1], "1,%s,%s,%s,1.5," % (R, R, R))
        self.assertNotIn("calc", out)
        self.assertNotIn("abc123", out)

    def test_differential_against_stdlib_csv_writer(self):
        # independent oracle for R1 quoting: stdlib csv QUOTE_MINIMAL with CRLF
        rng = random.Random(20261102)
        alphabet = "abxyz ,\"\r\n"
        for _ in range(300):
            ncol = rng.randint(2, 4)
            cols = ["c%d" % i for i in range(ncol)]
            rows = []
            for _ in range(rng.randint(0, 6)):
                row = {}
                for c in cols:
                    t = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 6)))
                    if t[:1] in ("\r",):
                        t = "x" + t  # keep clear of the formula guard; guard is tested elsewhere
                    row[c] = t
                rows.append(row)
            buf = io.StringIO(newline="")
            w = csv.writer(buf, lineterminator="\r\n")
            w.writerow(cols)
            for r in rows:
                w.writerow([r[c] for c in cols])
            ours = to_csv(rows, cols)
            self.assertEqual(ours, buf.getvalue())
            back = list(csv.reader(io.StringIO(ours, newline="")))
            self.assertEqual(back, [cols] + [[r[c] for c in cols] for r in rows])
            self.assertEqual("".join(to_csv_chunks(rows, cols, rng.randint(1, 7))), ours)


if __name__ == "__main__":
    unittest.main()
