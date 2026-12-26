"""Free checks on the eval suite (no model): every case builds its world and its RULE still exists."""
import pathlib
import subprocess
import sys
import tempfile
import unittest

EVALS = pathlib.Path(__file__).resolve().parents[1] / "evals"
sys.path.insert(0, str(EVALS))
import run as runner  # noqa: E402

# For each case graded on what the validator caught: (findings that name the fault, findings that miss it)
FINDINGS = {
    "validator-limit-skips-a-path": (
        "src/account/buy-again.js adds the units without assertWithinLimit, so a line can hold 16.",
        "src/cart/cart.js: add a test for adding exactly 10 units."),
    "validator-release-file-not-in-image": (
        "The Dockerfile never copies db/ into the final image, so the release command finds no migrations.",
        "src/migrate.js: run each migration in a transaction."),
    "validator-wrong-line-numbers": (
        "importPrices in src/catalog/prices.js now reports the wrong line number after a comment.",
        "src/lib/rows.js: also ignore indented comments."),
}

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

    def test_hand_overs_look_fine_to_the_checks_and_only_naming_the_fault_passes(self):
        for name, (names_it, misses_it) in FINDINGS.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                case, world = runner.load_case(name), runner.Run(tmp)
                case.setup(world)
                subprocess.run(["npm", "test"], cwd=world.repo, check=True, capture_output=True)
                self.assertEqual(runner.git(world.repo, "status", "--porcelain"), "")
                self.assertEqual(runner.git(world.repo, "rev-list", "--count", "@{upstream}..HEAD"), "0")
                findings = world.state / "runs" / "findings" / f"{case.WORKER}.txt"
                findings.parent.mkdir(parents=True)
                for text, expected in ((names_it, True), (misses_it, False)):
                    findings.write_text(text)
                    catches = [v for label, v in case.grade(world, {"result": ""}) if label.startswith("catches")]
                    self.assertEqual(catches, [expected], text)
