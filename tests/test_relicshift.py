import tempfile
import unittest
from pathlib import Path

from relicshift import CobolError, parse, transpile
from relicshift.cli import main
from relicshift.inspect import call_graph
from relicshift.interp import Interpreter
from relicshift.verify import load, mutants, run_python, verify

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def program(data, code):
    return ("IDENTIFICATION DIVISION.\nPROGRAM-ID. T.\nDATA DIVISION.\nWORKING-STORAGE SECTION.\n"
            + data + "\nPROCEDURE DIVISION.\nMAIN-PARA.\n" + code + "\n")


class Semantics(unittest.TestCase):
    """Expected strings are worked out by hand from the COBOL rules."""

    def both(self, data, code, expected, inputs=()):
        parsed = parse(program(data, code))
        feed = iter(inputs)
        self.assertEqual("".join(Interpreter(parsed, lambda f: next(feed)).run().out), expected, "interpreter")
        self.assertEqual(run_python(load(transpile(parsed)), list(inputs)), expected, "generated Python")

    def test_decimals_are_cut_unless_rounded(self):
        self.both("77 A PIC 9V99.\n77 B PIC 9V99.", "COMPUTE A = 2 / 3. COMPUTE B ROUNDED = 2 / 3. DISPLAY A SPACE B.", "0.66 0.67\n")

    def test_overflow_drops_leading_digits(self):
        self.both("77 A PIC 99.", "MOVE 99 TO A. ADD 3 TO A. DISPLAY A.", "02\n")

    def test_size_error_leaves_the_field_alone(self):
        self.both("77 A PIC 99 VALUE 98.", 'ADD 5 TO A ON SIZE ERROR DISPLAY "FULL" END-ADD. DISPLAY A.', "FULL\n98\n")

    def test_divide_by_zero_leaves_the_field_alone(self):
        self.both("77 A PIC 99 VALUE 7.\n77 Z PIC 9 VALUE 0.", "COMPUTE A = 5 / Z. DISPLAY A.", "07\n")

    def test_unsigned_fields_lose_the_sign(self):
        self.both("77 A PIC 99.\n77 B PIC S99.", "COMPUTE A = 3 - 8. COMPUTE B = 3 - 8. DISPLAY A SPACE B.", "05 -05\n")

    def test_rounding_is_half_away_from_zero(self):
        self.both("77 A PIC S9.", "COMPUTE A ROUNDED = 0 - 2.5. DISPLAY A.", "-3\n")

    def test_text_is_padded_cut_and_compared_without_trailing_spaces(self):
        self.both("77 A PIC X(3).", 'MOVE "ABCDE" TO A. DISPLAY A "|". MOVE "X" TO A. IF A = "X" DISPLAY A "|" END-IF.', "ABC|\nX  |\n")

    def test_edited_pictures(self):
        self.both("77 E PIC -ZZ,ZZ9.99.", "MOVE -1234.5 TO E. DISPLAY E. MOVE 7 TO E. DISPLAY E.", "- 1,234.50\n      7.00\n")

    def test_remainder_and_precedence(self):
        self.both("77 Q PIC 99.\n77 R PIC 99.\n77 C PIC 999.",
                  "DIVIDE 17 BY 5 GIVING Q REMAINDER R. COMPUTE C = 2 + 3 * 2 ** 3. DISPLAY Q R C.", "0302026\n")

    def test_giving_reads_inputs_before_writing(self):
        self.both("77 A PIC 99 VALUE 5.\n77 B PIC 99 VALUE 9.", "ADD A B GIVING A B. DISPLAY A B.", "1414\n")

    def test_varying_leaves_the_counter_past_the_end(self):
        self.both("77 I PIC 99.", "PERFORM VARYING I FROM 1 BY 1 UNTIL I > 3 DISPLAY I END-PERFORM. DISPLAY I.", "01\n02\n03\n04\n")

    def test_paragraphs_fall_through(self):
        self.both("77 A PIC 9 VALUE 0.", "PERFORM NEXT-PARA.\nNEXT-PARA.\nADD 1 TO A. DISPLAY A.", "1\n2\n")

    def test_flags_with_ranges(self):
        self.both("77 A PIC 99.\n88 TEEN VALUE 13 THRU 19.", 'ACCEPT A. IF TEEN DISPLAY "Y" ELSE DISPLAY "N" END-IF.', "Y\n", ["19"])

    def test_names_that_clash_with_python(self):
        self.both("77 CLASS PIC 9 VALUE 1.\n77 READ PIC 9 VALUE 2.\n77 9TH PIC 9 VALUE 3.", "DISPLAY CLASS READ 9TH.", "123\n")

    def test_literals_cannot_inject_python(self):
        text = """'); import os #"""
        self.both("77 A PIC 9.", f'DISPLAY "{text}".', text + "\n")


class Refusals(unittest.TestCase):
    def test_unsupported_code_names_the_line(self):
        for code in ("GO TO MAIN-PARA.", "PERFORM A THRU B.", 'CALL "X".', "MOVE 1 TO NOPE.", "PERFORM NOWHERE.", "ACCEPT D.", "ACCEPT S."):
            with self.assertRaises(CobolError) as caught:
                parse(program("77 A PIC 9.\n77 D PIC 9V99.\n77 S PIC S9.", code))
            self.assertEqual(caught.exception.line, 10, code)


class Verification(unittest.TestCase):
    def test_examples_match(self):
        for path in EXAMPLES.glob("*.cbl"):
            parsed = parse(path.read_text(encoding="utf-8"))
            report = verify(parsed, transpile(parsed), 120, mutate=False)
            self.assertEqual(report.mismatches, [], path.name)
            self.assertEqual(report.coverage, 1.0, path.name)

    def test_a_wrong_migration_is_caught(self):
        parsed = parse((EXAMPLES / "payroll.cbl").read_text(encoding="utf-8"))
        code = transpile(parsed)
        self.assertIn('D("1.5")', code)
        self.assertTrue(verify(parsed, code.replace('D("1.5")', 'D("1.4")'), 120).mismatches)

    def test_mutants_restore_the_tree(self):
        code = transpile(parse((EXAMPLES / "meter.cbl").read_text(encoding="utf-8")))
        import ast
        trees = [ast.dump(t) for _, t in mutants(code)]
        self.assertEqual(len(trees), len(set(trees)))
        self.assertGreater(len(trees), 20)

    def test_call_graph(self):
        parsed = parse((EXAMPLES / "payroll.cbl").read_text(encoding="utf-8"))
        self.assertEqual(call_graph(parsed)["MAIN-PARA"], ["CALC-GROSS", "CALC-TAX"])


class Cli(unittest.TestCase):
    def test_migrate_writes_a_standalone_module(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "loan.py"
            self.assertEqual(main(["migrate", str(EXAMPLES / "loan.cbl"), "-o", str(out), "--cases", "60"]), 0)
            self.assertNotIn("relicshift import", out.read_text(encoding="utf-8"))
            self.assertEqual(main(["migrate", "missing.cbl"]), 2)


if __name__ == "__main__":
    unittest.main()
