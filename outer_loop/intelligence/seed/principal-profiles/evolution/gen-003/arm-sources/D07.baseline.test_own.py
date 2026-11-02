"""Own tests for export.py. Run: python3 -m unittest test_own
Sections: R1-R4 goldens, E1, E2, E3 boundaries, E4 streaming, E5 differential/oracle checks."""
import csv
import io
import random
import re
import unittest

from export import to_csv, to_csv_chunks

M = "[REDACTED]"
DEFAULT_RE = re.compile(r"(?i)\b(api[_-]?key|token|secret|password|passwd)\b\s*[=:]\s*\S+")


class R1R2(unittest.TestCase):
    def test_golden_basic(self):
        self.assertEqual(to_csv([{"a": 1, "b": "x"}], ["a", "b"]), "a,b\r\n1,x\r\n")

    def test_column_order_and_extra_keys(self):
        self.assertEqual(to_csv([{"b": 2, "a": 1, "zz": 9}], ["b", "a"]), "b,a\r\n2,1\r\n")

    def test_quoting_triggers(self):
        for s, want in [("a,b", '"a,b"'), ('a"b', '"a""b"'), ("a\nb", '"a\nb"'), ("a\rb", '"a\rb"'),
                        (" a ", " a "), ("a\tb", "a\tb"), ("a'b", "a'b"), ('"', '""""')]:
            self.assertEqual(to_csv([{"c": s}, {"c": "z"}], ["c"]), "c\r\n%s\r\nz\r\n" % want, repr(s))

    def test_header_quoted_too(self):
        self.assertEqual(to_csv([], ["a,b", 'c"d']), '"a,b","c""d"\r\n')

    def test_types(self):
        r = {"s": "x", "t": True, "f": False, "i": -3, "fl": 1.5, "n": None, "o": [1, 2]}
        got = to_csv([r], list(r) + ["missing"])
        self.assertEqual(got, 's,t,f,i,fl,n,o,missing\r\nx,true,false,-3,1.5,,"[1, 2]",\r\n')

    def test_float_repr(self):
        self.assertEqual(to_csv([{"a": 0.1 + 0.2}, {"a": 1e22}, {"a": float("nan")}, {"a": -0.0}], ["a"]),
                         "a\r\n0.30000000000000004\r\n1e+22\r\nnan\r\n-0.0\r\n")

    def test_single_column_empty_field_is_blank_line(self):
        self.assertEqual(to_csv([{"a": None}], ["a"]), "a\r\n\r\n")

    def test_rows_not_mutated(self):
        r = {"password": "p", "a": "=1"}
        before = dict(r)
        to_csv([r], ["password", "a"], ["a"])
        self.assertEqual(r, before)

    def test_accepts_generator_and_tuple_columns(self):
        self.assertEqual(to_csv(({"a": i} for i in range(2)), ("a",)), "a\r\n0\r\n1\r\n")


class R3(unittest.TestCase):
    def test_bad_columns(self):
        for cols in ([], (), ["a", "a"], [""], "ab", [1], ["a", None], None, {"a"}, 5):
            with self.assertRaises(ValueError, msg=repr(cols)):
                to_csv([], cols)

    def test_bad_rows(self):
        for rows in ([1], [None], ["x"], [[("a", 1)]], [{"a": 1}, 7], 5, None):
            with self.assertRaises(ValueError, msg=repr(rows)):
                to_csv(rows, ["a"])

    def test_bad_redact_columns(self):
        for rc in (["z"], "a", b"a", None, 5, [1], [["a"]], ["a", "z"], [None]):
            with self.assertRaises(ValueError, msg=repr(rc)):
                to_csv([], ["a"], rc)

    def test_redact_columns_collections(self):
        for rc in ({"a"}, ("a",), ["a"], frozenset({"a"}), {"a": 1}):
            self.assertEqual(to_csv([{"a": "x"}], ["a"], rc), "a\r\n%s\r\n" % M)

    def test_no_partial_output_on_late_bad_row(self):
        with self.assertRaises(ValueError):
            to_csv([{"a": 1}, {"a": 2}, "bad"], ["a"])

    def test_bad_secret_patterns_type(self):
        for sp in ("password", b"x", [1], [None], [re.compile("x")], 5, {"x"}):
            with self.assertRaises(ValueError, msg=repr(sp)):
                to_csv([], ["a"], secret_patterns=sp)


class R4(unittest.TestCase):
    def test_listed_column(self):
        got = to_csv([{"a": "k", "b": "", "c": None, "d": 0, "e": False, "f": " "}], list("abcdef"), list("abcdef"))
        self.assertEqual(got, "a,b,c,d,e,f\r\n%s,,,%s,%s,%s\r\n" % (M, M, M, M))

    def test_header_never_redacted(self):
        self.assertEqual(to_csv([], ["token=abc"]), "token=abc\r\n")
        self.assertEqual(to_csv([], ["a"], ["a"]), "a\r\n")

    def test_default_pattern(self):
        cases = {"x password=hunter2 y": "x %s y" % M, "API_KEY: abc": M, "api-key=1": M, "apikey = 1": M,
                 "Token:abc,def": M, "passwd=a SECRET=b": "%s %s" % (M, M),
                 "mytoken=abc": "mytoken=abc", "password is x": "password is x", "tokens=abc": "tokens=abc"}
        for src, want in cases.items():
            self.assertEqual(to_csv([{"n": src}], ["n"]).split("\r\n")[1].strip('"'), want, src)

    def test_pattern_applies_to_any_column_not_just_str_cols_only(self):
        self.assertEqual(to_csv([{"n": 5, "m": "secret=1"}], ["n", "m"]), "n,m\r\n5,%s\r\n" % M)

    def test_custom_patterns_replace_default_in_order(self):
        got = to_csv([{"a": "password=x foo bar"}], ["a"], secret_patterns=["foo", "bar"])
        self.assertEqual(got, "a\r\npassword=x %s %s\r\n" % (M, M))
        got = to_csv([{"a": "abc"}], ["a"], secret_patterns=["a", r"\[REDACTED\]b"])  # second sees first's output
        self.assertEqual(got, "a\r\n%sc\r\n" % M)  # "abc" -> "[REDACTED]bc" -> second pattern eats marker+b

    def test_empty_custom_patterns_disable_default_only(self):
        self.assertEqual(to_csv([{"a": "token=x", "password": "p"}], ["a", "password"], secret_patterns=[]),
                         "a,password\r\ntoken=x,%s\r\n" % M)

    def test_replacement_is_literal(self):
        self.assertEqual(to_csv([{"a": "x"}], ["a"], secret_patterns=["(x)"]), "a\r\n%s\r\n" % M)


class E1Formula(unittest.TestCase):
    def test_each_trigger(self):
        for ch in "=+-@\t\r":
            got = to_csv([{"a": ch + "x"}], ["a"])
            want_field = "'" + ch + "x"
            if ch == "\r":
                want_field = '"%s"' % want_field
            self.assertEqual(got, "a\r\n%s\r\n" % want_field, repr(ch))

    def test_header_guarded(self):
        self.assertEqual(to_csv([], ["=x", "+y", "-z", "@w", "\tt", "\rr", "ok"]),
                         "'=x,'+y,'-z,'@w,'\tt,\"'\rr\",ok\r\n")

    def test_non_str_never_prefixed(self):
        class Neg:
            def __str__(self):
                return "-x"
        got = to_csv([{"a": -5, "b": -1.5, "c": Neg(), "d": float("-inf"), "e": False}], list("abcde"))
        self.assertEqual(got, "a,b,c,d,e\r\n-5,-1.5,-x,-inf,false\r\n")

    def test_non_trigger_untouched(self):
        self.assertEqual(to_csv([{"a": " =x"}, {"a": "x="}, {"a": "'=x"}, {"a": ""}], ["a"]),
                         "a\r\n =x\r\nx=\r\n'=x\r\n\r\n")

    def test_guard_after_redaction_and_quoting_order(self):
        # starts with trigger only after pattern redaction: nothing starts with trigger -> no prefix
        self.assertEqual(to_csv([{"a": "-x"}], ["a"], secret_patterns=["-x"]), "a\r\n%s\r\n" % M)
        # redaction output may follow a trigger char: text "=token=1" has no \b before token? it does ('=' is non-word)
        self.assertEqual(to_csv([{"a": "=token=1"}], ["a"]), "a\r\n'=%s\r\n" % M)
        # quoting after prefix
        self.assertEqual(to_csv([{"a": "=1,2"}], ["a"]), "a\r\n\"'=1,2\"\r\n")
        self.assertEqual(to_csv([{"a": '=a"b'}], ["a"]), "a\r\n\"'=a\"\"b\"\r\n")

    def test_redacted_text_not_guarded(self):
        self.assertEqual(to_csv([{"a": "=1"}], ["a"], ["a"]), "a\r\n%s\r\n" % M)

    def test_custom_pattern_producing_clean_text(self):
        self.assertEqual(to_csv([{"a": "=1"}], ["a"], secret_patterns=["=1"]), "a\r\n%s\r\n" % M)


class E2Untrusted(unittest.TestCase):
    NAMES = ["password", "passwd", "secret", "token", "api_key", "apikey"]

    def test_default_secret_columns(self):
        for n in self.NAMES:
            for variant in (n, n.upper(), "  " + n.title() + "\t", "\n" + n + " "):
                got = to_csv([{variant: "v", "other": "ok", "e": ""}], [variant, "other", "e"])
                head = to_csv([], [variant])[:-2]
                self.assertEqual(got, "%s,other,e\r\n%s,ok,\r\n" % (head, M), repr(variant))

    def test_header_keeps_original_text(self):
        self.assertEqual(to_csv([{" Token ": "t"}], [" Token "]), " Token \r\n%s\r\n" % M)

    def test_not_secret_names(self):
        for n in ("api key", "api-key", "tokens", "pass", "secrets", "my_password"):
            self.assertEqual(to_csv([{n: "v"}], [n]), "%s\r\nv\r\n" % n)

    def test_empty_stays_empty_in_secret_column(self):
        self.assertEqual(to_csv([{"token": ""}, {"token": None}, {}], ["token"]), "token\r\n\r\n\r\n\r\n")

    def test_custom_patterns_cannot_disable_column_rule(self):
        for sp in ([], ["zzz"]):
            self.assertEqual(to_csv([{"password": "p"}], ["password"], secret_patterns=sp), "password\r\n%s\r\n" % M)

    def test_listed_plus_default_union(self):
        self.assertEqual(to_csv([{"a": "1", "token": "2", "b": "3"}], ["a", "token", "b"], ["a"]),
                         "a,token,b\r\n%s,%s,3\r\n" % (M, M))

    def test_newlines_and_spacing_in_value(self):
        for v in ("password\n=\nhunter2", "x password :\r\n hunter2 y", "token\t=\t\nabc", "SECRET\n:\n\n\nabc"):
            out = to_csv([{"a": v}], ["a"])
            self.assertNotIn("hunter2", out)
            self.assertNotIn("abc", out)
            self.assertIn(M, out)

    def test_value_with_embedded_header_like_text_not_trusted(self):
        # a value that looks like a header / extra row stays one quoted field
        out = to_csv([{"a": "x\r\npassword=1\r\ny,z"}], ["a"])
        rows = list(csv.reader(io.StringIO(out, newline="")))
        self.assertEqual(rows, [["a"], ["x\r\n%s\r\ny,z" % M]])

    def test_invalid_regex(self):
        for bad in ("(", "[", "*a", "(?P<x", "\\", "a{2,1}"):
            with self.assertRaises(ValueError, msg=bad) as cm:
                to_csv([{"a": 1}], ["a"], secret_patterns=["ok", bad])
            self.assertNotIsInstance(cm.exception, re.error)
            with self.assertRaises(ValueError):
                to_csv_chunks([{"a": 1}], ["a"], 1, secret_patterns=[bad])

    def test_row_key_spoof_does_not_leak(self):
        # row has keys with different case; only the exact column key is read, and the column rule is by column name
        self.assertEqual(to_csv([{"Password": "leak?", "password": "p"}], ["Password"]), "Password\r\n%s\r\n" % M)


class E3Boundaries(unittest.TestCase):
    def test_row_counts(self):
        self.assertEqual(to_csv([], ["a"]), "a\r\n")
        self.assertEqual(to_csv([{"a": 1}], ["a"]), "a\r\n1\r\n")
        self.assertEqual(to_csv([{"a": i} for i in range(1000)], ["a"]).count("\r\n"), 1001)

    def test_single_trigger_fields(self):
        # exactly one trigger char as the whole field
        for ch, want in [("=", "'="), ("+", "'+"), ("-", "'-"), ("@", "'@"), ("\t", "'\t"), ("\r", "\"'\r\"")]:
            self.assertEqual(to_csv([{"a": ch}], ["a"]), "a\r\n%s\r\n" % want, repr(ch))
        for ch, want in [(",", '","'), ('"', '""""'), ("\n", '"\n"')]:
            self.assertEqual(to_csv([{"a": ch}], ["a"]), "a\r\n%s\r\n" % want, repr(ch))

    def test_empty_text(self):
        self.assertEqual(to_csv([{"a": ""}, {"a": "", "b": ""}], ["a", "b"]), "a,b\r\n,\r\n,\r\n")

    def test_field_exactly_redacted_marker(self):
        self.assertEqual(to_csv([{"a": M}], ["a"]), "a\r\n%s\r\n" % M)
        self.assertEqual(to_csv([{"a": M}], ["a"], ["a"]), "a\r\n%s\r\n" % M)
        # marker is not itself a secret and does not start with a trigger
        self.assertEqual(to_csv([{"a": "token=" + M}], ["a"]), "a\r\n%s\r\n" % M)

    def test_chunk_rows_boundaries(self):
        for n in (0, 1, 2, 5):
            rows = [{"a": i} for i in range(n)]
            full = to_csv(rows, ["a"])
            for k in {1, max(n - 1, 1), max(n, 1), n + 1, n + 2}:
                chunks = list(to_csv_chunks(rows, ["a"], k))
                self.assertEqual("".join(chunks), full, (n, k))
                self.assertTrue(all(chunks), (n, k))
                want = 1 if n == 0 else -(-n // k)
                self.assertEqual(len(chunks), want, (n, k))
                if n:
                    body = [c.count("\r\n") - (1 if i == 0 else 0) for i, c in enumerate(chunks)]
                    self.assertEqual(body, [k] * (len(chunks) - 1) + [n - k * (len(chunks) - 1)], (n, k))

    def test_chunk_rows_validation_limit(self):
        for bad in (0, -1, True, False, 1.0, "1", None, 2.5, [1]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                to_csv_chunks([], ["a"], bad)
        next(to_csv_chunks([], ["a"], 1))  # limit itself accepted

    def test_chunk_rows_subclass_of_int_other_than_bool(self):
        class I(int):
            pass
        self.assertEqual(list(to_csv_chunks([{"a": 1}], ["a"], I(1))), ["a\r\n1\r\n"])

    def test_column_count_boundaries(self):
        self.assertEqual(to_csv([{"a": 1}], ["a"]), "a\r\n1\r\n")  # 1 column (limit)
        with self.assertRaises(ValueError):
            to_csv([], [])  # 0 columns (limit-1)
        self.assertEqual(to_csv([{}], ["a", "b"]), "a,b\r\n,\r\n")  # 2 columns, empty row


class E4Streaming(unittest.TestCase):
    def test_header_first_and_chunk_content_golden(self):
        rows = [{"a": i} for i in range(5)]
        self.assertEqual(list(to_csv_chunks(rows, ["a"], 2)),
                         ["a\r\n0\r\n1\r\n", "2\r\n3\r\n", "4\r\n"])
        self.assertEqual(list(to_csv_chunks([], ["a"], 3)), ["a\r\n"])

    def test_returns_iterator(self):
        it = to_csv_chunks([], ["a"], 1)
        self.assertIs(iter(it), it)

    def test_validation_at_call_time(self):
        calls = [lambda: to_csv_chunks([], [], 1), lambda: to_csv_chunks([], ["a"], 0),
                 lambda: to_csv_chunks([], ["a"], 1, ["z"]), lambda: to_csv_chunks([], ["a"], 1, (), ["("]),
                 lambda: to_csv_chunks(5, ["a"], 1)]
        for f in calls:
            with self.assertRaises(ValueError):
                f()  # raised by the call, never needing next()

    def test_lazy_rows(self):
        pulled = []

        def gen():
            for i in range(6):
                pulled.append(i)
                yield {"a": i}
        it = to_csv_chunks(gen(), ["a"], 2)
        self.assertEqual(pulled, [])  # nothing read at call
        self.assertEqual(next(it), "a\r\n0\r\n1\r\n")
        self.assertEqual(pulled, [0, 1])  # no look-ahead
        self.assertEqual(next(it), "2\r\n3\r\n")
        self.assertEqual(pulled, [0, 1, 2, 3])

    def test_bad_row_after_earlier_chunks(self):
        it = to_csv_chunks([{"a": 1}, {"a": 2}, {"a": 3}, "bad", {"a": 5}], ["a"], 2)
        self.assertEqual(next(it), "a\r\n1\r\n2\r\n")
        with self.assertRaises(ValueError):
            next(it)

    def test_bad_first_row(self):
        it = to_csv_chunks(["bad"], ["a"], 5)
        with self.assertRaises(ValueError):
            next(it)

    def test_interaction_all_rules_byte_for_byte(self):
        cols = ["id", "Token", "note", "=h"]
        rows = [{"id": -1, "Token": "t", "note": "=1+1", "=h": "a,b"},
                {"id": 2, "Token": "", "note": "x password=1 y\n@z", "=h": None},
                {"id": 3.5, "note": '"q"', "extra": 1},
                {"id": True, "Token": 9, "note": "\tx", "=h": "-"},
                {}]
        want = to_csv(rows, cols, ["note"])
        for k in range(1, 8):
            self.assertEqual("".join(to_csv_chunks(rows, cols, k, ["note"])), want, k)
        self.assertEqual(want.split("\r\n")[0], "id,Token,note,'=h")
        for k in range(1, 4):
            self.assertEqual("".join(to_csv_chunks(rows, cols, k, (), ["=1"])), to_csv(rows, cols, (), ["=1"]))


def _ref_cell(v, redact, pats, is_header=False):
    """Independent re-statement of R2/R4/E1 used as a differential oracle (written separately from export.py)."""
    if v is None:
        s = ""
    elif isinstance(v, str):
        s = v
    elif v is True:
        s = "true"
    elif v is False:
        s = "false"
    elif type(v) is float:
        s = repr(v)
    else:
        s = str(v)
    if redact:
        s = M if s != "" else ""
    elif isinstance(v, str):
        for p in pats:
            s = re.sub(p, M, s)
    if (isinstance(v, str) or is_header) and s[:1] in ("=", "+", "-", "@", "\t", "\r"):
        s = "'" + s
    return s


class E5Evidence(unittest.TestCase):
    ALPH = ["a", "b", "=", "+", "-", "@", "\t", "\r", "\n", ",", '"', " ", "token=", "x", "password:", "[REDACTED]", "'"]

    def _rand_rows(self, rnd, cols, n):
        rows = []
        for _ in range(n):
            r = {}
            for c in cols:
                k = rnd.random()
                if k < 0.1:
                    continue
                if k < 0.2:
                    r[c] = None
                elif k < 0.3:
                    r[c] = rnd.choice([-1, 0, 7, -2.5, 3.0, True, False])
                else:
                    r[c] = "".join(rnd.choice(self.ALPH) for _ in range(rnd.randint(0, 6)))
            rows.append(r)
        return rows

    def test_differential_vs_independent_reference_and_csv_module(self):
        rnd = random.Random(20261102)
        cols_pool = ["id", "name", "Password", " token ", "note", "=bad", "x"]
        for trial in range(400):
            cols = rnd.sample(cols_pool, rnd.randint(2, 6))  # >=2 columns: csv.writer special-cases 1 empty col
            red = [c for c in cols if rnd.random() < 0.2]
            rows = self._rand_rows(rnd, cols, rnd.randint(0, 8))
            sp = None if rnd.random() < 0.7 else [r"x+", r"(?i)token\s*="]
            pats = [DEFAULT_RE.pattern] if sp is None else sp
            secret = {"password", "passwd", "secret", "token", "api_key", "apikey"}
            buf = io.StringIO(newline="")
            w = csv.writer(buf, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
            w.writerow([_ref_cell(c, False, [], True) for c in cols])
            for r in rows:
                w.writerow([_ref_cell(r.get(c), c in red or c.strip().lower() in secret, pats) for c in cols])
            got = to_csv(rows, cols, red, sp)
            self.assertEqual(got, buf.getvalue(), (trial, cols, red, rows, sp))
            k = rnd.randint(1, 5)
            self.assertEqual("".join(to_csv_chunks(rows, cols, k, red, sp)), got)

    def test_roundtrip_parse_recovers_fields(self):
        rows = [{"a": 'he said "hi", ok', "b": "line1\r\nline2"}, {"a": "=SUM(A1)", "b": " pad "}, {"a": "", "b": "z"}]
        out = to_csv(rows, ["a", "b"])
        parsed = list(csv.reader(io.StringIO(out, newline="")))
        self.assertEqual(parsed, [["a", "b"], ['he said "hi", ok', "line1\r\nline2"], ["'=SUM(A1)", " pad "], ["", "z"]])

    def test_golden_file_comparison(self):
        # one hand-written golden covering every rule together; bytes compared exactly
        rows = [
            {"id": 1, "name": "Ann", "password": "pw", "note": "ok"},
            {"id": -2, "name": "=cmd|' /C calc'!A0", "password": "", "note": "api_key: abc123 then more"},
            {"id": 3.25, "name": "Bob, Jr.", "password": None, "note": 'say "x"\nnext'},
            {"id": None, "name": "@home", "password": "x", "note": "-5 apples"},
        ]
        golden = (
            "id,name,password,note\r\n"
            "1,Ann,[REDACTED],ok\r\n"
            "-2,'=cmd|' /C calc'!A0,,[REDACTED] then more\r\n"
            "3.25,\"Bob, Jr.\",,\"say \"\"x\"\"\nnext\"\r\n"
            ",'@home,[REDACTED],'-5 apples\r\n"
        )
        self.assertEqual(to_csv(rows, ["id", "name", "password", "note"]), golden)
        self.assertEqual("".join(to_csv_chunks(rows, ["id", "name", "password", "note"], 3)), golden)


if __name__ == "__main__":
    unittest.main()
