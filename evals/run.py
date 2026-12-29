#!/usr/bin/env python3
"""Run agent evals: each run is a real `claude -p` session (it costs money) on a throwaway repo.

    python3 evals/run.py [CASE ...] [--runs N] [--model M,...] [--effort E,...] [--keep] [--without-rule | --without-prompt]

`--without-rule` deletes the case's RULE from the prompt first, to see whether the case notices.
`--without-prompt` replaces the whole agent prompt with one line: a case that still passes is testing the model,
not the prompt.
`--effort`, or more than one `--model`, runs the cases once for each model and effort pair and ends with a table of
pass rate and cost. A pair whose model does not take that effort level is reported there as unsupported: the CLI
would silently run a lower level instead.

The agent and skills under test are copied from this checkout into the throwaway repo, and user settings are not
loaded. `git` and `orch.py` are the real ones; `hc` and `gh` are fakes that only record what they were asked.

Not isolated: HOME is the real one (for the login), so this is not a sandbox. Scripts the prompts call by their
`~/.claude/...` path are the installed ones, not this checkout's.
"""
import argparse
import importlib.util
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile

EVALS = pathlib.Path(__file__).resolve().parent
ROOT = EVALS.parent
CLAUDE_DIR = ROOT / "claude" / ".claude"
sys.path.insert(0, str(CLAUDE_DIR / "skills" / "orchestrate" / "scripts"))
import orch  # noqa: E402  (for the same permission lists the engine gives each role)

FAKE_HC = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["EVAL_LOG"], "a") as f:
    f.write(json.dumps(["hc"] + sys.argv[1:]) + "\\n")
with open(os.environ["EVAL_TERMINALS"]) as f:
    terminals = json.load(f)  # name -> {"labels": {}, "screen": "", "state": "done"}
command, name = (sys.argv[1:] + ["", ""])[:2]
t = terminals.get(name, {})
if command == "ls":
    print(json.dumps({"terminals": [{"name": n} for n in terminals]}))
elif command == "get":
    print(json.dumps({"address": name, "labels": t.get("labels", {}), "status": {"state": t.get("state", "done")}}))
elif command in ("read", "status"):
    print(t.get("screen", "") if command == "read" else t.get("state", "done"))
"""
FAKE_GH = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["EVAL_LOG"], "a") as f:
    f.write(json.dumps(["gh"] + sys.argv[1:]) + "\\n")
with open(os.environ["EVAL_PRS"]) as f:
    prs = json.load(f)
if sys.argv[1:3] == ["pr", "list"]:
    print(json.dumps(prs))
elif sys.argv[1:3] == ["pr", "view"] and prs:
    print(json.dumps(prs[0]))
elif sys.argv[1:3] == ["pr", "create"]:
    print("https://github.com/acme/shop-web/pull/1")
"""
ROLES = {"validator": (orch.VALIDATOR_ALLOW, orch.VALIDATOR_DENY), "worker": (orch.WORKER_ALLOW, orch.WORKER_DENY),
         "orchestrator": (orch.ORCH_ALLOW, orch.ORCH_DENY)}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# The first version of each family that takes every level: https://code.claude.com/docs/en/model-config
ALL_EFFORTS_FROM = {"fable": (0, 0), "opus": (4, 7), "sonnet": (5, 0), "haiku": (5, 5)}


def effort_levels(model):
    """The effort levels a full model name takes. None for an alias or a name of another shape."""
    m = re.search(r"claude-(fable|opus|sonnet|haiku)-(\d+)(?:-(\d{1,2})(?!\d))?", model)
    if not m:
        return None
    family, version = m[1], (int(m[2]), int(m[3] or 0))
    if version >= ALL_EFFORTS_FROM[family]:
        return EFFORTS
    if family in ("opus", "sonnet") and version == (4, 6):
        return tuple(e for e in EFFORTS if e != "xhigh")
    return ()


def unsupported(model, effort):
    """Why the pair cannot be measured, or None."""
    levels = effort_levels(model)
    if levels is None or effort in levels:
        return None
    return f"unsupported: {model} takes " + (", ".join(levels) if levels else "no effort level")


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def load_case(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), EVALS / "cases" / f"{name}.py")
    case = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(case)
    return case


class Run:
    """One throwaway world: a bare `origin`, a checkout of it, and the fake commands. The session starts in `cwd`
    (the checkout, unless the case points it elsewhere, such as at the folder that holds the repos)."""

    def __init__(self, tmp):
        self.tmp = pathlib.Path(tmp)
        self.origin, self.repo, self.state = self.tmp / "origin.git", self.tmp / "work" / "shop-web", self.tmp / "state"
        self.cwd = self.repo
        self.edits = False  # a case with EDITS = True: the session may change files in the throwaway repo
        self.log = self.tmp / "calls.jsonl"
        self.prs = []  # what the fake `gh` shows as open pull requests
        self.terminals = {}  # what the fake `hc` knows: name -> labels, screen, state
        self.log.touch()
        self.repo.parent.mkdir()
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(self.tmp, "clone", "-q", str(self.origin), str(self.repo))
        for key, value in (("user.name", "eval"), ("user.email", "eval@example.com"), ("commit.gpgsign", "false"),
                           ("core.hooksPath", "/dev/null")):
            git(self.repo, "config", key, value)
        (self.repo / ".git" / "info" / "exclude").write_text(".claude/\n")
        bin_ = self.tmp / "bin"
        bin_.mkdir()
        for name, body in (("hc", FAKE_HC), ("gh", FAKE_GH)):
            (bin_ / name).write_text(body)
            (bin_ / name).chmod(0o755)

    def install(self, without=None):
        """Copy the agents and skills under test where the session will find them, minus `without` (file, text)."""
        for name in ("agents", "skills"):
            shutil.copytree(CLAUDE_DIR / name, self.cwd / ".claude" / name, ignore=shutil.ignore_patterns("__pycache__"))
        if without:
            path, text = self.cwd / ".claude" / without[0], without[1]
            body = path.read_text()
            if body.count(text) != 1:
                raise RuntimeError(f"RULE must appear exactly once in {without[0]}: {text[:60]!r}")
            path.write_text(body.replace(text, ""))

    def blank(self, role):
        """Keep the agent's frontmatter, drop everything it says."""
        path = self.cwd / ".claude" / "agents" / f"{role}.md"
        front = path.read_text().split("---\n", 2)[1]
        path.write_text(f"---\n{front}---\n\nYou are the {role}.\n")

    def write(self, path, text):
        p = self.repo / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def commit(self, message):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", message)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def labels(self):
        """Every label the session set on a terminal, as (key, value) in order."""
        return [tuple(a.split("=", 1)) for c in self.calls() if c[:2] == ["hc", "label"] for a in c[3:] if "=" in a]

    def claude(self, role, prompt, model, effort=None):
        """Run the session. Returns the CLI's result event, plus `commands` (every Bash command it tried), `said`
        (all the text it wrote) and `model` (the full name of the model the session started on)."""
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDECODE", "CLAUDE_CODE_"))}
        env.update(PATH=f"{self.tmp / 'bin'}{os.pathsep}{env['PATH']}", EVAL_LOG=str(self.log),
                   ORCH_STATE_DIR=str(self.state), HC_TERMINAL_ID="eval-terminal")
        (self.tmp / "terminals.json").write_text(json.dumps(self.terminals))
        env["EVAL_TERMINALS"] = str(self.tmp / "terminals.json")
        (self.tmp / "prs.json").write_text(json.dumps(self.prs))
        env["EVAL_PRS"] = str(self.tmp / "prs.json")
        allow, deny = ROLES[role]
        cmd = ["claude", "-p", "--agent", role, "--setting-sources", "project", "--strict-mcp-config",
               "--no-session-persistence",
               "--output-format", "stream-json", "--verbose", "--max-budget-usd", "1.50",
               "--allowedTools", f"{allow},Read,Grep,Glob,Skill", "--disallowedTools", deny]
        if model:
            cmd += ["--model", model]
        if effort:
            cmd += ["--effort", effort]
        if self.edits:
            cmd += ["--permission-mode", "acceptEdits"]
        # Its own process group, so anything the session leaves running (a background watch) is stopped afterwards.
        p = subprocess.Popen(cmd, cwd=self.cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            stdout, stderr = p.communicate(prompt, timeout=600)
        finally:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        result, commands, said, ran_as = None, [], [], ""
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("type") == "system" and event.get("subtype") == "init":
                ran_as = event.get("model") or ""
            elif event.get("type") == "result":
                result = event
            elif event.get("type") == "assistant":
                for block in event["message"].get("content", []):
                    if block.get("type") == "text":
                        said.append(block["text"])
                    elif block.get("type") == "tool_use" and block.get("name") == "Bash":
                        commands.append(block["input"].get("command", ""))
        if result is None:
            raise RuntimeError(f"claude failed (exit {p.returncode}): {(stderr or stdout).strip()[-500:]}")
        return {**result, "commands": commands, "said": "\n".join(said), "model": ran_as}


def run_case(name, a, model, effort):
    """Run one case `a.runs` times. Returns (runs passed, cost, why the pair is unsupported or None)."""
    case = load_case(name)
    passed, cost_of_case = 0, 0.0
    for i in range(1, a.runs + 1):
        tmp = tempfile.mkdtemp(prefix=f"eval-{name}-")
        try:
            run = Run(tmp)
            prompt = case.setup(run)
            run.install(without=case.RULE if a.without_rule else None)
            if a.without_prompt:
                run.blank(case.ROLE)
            run.edits = getattr(case, "EDITS", False)
            result = run.claude(case.ROLE, prompt, model, effort)
            cost = result.get("total_cost_usd") or 0
            cost_of_case += cost
            # An alias only shows which model it means once a session has started. A failed session is not judged:
            # a mistyped model name is a failure, not a model without effort levels.
            if effort and not result.get("is_error"):
                reason = unsupported(result["model"], effort)
                if reason or effort_levels(result["model"]) is None:
                    return 0, cost_of_case, reason or f"unsupported: {result['model']!r} takes no effort level"
            checks = case.grade(run, result)
            ok = not result.get("is_error") and all(v for _, v in checks)
            passed += ok
            print(f"{name} run {i}: {'PASS' if ok else 'FAIL'}  ${cost:.2f}  {result.get('num_turns')} turns  "
                  f"{(result.get('duration_ms') or 0) / 1000:.0f}s")
            u = result.get("usage") or {}
            print(f"    tokens: {u.get('input_tokens', 0):,} new in, {u.get('cache_creation_input_tokens', 0):,} cached, "
                  f"{u.get('cache_read_input_tokens', 0):,} re-read, {u.get('output_tokens', 0):,} out")
            for label, v in checks:
                print(f"    {'ok  ' if v else 'FAIL'} {label}")
            if not ok:
                print(f"    said: {str(result.get('result'))[:600]}")
                for d in result.get("permission_denials") or []:
                    print(f"    denied: {d.get('tool_name')} {json.dumps(d.get('tool_input'))[:200]}")
        finally:
            if a.keep:
                print(f"    kept {tmp}")
            else:
                shutil.rmtree(tmp, ignore_errors=True)
    print(f"{name}: {passed}/{a.runs} passed")
    return passed, cost_of_case, None


def table(rows):
    """`rows` are (model, effort, passed, runs, cost, why unsupported or None)."""
    width = max(len("model"), *(len(r[0]) for r in rows))
    print(f"\n{'model':<{width}}  effort   passed  rate  cost")
    for model, effort, passed, runs, cost, reason in rows:
        score, rate = ("-", "-") if reason or not runs else (f"{passed}/{runs}", f"{passed / runs:.0%}")
        print(f"{model:<{width}}  {effort:<7}  {score:<6}  {rate:<4}  ${cost:.2f}" + (f"  {reason}" if reason else ""))


def comma_list(value):
    return [v.strip() for v in value.split(",") if v.strip()]


def effort_list(value):
    for effort in comma_list(value):
        if effort not in EFFORTS:
            raise argparse.ArgumentTypeError(f"unknown effort {effort!r} (one of {', '.join(EFFORTS)})")
    return comma_list(value)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cases", nargs="*", help="case names (default: all)")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--model", type=comma_list, help="one or more, comma-separated (default: the model in the agent's "
                    "frontmatter)")
    ap.add_argument("--effort", type=effort_list, help=f"one or more of {','.join(EFFORTS)} (default: the CLI's)")
    ap.add_argument("--keep", action="store_true", help="keep the throwaway folders")
    ap.add_argument("--without-prompt", action="store_true", help="replace the agent's prompt with one line")
    ap.add_argument("--without-rule", action="store_true", help="delete each case's RULE from the prompt first")
    a = ap.parse_args()
    names = a.cases or sorted(p.stem for p in (EVALS / "cases").glob("*.py"))
    models, efforts = a.model or [None], a.effort or [None]
    compare = bool(a.effort) or len(models) > 1
    total, failed, rows = 0.0, False, []
    for model in models:
        for effort in efforts:
            passed, runs, spent = 0, 0, 0.0
            reason = unsupported(model, effort) if model and effort else None
            if compare:
                print(f"== model {model or 'default'}, effort {effort or 'default'} ==")
            for name in [] if reason else names:
                p, cost, reason = run_case(name, a, model, effort)
                spent += cost
                if reason:
                    break
                passed, runs = passed + p, runs + a.runs
            if reason:
                print(reason)
            total += spent
            failed |= bool(reason) or passed < runs
            rows.append((model or "default", effort or "default", passed, runs, spent, reason))
    if compare:
        table(rows)
    print(f"total cost (list price): ${total:.2f}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
