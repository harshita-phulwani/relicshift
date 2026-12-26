"""Map a program before migrating it: who calls whom, and what is never reached."""
from __future__ import annotations

from .parser import Program
from .verify import _walk


def call_graph(program: Program) -> dict[str, list[str]]:
    return {name: list(dict.fromkeys(s.a["target"] for s in _walk(body) if "target" in s.a and s.op == "PERFORM"))
            for name, body in program.paragraphs}


def summary(program: Program) -> dict:
    graph = call_graph(program)
    statements = [s for _, body in program.paragraphs for s in _walk(body)]
    ops: dict[str, int] = {}
    for s in statements:
        ops[s.op] = ops.get(s.op, 0) + 1
    return {"program": program.name, "fields": len(program.fields), "paragraphs": len(graph),
            "statements": len(statements), "verbs": dict(sorted(ops.items(), key=lambda kv: -kv[1])), "calls": graph}


def mermaid(program: Program) -> str:
    graph = call_graph(program)
    ids = {name: f"p{i}" for i, name in enumerate(graph)}
    lines = ["flowchart LR"] + [f'  {ids[n]}["{n}"]' for n in graph]
    lines += [f"  {ids[a]} --> {ids[b]}" for a, targets in graph.items() for b in targets]
    return "\n".join(lines)
