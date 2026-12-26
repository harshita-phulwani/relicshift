<p align="center"><img src="docs/hero.svg" alt="relicshift: COBOL to Python, with proof it still works" width="100%"></p>

<p align="center">
<a href="https://github.com/harshita-phulwani/relicshift/actions/workflows/ci.yml"><img alt="CI status" src="https://github.com/harshita-phulwani/relicshift/actions/workflows/ci.yml/badge.svg"></a>
<img alt="python: 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776ab?style=flat-square">
<img alt="dependencies: none" src="https://img.shields.io/badge/dependencies-none-2ea44f?style=flat-square">
<img alt="cost: free" src="https://img.shields.io/badge/cost-free-2ea44f?style=flat-square">
<img alt="license: MIT" src="https://img.shields.io/badge/license-MIT-555?style=flat-square">
</p>

**Translating old code is the easy half. Knowing that nothing changed is the hard half.** relicshift turns COBOL into plain Python, runs both on hundreds of generated inputs, then breaks the Python on purpose to check that those inputs would notice.

## Results

<p align="center"><img src="docs/results.svg" alt="Bar chart: generated tests catch 89 percent of planted bugs, three smoke tests catch 62 percent" width="100%"></p>

| Program | Cases that match | Lines covered | Planted bugs caught |
|---|---|---|---|
| [loan](examples/loan.cbl) | 400 of 400 | 100% | 23 of 24 |
| [meter](examples/meter.cbl) | 400 of 400 | 100% | 40 of 47 |
| [payroll](examples/payroll.cbl) | 400 of 400 | 100% | 38 of 44 |
| [stock](examples/stock.cbl) | 400 of 400 | 100% | 33 of 36 |

Most bugs that slip through sit exactly on a boundary, such as `<=` against `<` at one specific amount. `verify` lists each one.

## Quick start

```sh
git clone https://github.com/harshita-phulwani/relicshift
cd relicshift
pip install .
relicshift verify examples/payroll.cbl
relicshift migrate examples/payroll.cbl -o payroll.py
```

```text
PAYROLL: 300/300 cases match, 100% of statement lines covered
  mutation test: 38/44 planted bugs caught
    not caught, line 116: Gt became GtE
    ...
```

<table>
<tr><th>COBOL in</th><th>Python out</th></tr>
<tr><td>

```cobol
IF WS-HOURS > 40 AND IS-STAFF
    SUBTRACT 40 FROM WS-HOURS
        GIVING WS-EXTRA-HOURS
```

</td><td>

```python
if (self.ws_hours > D("40") and (...)):
    self.ws_extra_hours = num(
        self.ws_hours - D("40"), 3, 1)
```

</td></tr>
</table>

The output is one file that needs only the standard library.

## How it works

```mermaid
flowchart LR
  A[COBOL] --> B[Parser]
  B --> C[Interpreter<br/>exact fractions]
  B --> D[Transpiler] --> E[Python<br/>Decimal]
  F[Generated inputs<br/>limits and constants from the code] --> C & E
  C & E --> G{Same output?}
  G -->|yes| H[Plant bugs.<br/>Are they noticed?]
  G -->|no| I[Refuse]
```

- **Two implementations.** The interpreter and the generated code do their arithmetic in different ways, so they are unlikely to share a mistake.
- **A third opinion.** CI also compiles the examples with [GnuCOBOL](https://gnucobol.sourceforge.io/) and compares the real output. It caught a wrong assumption about how `ACCEPT` reads typed decimals, so relicshift now refuses that case. Run it yourself with `relicshift verify --cobc`.
- **No guessing.** Unsupported code stops with a line number.

<details>
<summary><b>What is supported</b></summary>

- **Data:** `PIC 9 S V X A`, edited pictures with `Z , . -`, `VALUE`, `OCCURS` on elementary items, 88 levels, fixed and free format.
- **Statements:** `MOVE`, `ADD`, `SUBTRACT`, `MULTIPLY`, `DIVIDE`, `COMPUTE`, `ROUNDED`, `ON SIZE ERROR`, `IF`, `EVALUATE`, `PERFORM` (paragraph, inline, `TIMES`, `UNTIL`, `VARYING`), `DISPLAY`, `ACCEPT`, `STOP RUN`.
- **Not yet:** files, `COPY`, `CALL`, SQL, `GO TO`, `REDEFINES`, tables of groups, group moves, `ACCEPT` into a field with decimals.

</details>

## Limits

- Real systems lean on files, copybooks and databases, which are not supported yet. This is a verified core, not a full migration product.
- Matching on generated inputs is strong evidence, not a mathematical proof.

## Development

```sh
git clone https://github.com/harshita-phulwani/relicshift
cd relicshift
pip install -e .
python -m unittest discover -s tests
python benchmarks/run.py          # rewrites benchmarks/results.json
```

The parts: [parser](src/relicshift/parser.py), [interpreter](src/relicshift/interp.py), [transpiler](src/relicshift/transpile.py), [verifier](src/relicshift/verify.py).

## License

[MIT](LICENSE)
