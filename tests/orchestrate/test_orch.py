"""Tests for the orchestration engine (orch.py). No model, no network: every git/gh/hc/tf call is faked.

Run from the repo root: python3 -m unittest discover -s tests -v
"""
import argparse
import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

_TMP = tempfile.TemporaryDirectory()
# orch.py reads HOME and ORCH_STATE_DIR when imported: point both at a throwaway folder first.
os.environ["HOME"] = _TMP.name
os.environ["ORCH_STATE_DIR"] = os.path.join(_TMP.name, "state")
os.environ.pop("ORCH_DRY", None)
os.environ.pop("ORCH_RUN", None)
SCRIPTS = pathlib.Path(__file__).resolve().parents[2] / "claude/.claude/skills/orchestrate/scripts"
sys.path.insert(0, str(SCRIPTS))
import orch  # noqa: E402


def done(stdout="", code=0, stderr=""):
    return subprocess.CompletedProcess([], code, stdout, stderr)


class World:
    """Fake terminals and commands. `reply(prefix, ...)` sets the result of commands starting with `prefix`."""

    def __init__(self):
        self.calls, self.replies, self.labels, self.sent, self.live = [], [], {}, [], set()

    def reply(self, prefix, stdout="", code=0, stderr=""):
        self.replies.insert(0, (prefix, done(stdout, code, stderr)))

    def sh(self, args, cwd=None, input=None):
        line = " ".join(args)
        self.calls.append(line)
        return next((r for p, r in self.replies if line.startswith(p)), done())

    def ran(self, prefix):
        return [c for c in self.calls if c.startswith(prefix)]

    def label(self, name, **kv):
        self.labels.setdefault(name, {}).update({k: str(v) for k, v in kv.items()})
        return True

    def send(self, name, text):
        self.sent.append((name, text))
        return True


def task(key="AB-1", **kw):
    t = {"id": key, "key": key, "repo": "/repo", "sub": "", "title": "Add a thing", "description": "", "url": "",
         "branch": f"feat/{key}_thing", "parents": [], "status": "pending", "round": 0, "prs": [],
         "ticket": "none", "ticket_enabled": True, "base": "main", "label": "", "worker_name": "w",
         "validator_name": "v"}
    t.update(kw)
    return t


def state(*tasks, **kw):
    return {"repo": "/repo", "bases": {"/repo": "main"}, "cap": 4, "tasks": {t["id"]: t for t in tasks}, **kw}


def out():
    return {"ticket": [], "notify": [], "finished": False}


class Base(unittest.TestCase):
    def setUp(self):
        self.w = w = World()
        patches = {"sh": w.sh, "hc_label": w.label, "hc_send": w.send,
                   "hc_labels": lambda n: dict(w.labels.get(n, {})),
                   "hc_get": lambda n: {"address": n, "labels": w.labels.get(n, {})} if n in w.live else None,
                   "hc_live": lambda: {n: {} for n in w.live},
                   "hc_start": mock.Mock(return_value="t1"), "hc_stop": mock.Mock()}
        for name, fake in patches.items():
            p = mock.patch.object(orch, name, fake)
            p.start()
            self.addCleanup(p.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def worktree(self, t):
        """Give the task a real directory as its repo, so isdir() checks on the worktree pass."""
        t["repo"] = self.tmp.name
        wt = os.path.join(self.tmp.name, ".claude", "worktrees", t["key"])
        os.makedirs(wt, exist_ok=True)
        return wt


class Dependencies(Base):
    def test_waits_for_a_parent_without_a_pr(self):
        a, b = task("AB-1", status="validating"), task("AB-2", parents=["AB-1"])
        self.assertFalse(orch.parent_state(state(a, b), b)[0])

    def test_stacks_on_one_unmerged_parent(self):
        a, b = task("AB-1", status="pr_open"), task("AB-2", parents=["AB-1"])
        self.assertEqual(orch.parent_state(state(a, b), b), (True, a["branch"], True))

    def test_waits_when_two_parents_are_unmerged(self):
        a, b = task("AB-1", status="pr_open"), task("AB-2", status="in_review")
        c = task("AB-3", parents=["AB-1", "AB-2"])
        self.assertFalse(orch.parent_state(state(a, b, c), c)[0])

    def test_parent_in_another_repo_must_be_merged(self):
        a, b = task("AB-1", status="pr_open", repo="/api"), task("AB-2", parents=["AB-1"], repo="/web")
        self.assertFalse(orch.parent_state(state(a, b), b)[0])
        a["status"] = "merged"
        self.assertTrue(orch.parent_state(state(a, b), b)[0])

    def test_wait_for_merge(self):
        a, b = task("AB-1", status="pr_open"), task("AB-2", parents=["AB-1"], wait_for_merge=True)
        self.assertFalse(orch.parent_state(state(a, b), b)[0])

    def test_tick_respects_the_cap(self):
        st = state(task("AB-1"), task("AB-2"), cap=1)
        with mock.patch.object(orch, "launch_worker") as launch:
            orch.tick(st)
        self.assertEqual(launch.call_count, 1)
        self.assertEqual(st["tasks"]["AB-2"]["status"], "pending")


class Init(Base):
    def init(self, tasks):
        f = pathlib.Path(self.tmp.name) / "tasks.json"
        f.write_text(json.dumps(tasks))
        self.w.reply("git rev-parse --path-format=absolute", "/repo/.git\n")
        orch.cmd_init(argparse.Namespace(tasks=str(f), cap=4, base=None, ignore_check=None, context=None))

    def spec(self, key, **kw):
        return {"key": key, "title": "t", "branch": f"feat/{key}", **kw}

    def test_rejects_a_cycle(self):
        with self.assertRaisesRegex(SystemExit, "cycle"):
            self.init([self.spec("AB-1", parents=["AB-2"]), self.spec("AB-2", parents=["AB-1"])])

    def test_rejects_an_unknown_parent(self):
        with self.assertRaisesRegex(SystemExit, "unknown parent"):
            self.init([self.spec("AB-1", parents=["AB-9"])])

    def test_rejects_a_dirty_checkout(self):
        self.w.reply("git status --porcelain", " M file\n")
        with self.assertRaisesRegex(SystemExit, "not clean"):
            self.init([self.spec("AB-1")])


class Tickets(Base):
    def test_never_moves_backwards(self):
        t, o = task(ticket="in_review"), out()
        orch.want_ticket(state(t), o, t, "in_progress")
        self.assertEqual(o["ticket"], [])

    def test_a_failed_move_is_not_asked_again(self):
        t, o = task(ticket_failed={"in_progress": True}), out()
        orch.want_ticket(state(t), o, t, "in_progress")
        self.assertEqual(o["ticket"], [])

    def test_done_waits_for_every_repo_of_the_ticket(self):
        a = task("AB-1", status="merged", id="AB-1@api")
        b = task("AB-1", status="pr_open", id="AB-1@web")
        o = out()
        orch.want_ticket(state(a, b), o, a, "done")
        self.assertEqual(o["ticket"], [])
        b["status"] = "merged"
        orch.want_ticket(state(a, b), o, a, "done")
        self.assertEqual(o["ticket"], [{"key": "AB-1", "to": "done", "assign": False}])


class Rounds(Base):
    def test_findings_for_an_old_commit_are_not_sent(self):
        t = task(status="validating")
        self.w.reply("git ls-remote", "bbbbbbbbbbbb\trefs\n")
        with mock.patch.object(orch, "launch_validator") as again:
            orch.handle_reject(state(t), t, out(), {"sha": "aaaaaaaaaaaa"})
        self.assertTrue(again.called)
        self.assertEqual(t["round"], 0)

    def test_third_rejection_is_stuck(self):
        t, o = task(status="validating", round=2), out()
        orch.handle_reject(state(t), t, o, {})
        self.assertEqual(t["status"], "stuck")
        self.assertEqual(o["notify"][0]["code"], "stuck-3")

    def test_rejection_wakes_the_worker(self):
        self.w.live.add("w")
        t = task(status="validating")
        orch.handle_reject(state(t), t, out(), {})
        self.assertEqual((t["status"], t["round"]), ("implementing", 1))
        self.assertEqual(self.w.labels["w"]["state"], "fixing")

    def test_a_failing_check_is_handled_once_per_head(self):
        self.w.live.add("w")
        pr = {"number": 7, "state": "OPEN", "isDraft": True, "headRefOid": "abc", "baseRefName": "main",
              "headRefName": "feat/AB-1_thing", "title": "AB-1", "statusCheckRollup": [{"conclusion": "FAILURE"}]}
        self.w.reply("gh pr list", json.dumps([pr]))
        t = task(status="pr_open")
        orch.pr_phase(state(t), t, out())
        t["status"] = "pr_open"
        orch.pr_phase(state(t), t, out())
        self.assertEqual(t["round"], 1)

    def test_ignored_checks_do_not_fail_ci(self):
        pr = {"statusCheckRollup": [{"name": "flaky-e2e", "conclusion": "FAILURE"}]}
        self.assertEqual(orch.ci_state(pr, ["flaky"]), "none")


class Handover(Base):
    def test_a_quiet_push_counts_only_after_it_settles(self):
        t = task(handed_sha="old")
        self.w.reply("git ls-remote", "new\trefs\n")
        self.assertFalse(orch.push_settled(state(t), t))
        t["head_seen"][1] -= orch.SETTLE + 1
        self.assertTrue(orch.push_settled(state(t), t))

    def test_an_idle_worker_is_nudged_once_then_handed_over(self):
        self.w.live.add("w")
        t = task(status="implementing")
        with mock.patch.object(orch, "worker_idle", return_value=True), \
                mock.patch.object(orch, "launch_validator") as validate:
            orch.tick(state(t))
            self.assertEqual(len(self.w.sent), 1)
            self.assertFalse(validate.called)
            orch.tick(state(t))
        self.assertEqual(t["status"], "validating")

    def test_a_gone_worker_restarts_without_resetting_the_branch(self):
        t = task(status="implementing")
        self.worktree(t)
        orch.wake_worker(state(t), t, "fix it")
        self.assertTrue(orch.hc_start.called)
        self.assertIn("Do NOT reset", self.w.sent[0][1])


class Stacked(Base):
    def child(self):
        parent = task("AB-1", status="merged")
        child = task("AB-2", parents=["AB-1"], stacked_on=parent["branch"], fork_point="f0", prs=[9])
        self.worktree(parent)
        self.worktree(child)
        return state(parent, child, bases={self.tmp.name: "main"}), child

    def test_child_is_retargeted_and_rebased(self):
        st, t = self.child()
        orch.retarget(st, t, out())
        self.assertTrue(self.w.ran("gh pr edit 9 --base main"))
        self.assertTrue(self.w.ran("git rebase --onto origin/main f0"))
        self.assertTrue(self.w.ran("git push"))

    def test_a_conflict_is_never_pushed(self):
        st, t = self.child()
        self.w.reply("git rebase --onto", code=1)
        o = out()
        orch.retarget(st, t, o)
        self.assertFalse(self.w.ran("git push"))
        self.assertEqual(o["notify"], [])


class CatchUp(Base):
    def run_catch_up(self, **replies):
        t = task(status="pr_open")
        self.worktree(t)
        self.w.reply("git rev-parse origin/main", "base2\n")
        self.w.reply(f"git rev-parse origin/{t['branch']}", "head1\n")
        self.w.reply("git rev-parse HEAD", replies.get("head", "head1") + "\n")
        self.w.reply("git merge-base", code=1)
        self.w.reply("git status --porcelain", replies.get("dirty", ""))
        orch.catch_up(state(t), t, out(), {"baseRefName": "main"})
        return t

    def test_pushes_with_a_pinned_lease(self):
        t = self.run_catch_up()
        self.assertTrue(self.w.ran(f"git push --force-with-lease={t['branch']}:head1"))

    def test_leaves_a_dirty_worktree(self):
        self.run_catch_up(dirty=" M x")
        self.assertFalse(self.w.ran("git rebase"))

    def test_leaves_unpushed_commits(self):
        self.run_catch_up(head="local")
        self.assertFalse(self.w.ran("git rebase"))


class Review(Base):
    def review(self, inline, rounds=0, checked=1):
        self.w.live.add("w")
        t = task(status="in_review", slug="o/r",
                 review={"seen": [], "rounds": rounds, "summary": "", "humans": [], "checked": checked})
        self.w.reply("gh api repos/o/r/pulls/5/comments", "\n".join(json.dumps(c) for c in inline))
        o = out()
        orch.review_phase(state(t, me="me"), t, o, {"number": 5, "url": "u", "headRefOid": "abcdef0"})
        return t, o

    def comment(self, login, kind, cid=1):
        return {"id": cid, "user": {"login": login, "type": kind}, "line": 3, "path": "a.py", "body": "hm"}

    def test_a_bot_comment_wakes_the_worker(self):
        t, _ = self.review([self.comment("claude[bot]", "Bot")])
        self.assertEqual((t["status"], t["review"]["rounds"]), ("implementing", 1))

    def test_a_person_only_notifies_the_user(self):
        t, o = self.review([self.comment("ana", "User")])
        self.assertEqual(t["status"], "in_review")
        self.assertEqual(self.w.sent, [])
        self.assertTrue(o["notify"][0]["code"].startswith("human-review-"))

    def test_stops_after_two_rounds(self):
        t, o = self.review([self.comment("claude[bot]", "Bot")], rounds=2)
        self.assertEqual(self.w.sent, [])
        self.assertTrue(o["notify"][0]["code"].startswith("review-cap-"))


class RebaseConflict(Base):
    """A conflict goes to the task's worker; the user hears of it only when the worker's rebase did not work."""

    def behind(self, **kw):
        t = task(status="pr_open", round=1, **kw)
        self.worktree(t)
        self.w.live.add("w")
        self.w.reply("git rev-parse origin/main", "base2\n")
        self.w.reply(f"git rev-parse origin/{t['branch']}", "head1\n")
        self.w.reply("git rev-parse HEAD", "head1\n")
        self.w.reply("git merge-base", code=1)
        self.w.reply("git rebase origin/main", code=1)
        return state(t), t

    def catch_up(self, st, t):
        o = out()
        t.pop("catchup_at", None)
        orch.catch_up(st, t, o, {"baseRefName": "main"})
        return o

    def test_the_worker_is_sent_to_rebase_without_a_notice(self):
        st, t = self.behind()
        o = self.catch_up(st, t)
        self.assertEqual(o["notify"], [])
        self.assertEqual([n for n, _ in self.w.sent], ["w"])
        self.assertIn("rebase-and-push", self.w.sent[0][1])
        self.assertEqual((t["status"], t["round"]), ("implementing", 1))
        self.assertFalse(self.w.ran("git push"))

    def test_the_user_is_told_when_the_same_base_still_conflicts(self):
        st, t = self.behind()
        self.catch_up(st, t)
        t["status"] = "pr_open"  # back from the worker, still behind
        o = self.catch_up(st, t)
        self.assertEqual([n["code"] for n in o["notify"]], ["behind-conflict-base2"])
        self.assertEqual(len(self.w.sent), 1)

    def test_a_new_base_commit_is_sent_again(self):
        st, t = self.behind()
        self.catch_up(st, t)
        t["status"] = "pr_open"
        self.w.reply("git rev-parse origin/main", "base3\n")
        o = self.catch_up(st, t)
        self.assertEqual(o["notify"], [])
        self.assertEqual(len(self.w.sent), 2)

    def test_a_merged_parent_conflict_sends_one_instruction(self):
        parent = task("AB-1", status="merged")
        st, t = self.behind(parents=["AB-1"], stacked_on=parent["branch"], fork_point="f0", prs=[9])
        t.update(id="AB-2", key="AB-2")
        st = state(parent, t)
        self.worktree(t)
        self.w.reply("git rebase --onto", code=1)
        pr = {"number": 9, "state": "OPEN", "isDraft": True, "headRefOid": "head1", "baseRefName": "main"}
        o = out()
        with mock.patch.object(orch, "prs", return_value=[pr]), mock.patch.object(orch, "ci_state", return_value="passed"):
            orch.pr_phase(st, t, o)
        self.assertEqual(o["notify"], [])
        self.assertEqual(len(self.w.sent), 1)
        self.assertIn("git rebase --onto origin/main f0", self.w.sent[0][1])


class ScratchAfterVerdict(Base):
    def scratch(self):
        root = os.path.realpath(self.tmp.name)
        pad = os.path.join(root, "s", "1", "scratchpad")
        for d in ("base/node_modules/x", "base/src", "outside"):
            os.makedirs(os.path.join(pad, d))
        os.makedirs(os.path.join(root, "elsewhere", "node_modules"))
        os.symlink(os.path.join(root, "elsewhere"), os.path.join(pad, "link"))
        p = mock.patch.object(orch, "SCRATCH_RE", orch.re.compile(orch.re.escape(root) + r"/s/\d+/scratchpad$"))
        p.start()
        self.addCleanup(p.stop)
        return root, pad

    def test_a_verdict_removes_the_validators_installed_dependencies(self):
        for verdict in ("pr_open", "rejected"):
            with self.subTest(verdict):
                self.tmp = tempfile.TemporaryDirectory()
                self.addCleanup(self.tmp.cleanup)
                root, pad = self.scratch()
                self.w.live.update({"w", "v"})
                self.w.labels["v"] = {"scratch": pad, "state": verdict}
                t = task(status="validating")
                with mock.patch.object(orch, "handle_reject"), mock.patch.object(orch, "watch_stall"), \
                        mock.patch.object(orch, "check_started"):
                    orch.tick(state(t))
                self.assertFalse(os.path.exists(os.path.join(pad, "base/node_modules")))
                self.assertTrue(os.path.isdir(os.path.join(pad, "base/src")))
                self.assertTrue(os.path.isdir(os.path.join(root, "elsewhere/node_modules")))


class Cleanup(Base):
    def test_env_is_deleted(self):
        t = task(env="ab-1-env")
        orch.delete_env(state(t), t, out())
        self.assertTrue(self.w.ran("tf env delete --env ab-1-env"))

    def test_the_current_env_is_kept(self):
        self.w.reply("tf env info", "tf mine\n")
        t = task(env="mine")
        orch.delete_env(state(t), t, out())
        self.assertFalse(self.w.ran("tf env delete"))

    def test_an_odd_env_name_is_refused(self):
        t = task(env="--all")
        orch.delete_env(state(t), t, out())
        self.assertFalse(self.w.ran("tf"))

    def test_only_a_scratchpad_path_is_removed(self):
        self.w.live.add("w")
        self.w.labels["w"] = {"scratch": self.tmp.name}
        t, o = task(), out()
        orch.remove_scratch("w", o, t)
        self.assertTrue(os.path.isdir(self.tmp.name))
        self.assertEqual(o["notify"][0]["code"], "scratch-name")

    def test_a_dirty_worktree_is_kept(self):
        t = task(status="merged")
        self.worktree(t)
        self.w.reply("git status --porcelain", " M x")
        orch.complete(state(t), t, out())
        self.assertFalse(self.w.ran("git worktree remove"))

    def test_a_held_task_is_not_completed(self):
        t = task(status="merged", hold="waiting", ticket="done")
        with mock.patch.object(orch, "complete") as complete:
            orch.tick(state(t))
        self.assertFalse(complete.called)


class Notices(Base):
    def test_a_notice_fires_once(self):
        t, o = task(), out()
        orch.notify(o, t, "c", "m")
        orch.notify(o, t, "c", "m")
        self.assertEqual(len(o["notify"]), 1)

    def test_one_broken_task_does_not_stop_the_others(self):
        st = state(task("AB-1"), task("AB-2"))
        with mock.patch.object(orch, "launch_worker", side_effect=[RuntimeError("x"), None]):
            o = orch.tick(st)
        self.assertEqual(o["notify"][0]["code"], "engine-error")
        self.assertEqual(st["tasks"]["AB-2"]["status"], "implementing")

    def test_a_silent_task_is_reported_as_stalled(self):
        t = task(status="implementing", fp=["implementing", None, None, ""], fp_at=time.time() - orch.STALL - 1)
        o = out()
        orch.watch_stall(state(t), t, o)
        self.assertEqual(o["notify"][0]["code"], "stalled-implementing-0-1")


class Activity(Base):
    def watch(self, msg_then, msg_now):
        current = {"msg": msg_then}
        get = lambda n: {"address": n, "labels": {}, "status": {"state": "working", "msg": current["msg"]}}
        t = task(status="validating")
        with mock.patch.object(orch, "hc_get", get):
            orch.watch_stall(state(t), t, out())
            t["fp_at"] -= orch.STALL + 1
            current["msg"] = msg_now
            o = out()
            orch.watch_stall(state(t), t, o)
        return o["notify"]

    def test_a_session_whose_activity_changes_is_not_stalled(self):
        self.assertEqual(self.watch("Running the tests", "Reading a screenshot"), [])

    def test_a_session_stuck_on_one_activity_is_stalled(self):
        self.assertEqual(self.watch("Running the tests", "Running the tests")[0]["code"], "stalled-validating-0-1")


class BusyCeiling(Base):
    def test_a_session_that_keeps_changing_is_still_reported_after_the_ceiling(self):
        current = {"msg": "a"}
        get = lambda n: {"address": n, "labels": {}, "status": {"state": "working", "msg": current["msg"]}}
        t = task(status="validating")
        with mock.patch.object(orch, "hc_get", get):
            orch.watch_stall(state(t), t, out())
            t["moved_at"] -= orch.BUSY_MAX + 1
            t["fp_at"] = time.time()
            current["msg"] = "b"
            o = out()
            orch.watch_stall(state(t), t, o)
        self.assertTrue(o["notify"][0]["code"].startswith("stalled-validating"))


class Secrets(Base):
    def creds(self, action, *items):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            orch.cmd_creds(argparse.Namespace(action=action, items=list(items), stdin=False))
        return buf.getvalue()

    def test_values_are_never_printed_and_the_file_is_private(self):
        shown = self.creds("set", "API_KEY=s3cretvalue") + self.creds("list")
        self.assertNotIn("s3cretvalue", shown)
        self.assertEqual(os.stat(orch.CRED_FILE).st_mode & 0o777, 0o600)


class Retarget(Base):
    def child(self):
        parent = task("AB-1", status="merged")
        child = task("AB-2", parents=["AB-1"], stacked_on=parent["branch"], fork_point="f0", prs=[9])
        self.worktree(parent)
        self.worktree(child)
        self.w.reply(f"git rev-parse origin/{child['branch']}", "head1\n")
        self.w.reply("git rev-parse HEAD", "head1\n")
        return state(parent, child, bases={self.tmp.name: "main"}), child

    def test_pushes_with_a_pinned_lease(self):
        st, t = self.child()
        orch.retarget(st, t, out())
        self.assertTrue(self.w.ran(f"git push --force-with-lease={t['branch']}:head1"))
        self.assertTrue(t["retargeted"])

    def test_a_failed_push_is_reported_undone_and_retried(self):
        st, t = self.child()
        self.w.reply("git push", code=1, stderr="rejected")
        o = out()
        orch.retarget(st, t, o)
        self.assertFalse(t.get("retargeted"))
        self.assertTrue(self.w.ran("git reset --keep head1"))
        self.assertEqual(o["notify"][0]["code"], "retarget-push-failed-head1")

    def test_leaves_unpushed_work_alone_and_says_so(self):
        st, t = self.child()
        self.w.reply("git rev-parse HEAD", "local\n")
        o = out()
        orch.retarget(st, t, o)
        self.assertFalse(self.w.ran("git rebase"))
        self.assertEqual(o["notify"][0]["code"], "retarget-waiting-head1")


class Waiting(Base):
    """Anything waiting on the user is said again until it is answered."""

    def later(self, t):
        for code in t["waiting"]:
            t["waiting"][code] -= orch.REMIND + 1

    def assert_repeats(self, st, t):
        first = orch.tick(st)["notify"]
        self.assertEqual(len(first), 1)
        self.assertEqual(orch.tick(st)["notify"], [])
        self.later(t)
        again = orch.tick(st)["notify"]
        self.assertEqual(len(again), 1)
        self.assertIn("Still waiting on you", again[0]["message"])
        self.assertEqual(orch.tick(st)["notify"], [])

    def test_validator_question(self):
        self.w.live.update({"w", "v"})
        self.w.labels["v"] = {"state": "needs_user", "ask": "1", "note": "which env?"}
        t = task(status="validating")
        self.assert_repeats(state(t), t)

    def test_validator_credentials(self):
        self.w.live.update({"w", "v"})
        self.w.labels["v"] = {"state": "needs_creds", "ask": "1"}
        t = task(status="validating")
        self.assert_repeats(state(t), t)

    def test_worker_question_and_blocked(self):
        for label in ({"state": "needs_user", "ask": "1"}, {"state": "blocked"}):
            self.w.live.add("w")
            self.w.labels["w"] = dict(label)
            t = task(status="implementing")
            self.assert_repeats(state(t), t)

    def test_stuck_task(self):
        t = task(status="validating", round=2)
        o = out()
        orch.handle_reject(state(t), t, o, {})
        st = state(t)
        self.assertEqual(orch.tick(st)["notify"], [])
        self.later(t)
        self.assertIn("Still waiting on you", orch.tick(st)["notify"][0]["message"])

    def test_answered_question_stops_repeating(self):
        self.w.live.update({"w", "v"})
        self.w.labels["v"] = {"state": "needs_user", "ask": "1"}
        t = task(status="validating")
        orch.tick(state(t))
        self.w.labels["v"]["state"] = "working"
        self.later(t)
        self.assertEqual(orch.tick(state(t))["notify"], [])


class Messages(Base):
    def test_ci_failure_message_names_one_way_to_hand_over(self):
        self.w.live.add("w")
        pr = {"number": 7, "state": "OPEN", "isDraft": True, "headRefOid": "abc", "baseRefName": "main",
              "headRefName": "feat/AB-1_thing", "title": "AB-1", "statusCheckRollup": [{"conclusion": "FAILURE"}]}
        self.w.reply("gh pr list", json.dumps([pr]))
        t = task(status="pr_open")
        orch.pr_phase(state(t), t, out())
        self.assertNotIn("label state=", self.w.sent[0][1])
        self.assertIn("signal impl_done", self.w.sent[0][1])


class Permissions(unittest.TestCase):
    def test_no_role_may_merge_mark_ready_or_force_push(self):
        for deny in (orch.WORKER_DENY, orch.VALIDATOR_DENY, orch.ORCH_DENY):
            for rule in ("gh pr merge*", "gh pr ready*", "git push --force *", "git push -f *"):
                self.assertIn(f"Bash({rule})", deny)

    def test_who_cannot_do_what(self):
        self.assertIn("Bash(gh pr create*)", orch.WORKER_DENY)
        for deny in (orch.VALIDATOR_DENY, orch.ORCH_DENY):
            self.assertIn("Edit,Write", deny)


class LostBrief(Base):
    def launched(self, turn=0, status="idle", age=1000):
        t = task(status="implementing", unstarted=True, woken_at=time.time() - age)
        self.w.live.add("w")
        get = lambda n: {"address": n, "labels": {}, "turn": turn, "status": {"state": status}}
        p = mock.patch.object(orch, "hc_get", get)
        p.start()
        self.addCleanup(p.stop)
        return t

    def tick(self, t):
        with mock.patch.object(orch, "watch_stall"), mock.patch.object(orch, "push_settled", return_value=False):
            return orch.tick(state(t))

    def test_a_worker_that_never_started_gets_its_brief_again_once(self):
        t = self.launched()
        self.tick(t)
        self.assertEqual([text for _, text in self.w.sent], [""])  # Enter, for a brief left in the input box
        t["woken_at"] -= 1000
        self.tick(t)
        self.assertIn(t["branch"], self.w.sent[1][1])
        t["woken_at"] -= 1000
        o = self.tick(t)
        self.assertEqual(len(self.w.sent), 2)
        self.assertEqual(o["notify"][0]["code"], "brief-lost")

    def test_a_working_or_fresh_worker_is_left_alone(self):
        for kw in ({"status": "working"}, {"turn": 1}, {"age": 5}):
            self.tick(self.launched(**kw))
        self.assertEqual(self.w.sent, [])


class LostValidatorBrief(Base):
    def launched(self, turn=0, status="idle"):
        t = task(status="validating")
        get = lambda n: {"address": n, "labels": {}, "turn": turn, "status": {"state": status}}
        p = mock.patch.object(orch, "hc_get", get)
        p.start()
        self.addCleanup(p.stop)
        with mock.patch.object(orch, "remote_head", return_value="abc"):
            orch.launch_validator(state(t), t, out())
        self.w.live.add("v")
        for key in [k for k in t if k.endswith("woken_at")]:
            t[key] -= 1000
        return t

    def tick(self, t):
        with mock.patch.object(orch, "watch_stall"):
            return orch.tick(state(t))

    def test_a_validator_that_never_started_gets_its_brief_again_once(self):
        t = self.launched()
        for _ in range(2):
            self.tick(t)
            for key in [k for k in t if k.endswith("woken_at")]:
                t[key] -= 1000
        self.assertEqual([n for n, _ in self.w.sent], ["v", "v", "v"])
        self.assertEqual(self.w.sent[1][1], "")
        self.assertEqual(self.w.sent[0][1], self.w.sent[2][1])
        o = self.tick(t)
        self.assertEqual(len(self.w.sent), 3)
        self.assertEqual(o["notify"][0]["code"], "validator-brief-lost")

    def test_a_working_validator_is_left_alone(self):
        self.tick(self.launched(status="working"))
        self.assertEqual(len(self.w.sent), 1)


class RetryWording(Base):
    def test_a_retry_does_not_put_words_in_the_users_mouth(self):
        t = task(status="pr_open")
        self.w.live.add("w")
        with mock.patch.object(orch, "load", return_value=state(t)), mock.patch.object(orch, "save"):
            orch.cmd_retry(argparse.Namespace(key="AB-1", message="Rebase onto main.", keep_rounds=False))
        self.assertIn("Rebase onto main.", self.w.sent[0][1])
        self.assertNotIn("The user says", self.w.sent[0][1])


class RetryRounds(Base):
    def retry(self, keep):
        t = task(status="pr_open", round=2)
        self.w.live.add("w")
        with mock.patch.object(orch, "load", return_value=state(t)), mock.patch.object(orch, "save"):
            orch.cmd_retry(argparse.Namespace(key="AB-1", message="Rebase.", keep_rounds=keep))
        return t["round"]

    def test_an_automatic_retry_can_keep_the_round_count(self):
        self.assertEqual(self.retry(True), 2)

    def test_a_retry_after_stuck_starts_over(self):
        self.assertEqual(self.retry(False), 0)


class LockedWorktree(Base):
    def finish(self, *replies):
        t = task(status="merged", ticket="done")
        wt = self.worktree(t)
        answers, inner = list(replies), self.w.sh

        def sh(args, cwd=None, input=None):
            r = inner(args, cwd, input)
            return done(code=answers.pop(0)) if args[:3] == ["git", "worktree", "remove"] else r

        o = out()
        with mock.patch.object(orch, "sh", sh):
            orch.complete(state(t), t, o)
        return wt, o

    def test_a_locked_worktree_is_unlocked_and_removed(self):
        wt, o = self.finish(128, 0)
        self.assertTrue(self.w.ran(f"git worktree unlock {wt}"))
        self.assertEqual(len(self.w.ran("git worktree remove")), 2)
        self.assertEqual(o["notify"], [])

    def test_a_failed_removal_is_reported(self):
        _, o = self.finish(128, 128)
        self.assertEqual(o["notify"][0]["code"], "cleanup-blocked")


class FrictionLog(Base):
    """Every time a run needs the user, stalls or retries is appended to the run's events.jsonl."""

    def run_state(self, *tasks, **kw):
        return state(*tasks, _file=os.path.join(self.tmp.name, "state.json"), **kw)

    def events(self):
        f = pathlib.Path(self.tmp.name) / "events.jsonl"
        return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []

    def command(self, st, f, **kw):
        with mock.patch.object(orch, "load", return_value=st), contextlib.redirect_stdout(io.StringIO()):
            f(argparse.Namespace(**kw))

    def test_a_question_is_logged_once_with_task_reason_and_time(self):
        self.w.live.update({"w", "v"})
        self.w.labels["v"] = {"state": "needs_user", "ask": "1", "note": "which env?"}
        t = task(status="validating")
        st = self.run_state(t)
        orch.tick(st)
        orch.tick(st)
        t["waiting"] = {c: at - orch.REMIND - 1 for c, at in t["waiting"].items()}
        self.assertIn("Still waiting", orch.tick(st)["notify"][0]["message"])
        [e] = self.events()
        self.assertEqual((e["task"], e["type"], e["code"]), ("AB-1", "needs_user", "needs-user-1"))
        self.assertIn("which env?", e["reason"])
        self.assertRegex(e["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_a_stuck_task_is_logged_once_and_a_retry_keeps_it(self):
        self.w.live.add("w")
        t = task(status="validating", round=2)
        st = self.run_state(t)
        self.w.live.add("v")
        self.w.labels["v"] = {"state": "rejected"}
        orch.tick(st)
        orch.tick(st)
        self.assertEqual([(e["type"], e["round"]) for e in self.events()], [("needs_user", 3)])
        self.command(st, orch.cmd_retry, key="AB-1", message="Try the other way.", keep_rounds=False)
        self.assertEqual(t["round"], 0)
        first, second = self.events()
        self.assertEqual((first["type"], first["round"]), ("needs_user", 3))
        self.assertEqual((second["type"], second["code"], second["reason"]), ("retry", "command", "Try the other way."))

    def test_a_retry_after_a_rejection_or_failed_ci_is_logged(self):
        self.w.live.update({"w", "v"})
        self.w.labels["v"] = {"state": "rejected"}
        orch.tick(self.run_state(task(status="validating")))
        pr = {"number": 7, "state": "OPEN", "isDraft": True, "headRefOid": "abc", "baseRefName": "main",
              "headRefName": "feat/AB-2_thing", "title": "AB-2", "statusCheckRollup": [{"conclusion": "FAILURE"}]}
        self.w.reply("gh pr list", json.dumps([pr]))
        orch.tick(self.run_state(task("AB-2", status="pr_open")))
        self.assertEqual([(e["task"], e["type"], e["code"], e["round"]) for e in self.events()],
                         [("AB-1", "retry", "rejected", 1), ("AB-2", "retry", "ci", 1)])

    def test_revalidate_is_logged_as_a_retry(self):
        st = self.run_state(task(status="pr_open"))
        self.command(st, orch.cmd_revalidate, key="AB-1")
        self.assertEqual([(e["type"], e["code"]) for e in self.events()], [("retry", "revalidate")])

    def test_each_stall_is_logged_once(self):
        current = {"msg": "a"}
        get = lambda n: {"address": n, "labels": {}, "status": {"state": "working", "msg": current["msg"]}}
        t = task(status="validating")
        st = self.run_state(t)

        def watch(age=0, msg="a"):
            current["msg"] = msg
            if age:
                t["fp_at"] -= age
            o = out()
            orch.watch_stall(st, t, o)
            orch.flush_events(st, o)

        with mock.patch.object(orch, "hc_get", get):
            watch()
            watch(orch.STALL + 1)
            watch(orch.STALL)  # the same stall, 20 minutes later
            self.assertEqual([e["type"] for e in self.events()], ["stall"])
            watch(msg="b")  # moved again
            watch(orch.STALL + 1, msg="b")
            self.assertEqual([e["type"] for e in self.events()], ["stall", "stall"])
            t["moved_at"] -= orch.BUSY_MAX + 1  # still the same quiet spell, now past the ceiling
            watch(msg="b")
        self.assertEqual(len(self.events()), 2)

    def test_a_lost_session_and_a_note_for_the_user_are_logged(self):
        orch.tick(self.run_state(task(status="implementing")))
        o = out()
        t = task("AB-2")
        orch.notify(o, t, "human-review-5", "New comment.")
        orch.notify(o, t, "rebase-conflict", "Conflicts.")
        orch.flush_events(self.run_state(t), o)
        self.assertEqual([(e["code"], e["type"]) for e in self.events()],
                         [("worker-gone", "stall"), ("human-review-5", "needs_user"), ("rebase-conflict", "problem")])
        self.assertNotIn("events", o)

    def test_the_orchestrator_can_log_a_question_of_its_own(self):
        st = self.run_state(task())
        self.command(st, orch.cmd_asked, key="AB-1", reason="Permission prompt outside the worktree.")
        [e] = self.events()
        self.assertEqual((e["task"], e["type"], e["reason"]),
                         ("AB-1", "needs_user", "Permission prompt outside the worktree."))

    def test_a_run_saved_before_the_log_existed_still_works(self):
        old = {"repo": "/repo", "cap": 4, "tasks": {"AB-1": task(status="stuck", round=3, notified=["stuck-3"],
                                                                waiting={"stuck-3": time.time()})}}
        f = pathlib.Path(self.tmp.name) / "state.json"
        f.write_text(json.dumps(old))
        with mock.patch.object(orch, "state_file", return_value=f):
            st = orch.load()
            self.assertEqual(orch.tick(st)["notify"], [])
            self.assertEqual(self.events(), [])
            self.w.live.add("w")
            self.command(st, orch.cmd_retry, key="AB-1", message="Again.", keep_rounds=False)
        self.assertEqual([e["type"] for e in self.events()], ["retry"])

    def test_a_log_that_cannot_be_written_does_not_stop_the_run(self):
        os.mkdir(os.path.join(self.tmp.name, "events.jsonl"))
        with contextlib.redirect_stderr(io.StringIO()):
            o = orch.tick(self.run_state(task(status="implementing")))
        self.assertEqual(o["notify"][0]["code"], "worker-gone")


class History(Base):
    """One row per run in a local history file: cost per role, rounds, friction and fixes after the PR opened."""

    T0 = 1_800_000_000  # the run's start

    def setUp(self):
        super().setUp()
        root = pathlib.Path(self.tmp.name)
        self.projects, self.runs = root / "projects", root / "state" / "runs"
        for name, value in (("PROJECTS", self.projects), ("STATE_ROOT", self.runs),
                            ("load_prices", lambda: {"m": {"input": 1, "output": 1, "cache_read": 1, "cache_write": 1}})):
            p = mock.patch.object(orch, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.pr(7)

    def pr(self, n, *commits, at=600):
        iso = lambda s: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.T0 + s))
        self.w.reply(f"gh pr view {n} ", json.dumps({"createdAt": iso(at), "commits": [
            {"authoredDate": iso(s), "messageHeadline": msg} for s, msg in commits]}))

    def transcript(self, folder, sid, agent, *entries, sub=""):
        d = self.projects / folder
        f = d / sid / "subagents" / f"{sub}.jsonl" if sub else d / f"{sid}.jsonl"
        f.parent.mkdir(parents=True, exist_ok=True)
        lines = [{"type": "agent-setting", "agentSetting": agent}] if agent else []
        for i, (offset, tokens, text) in enumerate(entries):
            content = [{"type": "text", "text": text}]
            if text.startswith("python3 "):
                content = [{"type": "tool_use", "id": f"{sid}{i}", "name": "Bash", "input": {"command": text}}]
            lines.append({"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.T0 + offset)),
                          "message": {"id": f"{sid}{sub}{i}", "model": "m", "content": content,
                                      "usage": {"output_tokens": tokens}}})
        f.write_text("".join(json.dumps(x, separators=(",", ":")) + "\n" for x in lines))

    def run_state(self, run="r1", started=0, events=(), logged=True, save=True, **kw):
        t = task(status="completed", prs=[7], **kw)
        st = {"run": run, "root": "/code", "bases": {"/repo": "main"}, "cap": 4, "started": self.T0 + started,
              "tasks": {t["id"]: t}}
        if logged:
            st["friction_log"] = True
        d = self.runs / run
        d.mkdir(parents=True, exist_ok=True)
        if events:
            (d / "events.jsonl").write_text("".join(json.dumps({"type": e}) + "\n" for e in events))
        if save:
            (d / "state.json").write_text(json.dumps(st))
        return {**st, "_file": str(d / "state.json")}

    def sessions(self, run="r1", at=0):
        verdict = "python3 ~/.claude/skills/orchestrate/scripts/orch.py signal "
        wt = "-repo--claude-worktrees-AB-1"
        self.transcript(wt, f"wk{run}", "worker", (at + 100, 1_000_000, "hi"))
        self.transcript(wt, f"va{run}", "validator", (at + 200, 1_000_000, verdict + "reject --worker w"),
                        (at + 300, 1_000_000, verdict + "pr_open --pr 7"))
        self.transcript("-code", f"or{run}", "orchestrator", (at - 50, 500_000, "intake"),
                        (at + 10, 500_000, f"tasks written\nrun {run}: 1 tasks in 1 repo(s)"))

    def rows(self):
        return {r["run"]: r for r in orch.history_load()}

    def test_a_finished_run_adds_one_row(self):
        self.sessions()
        self.pr(7, (500, "feat: the work"), (700, "fix: review finding"), (800, "Merge branch 'main'"))
        st = self.run_state(events=["retry", "needs_user", "retry"])
        self.assertTrue(orch.tick(st)["finished"])
        orch.tick(st)
        [r] = orch.history_load()
        self.assertEqual((r["run"], r["finished"], r["tasks"], r["validation_rounds"], r["fixes_after_pr"]),
                         ("r1", True, 1, 2, 1))
        self.assertEqual(r["friction"], {"needs_user": 1, "stall": 0, "retry": 2, "problem": 0})
        self.assertEqual({k: v["usd"] for k, v in r["cost"].items()},
                         {"total": 4.0, "worker": 1.0, "validator": 2.0, "orchestrator": 1.0})
        self.assertEqual(r["note"], "")

    def test_subagents_count_for_the_role_that_started_them(self):
        self.sessions()
        self.transcript("-repo--claude-worktrees-AB-1", "wkr1", "", (150, 1_000_000, "search"), sub="agent-1")
        orch.tick(self.run_state())
        self.assertEqual(self.rows()["r1"]["cost"]["worker"]["usd"], 2.0)

    def test_what_cannot_be_recovered_is_unknown_not_zero(self):
        self.w.reply("gh pr view", code=1)
        st = self.run_state(logged=False)  # no transcripts, no friction log, GitHub does not answer
        orch.tick(st)
        r = self.rows()["r1"]
        self.assertEqual((r["validation_rounds"], r["friction"], r["fixes_after_pr"]), ("unknown",) * 3)
        self.assertEqual(r["cost"], {k: "unknown" for k in ("total", "worker", "validator", "orchestrator")})

    def test_a_model_without_a_price_keeps_its_tokens_and_has_unknown_dollars(self):
        self.sessions()
        with mock.patch.object(orch, "load_prices", lambda: {}):
            orch.tick(self.run_state())
        worker = self.rows()["r1"]["cost"]["worker"]
        self.assertEqual((worker["usd"], worker["models"]["m"]["output"]), ("unknown", 1_000_000))

    def test_the_note_is_one_line_and_survives_a_backfill(self):
        self.sessions()
        self.run_state()
        with contextlib.redirect_stdout(io.StringIO()):
            orch.cmd_note(argparse.Namespace(run_id="r1", text="too many\nprompts"))
            orch.cmd_history(argparse.Namespace(action="backfill", refresh=True))
        self.assertEqual(self.rows()["r1"]["note"], "too many prompts")

    def test_backfill_fills_past_runs_and_does_not_touch_their_state(self):
        self.sessions("r1")
        self.sessions("r2", at=10_000)  # the same ticket key again, later
        self.run_state("r1", logged=False)
        self.run_state("r2", started=10_000)
        before = {f: f.read_bytes() for f in self.runs.rglob("*") if f.is_file()}
        with contextlib.redirect_stdout(io.StringIO()):
            orch.cmd_history(argparse.Namespace(action="backfill", refresh=False))
        self.assertEqual({f: f.read_bytes() for f in before}, before)
        rows = self.rows()
        self.assertEqual([rows[r]["cost"]["worker"]["usd"] for r in ("r1", "r2")], [1.0, 1.0])
        self.assertEqual([rows[r]["validation_rounds"] for r in ("r1", "r2")], [2, 2])

    def test_an_untimestamped_copy_of_a_verdict_is_not_counted_in_a_later_run(self):
        self.sessions("r1")
        self.sessions("r2", at=10_000)  # the same ticket key again
        f = self.projects / "-repo--claude-worktrees-AB-1" / "var1.jsonl"
        verdicts = [json.loads(x) for x in f.read_text().splitlines()[1:]]
        with f.open("a") as out_:  # the request copies Claude Code keeps have no timestamp
            for v in verdicts:
                out_.write(json.dumps({"type": "api-request-blob", "message": v["message"]}) + "\n")
        self.run_state("r1")
        self.run_state("r2", started=10_000)
        with contextlib.redirect_stdout(io.StringIO()):
            orch.cmd_history(argparse.Namespace(action="backfill", refresh=False))
        self.assertEqual([self.rows()[r]["validation_rounds"] for r in ("r1", "r2")], [2, 2])

    def test_one_orchestrator_session_is_split_between_its_runs(self):
        self.sessions("r1")
        self.transcript("-code", "orr1", "orchestrator", (-50, 500_000, "intake"),
                        (10, 500_000, "run r1: 1 tasks"), (10_010, 3_000_000, "run r2: 1 tasks"))
        os.utime(self.run_state("r1")["_file"], (self.T0 + 1000, self.T0 + 1000))
        self.run_state("r2", started=10_000)
        with contextlib.redirect_stdout(io.StringIO()):
            orch.cmd_history(argparse.Namespace(action="backfill", refresh=False))
        self.assertEqual([self.rows()[r]["cost"]["orchestrator"]["usd"] for r in ("r1", "r2")], [1.0, 3.0])

    def test_a_refresh_after_transcripts_are_deleted_keeps_what_was_known(self):
        self.sessions()
        self.run_state()
        with contextlib.redirect_stdout(io.StringIO()):
            orch.cmd_history(argparse.Namespace(action="backfill", refresh=False))
            for f in self.projects.rglob("*.jsonl"):
                f.unlink()
            orch.cmd_history(argparse.Namespace(action="backfill", refresh=True))
        self.assertEqual(self.rows()["r1"]["cost"]["total"]["usd"], 4.0)

    def test_the_table_says_unknown(self):
        orch.tick(self.run_state(logged=False))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            orch.cmd_history(argparse.Namespace(action="show", refresh=False))
        self.assertIn("unknown", buf.getvalue())


class Scorecard(Base):
    T0 = 1_700_000_000

    def setUp(self):
        super().setUp()
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = pathlib.Path(d.name)
        self.runs = self.root / "state" / "runs"
        for name, value in (("STATE_ROOT", self.runs), ("PROJECTS", self.root / "projects")):
            p = mock.patch.object(orch, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_a_run_is_labelled_by_its_project_or_its_first_title(self):
        def state(run, tasks):
            (self.runs / run).mkdir(parents=True)
            (self.runs / run / "state.json").write_text(json.dumps({"tasks": tasks}))

        state("a", {"1": {"key": "1", "repo": "/x/app", "title": "One", "description": "Project 'Search'. Add it."}})
        state("b", {k: {"key": k, "repo": "/x/app", "title": f"Fix {k}"} for k in ("1", "2")})
        self.assertEqual(orch.run_label("a"), "app: Search")
        self.assertEqual(orch.run_label("b"), "app: Fix 1 (+1)")
        self.assertEqual(orch.run_label("gone"), "?")

    def history(self, *specs):
        """One finished row per (cost in dollars, friction events), oldest first, two tasks each."""
        rows = []
        for i, (usd, events, *finished) in enumerate(specs):
            friction = events if events == "unknown" else {"needs_user": events, "stall": 0, "retry": 0, "problem": 0}
            cost = "unknown" if usd == "unknown" else {"usd": usd, "models": {}}
            rows.append({"run": f"r{i:02}", "started": f"2026-01-{i + 1:02}T00:00:00Z",
                         "finished": finished[0] if finished else True, "tasks": 2,
                         "cost": {k: cost for k in ("total", "worker", "validator", "orchestrator")},
                         "validation_rounds": 2, "friction": friction, "fixes_after_pr": 0, "note": ""})
        orch.history_file().parent.mkdir(parents=True, exist_ok=True)
        orch.history_file().write_text("".join(json.dumps(r) + "\n" for r in rows))

    def live(self, run, status="implementing", age=0):
        d = self.runs / run
        d.mkdir(parents=True, exist_ok=True)
        t = task(status=status)
        (d / "state.json").write_text(json.dumps(
            {"run": run, "root": "/code", "bases": {"/repo": "main"}, "cap": 4, "started": self.T0,
             "tasks": {t["id"]: t}}))
        os.utime(d / "state.json", (time.time() - age,) * 2)

    def scorecard(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            orch.cmd_scorecard(argparse.Namespace())
        return buf.getvalue()

    def line(self, text, start):
        return next(x for x in text.splitlines() if x.strip().startswith(start))

    def test_cost_and_friction_say_which_way_they_go(self):
        self.history((8, 0), (8, 0), (2, 4), (2, 4))
        text = self.scorecard()
        cost, friction = self.line(text, "cost per task"), self.line(text, "friction per task")
        self.assertIn("going down", cost)
        self.assertIn("$4.00 -> $1.00", cost)
        self.assertIn("going up", friction)
        self.assertIn("0.0 -> 2.0", friction)

    def test_a_small_change_is_steady(self):
        self.history((10, 2), (10.5, 2))
        text = self.scorecard()
        self.assertIn("steady", self.line(text, "cost per task"))
        self.assertIn("steady", self.line(text, "friction per task"))

    def test_only_the_last_runs_are_compared_and_unfinished_or_unknown_ones_are_left_out(self):
        self.history((100, 9), *[(4, 1)] * 5, *[(8, 1)] * 5, (900, 90, False), ("unknown", "unknown"))
        cost = self.line(self.scorecard(), "cost per task")
        self.assertIn("$2.00 -> $4.00", cost)
        self.assertIn("last 5 runs against the 5 before", cost)

    def test_one_run_is_not_enough_for_a_trend(self):
        self.history((4, 1))
        text = self.scorecard()
        self.assertIn("not enough data", self.line(text, "cost per task"))
        self.assertIn("not enough data", self.line(text, "friction per task"))

    def test_the_latest_runs_are_listed(self):
        self.history(*[(4, 1)] * 12)
        text = self.scorecard()
        self.assertIn("r11", text)
        self.assertNotIn("r01", text)

    def test_a_run_in_progress_shows_its_tasks_and_old_or_finished_ones_do_not(self):
        self.live("now-run")
        self.live("done-run", status="completed")
        self.live("old-run", age=3 * 86400)
        text = self.scorecard()
        self.assertIn("run now-run", text)
        self.assertIn("implementing", text)
        self.assertNotIn("done-run", text)
        self.assertNotIn("run old-run", text)
        self.assertIn("1 older unfinished run(s): old-run", text)

    def test_without_a_price_the_cost_trend_is_in_tokens_and_says_why(self):
        self.history((4, 1), (4, 1))
        rows = [json.loads(x) for x in orch.history_file().read_text().splitlines()]
        for r, out_tokens in zip(rows, (2_000_000, 8_000_000)):
            r["cost"]["total"] = {"usd": "unknown", "models": {"new-model": {
                "input": 0, "output": out_tokens, "cache_read": 0, "cache_write": 0}}}
        orch.history_file().write_text("".join(json.dumps(r) + "\n" for r in rows))
        cost = self.line(self.scorecard(), "cost per task")
        self.assertIn("1.0M tok -> 4.0M tok", cost)
        self.assertIn("prices.json lacks a model", cost)

    def test_no_data_is_said_clearly(self):
        text = self.scorecard()
        self.assertIn("No run is in progress", text)
        self.assertIn("No run history yet", text)
        self.assertIn("No data for a trend", text)

    def test_it_changes_nothing(self):
        def files():
            return {f: (f.stat().st_mtime_ns, f.read_bytes()) for f in self.root.rglob("*") if f.is_file()}
        self.scorecard()
        self.assertFalse(list(self.root.rglob("*")))
        self.history((4, 1), (8, 2))
        self.live("now-run")
        before = files()
        self.scorecard()
        self.assertEqual(files(), before)


class DraftNotice(Base):
    def test_a_new_draft_pr_is_announced_once(self):
        t = task(status="pr_open")
        pr = {"number": 7, "state": "OPEN", "isDraft": True, "headRefOid": "abc"}
        notices = []
        with mock.patch.object(orch, "prs", return_value=[pr]), mock.patch.object(orch, "retarget"), \
                mock.patch.object(orch, "catch_up"), mock.patch.object(orch, "ci_state", return_value="passed"):
            for _ in range(2):
                o = out()
                orch.pr_phase(state(t), t, o)
                notices += o["notify"]
        self.assertEqual([n["code"] for n in notices], ["pr-open-7"])
        self.assertIn("#7", notices[0]["message"])


class SharedState(Base):
    def test_set_ticket_during_a_tick_survives_the_save(self):
        path = pathlib.Path(self.tmp.name) / "state.json"
        path.write_text(json.dumps(state(task(status="implementing"))))
        started, procs = os.path.join(self.tmp.name, "started"), []
        code = ("import argparse, pathlib, sys; sys.path.insert(0, sys.argv[1]); import orch;"
                "p = pathlib.Path(sys.argv[2]); orch.state_file = lambda: p; pathlib.Path(sys.argv[3]).touch();"
                "sys.argv = ['orch.py', 'set-ticket', 'AB-1', 'in_progress']; orch.main()")

        def tick_with_a_command_in_the_middle(st):
            procs.append(subprocess.Popen([sys.executable, "-c", code, str(SCRIPTS), str(path), started]))
            while not os.path.exists(started) and procs[0].poll() is None:
                time.sleep(0.01)
            time.sleep(0.5)  # long enough for an unlocked set-ticket to finish before the tick saves
            return out()

        def state_file():
            return path

        with mock.patch.object(orch, "state_file", state_file), \
                mock.patch.object(orch, "tick", tick_with_a_command_in_the_middle), \
                contextlib.redirect_stdout(io.StringIO()):
            orch.cmd_tick(argparse.Namespace(every=0))
        self.assertEqual(procs[0].wait(timeout=10), 0)
        self.assertEqual(json.loads(path.read_text())["tasks"]["AB-1"]["ticket"], "in_progress")


class Cost(Base):
    def test_counts_only_this_session_by_default(self):
        args = mock.Mock(repo=None, since=None, orch_session=None)
        with mock.patch.object(orch, "load", return_value={"started": 0}), \
                mock.patch.object(orch, "print_cost"), mock.patch.object(orch, "run_cost_rows") as rows, \
                mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "abc"}):
            orch.cmd_cost(args)
        self.assertEqual(rows.call_args[0][1], "abc")


if __name__ == "__main__":
    unittest.main()
