"""Do the generated tests notice bugs in the migrated code?

For each example: check that COBOL and Python agree, then plant one bug at a
time in the Python. The baseline is three random smoke tests.
Run: python benchmarks/run.py [--quick]
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from relicshift import parse, transpile
from relicshift.verify import kill_count, make_cases, verify

ROOT = Path(__file__).resolve().parents[1]


def measure(job):
    name, count = job
    program = parse((ROOT / "examples" / name).read_text(encoding="utf-8"))
    code = transpile(program)
    report = verify(program, code, count)
    smoke = [kill_count(code, make_cases(program, 3, seed)[0])[1] for seed in range(100, 105)]
    return Path(name).stem, {
        "cases": len(report.cases), "mismatches": len(report.mismatches), "coverage": round(report.coverage, 3),
        "planted_bugs": report.mutants, "caught": report.killed, "caught_by_3_smoke_tests": round(sum(smoke) / len(smoke), 1),
        "not_caught": report.survivors}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="fewer cases, and do not save results")
    quick = parser.parse_args().quick
    jobs = [(p.name, 60 if quick else 400) for p in sorted((ROOT / "examples").glob("*.cbl"))]
    with ProcessPoolExecutor(max_workers=4) as pool:
        programs = dict(pool.map(measure, jobs))
    total = sum(p["planted_bugs"] for p in programs.values())
    results = {"programs": programs, "planted_bugs": total,
               "caught": round(sum(p["caught"] for p in programs.values()) / total, 4),
               "caught_by_3_smoke_tests": round(sum(p["caught_by_3_smoke_tests"] for p in programs.values()) / total, 4)}
    print(json.dumps(results, indent=2))
    if not quick:
        (Path(__file__).parent / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    assert all(p["mismatches"] == 0 for p in programs.values())
    assert results["caught"] > 0.8
