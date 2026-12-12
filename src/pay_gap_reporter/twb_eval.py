"""A small evaluator for the Tableau calculation subset the workbook uses.

Supported: AVG, MEDIAN, SUM over row-level expressions; IF ... THEN ... [ELSEIF ...] [ELSE ...]
END; comparisons (=, ==, !=, <>, <, <=, >, >=); AND, OR, NOT; + - * /; NULL; number and string
literals; [field] references to columns and to other calculations. NULL propagates the way it
does in Tableau: arithmetic and comparisons with NULL give NULL, aggregates skip NULL.
"""

from __future__ import annotations

import re
import statistics

AGGREGATES = {"AVG", "MEDIAN", "SUM"}
KEYWORDS = AGGREGATES | {"IF", "THEN", "ELSE", "ELSEIF", "END", "AND", "OR", "NOT", "NULL"}

_TOKEN = re.compile(
    r"""\s*(?:
        (?P<number>\d+(?:\.\d+)?)
      | (?P<string>'(?:[^']|'')*'|"(?:[^"]|"")*")
      | (?P<field>\[[^\]]+\])
      | (?P<op><>|!=|<=|>=|==|[=<>+\-*/(),])
      | (?P<word>[A-Za-z_]+)
    )""",
    re.VERBOSE,
)


class FormulaError(ValueError):
    pass


def tokenize(text: str) -> list[tuple[str, str]]:
    tokens, pos = [], 0
    text = text.strip()
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if not match or match.end() == pos:
            raise FormulaError(f"cannot tokenize {text[pos : pos + 20]!r}")
        pos = match.end()
        kind = match.lastgroup
        value = match.group(kind)
        if kind == "word":
            if value.upper() not in KEYWORDS:
                raise FormulaError(f"unsupported function or keyword {value!r}")
            tokens.append(("kw", value.upper()))
        elif kind == "field":
            tokens.append(("field", value[1:-1]))
        elif kind == "string":
            quote = value[0]
            tokens.append(("string", value[1:-1].replace(quote * 2, quote)))
        elif kind == "number":
            tokens.append(("number", value))
        else:
            tokens.append(("op", value))
    return tokens


class _Parser:
    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else (None, None)

    def take(self, kind=None, value=None):
        tok = self.peek()
        if tok[0] is None or (kind and tok[0] != kind) or (value and tok[1] != value):
            raise FormulaError(f"expected {value or kind}, found {tok[1]!r}")
        self.pos += 1
        return tok

    def accept(self, kind, value):
        if self.peek() == (kind, value):
            self.pos += 1
            return True
        return False

    def parse(self):
        node = self.expr()
        if self.pos != len(self.tokens):
            raise FormulaError(f"unexpected {self.peek()[1]!r}")
        return node

    def expr(self):
        node = self.and_expr()
        while self.accept("kw", "OR"):
            node = ("or", node, self.and_expr())
        return node

    def and_expr(self):
        node = self.not_expr()
        while self.accept("kw", "AND"):
            node = ("and", node, self.not_expr())
        return node

    def not_expr(self):
        if self.accept("kw", "NOT"):
            return ("not", self.not_expr())
        return self.comparison()

    def comparison(self):
        node = self.additive()
        tok = self.peek()
        if tok[0] == "op" and tok[1] in {"=", "==", "!=", "<>", "<", "<=", ">", ">="}:
            self.pos += 1
            return ("cmp", tok[1], node, self.additive())
        return node

    def additive(self):
        node = self.term()
        while self.peek()[0] == "op" and self.peek()[1] in "+-" and len(self.peek()[1]) == 1:
            op = self.take()[1]
            node = ("bin", op, node, self.term())
        return node

    def term(self):
        node = self.unary()
        while self.peek()[0] == "op" and self.peek()[1] in {"*", "/"}:
            op = self.take()[1]
            node = ("bin", op, node, self.unary())
        return node

    def unary(self):
        if self.peek() == ("op", "-"):
            self.pos += 1
            return ("neg", self.unary())
        return self.atom()

    def atom(self):
        kind, value = self.peek()
        if kind == "number":
            self.pos += 1
            return ("lit", float(value))
        if kind == "string":
            self.pos += 1
            return ("lit", value)
        if kind == "field":
            self.pos += 1
            return ("field", value)
        if kind == "op" and value == "(":
            self.pos += 1
            node = self.expr()
            self.take("op", ")")
            return node
        if kind == "kw" and value == "NULL":
            self.pos += 1
            return ("lit", None)
        if kind == "kw" and value in AGGREGATES:
            self.pos += 1
            self.take("op", "(")
            arg = self.expr()
            self.take("op", ")")
            return ("agg", value, arg)
        if kind == "kw" and value == "IF":
            return self.if_expr()
        raise FormulaError(f"unexpected {value!r}")

    def if_expr(self):
        self.take("kw", "IF")
        cond = self.expr()
        self.take("kw", "THEN")
        then = self.expr()
        if self.accept("kw", "ELSEIF"):
            # ELSEIF is IF without the closing END of its own
            self.pos -= 1
            self.tokens[self.pos] = ("kw", "IF")
            other = self.if_expr()
            return ("if", cond, then, other)
        other = ("lit", None)
        if self.accept("kw", "ELSE"):
            other = self.expr()
        self.take("kw", "END")
        return ("if", cond, then, other)


def parse(formula: str):
    return _Parser(tokenize(formula)).parse()


def field_references(formula: str) -> list[str]:
    return [value for kind, value in tokenize(formula) if kind == "field"]


def _is_number(value) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _compare(op, left, right):
    if left is None or right is None:
        return None
    if op in {"=", "=="}:
        return left == right
    if op in {"!=", "<>"}:
        return left != right
    if _is_number(left) != _is_number(right):
        raise FormulaError("cannot order a string against a number")
    return {"<": left < right, "<=": left <= right, ">": left > right, ">=": left >= right}[op]


class Evaluator:
    """Evaluate calculations over a list of row dictionaries."""

    def __init__(self, calculations: dict[str, str], columns: set[str]):
        self.calculations = {name: parse(formula) for name, formula in calculations.items()}
        self.columns = columns

    def evaluate(self, name: str, rows: list[dict]):
        """Evaluate calculation `name` as an aggregate over `rows`."""
        return self._eval(self.calculations[name], None, rows)

    def _eval(self, node, row, rows):
        kind = node[0]
        if kind == "lit":
            return node[1]
        if kind == "field":
            name = node[1]
            if name in self.calculations:
                return self._eval(self.calculations[name], row, rows)
            if name not in self.columns:
                raise FormulaError(f"unknown field [{name}]")
            if row is None:
                raise FormulaError(f"[{name}] used outside an aggregate")
            return row.get(name)
        if kind == "agg":
            values = [self._eval(node[2], r, rows) for r in rows]
            values = [v for v in values if v is not None]
            if not values:
                return None
            if node[1] == "AVG":
                return statistics.fmean(values)
            if node[1] == "SUM":
                return float(sum(values))
            return float(statistics.median(values))
        if kind == "bin":
            left, right = self._eval(node[2], row, rows), self._eval(node[3], row, rows)
            if left is None or right is None:
                return None
            if node[1] == "+":
                return left + right
            if node[1] == "-":
                return left - right
            if node[1] == "*":
                return left * right
            return None if right == 0 else left / right
        if kind == "neg":
            value = self._eval(node[1], row, rows)
            return None if value is None else -value
        if kind == "cmp":
            return _compare(node[1], self._eval(node[2], row, rows), self._eval(node[3], row, rows))
        if kind == "not":
            value = self._eval(node[1], row, rows)
            return None if value is None else not value
        if kind in {"and", "or"}:
            left, right = self._eval(node[1], row, rows), self._eval(node[2], row, rows)
            if kind == "and":
                if left is False or right is False:
                    return False
                return None if left is None or right is None else True
            if left is True or right is True:
                return True
            return None if left is None or right is None else False
        if kind == "if":
            cond = self._eval(node[1], row, rows)
            return self._eval(node[2] if cond else node[3], row, rows)
        raise FormulaError(f"unknown node {kind}")
