"""Evidence that the Python behaves like the COBOL.

1. Differential testing: run both on many inputs and compare everything printed.
2. Mutation testing: break the Python on purpose and check the inputs notice.
3. Optionally, compare with a real compiler (GnuCOBOL's cobc).
"""
from __future__ import annotations

import ast
import copy
import random
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .interp import Interpreter, StepLimit
from .parser import Field, Program, Stmt


@dataclass
class Case:
    inputs: list[str]
    output: str


@dataclass
class Report:
    cases: list[Case]
    mismatches: list[tuple[Case, str]]
    skipped: int
    covered: set[int]
    statements: set[int]
    mutants: int = 0
    killed: int = 0
    survivors: list[str] = field(default_factory=list)

    @property
    def coverage(self) -> float:
        return len(self.covered) / len(self.statements) if self.statements else 1.0

    @property
    def kill_rate(self) -> float:
        return self.killed / self.mutants if self.mutants else 0.0


def _walk(body: list[Stmt]):
    for s in body:
        yield s
        for key in ("then", "else", "body", "other", "on_error"):
            yield from _walk(s.a.get(key) or [])
        for _, inner in s.a.get("cases", []):
            yield from _walk(inner)


def statement_lines(program: Program) -> set[int]:
    return {s.line for _, body in program.paragraphs for s in _walk(body)}


def _literals(node, found: set) -> None:
    if isinstance(node, tuple) and len(node) == 2 and node[0] in ("num", "str") and isinstance(node[1], str):
        found.add(node)
    if isinstance(node, dict):
        node = node.values()
    if isinstance(node, Stmt):
        _literals(node.a, found)
    elif not isinstance(node, (str, int, bool, type(None))):
        for item in node:
            _literals(item, found)


class InputMaker:
    """Boundary values, constants from the program (and their neighbours), and noise."""

    def __init__(self, program: Program, rng: random.Random) -> None:
        found: set = set()
        for _, body in program.paragraphs:
            _literals(body, found)
        for flag in program.flags.values():
            _literals(flag.values, found)
        self.numbers = sorted({n[1] for n in found if n[0] == "num"})
        self.strings = sorted({n[1] for n in found if n[0] == "str" and len(n[1]) <= 12})
        self.rng = rng

    def __call__(self, f: Field) -> str:
        rng, p = self.rng, f.pic
        if p.kind == "text":
            fitting = [s for s in self.strings if 0 < len(s) <= p.size]
            if fitting and rng.random() < 0.8:
                return rng.choice(fitting)
            return "".join(rng.choices("ABCXYZ", k=rng.randint(1, p.size)))
        unit, top = 10 ** p.places, 10 ** (p.whole + p.places) - 1
        roll = rng.random()
        if roll < 0.15:
            value = rng.choice([0, 1, top, top // 2])
        elif roll < 0.55 and self.numbers:
            whole, _, part = rng.choice(self.numbers).lstrip("-").partition(".")
            value = int(whole or 0) * unit + int(part.ljust(p.places, "0")[:p.places] or 0) + rng.choice([-1, 0, 1])
        elif roll < 0.8:
            value = rng.randint(0, min(top, 50 * unit))
        else:
            value = rng.randint(0, top)
        value = max(0, min(top, value))
        sign = "-" if p.signed and rng.random() < 0.3 and value else ""
        digits = str(value).zfill(p.whole + p.places)
        return sign + digits[:p.whole] + ("." + digits[p.whole:] if p.places else "")


def make_cases(program: Program, count: int, seed: int = 0) -> tuple[list[Case], int, set[int]]:
    make, cases, skipped, covered = InputMaker(program, random.Random(seed)), [], 0, set()
    for _ in range(count):
        inputs: list[str] = []

        def read(f: Field) -> str:
            inputs.append(make(f))
            return inputs[-1]
        try:
            run = Interpreter(program, read).run()
        except (StepLimit, IndexError):
            skipped += 1
            continue
        covered |= run.lines
        cases.append(Case(inputs, "".join(run.out)))
    return cases, skipped, covered


class _Budget(Exception):
    pass


def load(code: str | ast.AST) -> type:
    space: dict = {"__name__": "migrated"}
    exec(compile(code, "<migrated>", "exec"), space)  # noqa: S102 - code this package generated
    return space["Program"]


def run_python(cls: type, inputs: list[str], max_lines: int | None = None) -> str:
    """Run migrated code. ``max_lines`` stops mutants that loop forever."""
    out: list[str] = []
    feed = iter(inputs)
    program = cls(lambda: next(feed), out.append)
    if max_lines is None:
        program.run()
        return "".join(out)
    left = max_lines

    def tracer(frame, event, arg):
        nonlocal left
        left -= 1
        if left < 0:
            raise _Budget
        return tracer
    previous = sys.gettrace()
    sys.settrace(tracer)
    try:
        program.run()
    finally:
        sys.settrace(previous)
    return "".join(out)


_SWAP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq,
         ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Add, ast.And: ast.Or, ast.Or: ast.And}


def mutants(code: str):
    """Yield (description, tree), each with one deliberate bug in the migrated paragraphs."""
    tree = ast.parse(code)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Program")
    methods = [m for m in cls.body if isinstance(m, ast.FunctionDef) and m.name not in ("__init__", "run")]
    nodes = [n for m in methods for n in ast.walk(m)]
    for node in nodes:
        where = f"line {getattr(node, 'lineno', '?')}"
        if isinstance(node, ast.Compare) and type(node.ops[0]) in _SWAP:
            old = node.ops[0]
            node.ops[0] = _SWAP[type(old)]()
            yield f"{where}: {type(old).__name__} became {type(node.ops[0]).__name__}", tree
            node.ops[0] = old
        elif isinstance(node, (ast.BinOp, ast.BoolOp)) and type(node.op) in _SWAP and not _joins_text(node):
            old = node.op
            node.op = _SWAP[type(old)]()
            yield f"{where}: {type(old).__name__} became {type(node.op).__name__}", tree
            node.op = old
        elif isinstance(node, ast.keyword) and node.arg == "rounded":
            old, node.value = node.value, ast.copy_location(ast.Constant(False), node.value)
            yield f"line {node.value.lineno}: rounding dropped", tree
            node.value = old
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "D" and isinstance(node.args[0], ast.Constant):
            old = node.args[0]
            node.args[0] = ast.copy_location(ast.Constant(str(float(old.value) + 1)), old)
            yield f"{where}: constant {old.value} increased by 1", tree
            node.args[0] = old


def _joins_text(node: ast.AST) -> bool:
    """String building in a write() call, where Sub would only raise a TypeError."""
    return any(isinstance(n, ast.Constant) and isinstance(n.value, str) and "\n" in n.value for n in ast.walk(node)) or any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "show" for n in ast.walk(node))


def kill_count(code: str, cases: list[Case]) -> tuple[int, int, list[str]]:
    total = killed = 0
    survivors = []
    # Short cases first: most mutants die on their first run.
    ordered = sorted(cases, key=lambda c: (len(c.output), len(c.inputs)))
    for description, tree in mutants(code):
        total += 1
        cls = load(copy.deepcopy(tree))
        for case in ordered:
            try:
                same = run_python(cls, case.inputs, 60_000) == case.output
            except Exception:
                same = False
            if not same:
                killed += 1
                break
        else:
            survivors.append(description)
    return total, killed, survivors


def verify(program: Program, code: str, count: int = 300, seed: int = 0, mutate: bool = True) -> Report:
    cases, skipped, covered = make_cases(program, count, seed)
    cls, mismatches = load(code), []
    for case in cases:
        try:
            actual = run_python(cls, case.inputs)
        except Exception as exc:
            actual = f"{type(exc).__name__}: {exc}"
        if actual != case.output:
            mismatches.append((case, actual))
    report = Report(cases, mismatches, skipped, covered, statement_lines(program))
    if mutate and not mismatches:
        report.mutants, report.killed, report.survivors = kill_count(code, cases)
    return report


def check_with_cobc(source: Path, cases: list[Case]) -> list[tuple[Case, str]]:
    """Compile the original with GnuCOBOL and compare real output with ours."""
    compiler = shutil.which("cobc")
    if not compiler:
        raise FileNotFoundError("cobc is not installed (Debian/Ubuntu: apt install gnucobol)")
    free = any(l[:6].strip() and not l[:6].strip().isdigit() for l in source.read_text(encoding="utf-8").splitlines())
    with tempfile.TemporaryDirectory() as folder:
        binary = Path(folder) / "program"
        subprocess.run([compiler, "-x", *(["-free"] if free else []), "-o", str(binary), str(source)], check=True)
        wrong = []
        for case in cases:
            result = subprocess.run([str(binary)], input="".join(i + "\n" for i in case.inputs),
                                    capture_output=True, text=True, timeout=20)
            if result.stdout != case.output:
                wrong.append((case, result.stdout))
        return wrong
