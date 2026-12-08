"""Small independent evaluator for the Excel formulas the workbook export writes (LibreOffice / Excel are not installed in CI).

It is NOT Excel: it implements only the operators and functions the exporter uses, in plain Python floats, so a successful reconciliation shows
the formulas are consistent with the Decimal engine; recalculation in real Excel is a separate manual check (documented as not performed).
Supported: + - * / ^, comparisons, unary minus, strings, numbers, TRUE/FALSE, cell and range references with optional sheet prefix,
IF AND OR SUM SUMIF MIN MAX INT ABS COUNT COUNTIF ISNUMBER.
"""
from __future__ import annotations

import re
from typing import Any

from openpyxl.utils import column_index_from_string, get_column_letter

TOKEN = re.compile(r"""\s*(?:
  (?P<num>\d+\.?\d*(?:[eE][+-]?\d+)?)|
  (?P<str>"(?:[^"]|"")*")|
  (?P<ref>(?:[A-Za-z_][A-Za-z0-9_]*!)?\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?)|
  (?P<func>[A-Z]+)\(|
  (?P<name>TRUE|FALSE)|
  (?P<op><=|>=|<>|[-+*/^(),=<>&])
)""", re.X)


class Workbook:
    def __init__(self, wb) -> None:
        self.wb = wb
        self.cache: dict[tuple[str, str], Any] = {}
        self.stack: set[tuple[str, str]] = set()

    def value(self, sheet: str, coord: str) -> Any:
        key = (sheet, coord.replace("$", ""))
        if key in self.cache:
            return self.cache[key]
        if key in self.stack:
            raise RuntimeError(f"circular reference at {key}")
        raw = self.wb[sheet][key[1]].value
        self.stack.add(key)
        try:
            val = Parser(self, sheet, raw[1:]).parse() if isinstance(raw, str) and raw.startswith("=") else raw
        finally:
            self.stack.discard(key)
        self.cache[key] = val
        return val


class XlErr:
    """An Excel error value (#DIV/0!, #VALUE!). Excel's IF is lazy, so an error in the unselected branch is harmless; here errors simply propagate."""
    def __repr__(self) -> str:
        return "#ERR"


def _arith(op, a, b):
    if isinstance(a, XlErr) or isinstance(b, XlErr):
        return XlErr()
    try:
        return op(_num(a), _num(b))
    except (TypeError, ZeroDivisionError, OverflowError):
        return XlErr()


def _num(v: Any) -> float:
    if v is None or v == "":
        return 0.0
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    raise TypeError(f"#VALUE! {v!r}")


def _cmp_norm(v: Any) -> Any:
    return "" if v is None else v


class Parser:
    def __init__(self, book: Workbook, sheet: str, text: str) -> None:
        self.book, self.sheet, self.toks, self.i = book, sheet, [], 0
        pos = 0
        while pos < len(text):
            m = TOKEN.match(text, pos)
            if not m or m.end() == pos:
                raise SyntaxError(f"cannot tokenise {text[pos:pos + 20]!r} in {text!r}")
            pos = m.end()
            kind = m.lastgroup
            self.toks.append((kind, m.group(kind)))

    # ---- helpers
    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def take(self):
        t = self.toks[self.i]
        self.i += 1
        return t

    def parse(self):
        v = self.comparison()
        if self.i != len(self.toks):
            raise SyntaxError(f"trailing tokens {self.toks[self.i:]}")
        return v

    # ---- grammar
    def comparison(self):
        left = self.additive()
        while self.peek()[0] == "op" and self.peek()[1] in ("=", "<>", "<", ">", "<=", ">="):
            op = self.take()[1]
            right = self.additive()
            if isinstance(left, XlErr) or isinstance(right, XlErr):
                left = XlErr()
                continue
            a, b = _cmp_norm(left), _cmp_norm(right)
            if isinstance(a, str) != isinstance(b, str):
                if (a == "" and b == 0) or (b == "" and a == 0):
                    a = b = 0
                else:  # strings compare greater than numbers in Excel; only equality matters for this exporter
                    left = op == "<>"
                    continue
            left = {"=": a == b, "<>": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
        return left

    def additive(self):
        left = self.term()
        while self.peek()[0] == "op" and self.peek()[1] in ("+", "-"):
            op = self.take()[1]
            right = self.term()
            left = _arith((lambda x, y: x + y) if op == "+" else (lambda x, y: x - y), left, right)
        return left

    def term(self):
        left = self.power()
        while self.peek()[0] == "op" and self.peek()[1] in ("*", "/"):
            op = self.take()[1]
            right = self.power()
            left = _arith((lambda x, y: x * y) if op == "*" else (lambda x, y: x / y), left, right)
        return left

    def power(self):
        base = self.unary()
        while self.peek() == ("op", "^"):
            self.take()
            base = _arith(lambda x, y: x ** y, base, self.unary())
        return base

    def unary(self):
        if self.peek() == ("op", "-"):
            self.take()
            return _arith(lambda x, y: x - y, 0, self.unary())
        if self.peek() == ("op", "+"):
            self.take()
            return self.unary()
        return self.atom()

    def atom(self):
        kind, val = self.take()
        if kind == "num":
            return float(val)
        if kind == "str":
            return val[1:-1].replace('""', '"')
        if kind == "name":
            return val == "TRUE"
        if kind == "op" and val == "(":
            v = self.comparison()
            assert self.take() == ("op", ")")
            return v
        if kind == "ref":
            return self.reference(val)
        if kind == "func":
            args = []
            if self.peek() != ("op", ")"):
                while True:
                    args.append(self.arg())
                    if self.peek() == ("op", ","):
                        self.take()
                        continue
                    break
            assert self.take() == ("op", ")"), "missing )"
            return self.call(val, args)
        raise SyntaxError(f"unexpected {kind} {val}")

    def arg(self):
        # a bare range stays a range; anything else is a value
        kind, val = self.peek()
        if kind == "ref" and ":" in val and self.toks[self.i + 1][1] in (",", ")"):
            self.take()
            return self.range_values(val)
        return self.comparison()

    def reference(self, text: str):
        if ":" in text:
            return self.range_values(text)
        sheet, coord = (text.split("!") + [None])[:2] if "!" in text else (self.sheet, text)
        return self.book.value(sheet, coord)

    def range_values(self, text: str) -> list:
        sheet, rng = text.split("!") if "!" in text else (self.sheet, text)
        a, b = rng.replace("$", "").split(":")
        ma, mb = re.match(r"([A-Z]+)(\d+)", a), re.match(r"([A-Z]+)(\d+)", b)
        c1, c2 = column_index_from_string(ma.group(1)), column_index_from_string(mb.group(1))
        r1, r2 = int(ma.group(2)), int(mb.group(2))
        return [self.book.value(sheet, f"{get_column_letter(c)}{r}") for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]

    # ---- functions
    def call(self, name: str, a: list):
        flat = lambda xs: [v for x in xs for v in (x if isinstance(x, list) else [x])]  # noqa: E731
        nums = lambda xs: [float(v) for v in flat(xs) if isinstance(v, (int, float)) and not isinstance(v, bool)]  # noqa: E731
        if name == "IF":
            return XlErr() if isinstance(a[0], XlErr) else (a[1] if a[0] else (a[2] if len(a) > 2 else False))
        if name == "AND":
            return all(bool(v) for v in flat(a))
        if name == "OR":
            return any(bool(v) for v in flat(a))
        if name == "SUM":
            return sum(nums(a))
        if name == "MIN":
            n = nums(a)
            return min(n) if n else 0.0
        if name == "MAX":
            n = nums(a)
            return max(n) if n else 0.0
        if name == "COUNT":
            return float(len(nums(a)))
        if name == "INT":
            return _arith(lambda x, y: float(int(x // 1)), a[0], 0)
        if name == "ABS":
            return _arith(lambda x, y: abs(x), a[0], 0)
        if name == "ISNUMBER":
            return isinstance(a[0], (int, float)) and not isinstance(a[0], bool)
        if name == "SUMIF":
            crit, rng, total = a[1], a[0], a[2] if len(a) > 2 else a[0]
            return sum(float(v) for c, v in zip(rng, total) if c == crit and isinstance(v, (int, float)))
        if name == "COUNTIF":
            return float(sum(1 for c in a[0] if c == a[1]))
        raise NotImplementedError(name)


def evaluate(wb) -> Workbook:
    return Workbook(wb)
