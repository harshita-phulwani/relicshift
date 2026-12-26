"""Reference interpreter: runs the parsed COBOL directly.

It is written separately from the transpiler on purpose. Numbers here are
scaled integers and exact fractions, while generated code uses Decimal, so a
mistake in one is unlikely to be repeated in the other.
"""
from __future__ import annotations

from fractions import Fraction
from typing import Any, Callable

from .parser import CobolError, Field, Program, Stmt

DIVISION_PLACES = 40


class StopRun(Exception):
    pass


class SizeError(Exception):
    pass


class StepLimit(Exception):
    pass


def truncate(value: Fraction, places: int) -> int:
    """Scaled integer, cut towards zero."""
    scaled = value * 10 ** places
    whole = abs(scaled.numerator) // scaled.denominator
    return -whole if scaled < 0 else whole


class Interpreter:
    def __init__(self, program: Program, read: Callable[[Field], str], max_steps: int = 100_000) -> None:
        self.program, self.read, self.max_steps = program, read, max_steps
        self.paragraphs = dict(program.paragraphs)
        self.out: list[str] = []
        self.lines: set[int] = set()
        self.steps = 0
        self.store: dict[str, list[Any]] = {}
        for f in program.fields.values():
            initial = f.value or (("zero",) if f.pic.kind == "num" else ("space",))
            self.store[f.name] = [self.fit(f, initial) for _ in range(f.occurs or 1)]

    # -- values. Numbers live in the store as integers scaled by the picture.
    def constant(self, node: tuple) -> Fraction | str:
        if node[0] == "num":
            return Fraction(node[1])
        return {"zero": Fraction(0), "space": ""}.get(node[0], node[-1])

    def fit(self, f: Field, node: tuple) -> Any:
        value = self.constant(node)
        if f.pic.kind == "text":
            if node[0] == "zero":
                return "0" * f.pic.size
            text = node[1] if node[0] == "num" else value
            return text[:f.pic.size].ljust(f.pic.size)
        if f.pic.kind == "edited":
            return " " * f.pic.size if node[0] in ("space", "str") else self.edit(f, value)
        return self.scaled(f, value)

    def scaled(self, f: Field, value: Fraction, rounded: bool = False) -> int:
        if rounded:
            value += Fraction(1 if value >= 0 else -1, 2 * 10 ** f.pic.places)
        n = truncate(value, f.pic.places)
        n = abs(n) % 10 ** (f.pic.whole + f.pic.places) * (-1 if n < 0 else 1)
        return n if f.pic.signed else abs(n)

    def edit(self, f: Field, value: Fraction, rounded: bool = False) -> str:
        n = self.scaled(f, value, rounded)
        digits = list(str(abs(n)).zfill(f.pic.whole + f.pic.places))
        out, blank = [], True
        for char in f.pic.mask:
            if char == "-":
                out.append("-" if n < 0 else " ")
            elif char == ",":
                out.append(" " if blank else ",")
            elif char == ".":
                blank = False
                out.append(".")
            else:
                digit = digits.pop(0)
                blank = blank and char == "Z" and digit == "0"
                out.append(" " if blank else digit)
        return "".join(out)

    def slot(self, name: str, index: tuple | None) -> tuple[Field, int]:
        f = self.program.fields[name]
        if index is None:
            return f, 0
        position = truncate(self.eval(index), 0)
        if not 1 <= position <= f.occurs:
            raise IndexError(f"{name}({position}) is outside 1..{f.occurs}")
        return f, position - 1

    def eval(self, node: tuple) -> Any:
        kind = node[0]
        if kind == "ref":
            f, i = self.slot(node[1], node[2])
            value = self.store[f.name][i]
            return Fraction(value, 10 ** f.pic.places) if f.pic.kind == "num" else value
        if kind == "neg":
            return -self.eval(node[1])
        if kind == "**":
            return self.eval(node[1]) ** node[2]
        if kind in ("+", "-", "*", "/") and len(node) == 3:
            left, right = self.eval(node[1]), self.eval(node[2])
            if kind == "/":
                if right == 0:
                    raise SizeError
                return Fraction(truncate(left / right, DIVISION_PLACES), 10 ** DIVISION_PLACES)
            return left + right if kind == "+" else left - right if kind == "-" else left * right
        return self.constant(node)

    def test(self, cond: tuple) -> bool:
        kind = cond[0]
        if kind == "not":
            return not self.test(cond[1])
        if kind == "and":
            return self.test(cond[1]) and self.test(cond[2])
        if kind == "or":
            return self.test(cond[1]) or self.test(cond[2])
        if kind == "flag":
            flag = self.program.flags[cond[1]]
            ref = ("ref", flag.parent, None)
            return any(self.compare(ref, low) >= 0 and self.compare(ref, high) <= 0 for low, high in flag.values)
        order = self.compare(cond[2], cond[3])
        return {"=": order == 0, "<>": order != 0, "<": order < 0, ">": order > 0, "<=": order <= 0, ">=": order >= 0}[cond[1]]

    def compare(self, a: tuple, b: tuple) -> int:
        x, y = self.eval(a), self.eval(b)
        if isinstance(x, str) or isinstance(y, str):
            x = x if isinstance(x, str) else "0" * len(y)
            y = y if isinstance(y, str) else "0" * len(x)
            width = max(len(x), len(y))
            x, y = x.ljust(width), y.ljust(width)
        return (x > y) - (x < y)

    def show(self, node: tuple) -> str:
        if node[0] != "ref":
            return {"space": " ", "zero": "0"}.get(node[0], node[-1])
        f, i = self.slot(node[1], node[2])
        value = self.store[f.name][i]
        if f.pic.kind != "num":
            return value
        digits = str(abs(value)).zfill(f.pic.whole + f.pic.places)
        cut = len(digits) - f.pic.places
        text = digits[:cut] + ("." + digits[cut:] if f.pic.places else "")
        return ("-" if value < 0 else "+") * f.pic.signed + text

    # -- execution
    def run(self) -> "Interpreter":
        try:
            for _, body in self.program.paragraphs:
                self.block(body)
        except StopRun:
            pass
        return self

    def block(self, body: list[Stmt]) -> None:
        for stmt in body:
            self.steps += 1
            if self.steps > self.max_steps:
                raise StepLimit(f"more than {self.max_steps} steps")
            self.lines.add(stmt.line)
            getattr(self, "x_" + stmt.op.lower())(stmt.a)

    def assign(self, target: tuple, value: Fraction, guard: bool) -> bool:
        """Store a number. With ON SIZE ERROR, an overflow leaves the field alone."""
        rounded, name, index = target
        f, i = self.slot(name, index)
        if guard:
            probe = value + (Fraction(1 if value >= 0 else -1, 2 * 10 ** f.pic.places) if rounded else 0)
            if abs(truncate(probe, f.pic.places)) >= 10 ** (f.pic.whole + f.pic.places):
                return False
        self.store[name][i] = (self.edit if f.pic.kind == "edited" else self.scaled)(f, value, rounded)
        return True

    def x_move(self, a: dict) -> None:
        source = a["source"]
        value = self.eval(source)
        for _, name, index in a["targets"]:
            f, i = self.slot(name, index)
            if isinstance(value, Fraction) and source[0] == "ref":
                if f.pic.kind == "text":
                    src = self.program.fields[source[1]].pic
                    text = str(abs(int(value))).zfill(src.whole)
                    self.store[name][i] = text[:f.pic.size].ljust(f.pic.size)
                else:
                    self.store[name][i] = (self.edit if f.pic.kind == "edited" else self.scaled)(f, value)
            else:
                self.store[name][i] = self.fit(f, source if source[0] != "ref" else ("str", value))

    def math(self, a: dict, combine: Callable[[Fraction | None], Fraction]) -> None:
        guard, failed = "on_error" in a, False
        for target in a["targets"]:
            try:
                current = None if a.get("giving") else self.eval(("ref", target[1], target[2]))
                failed = not self.assign(target, combine(current), guard) or failed
            except SizeError:
                failed = True
        if failed and guard:
            self.block(a["on_error"])

    def x_add(self, a: dict) -> None:
        total = sum(self.eval(o) for o in a["operands"])
        base = self.eval(a["base"]) if "base" in a else Fraction(0)
        self.math(a, lambda cur: total + (base if cur is None else cur))

    def x_subtract(self, a: dict) -> None:
        total = sum(self.eval(o) for o in a["operands"])
        base = self.eval(a["base"]) if "base" in a else Fraction(0)
        self.math(a, lambda cur: (base if cur is None else cur) - total)

    def x_multiply(self, a: dict) -> None:
        factor = self.eval(a["operands"][0])
        base = self.eval(a["base"]) if "base" in a else Fraction(0)
        self.math(a, lambda cur: factor * (base if cur is None else cur))

    def x_divide(self, a: dict) -> None:
        first = self.eval(a["operands"][0])
        base = self.eval(a["base"]) if "base" in a else None

        def quotient(cur: Fraction | None) -> Fraction:
            top, bottom = (first, base) if a["joiner"] == "BY" else (base if cur is None else cur, first)
            if bottom == 0:
                raise SizeError
            return Fraction(truncate(top / bottom, DIVISION_PLACES), 10 ** DIVISION_PLACES)

        self.math(a, quotient)
        if "remainder" in a:
            top, bottom = (first, base) if a["joiner"] == "BY" else (base, first)
            if bottom != 0:
                places = self.program.fields[a["targets"][0][1]].pic.places
                cut = Fraction(truncate(top / bottom, places), 10 ** places)
                self.assign(a["remainder"], top - cut * bottom, False)

    def x_compute(self, a: dict) -> None:
        def value(_: Any) -> Fraction:
            return self.eval(a["expr"])
        self.math({**a, "giving": True}, value)

    def x_if(self, a: dict) -> None:
        self.block(a["then"] if self.test(a["cond"]) else a["else"])

    def x_evaluate(self, a: dict) -> None:
        for cond, body in a["cases"]:
            if self.test(cond):
                return self.block(body)
        self.block(a["other"])

    def x_perform(self, a: dict) -> None:
        body = self.paragraphs[a["target"]] if "target" in a else a["body"]
        if "times" in a:
            for _ in range(max(0, truncate(self.eval(a["times"]), 0))):
                self.block(body)
        elif "until" in a:
            if "var" in a:
                self.assign(a["var"], self.eval(a["from"]), False)
            while not self.test(a["until"]):
                self.steps += 1
                if self.steps > self.max_steps:
                    raise StepLimit(f"more than {self.max_steps} steps")
                self.block(body)
                if "var" in a:
                    now = self.eval(("ref", a["var"][1], a["var"][2]))
                    self.assign(a["var"], now + self.eval(a["by"]), False)
        else:
            self.block(body)

    def x_display(self, a: dict) -> None:
        self.out.append("".join(self.show(i) for i in a["items"]) + ("\n" if a["newline"] else ""))

    def x_accept(self, a: dict) -> None:
        _, name, index = a["target"]
        f, i = self.slot(name, index)
        text = self.read(f)
        if f.pic.kind == "text":
            self.store[name][i] = text[:f.pic.size].ljust(f.pic.size)
        else:
            try:
                self.store[name][i] = self.scaled(f, Fraction(text.strip() or "0"))
            except ValueError:
                raise CobolError(f"input {text!r} is not a number for {name}") from None

    def x_stop(self, a: dict) -> None:
        raise StopRun

    x_goback = x_stop

    def x_exit(self, a: dict) -> None:
        pass

    x_continue = x_exit
