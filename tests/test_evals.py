"""Free checks on the eval suite (no model): every case builds its world and its RULE still exists."""
import pathlib
import sys
import tempfile
import unittest

EVALS = pathlib.Path(__file__).resolve().parents[1] / "evals"
sys.path.insert(0, str(EVALS))
import run as runner  # noqa: E402

CASES = sorted(p.stem for p in (EVALS / "cases").glob("*.py"))


class Cases(unittest.TestCase):
    def test_every_case_sets_up_and_its_rule_exists(self):
        self.assertTrue(CASES)
        for name in CASES:
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                case, world = runner.load_case(name), runner.Run(tmp)
                self.assertIn(case.ROLE, runner.ROLES)
                self.assertTrue(case.setup(world))
                world.install(without=case.RULE)
