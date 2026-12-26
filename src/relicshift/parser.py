"""Lexer and parser for a practical COBOL subset.

Anything outside the subset raises CobolError with a line number. Guessing at
unsupported code would defeat the point of a verified migration.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


class CobolError(ValueError):
    def __init__(self, message: str, line: int = 0) -> None:
        super().__init__(f"line {line}: {message}" if line else message)
        self.line = line


@dataclass(frozen=True)
class Token:
    kind: str  # word, number, string, op, end
    text: str
    line: int


@dataclass
class Picture:
    kind: str  # num, text, edited
    size: int = 0        # characters, for text and edited
    whole: int = 0
    places: int = 0
    signed: bool = False
    mask: str = ""


@dataclass
class Field:
    name: str
    pic: Picture
    value: Any = None    # ("num", "1.5") or ("str", "abc") or ("zero",) or ("space",)
    occurs: int = 0
    line: int = 0


@dataclass
class Flag:
    """An 88-level condition name."""
    name: str
    parent: str
    values: list[tuple]


@dataclass
class Stmt:
    op: str
    line: int
    a: dict[str, Any] = field(default_factory=dict)


@dataclass
class Program:
    name: str
    fields: dict[str, Field]
    flags: dict[str, Flag]
    paragraphs: list[tuple[str, list[Stmt]]]


_TOKEN = re.compile(r"""
    (?P<string>"(?:[^"]|"")*"|'(?:[^']|'')*')
  | (?P<number>\d+\.\d+|\.\d+|\d+(?![\w-]))
  | (?P<word>[A-Za-z0-9][A-Za-z0-9-]*[A-Za-z0-9]|[A-Za-z0-9])
  | (?P<op>\*\*|<=|>=|<>|[-+*/=<>().,;])
  | (?P<bad>\S)
""", re.X)
_PIC = re.compile(r"\bPIC(?:TURE)?\s+(?:IS\s+)?(\S+)", re.I)

VERBS = {"MOVE", "ADD", "SUBTRACT", "MULTIPLY", "DIVIDE", "COMPUTE", "IF", "EVALUATE", "PERFORM",
         "DISPLAY", "ACCEPT", "STOP", "GOBACK", "EXIT", "CONTINUE"}
STOPPERS = {"ELSE", "WHEN", "ON", "NOT", "SIZE"}


def _source_lines(source: str) -> list[tuple[int, str]]:
    """Handle fixed format (columns 7-72) and free format."""
    raw = source.expandtabs(4).splitlines()
    fixed = not any(l[:6].strip() and not l[:6].strip().isdigit() for l in raw)
    lines = []
    for number, line in enumerate(raw, 1):
        if fixed:
            marker, line = line[6:7], line[7:72]
            if marker in ("*", "/"):
                continue
            if marker == "-":
                raise CobolError("continued literals are not supported", number)
        elif line.lstrip().startswith((">>", "$")):
            raise CobolError("compiler directives are not supported", number)
        lines.append((number, _strip_comment(line)))
    return lines


def _strip_comment(line: str) -> str:
    quote = ""
    for i, char in enumerate(line):
        if quote:
            quote = "" if char == quote else quote
        elif char in "\"'":
            quote = char
        elif line.startswith("*>", i):
            return line[:i]
    return line


def tokenize(source: str) -> list[Token]:
    tokens: list[Token] = []
    for number, line in _source_lines(source):
        pictures: list[str] = []

        def hide(match: re.Match) -> str:  # a picture has its own grammar
            pictures.append(match.group(1).rstrip("."))
            return "PIC \"\x01\"" + (" ." if match.group(1).endswith(".") else "")

        for m in _TOKEN.finditer(_PIC.sub(hide, line)):
            kind, text = m.lastgroup, m.group()
            if kind == "bad":
                raise CobolError(f"unexpected character {text!r}", number)
            if kind == "string":
                text = pictures.pop(0) if text == '"\x01"' else text[1:-1].replace(text[0] * 2, text[0])
            elif kind == "word":
                text = text.upper()
            if kind == "op" and text in ",;":
                continue
            tokens.append(Token(kind, text, number))
    tokens.append(Token("end", "", tokens[-1].line if tokens else 0))
    return tokens


def picture(text: str, line: int) -> Picture:
    expanded = re.sub(r"(.)\((\d+)\)", lambda m: m.group(1) * int(m.group(2)), text.upper())
    if re.fullmatch(r"[XA]+", expanded):
        return Picture("text", size=len(expanded))
    if m := re.fullmatch(r"(S?)(9*)(?:V(9*))?", expanded):
        whole, places = len(m.group(2)), len(m.group(3) or "")
        if whole + places:
            return Picture("num", whole=whole, places=places, signed=bool(m.group(1)))
    if re.fullmatch(r"-?[Z,]*[9,]*(\.9+)?", expanded) and re.search(r"[Z9]", expanded):
        whole, _, places = expanded.partition(".")
        return Picture("edited", size=len(expanded), mask=expanded, signed=expanded.startswith("-"),
                       whole=sum(c in "Z9" for c in whole), places=len(places))
    raise CobolError(f"picture {text!r} is not supported", line)


class Parser:
    def __init__(self, source: str) -> None:
        self.tokens = tokenize(source)
        self.i = 0
        self.fields: dict[str, Field] = {}
        self.flags: dict[str, Flag] = {}
        self.groups: set[str] = set()
        self.performed: list[tuple[str, int]] = []

    # -- token helpers
    @property
    def tok(self) -> Token:
        return self.tokens[self.i]

    def at(self, *words: str) -> bool:
        return self.tok.kind in ("word", "op") and self.tok.text in words

    def take(self, *words: str) -> bool:
        if self.at(*words):
            self.i += 1
            return True
        return False

    def next(self) -> Token:
        token = self.tok
        self.i += token.kind != "end"
        return token

    def expect(self, *words: str) -> None:
        if not self.take(*words):
            self.fail(f"expected {' or '.join(words)}, found {self.tok.text or 'end of file'!r}")

    def fail(self, message: str) -> None:
        raise CobolError(message, self.tok.line)

    # -- divisions
    def parse(self) -> Program:
        name = "PROGRAM"
        while not self.at("PROCEDURE"):
            if self.tok.kind == "end":
                self.fail("no PROCEDURE DIVISION")
            if self.take("PROGRAM-ID"):
                self.expect(".")
                name = self.next().text
            elif self.at("FILE", "LINKAGE") and self.tokens[self.i + 1].text == "SECTION":
                self.fail(f"{self.tok.text} SECTION is not supported")
            elif self.take("WORKING-STORAGE"):
                self.expect("SECTION")
                self.expect(".")
                self.storage()
            else:
                self.next()
        self.next()
        self.expect("DIVISION")
        self.expect(".")
        paragraphs = self.procedure()
        known = {p for p, _ in paragraphs}
        for target, line in self.performed:
            if target not in known:
                raise CobolError(f"PERFORM of unknown paragraph {target}", line)
        return Program(name, self.fields, self.flags, paragraphs)

    def storage(self) -> None:
        last, occurs_group = None, None
        while self.tok.kind in ("number", "word") and self.tok.text.isdigit():
            line, level = self.tok.line, int(self.next().text)
            name = self.next().text
            if level == 88:
                if last is None:
                    raise CobolError("88 level without a field", line)
                self.expect("VALUE", "VALUES")
                self.take("IS", "ARE")
                values = []
                while not self.at("."):
                    low = self.literal()
                    values.append((low, self.literal()) if self.take("THRU", "THROUGH") else (low, low))
                self.expect(".")
                self.flags[name] = Flag(name, last.name, values)
                continue
            if level not in range(1, 50) and level != 77:
                raise CobolError(f"level {level} is not supported", line)
            if name in self.fields or name in self.groups:
                raise CobolError(f"{name} is declared twice; qualified names are not supported", line)
            item = Field(name, Picture("group"), line=line)
            while not self.take("."):
                if self.take("PIC"):
                    item.pic = picture(self.next().text, line)
                elif self.take("VALUE"):
                    self.take("IS")
                    item.value = self.literal()
                elif self.take("OCCURS"):
                    item.occurs = int(self.next().text)
                    self.take("TIMES")
                elif not self.take("USAGE", "IS", "COMP", "COMP-3", "COMP-5", "BINARY", "DISPLAY", "PACKED-DECIMAL"):
                    self.fail(f"{self.tok.text} is not supported in a data item")
            if item.pic.kind == "group":
                if item.occurs:
                    raise CobolError("OCCURS on a group is not supported", line)
                self.groups.add(name)
            else:
                self.fields[name] = last = item

    def procedure(self) -> list[tuple[str, list[Stmt]]]:
        paragraphs: list[tuple[str, list[Stmt]]] = []
        while self.tok.kind != "end":
            if self.tok.kind == "word" and self.tok.text not in VERBS and self.tokens[self.i + 1].text == ".":
                name = self.next().text
                self.next()
                if name in dict(paragraphs):
                    self.fail(f"paragraph {name} appears twice")
                paragraphs.append((name, []))
                continue
            if not paragraphs:
                paragraphs.append(("MAIN-ENTRY", []))
            paragraphs[-1][1].extend(self.block())
            self.expect(".")
        return paragraphs

    # -- statements
    def block(self) -> list[Stmt]:
        out = []
        while self.tok.kind == "word" and self.tok.text in VERBS:
            out.append(self.statement())
        if self.tok.kind == "word" and self.tok.text not in STOPPERS and not self.tok.text.startswith("END-"):
            self.fail(f"{self.tok.text} is not a supported statement")
        return out

    def statement(self) -> Stmt:
        token = self.next()
        method = getattr(self, "s_" + token.text.lower())
        return Stmt(token.text, token.line, method())

    def s_move(self) -> dict:
        source = self.operand()
        self.expect("TO")
        targets = self.targets()
        for _, name, _ in targets:
            pic = self.fields[name].pic
            if source[0] == "ref":
                src = self.fields[source[1]].pic
                if src.kind == "text" and pic.kind != "text" or src.kind == "edited" and pic.kind != "text":
                    self.fail(f"MOVE from {source[1]} to {name}: text to number is not supported")
                if src.kind == "num" and pic.kind == "text" and src.places:
                    self.fail(f"MOVE of a decimal field to text field {name} is not supported")
            elif source[0] == "str" and pic.kind != "text":
                self.fail(f"MOVE of a text literal to {name} is not supported")
            elif source[0] == "num" and pic.kind == "text" and not source[1].isdigit():
                self.fail(f"MOVE of {source[1]} to text field {name} is not supported")
            elif source[0] == "space" and pic.kind == "num":
                self.fail(f"MOVE SPACES to number {name} is not supported")
        return {"source": source, "targets": targets}

    def _math(self, first: str, joiners: tuple[str, ...], verb: str) -> dict:
        operands = [self.number()]
        while not self.at(*joiners, "GIVING"):
            operands.append(self.number())
        joiner = self.next().text if not self.at("GIVING") else "GIVING"
        a: dict[str, Any] = {"operands": operands, "joiner": joiner}
        if joiner != "GIVING":
            mark = self.i
            a["base"] = self.number()
            if not self.at("GIVING"):
                self.i = mark
        if self.take("GIVING"):
            a["giving"] = True
        elif joiner == "GIVING":
            a["giving"] = True
        a["targets"] = self.targets(rounded=True, numeric=True)
        if not a.get("giving"):
            a.pop("base", None)
        if verb == "DIVIDE" and self.take("REMAINDER"):
            a["remainder"] = self.targets(numeric=True)[0]
        return self._size_error(a, verb)

    def _size_error(self, a: dict, verb: str) -> dict:
        if self.at("ON", "SIZE"):
            self.take("ON")
            self.expect("SIZE")
            self.expect("ERROR")
            a["on_error"] = self.block()
        if self.at("NOT"):
            self.fail("NOT ON SIZE ERROR is not supported")
        self.take("END-" + verb)
        return a

    def s_add(self) -> dict:
        return self._math("ADD", ("TO",), "ADD")

    def s_subtract(self) -> dict:
        return self._math("SUBTRACT", ("FROM",), "SUBTRACT")

    def s_multiply(self) -> dict:
        return self._math("MULTIPLY", ("BY",), "MULTIPLY")

    def s_divide(self) -> dict:
        a = self._math("DIVIDE", ("INTO", "BY"), "DIVIDE")
        if a["joiner"] == "BY" and not a.get("giving"):
            self.fail("DIVIDE ... BY needs GIVING")
        return a

    def s_compute(self) -> dict:
        targets = self.targets(rounded=True, numeric=True)
        self.expect("=")
        return self._size_error({"targets": targets, "expr": self.expr()}, "COMPUTE")

    def s_if(self) -> dict:
        cond = self.condition()
        self.take("THEN")
        then, other = self.block(), []
        if self.take("ELSE"):
            other = self.block()
        self.take("END-IF")
        return {"cond": cond, "then": then, "else": other}

    def s_evaluate(self) -> dict:
        subject = None if self.take("TRUE") else self.operand()
        if self.at("ALSO"):
            self.fail("EVALUATE ... ALSO is not supported")
        cases, other = [], []
        while self.take("WHEN"):
            if self.take("OTHER"):
                other = self.block()
                break
            conds = []
            while True:
                if subject is None:
                    conds.append(self.condition())
                else:
                    low = self.operand()
                    high = self.operand() if self.take("THRU", "THROUGH") else None
                    conds.append(("cmp", "=", subject, low) if high is None else
                                 ("and", ("cmp", ">=", subject, low), ("cmp", "<=", subject, high)))
                if not self.take("WHEN"):
                    break
            cond = conds[0]
            for extra in conds[1:]:
                cond = ("or", cond, extra)
            cases.append((cond, self.block()))
        self.expect("END-EVALUATE")
        return {"cases": cases, "other": other}

    def s_perform(self) -> dict:
        a: dict[str, Any] = {}
        word = self.tok.text
        if self.tok.kind == "word" and word not in VERBS | {"UNTIL", "VARYING", "WITH", "TEST"} and word not in self.fields:
            a["target"] = word
            self.performed.append((word, self.next().line))
            if self.at("THRU", "THROUGH"):
                self.fail("PERFORM ... THRU is not supported")
        if self.at("WITH", "TEST"):
            self.fail("PERFORM WITH TEST is not supported")
        if self.take("VARYING"):
            a["var"] = self.targets(numeric=True, limit=1)[0]
            self.expect("FROM")
            a["from"] = self.number()
            self.expect("BY")
            a["by"] = self.number()
            self.expect("UNTIL")
            a["until"] = self.condition()
            if self.at("AFTER"):
                self.fail("PERFORM ... AFTER is not supported")
        elif self.take("UNTIL"):
            a["until"] = self.condition()
        elif self.tok.kind == "number" or self.tok.text in self.fields:
            a["times"] = self.number()
            self.expect("TIMES")
        if "target" not in a:
            a["body"] = self.block()
            self.expect("END-PERFORM")
        return a

    def s_display(self) -> dict:
        items = []
        while self.tok.kind in ("string", "number") or self.tok.text in self.fields or self.at("SPACE", "SPACES", "ZERO"):
            items.append(self.operand())
        if not items:
            self.fail(f"cannot DISPLAY {self.tok.text}")
        if self.take("WITH"):
            self.expect("NO")
            self.expect("ADVANCING")
            return {"items": items, "newline": False}
        return {"items": items, "newline": True}

    def s_accept(self) -> dict:
        target = self.targets(limit=1)[0]
        if self.at("FROM"):
            self.fail("ACCEPT ... FROM is not supported")
        if self.fields[target[1]].pic.kind == "edited":
            self.fail("ACCEPT into an edited field is not supported")
        if self.fields[target[1]].pic.places or self.fields[target[1]].pic.signed:
            self.fail(f"ACCEPT into {target[1]} is not supported, because compilers read typed decimals and signs "
                      "differently. Accept an unsigned whole number and convert it")
        return {"target": target}

    def s_stop(self) -> dict:
        self.expect("RUN")
        return {}

    def s_goback(self) -> dict:
        return {}

    def s_exit(self) -> dict:
        if self.at("PERFORM", "PARAGRAPH", "SECTION"):
            self.fail(f"EXIT {self.tok.text} is not supported")
        self.take("PROGRAM")
        return {}

    def s_continue(self) -> dict:
        return {}

    # -- operands
    def literal(self) -> tuple:
        sign = "-" if self.take("-") else ""
        self.take("+")
        token = self.next()
        if token.kind in ("number", "word") and re.fullmatch(r"\d*\.?\d+", token.text):
            return ("num", sign + token.text)
        if token.kind == "string":
            return ("str", token.text)
        if token.text in ("ZERO", "ZEROS", "ZEROES"):
            return ("zero",)
        if token.text in ("SPACE", "SPACES"):
            return ("space",)
        raise CobolError(f"expected a literal, found {token.text!r}", token.line)

    def reference(self) -> tuple:
        token = self.next()
        if token.text in self.groups:
            raise CobolError(f"group item {token.text} cannot be used as an operand", token.line)
        if token.kind != "word" or token.text not in self.fields:
            raise CobolError(f"{token.text!r} is not a declared field", token.line)
        index = None
        if self.at("(") and self.fields[token.text].occurs:
            self.next()
            index = self.expr()
            self.expect(")")
        if bool(self.fields[token.text].occurs) != (index is not None):
            raise CobolError(f"{token.text} is {'missing' if index is None else 'not allowed'} a subscript", token.line)
        return ("ref", token.text, index)

    def operand(self) -> tuple:
        if self.tok.kind == "word" and (self.tok.text in self.fields or self.tok.text in self.groups):
            return self.reference()
        return self.literal()

    def number(self) -> tuple:
        value = self.operand()
        if value[0] in ("str", "space") or value[0] == "ref" and self.fields[value[1]].pic.kind != "num":
            self.fail("expected a numeric operand")
        return value

    def targets(self, rounded: bool = False, numeric: bool = False, limit: int = 99) -> list[tuple]:
        """Each target is (rounded, name, index)."""
        out = []
        while len(out) < limit and self.tok.kind == "word" and (self.tok.text in self.fields or self.tok.text in self.groups):
            _, name, index = self.reference()
            if numeric and self.fields[name].pic.kind == "text":
                self.fail(f"{name} is not numeric")
            out.append((rounded and self.take("ROUNDED"), name, index))
        if not out:
            self.fail(f"expected a field, found {self.tok.text!r}")
        return out

    # -- expressions
    def expr(self) -> tuple:
        left = self.term()
        while self.at("+", "-"):
            left = (self.next().text, left, self.term())
        return left

    def term(self) -> tuple:
        left = self.power()
        while self.at("*", "/"):
            left = (self.next().text, left, self.power())
        return left

    def power(self) -> tuple:
        base = self.unary()
        if self.take("**"):
            exponent = self.unary()
            if exponent[0] != "num" or not exponent[1].isdigit():
                self.fail("only whole-number literal exponents are supported")
            return ("**", base, int(exponent[1]))
        return base

    def unary(self) -> tuple:
        if self.take("-"):
            return ("neg", self.unary())
        self.take("+")
        if self.take("("):
            inner = self.expr()
            self.expect(")")
            return inner
        return self.number()

    # -- conditions
    def condition(self) -> tuple:
        left = self.conjunction()
        while self.take("OR"):
            left = ("or", left, self.conjunction())
        return left

    def conjunction(self) -> tuple:
        left = self.negation()
        while self.take("AND"):
            left = ("and", left, self.negation())
        return left

    def negation(self) -> tuple:
        if self.take("NOT"):
            return ("not", self.negation())
        if self.at("("):  # a bracket may open a condition or an expression
            mark = self.i
            self.next()
            try:
                inner = self.condition()
                self.expect(")")
                if not self.at("=", "<", ">", "<=", ">=", "<>", "+", "-", "*", "/", "**", "IS", "EQUAL", "GREATER", "LESS"):
                    return inner
            except CobolError:
                pass
            self.i = mark
        if self.tok.text in self.flags and self.tok.kind == "word":
            return ("flag", self.next().text)
        return self.comparison()

    def side(self) -> tuple:
        if self.tok.kind == "string" or self.at("SPACE", "SPACES"):
            return self.literal()
        if self.tok.text in self.fields and self.fields[self.tok.text].pic.kind != "num":
            return self.reference()
        return self.expr()

    def is_text(self, node: tuple) -> bool:
        return node[0] in ("str", "space") or node[0] == "ref" and self.fields[node[1]].pic.kind != "num"

    def comparison(self) -> tuple:
        left = self.side()
        self.take("IS")
        negate = self.take("NOT")
        if self.take("GREATER"):
            self.take("THAN")
            op = ">"
        elif self.take("LESS"):
            self.take("THAN")
            op = "<"
        elif self.take("EQUAL"):
            self.take("TO")
            op = "="
        elif self.at("=", "<", ">", "<=", ">=", "<>"):
            op = self.next().text
        elif self.take("ZERO"):
            result = ("cmp", "=", left, ("zero",))
            return ("not", result) if negate else result
        else:
            self.fail(f"expected a comparison, found {self.tok.text!r}")
        if op in "<>" and self.take("OR"):
            self.expect("EQUAL")
            self.take("TO")
            op += "="
        right = self.side()
        if left[0] != "zero" and right[0] != "zero" and self.is_text(left) != self.is_text(right):
            self.fail("comparing text with a number is not supported")
        result = ("cmp", op, left, right)
        return ("not", result) if negate else result


def parse(source: str) -> Program:
    return Parser(source).parse()
