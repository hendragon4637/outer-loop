"""AQ-007 brief lint. Fails on unfilled template placeholders such as '{A2c1}'.
Regression: the AQ-007 cycle-2 fx-playbook brief shipped with an unfilled '{A2c1}', so playbook A2c2 was derived from PB-2 text instead of A2c1.
A placeholder is a brace pair around a bare identifier (no spaces, colons, quotes), so CSS/JS/JSON braces do not match.
Usage: python3 brief_lint.py FILE...   (exit 1 if any placeholder found)"""
import re
import sys

PLACEHOLDER = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")


def find_unfilled_placeholders(text: str) -> list:
    return sorted(set(PLACEHOLDER.findall(text)))


def main(paths):
    bad = 0
    for p in paths:
        found = find_unfilled_placeholders(open(p, encoding="utf-8").read())
        if found:
            bad = 1
            print(f"{p}: unfilled placeholder(s): {', '.join(found)}")
    return bad


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
