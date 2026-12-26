"""Free checks on the runner's model/effort comparison: no session is started."""
import contextlib
import io
import pathlib
import sys
import types
import unittest
from unittest import mock

EVALS = pathlib.Path(__file__).resolve().parents[1] / "evals"
sys.path.insert(0, str(EVALS))
import run as runner  # noqa: E402


class Comparison(unittest.TestCase):
    def run_main(self, *argv, passes=lambda model, effort: True, ran_as=None):
        """Run `main` with the sessions faked. Returns (output, exit code, the (model, effort) of each session)."""
        sessions = []

        def claude(world, role, prompt, model, effort=None):
            sessions.append((model, effort))
            full = ran_as or (model if model and model.startswith("claude-") else f"claude-{model or 'sonnet'}-9-9")
            return {"total_cost_usd": 0.25, "ok": passes(model, effort), "model": full}

        case = types.SimpleNamespace(ROLE="worker", RULE=None, setup=lambda run: "go",
                                     grade=lambda run, result: [("did it", result["ok"])])
        out = io.StringIO()
        with mock.patch.object(runner.Run, "claude", claude), mock.patch.object(runner.Run, "install"), \
                mock.patch.object(runner, "load_case", lambda name: case), \
                mock.patch.object(sys, "argv", ["run.py", "a-case", "--runs", "2", *argv]), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            runner.main()
        return out.getvalue(), stop.exception.code, sessions

    def rows(self, out):
        lines = out.splitlines()
        start = next(i for i, line in enumerate(lines) if line.split()[:2] == ["model", "effort"])
        return [line.split(maxsplit=4) for line in lines[start + 1:-1]]

    def test_without_the_new_options_nothing_changes(self):
        for argv, model in (((), None), (("--model", "opus"), "opus")):
            out, code, sessions = self.run_main(*argv)
            self.assertEqual(sessions, [(model, None)] * 2)
            self.assertEqual(code, 0)
            self.assertNotIn("effort", out)
            self.assertTrue(out.endswith("a-case: 2/2 passed\ntotal cost (list price): $0.50\n"), out)

    def test_every_pair_runs_and_gets_a_row(self):
        out, code, sessions = self.run_main("--model", "sonnet,opus", "--effort", "low,high",
                                            passes=lambda m, e: (m, e) != ("sonnet", "low"))
        pairs = [("sonnet", "low"), ("sonnet", "high"), ("opus", "low"), ("opus", "high")]
        self.assertEqual(sessions, [p for p in pairs for _ in range(2)])
        self.assertEqual(code, 1)
        self.assertEqual([r[:4] for r in self.rows(out)],
                         [["sonnet", "low", "0/2", "0%"], ["sonnet", "high", "2/2", "100%"],
                          ["opus", "low", "2/2", "100%"], ["opus", "high", "2/2", "100%"]])
        self.assertEqual([r[4] for r in self.rows(out)], ["$0.50"] * 4)
        self.assertIn("total cost (list price): $2.00", out)

    def test_an_unsupported_pair_is_reported_and_not_run(self):
        out, code, sessions = self.run_main("--model", "claude-opus-4-6,claude-haiku-4-5,sonnet",
                                            "--effort", "xhigh")
        self.assertEqual(sessions, [("sonnet", "xhigh")] * 2)
        rows = [" ".join(" ".join(r).split()) for r in self.rows(out)]
        self.assertIn("claude-opus-4-6 xhigh - - $0.00 unsupported: claude-opus-4-6 takes low, medium, high, max",
                      rows[0])
        self.assertIn("unsupported: claude-haiku-4-5 takes no effort level", rows[1])
        self.assertEqual(code, 1)

    def test_an_alias_that_runs_an_older_model_is_reported(self):
        out, code, sessions = self.run_main("--model", "haiku", "--effort", "high", ran_as="claude-haiku-4-5-20251001")
        self.assertEqual(len(sessions), 1)  # no point paying for the other runs
        self.assertIn("unsupported: claude-haiku-4-5-20251001 takes no effort level", out)
        self.assertEqual(code, 1)

    def test_effort_without_a_model_uses_the_agents_model(self):
        out, code, sessions = self.run_main("--effort", "low")
        self.assertEqual(sessions, [(None, "low")] * 2)
        self.assertEqual(self.rows(out)[0][:3], ["default", "low", "2/2"])

    def test_two_models_without_effort_are_compared(self):
        out, _, _ = self.run_main("--model", "sonnet,opus")
        self.assertEqual([r[:2] for r in self.rows(out)], [["sonnet", "default"], ["opus", "default"]])

    def test_an_unknown_effort_level_is_refused(self):
        with contextlib.redirect_stderr(io.StringIO()), mock.patch.object(sys, "argv", ["run.py", "--effort", "huge"]), \
                self.assertRaises(SystemExit) as stop:
            runner.main()
        self.assertEqual(stop.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
