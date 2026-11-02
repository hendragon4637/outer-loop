"""FROZEN acceptance tests for D-software_engineering-07-h2 (CSV export v2). Author: test_author role.
Run with cwd = the arm directory containing export.py. One check per class (G_*)."""
import unittest

from export import to_csv, to_csv_chunks

CRLF = "\r\n"


def lines(*recs):
    return "".join(r + CRLF for r in recs)


class G_format_values(unittest.TestCase):
    def test_header_rows_crlf_and_column_order(self):
        rows = [{"a": "x", "b": "y"}, {"b": "2", "a": "1"}]
        self.assertEqual(to_csv(rows, ["b", "a"]), lines("b,a", "y,x", "2,1"))
        self.assertEqual(to_csv(rows, ("a",)), lines("a", "x", "1"))

    def test_quoting_happens_exactly_when_the_text_has_comma_quote_cr_or_lf(self):
        rows = [{"a": "p,q", "b": 'say "hi"', "c": "l1\nl2", "d": "c\rr", "e": " lead and trail ", "f": "semi;colon", "g": "tab\there"}]
        out = to_csv(rows, list("abcdefg"))
        self.assertEqual(out, lines("a,b,c,d,e,f,g", '"p,q","say ""hi""","l1\nl2","c\rr", lead and trail ,semi;colon,tab\there'))

    def test_value_rendering_by_type_missing_none_and_extra_keys(self):
        rows = [{"i": 7, "n": -3, "f": 2.5, "f2": 1e22, "t": True, "u": False, "z": None, "extra": "ignored", "o": [1, 2]}]
        out = to_csv(rows, ["i", "n", "f", "f2", "t", "u", "z", "missing", "o"])
        self.assertEqual(out, lines("i,n,f,f2,t,u,z,missing,o", '7,-3,2.5,1e+22,true,false,,,"[1, 2]"'))

    def test_rows_are_not_mutated_and_empty_rows_give_header_only(self):
        r = {"a": "=1", "token": "t"}
        before = dict(r)
        to_csv([r], ["a", "token"])
        self.assertEqual(r, before)
        self.assertEqual(to_csv([], ["a", "b"]), lines("a,b"))
        self.assertEqual(to_csv(iter(()), ["a"]), lines("a"))

    def test_rows_may_be_a_generator_and_empty_text_is_not_quoted(self):
        self.assertEqual(to_csv(({"a": s} for s in ("", "x")), ["a"]), lines("a", "", "x"))

    def test_unicode_and_a_field_that_is_only_a_quote(self):
        self.assertEqual(to_csv([{"a": "é😀", "b": '"'}], ["a", "b"]), lines("a,b", 'é😀,""""'))


class G_redaction(unittest.TestCase):
    def test_listed_columns_are_replaced_unless_empty(self):
        rows = [{"a": "keep", "b": "hide", "c": 5}, {"a": "k", "b": "", "c": None}, {"a": "k2", "b": None, "c": 0}, {"a": "k3", "c": 9}]
        out = to_csv(rows, ["a", "b", "c"], redact_columns=["b", "c"])
        self.assertEqual(out, lines("a,b,c", "keep,[REDACTED],[REDACTED]", "k,,", "k2,,[REDACTED]", "k3,,[REDACTED]"))

    def test_default_pattern_redacts_inline_secrets_in_any_column_case_insensitively(self):
        rows = [{"note": "call me, password=hunter2 ok", "n2": "API_KEY: abc123 and Token = zzz", "n3": "my_token=notasecret", "n4": "passwordless"}]
        out = to_csv(rows, ["note", "n2", "n3", "n4"])
        self.assertEqual(out, lines("note,n2,n3,n4", '"call me, [REDACTED] ok",[REDACTED] and [REDACTED],my_token=notasecret,passwordless'))

    def test_pattern_does_not_depend_on_spaces_or_line_breaks(self):
        rows = [{"a": "token\n=\nabc def", "b": "secret :\t xyz", "c": "x apikey=k1 y api-key=k2"}]
        out = to_csv(rows, ["a", "b", "c"])
        self.assertEqual(out, lines("a,b,c", "[REDACTED] def,[REDACTED],x [REDACTED] y [REDACTED]"))

    def test_custom_patterns_replace_the_default_in_order(self):
        rows = [{"a": "ssn 123-45-6789 password=pw"}]
        self.assertEqual(to_csv(rows, ["a"], secret_patterns=[r"\d{3}-\d{2}-\d{4}"]), lines("a", "ssn [REDACTED] password=pw"))
        self.assertEqual(to_csv(rows, ["a"], secret_patterns=[]), lines("a", "ssn 123-45-6789 password=pw"))
        self.assertEqual(to_csv(rows, ["a"], secret_patterns=[r"ssn \S+", r"password=\S+"]), lines("a", "[REDACTED] [REDACTED]"))

    def test_headers_are_never_redacted_and_non_str_values_are_not_pattern_scanned(self):
        rows = [{"password=x": "v", "n": 12345}]
        self.assertEqual(to_csv(rows, ["password=x", "n"]), lines("password=x,n", "v,12345"))

    def test_secure_by_default_columns_cannot_be_forgotten_or_disabled(self):
        rows = [{"Password": "p1", " TOKEN ": "t1", "api_key": "k1", "ApiKey": "k2", "secret": "s1", "passwd": "x", "name": "n", "tokens": "visible", "api-key": "visible2"}]
        cols = ["Password", " TOKEN ", "api_key", "ApiKey", "secret", "passwd", "name", "tokens", "api-key"]
        out = to_csv(rows, cols)
        self.assertEqual(out, lines("Password, TOKEN ,api_key,ApiKey,secret,passwd,name,tokens,api-key", "[REDACTED]," + "[REDACTED]," * 5 + "n,visible,visible2"))
        self.assertEqual(to_csv(rows, cols, secret_patterns=[]), out)  # custom patterns cannot switch the column rule off
        self.assertEqual(to_csv(rows, cols, redact_columns=["name"]).split(CRLF)[1].split(",")[6], "[REDACTED]")


class G_formula_guard(unittest.TestCase):
    def test_str_values_starting_with_a_trigger_get_a_leading_quote_before_csv_quoting(self):
        rows = [{"a": "=1+1", "b": "+x", "c": "-y", "d": "@sum", "e": "\tt", "f": "\rr", "g": "x=1", "h": "a-b", "i": " =1", "j": "=a,b"}]
        out = to_csv(rows, list("abcdefghij"))
        self.assertEqual(out, lines("a,b,c,d,e,f,g,h,i,j", "'=1+1,'+x,'-y,'@sum,'\tt,\"'\rr\",x=1,a-b, =1,\"'=a,b\""))

    def test_numbers_bools_and_other_types_are_never_guarded(self):
        class W:
            def __str__(self):
                return "=boom"

        rows = [{"a": -5, "b": -1.5, "c": True, "d": W(), "e": "-5"}]
        self.assertEqual(to_csv(rows, list("abcde")), lines("a,b,c,d,e", "-5,-1.5,true,=boom,'-5"))

    def test_headers_are_guarded_too_and_empty_or_redacted_text_is_not(self):
        out = to_csv([{"=h": "x", "-n": "", "ok": "token=abc"}], ["=h", "-n", "ok"])
        self.assertEqual(out, lines("'=h,'-n,ok", "x,,[REDACTED]"))

    def test_guard_is_applied_after_redaction(self):
        out = to_csv([{"a": "-token=abc", "b": "password=abc", "c": "=password=abc"}], ["a", "b", "c"])
        self.assertEqual(out, lines("a,b,c", "'-[REDACTED],[REDACTED],'=[REDACTED]"))  # the guard looks at the text after redaction


class G_validation_boundaries(unittest.TestCase):
    def test_bad_columns_raise(self):
        for bad in ([], (), None, "ab", ["a", "a"], ["a", ""], ["a", 1], [None], {"a"}, ("a", "b", "a")):
            with self.assertRaises(ValueError, msg=repr(bad)):
                to_csv([{"a": 1}], bad)

    def test_bad_rows_raise_before_returning_anything(self):
        for rows in ([{"a": 1}, "str"], [None], [("a", 1)], [{"a": 1}, 5]):
            with self.assertRaises(ValueError, msg=repr(rows)):
                to_csv(rows, ["a"])

    def test_bad_redact_columns_and_patterns_raise(self):
        for rc in (["zzz"], ["a", "nope"], 5, None):
            with self.assertRaises(ValueError, msg=repr(rc)):
                to_csv([{"a": 1}], ["a"], redact_columns=rc)
        for sp in ([r"("], [r"a", r"[z-a]"], "abc", [5], 7):
            with self.assertRaises(ValueError, msg=repr(sp)):
                to_csv([{"a": 1}], ["a"], secret_patterns=sp)

    def test_exact_trigger_characters_and_the_redaction_marker_as_values(self):
        rows = [{"a": c} for c in ("=", "+", "-", "@", "[REDACTED]", "")]
        self.assertEqual(to_csv(rows, ["a"]), lines("a", "'=", "'+", "'-", "'@", "[REDACTED]", ""))

    def test_one_row_and_many_rows(self):
        self.assertEqual(to_csv([{"a": 1}], ["a"]), lines("a", "1"))
        big = [{"a": i} for i in range(1000)]
        out = to_csv(big, ["a"])
        self.assertEqual(out.count(CRLF), 1001)
        self.assertTrue(out.endswith("999" + CRLF))


class G_chunks(unittest.TestCase):
    ROWS = [{"a": i, "b": f"v{i}", "token": "t"} for i in range(5)] + [{"a": "=x", "b": "password=p", "token": None}]

    def test_chunk_boundaries_and_equality_with_to_csv(self):
        cols = ["a", "b", "token"]
        whole = to_csv(self.ROWS, cols)
        n = len(self.ROWS)
        for k in (1, 2, n - 1, n, n + 1, 100):
            ch = list(to_csv_chunks(iter(self.ROWS), cols, k))
            self.assertEqual("".join(ch), whole, k)
            self.assertTrue(all(isinstance(c, str) and c for c in ch))
            self.assertEqual(len(ch), -(-n // k), k)
            self.assertTrue(ch[0].startswith("a,b,token\r\n"))
            self.assertEqual(sum(c.count("a,b,token\r\n") for c in ch), 1)  # the header only once
            self.assertEqual([c.count(CRLF) - (1 if i == 0 else 0) for i, c in enumerate(ch)], [min(k, n - i * k) for i in range(len(ch))])

    def test_zero_rows_gives_exactly_one_header_chunk(self):
        self.assertEqual(list(to_csv_chunks([], ["a", "b"], 3)), [lines("a,b")])

    def test_chunks_apply_redaction_guard_and_custom_patterns_identically(self):
        kw = dict(redact_columns=["b"], secret_patterns=[r"v\d"])
        cols = ["a", "b", "token"]
        self.assertEqual("".join(to_csv_chunks(self.ROWS, cols, 2, **kw)), to_csv(self.ROWS, cols, **kw))

    def test_validation_is_eager(self):
        for bad in (0, -1, 1.0, "2", True, None):
            with self.assertRaises(ValueError, msg=repr(bad)):
                to_csv_chunks([], ["a"], bad)
        with self.assertRaises(ValueError):
            to_csv_chunks([], [], 2)
        with self.assertRaises(ValueError):
            to_csv_chunks([], ["a"], 2, redact_columns=["zz"])
        with self.assertRaises(ValueError):
            to_csv_chunks([], ["a"], 2, secret_patterns=["("])

    def test_rows_are_consumed_lazily_and_a_bad_row_raises_when_reached(self):
        pulled = []

        def gen():
            for i in range(4):
                pulled.append(i)
                yield {"a": i}
            pulled.append("bad")
            yield "not a dict"

        it = iter(to_csv_chunks(gen(), ["a"], 2))
        self.assertEqual(next(it), lines("a", "0", "1"))
        self.assertLessEqual(len(pulled), 3)  # the third row may have been read, no further than that
        self.assertEqual(next(it), lines("2", "3"))
        with self.assertRaises(ValueError):
            next(it)


class G_golden(unittest.TestCase):
    def test_a_realistic_export_matches_byte_for_byte(self):
        rows = [
            {"id": 1, "name": "Ana", "note": "likes =cats, dogs", "balance": -12.5, "api_key": "AK-1", "active": True},
            {"id": 2, "name": "=HYPERLINK(\"x\")", "note": "multi\nline", "balance": 0.1, "api_key": None, "active": False},
            {"id": 3, "name": "Bo \"B\" Li", "note": "token: abc rest", "balance": None, "api_key": "AK-3", "extra": 1},
        ]
        cols = ["id", "name", "note", "balance", "api_key", "active"]
        want = (
            "id,name,note,balance,api_key,active\r\n"
            '1,Ana,"likes =cats, dogs",-12.5,[REDACTED],true\r\n'
            '2,"\'=HYPERLINK(""x"")","multi\nline",0.1,,false\r\n'
            '3,"Bo ""B"" Li",[REDACTED] rest,,[REDACTED],\r\n'
        )
        self.assertEqual(to_csv(rows, cols), want)
        self.assertEqual("".join(to_csv_chunks(rows, cols, 2)), want)


if __name__ == "__main__":
    unittest.main()
