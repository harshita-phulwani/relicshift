"""Turn a parsed program into one readable, dependency-free Python module."""
from __future__ import annotations

import keyword

from .parser import Field, Program, Stmt

HEADER = '''"""{name}, migrated from COBOL by relicshift. Needs only the standard library."""
from decimal import ROUND_DOWN, ROUND_HALF_UP, Context, Decimal, localcontext

D = Decimal
CONTEXT = Context(prec=80, rounding=ROUND_DOWN)


class StopRun(Exception):
    pass


class SizeError(ArithmeticError):
    pass


def num(value, whole, places, signed=False, rounded=False, guard=False):
    """Fit a value into a COBOL number: cut extra decimals, then extra leading digits."""
    unit = D(1).scaleb(-places)
    value = value.quantize(unit, rounding=ROUND_HALF_UP if rounded else ROUND_DOWN)
    limit = D(10) ** whole
    if guard and abs(value) >= limit:
        raise SizeError
    value = value % limit  # keeps the sign of the value
    return value + 0 if signed else abs(value)


def text(value, size):
    return value[:size].ljust(size)


def div(top, bottom):
    if bottom == 0:
        raise SizeError
    return (top / bottom).quantize(D(1).scaleb(-40), rounding=ROUND_DOWN)


def show(value, whole, places, signed=False):
    """Format a number the way DISPLAY does: zero filled, with a sign if it has one."""
    body = f"{{abs(value):0{{whole + places + (places > 0)}}.{{places}}f}}"
    body = body if whole else body[-places - 1:]
    return ("-" if value < 0 else "+") + body if signed else body


def edit(value, mask, whole, places, rounded=False):
    """Format a number through an edited picture such as ZZ,ZZ9.99."""
    value = num(value, whole, places, mask.startswith("-"), rounded)
    digits = iter(f"{{abs(value):0{{whole + places + 1}}.{{places}}f}}".replace(".", "")[-(whole + places):])
    out, started = "", False
    for char in mask:
        if char == "-":
            out += "-" if value < 0 else " "
        elif char in ",.":
            started = started or char == "."
            out += char if started else " "
        else:
            digit = next(digits)
            started = started or char == "9" or digit != "0"
            out += digit if started else " "
    return out


def order(left, right):
    """Compare text, ignoring trailing spaces: -1, 0 or 1."""
    width = max(len(left), len(right))
    left, right = left.ljust(width), right.ljust(width)
    return (left > right) - (left < right)


def at(position, size):
    position = int(position)
    if not 1 <= position <= size:
        raise IndexError(f"subscript {{position}} is outside 1..{{size}}")
    return position - 1


class Program:
    def __init__(self, read=input, write=lambda s: print(s, end="")):
        self.read, self.write = read, write
'''


def ident(name: str) -> str:
    out = name.lower().replace("-", "_")
    if out[0].isdigit():
        out = "n_" + out
    return out + "_" if keyword.iskeyword(out) or out in ("read", "write", "run") else out


class Transpiler:
    def __init__(self, program: Program) -> None:
        self.p = program
        self.lines: list[str] = []
        self.depth = 0
        self.loops = 0
        taken: set[str] = set()
        self.names: dict[str, str] = {}
        for kind, names in (("f", program.fields), ("p", [n for n, _ in program.paragraphs])):
            for name in names:  # a field and a paragraph may share a name in COBOL
                out = ident(name)
                while out in taken:
                    out += "_" if kind == "f" else "_para"
                taken.add(out)
                self.names[kind + name] = out

    def emit(self, line: str) -> None:
        self.lines.append("    " * self.depth + line)

    # -- values
    def ref(self, name: str, index: tuple | None) -> str:
        out = "self." + self.names["f" + name]
        return out if index is None else f"{out}[at({self.expr(index)}, {self.p.fields[name].occurs})]"

    def expr(self, node: tuple) -> str:
        kind = node[0]
        if kind == "ref":
            return self.ref(node[1], node[2])
        if kind == "num":
            return f'D("{node[1]}")'
        if kind == "zero":
            return "D(0)"
        if kind == "neg":
            return f"(-{self.expr(node[1])})"
        if kind == "/":
            return f"div({self.expr(node[1])}, {self.expr(node[2])})"
        if kind == "**":
            return f"({self.expr(node[1])} ** {node[2]})"
        return f"({self.expr(node[1])} {kind} {self.expr(node[2])})"

    def fit(self, f: Field, value: str, rounded: bool = False, guard: bool = False) -> str:
        p = f.pic
        if p.kind == "edited" and not guard:
            return f"edit({value}, {p.mask!r}, {p.whole}, {p.places}{', rounded=True' if rounded else ''})"
        flags = "".join(f", {k}=True" for k, on in (("signed", p.signed), ("rounded", rounded), ("guard", guard)) if on)
        inner = f"num({value}, {p.whole}, {p.places}{flags})"
        return f"edit({inner}, {p.mask!r}, {p.whole}, {p.places})" if p.kind == "edited" else inner

    def constant(self, f: Field, node: tuple) -> str:
        if f.pic.kind == "text":
            raw = {"zero": "0" * f.pic.size, "space": ""}.get(node[0], node[-1])
            return repr(raw[:f.pic.size].ljust(f.pic.size))
        if f.pic.kind == "edited" and node[0] in ("space", "str"):
            return repr(" " * f.pic.size)
        return self.fit(f, self.expr(node))

    def cond(self, c: tuple) -> str:
        kind = c[0]
        if kind == "not":
            return f"not ({self.cond(c[1])})"
        if kind in ("and", "or"):
            return f"({self.cond(c[1])} {kind} {self.cond(c[2])})"
        if kind == "flag":
            flag = self.p.flags[c[1]]
            ref = ("ref", flag.parent, None)
            parts = [self.compare("=", ref, lo) if lo == hi else f"({self.compare('>=', ref, lo)} and {self.compare('<=', ref, hi)})"
                     for lo, hi in flag.values]
            return "(" + " or ".join(parts) + ")" if len(parts) > 1 else parts[0]
        return self.compare(c[1], c[2], c[3])

    def _is_text(self, n: tuple) -> bool:
        return n[0] in ("str", "space") or n[0] == "ref" and self.p.fields[n[1]].pic.kind != "num"

    def compare(self, op: str, a: tuple, b: tuple) -> str:
        py = {"=": "==", "<>": "!="}.get(op, op)
        if not (self._is_text(a) or self._is_text(b)):
            return f"{self.expr(a)} {py} {self.expr(b)}"

        def side(n: tuple, other: tuple) -> str:
            if n[0] == "ref":
                return self.ref(n[1], n[2])
            if n[0] == "zero":
                size = self.p.fields[other[1]].pic.size if other[0] == "ref" else len(other[-1])
                return repr("0" * size)
            return repr("" if n[0] == "space" else n[1])
        return f"order({side(a, b)}, {side(b, a)}) {py} 0"

    # -- program
    def build(self) -> str:
        self.lines = [HEADER.format(name=self.p.name).rstrip("\n")]
        self.depth = 2
        for f in self.p.fields.values():
            first = self.constant(f, f.value or (("zero",) if f.pic.kind == "num" else ("space",)))
            self.emit(f"self.{self.names['f' + f.name]} = " + (f"[{first}] * {f.occurs}" if f.occurs else first))
        for name, body in self.p.paragraphs:
            self.depth = 1
            self.lines.append("")
            self.emit(f"def {self.names['p' + name]}(self):")
            self.depth = 2
            self.emit(f'"""{name}{f", COBOL line {body[0].line}" if body else ""}"""')
            self.block(body)
        self.depth = 1
        self.lines.append("")
        self.emit("def run(self):")
        self.depth = 2
        self.emit("with localcontext(CONTEXT):")
        self.emit("    try:")
        for name, _ in self.p.paragraphs:
            self.emit(f"        self.{self.names['p' + name]}()")
        self.emit("    except StopRun:")
        self.emit("        pass")
        self.emit("return self")
        self.lines += ["", "", 'if __name__ == "__main__":', "    Program().run()", ""]
        return "\n".join(self.lines)

    def block(self, body: list[Stmt]) -> None:
        start = len(self.lines)
        for stmt in body:
            getattr(self, "g_" + stmt.op.lower())(stmt.a)
        if len(self.lines) == start:
            self.emit("pass")

    def nested(self, body: list[Stmt]) -> None:
        self.depth += 1
        self.block(body)
        self.depth -= 1

    def g_move(self, a: dict) -> None:
        source, targets = a["source"], a["targets"]
        value = self.expr(source) if source[0] == "ref" else ""
        if source[0] == "ref" and len(targets) > 1:  # read once, in case a target is also the source
            self.emit(f"moved = {value}")
            value = "moved"
        for _, name, index in targets:
            f = self.p.fields[name]
            if source[0] != "ref":
                out = self.constant(f, source)
            elif self.p.fields[source[1]].pic.kind == "num":
                src = self.p.fields[source[1]].pic
                out = f"text(show({value}, {src.whole}, 0), {f.pic.size})" if f.pic.kind == "text" else self.fit(f, value)
            else:
                out = f"text({value}, {f.pic.size})"
            self.emit(f"{self.ref(name, index)} = {out}")

    def math(self, a: dict, value) -> None:
        """``value(current)`` builds the expression for one target."""
        guard = "on_error" in a
        risky = guard or "div(" in value("0")
        if guard:
            self.emit("failed = False")
        for rounded, name, index in a["targets"]:
            f, ref = self.p.fields[name], self.ref(name, index)
            line = f"{ref} = {self.fit(f, value(ref), rounded, guard)}"
            if not risky:
                self.emit(line)
                continue
            self.emit("try:")
            self.emit("    " + line)
            self.emit("except SizeError:")
            self.emit("    failed = True" if guard else "    pass  # COBOL leaves the field unchanged")
        if guard:
            self.emit("if failed:")
            self.nested(a["on_error"])

    def _operands(self, a: dict) -> tuple[str, str | None]:
        """Name the inputs first when several targets could change them midway."""
        total = " + ".join(self.expr(o) for o in a["operands"])
        total = f"({total})" if len(a["operands"]) > 1 else total
        base = self.expr(a["base"]) if "base" in a else None
        if len(a["targets"]) > 1 or "remainder" in a:
            self.emit(f"amount = {total}")
            total = "amount"
            if base:
                self.emit(f"base = {base}")
                base = "base"
        return total, base

    def g_add(self, a: dict) -> None:
        total, base = self._operands(a)
        giving = f"{total} + {base}" if base else total
        self.math(a, lambda cur: giving if a.get("giving") else f"{cur} + {total}")

    def g_subtract(self, a: dict) -> None:
        total, base = self._operands(a)
        self.math(a, lambda cur: f"{base if a.get('giving') else cur} - {total}")

    def g_multiply(self, a: dict) -> None:
        factor, base = self._operands(a)
        self.math(a, lambda cur: f"{base if a.get('giving') else cur} * {factor}")

    def g_divide(self, a: dict) -> None:
        first, base = self._operands(a)
        swap = a["joiner"] == "BY"
        self.math(a, lambda cur: f"div({first}, {base})" if swap else f"div({base if a.get('giving') else cur}, {first})")
        if "remainder" in a:
            top, bottom = (first, base) if swap else (base, first)
            places = self.p.fields[a["targets"][0][1]].pic.places
            _, name, index = a["remainder"]
            self.emit(f"if {bottom} != 0:")
            cut = f"div({top}, {bottom}).quantize(D(1).scaleb(-{places}))"
            self.emit(f"    {self.ref(name, index)} = {self.fit(self.p.fields[name], f'{top} - {cut} * {bottom}')}")

    def g_compute(self, a: dict) -> None:
        self.math(a, lambda _: self.expr(a["expr"]))

    def g_if(self, a: dict) -> None:
        self.emit(f"if {self.cond(a['cond'])}:")
        self.nested(a["then"])
        if a["else"]:
            self.emit("else:")
            self.nested(a["else"])

    def g_evaluate(self, a: dict) -> None:
        if not a["cases"]:
            return self.block(a["other"])
        for i, (cond, body) in enumerate(a["cases"]):
            self.emit(f"{'elif' if i else 'if'} {self.cond(cond)}:")
            self.nested(body)
        if a["other"]:
            self.emit("else:")
            self.nested(a["other"])

    def g_perform(self, a: dict) -> None:
        def body() -> None:
            if "target" in a:
                self.emit(f"self.{self.names['p' + a['target']]}()")
            else:
                self.block(a["body"])
        if "times" in a:
            self.emit(f"for _ in range(int({self.expr(a['times'])})):")
        elif "until" in a:
            if "var" in a:
                _, name, index = a["var"]
                f, ref = self.p.fields[name], self.ref(name, index)
                self.emit(f"{ref} = {self.fit(f, self.expr(a['from']))}")
            self.emit(f"while not ({self.cond(a['until'])}):")
        else:
            return body()
        self.depth += 1
        body()
        if "var" in a:
            self.emit(f"{ref} = {self.fit(f, ref + ' + ' + self.expr(a['by']))}")
        self.depth -= 1

    def g_display(self, a: dict) -> None:
        parts = []
        for node in a["items"]:
            if node[0] == "ref":
                pic = self.p.fields[node[1]].pic
                ref = self.ref(node[1], node[2])
                parts.append(ref if pic.kind != "num" else
                             f"show({ref}, {pic.whole}, {pic.places}{', signed=True' if pic.signed else ''})")
            else:
                parts.append(repr({"space": " ", "zero": "0"}.get(node[0], node[-1])))
        if a["newline"]:
            parts.append(repr("\n"))
        self.emit(f"self.write({' + '.join(parts)})")

    def g_accept(self, a: dict) -> None:
        _, name, index = a["target"]
        f = self.p.fields[name]
        value = f"text(self.read(), {f.pic.size})" if f.pic.kind == "text" else self.fit(f, 'D(self.read().strip() or "0")')
        self.emit(f"{self.ref(name, index)} = {value}")

    def g_stop(self, a: dict) -> None:
        self.emit("raise StopRun")

    g_goback = g_stop

    def g_exit(self, a: dict) -> None:
        pass

    g_continue = g_exit


def transpile(program: Program) -> str:
    return Transpiler(program).build()
