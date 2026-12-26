from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .inspect import mermaid, summary
from .parser import CobolError, parse
from .transpile import transpile
from .verify import check_with_cobc, verify


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="relicshift", description="COBOL to Python, with evidence.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("inspect", help="summarise a program and its call graph")
    p.add_argument("source")
    p.add_argument("--mermaid", action="store_true")
    p = sub.add_parser("migrate", help="write Python, only if it passes verification")
    p.add_argument("source")
    p.add_argument("-o", "--out")
    p.add_argument("--cases", type=int, default=300)
    p.add_argument("--min-coverage", type=float, default=0.9)
    p = sub.add_parser("verify", help="differential and mutation tests")
    p.add_argument("source")
    p.add_argument("--cases", type=int, default=300)
    p.add_argument("--cobc", action="store_true", help="also compare with a real GnuCOBOL build")
    args = parser.parse_args(argv)
    try:
        source = Path(args.source)
        program = parse(source.read_text(encoding="utf-8"))
        if args.command == "inspect":
            print(mermaid(program) if args.mermaid else json.dumps(summary(program), indent=2))
            return 0
        code = transpile(program)
        report = verify(program, code, args.cases, mutate=args.command == "verify")
        print(f"{program.name}: {len(report.cases) - len(report.mismatches)}/{len(report.cases)} cases match, "
              f"{report.coverage:.0%} of statement lines covered"
              + (f", {report.skipped} skipped (endless loop or bad subscript)" if report.skipped else ""))
        if missed := sorted(report.statements - report.covered):
            print(f"  never executed: COBOL lines {', '.join(map(str, missed))}")
        if report.mismatches:
            case, actual = report.mismatches[0]
            print(f"  first mismatch, inputs {case.inputs}:\n    expected {case.output!r}\n    got      {actual!r}")
            return 1
        if not report.cases:
            print("  no case finished, so nothing was verified")
            return 1
        if args.command == "verify":
            print(f"  mutation test: {report.killed}/{report.mutants} planted bugs caught")
            for survivor in report.survivors:
                print(f"    not caught, {survivor}")
            if args.cobc:
                wrong = check_with_cobc(source, report.cases)
                print(f"  GnuCOBOL: {len(report.cases) - len(wrong)}/{len(report.cases)} cases match")
                for case, actual in wrong[:3]:
                    print(f"    inputs {case.inputs}\n      cobc {actual!r}\n      ours {case.output!r}")
                return int(bool(wrong))
            return 0
        if report.coverage < args.min_coverage:
            print(f"  refused: coverage is below {args.min_coverage:.0%}")
            return 1
        out = Path(args.out or source.with_suffix(".py").name)
        out.write_text(code, encoding="utf-8", newline="\n")
        print(f"  wrote {out}")
        return 0
    except (OSError, CobolError, subprocess.SubprocessError) as exc:
        print(f"relicshift: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
