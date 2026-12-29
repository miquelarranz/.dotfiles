#!/usr/bin/env python3
"""Deterministic engine for the orchestrate skill. No LLM involved.

It launches workers and validators, reads their labels, watches PRs and CI,
wakes workers with findings, retargets stacked PRs, cleans up completed tasks
and totals the cost. It only returns to the LLM for things the LLM must do:
ticket-tracker updates and escalations to the user.

The tracker is per machine: ~/.claude/machine.json names a tracker skill (tracker-linear, tracker-jira,
tracker-none), and that skill's tracker.json says which MCP tools the orchestrator may use and what a
ticket key looks like. See skills/orchestrate/trackers.md.

Commands (run from the orchestrator's terminal; the run is bound to it. Add --run ID to pick another):
  repos [ROOT]                                  list the git repos under a folder (for matching repo names in tickets)
  init <tasks.json> [--cap N] [--base BRANCH] [--context FILE.md]   create a run; tasks may carry status/prs/ticket/url/worker_name/hold to adopt work in progress
  watch [--every SEC]                           loop until the LLM is needed; prints JSON and exits
  tick                                          one pass (same output as watch, no loop)
  status                                        table of tasks, rounds, PRs, tokens
  set-ticket KEY in_progress|in_review|done|failed:<state>   record a tracker update (set-jira is an alias)
  retry KEY "message" [--keep-rounds]           wake the worker; resets rounds (after `stuck`) unless --keep-rounds
  asked KEY "reason"                            log that you asked the user something the engine cannot see (events.jsonl)
  cost [--repo PATH] [--since EPOCH]            token totals (dollars if prices.json is filled)
  history [backfill [--refresh]]                one row per run (cost per role, rounds, friction, fixes); backfill adds past runs
  note RUN "what annoyed me"                    the user's one-line note on a run
  scorecard                                     runs in progress, cost and friction trend, latest runs (only reads)
  adopt-v1 <v1 state.json> [--out tasks.json]   convert an orchestrate (v1) run into a tasks.json for init
  revalidate KEY                                run the validator again on a task whose PR is already open (wakes the live validator, which keeps its old instructions; kill it first for a fresh session)
  envs                                          each task's own ephemeral env (created by its validator, deleted after merge)
  hold KEY "reason" | hold KEY --release        keep a merged task from going Done / being cleaned up (external condition)
  signal needs_user --note "<question>"         a validator asks the user something (through the orchestrator)
  creds list | check NAME... | set NAME=VALUE... [--stdin] | unset NAME | run -- <command>
                                                test credentials (never printed; `run` injects them as env vars)
  lock NAME [--release] [--wait MIN]            one validator at a time per ephemeral env + service
  start "<request>"                             launch the orchestrator agent in a new tab (used by the skill)
  signal impl_done|blocked|pr_open|reject       how worker/validator sessions report (labels; the engine delivers reject findings)

Env: ORCH_DRY=1 prints launches instead of running them.
"""
import argparse
import contextlib
import datetime
import fcntl
import hashlib
import json
import os, shutil
import pathlib
import re
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(HERE))
import hc_tab  # noqa: E402

DRY = bool(os.environ.get("ORCH_DRY"))
MAX_ROUNDS = 3
REMIND = 30 * 60  # how often something that waits on the user is said again
BUSY_MAX = 60 * 60  # changing activity postpones the stall notice for this long at most
STALL = 20 * 60  # seconds a worker/validator task can sit without any change before the orchestrator is woken to look
IDLE = 180  # seconds a worker must sit idle (turn finished, nothing new pushed) before it is nudged to signal
SETTLE = 180  # seconds a pushed fix must stay unchanged before the engine treats a silent worker as done
PROJECTS = pathlib.Path.home() / ".claude" / "projects"
TICKET_ORDER = {"none": 0, "in_progress": 1, "in_review": 2, "done": 3}
LIVE = ("implementing", "validating")
PARENT_OK = ("pr_open", "in_review", "merged", "completed")

LEASE = "Bash(git push --force-with-lease*)"  # rebase grant; a deny in ~/.claude/settings.json still wins, it must only match plain --force/-f
SCRIPTS = "Bash(python3 *)"  # run-checks, orch.py signal
WORKER_ALLOW = f"Bash(git *),Bash(gh pr view*),Bash(gh pr checks*),Bash(gh pr edit*),Bash(gh run *),Bash(make *),{SCRIPTS},{LEASE}"
EPHEMERAL_ALLOW = ",".join((  # ephemeral-env validation: deploy or dev-mode the service, read the cluster, send requests
    "Bash(tf env create*)", "Bash(tf env change*)",  # create the task's own env, then restore the user's current one
    "Bash(tf env deploy*)", "Bash(tf env dev*)", "Bash(tf env info*)", "Bash(tf env extend*)", "Bash(tf update*)",
    "Bash(kubectl --context dev -n * get *)", "Bash(kubectl --context dev -n * logs *)",
    "Bash(kubectl --context dev -n * rollout status *)", "Bash(kubectl --context dev -n * port-forward *)",
    "Bash(tilt *)", "Bash(curl *)", "Bash(aws ecr describe-images*)", "Bash(pkill -INT -f tf env dev*)"))
EPHEMERAL_DENY = "Bash(tf env delete*)"  # agents never delete an env: the engine does, after the PR is merged
VALIDATOR_ALLOW = f"Bash(git *),Bash(gh *),Bash(make *),{SCRIPTS},{LEASE},{EPHEMERAL_ALLOW},mcp__github__create_pull_request"
MACHINE_FILE = pathlib.Path.home() / ".claude" / "machine.json"
SKILLS_DIR = pathlib.Path.home() / ".claude" / "skills"


def load_tracker():
    """This machine's ticket tracker: ~/.claude/machine.json names a tracker skill; its tracker.json lists the MCP
    tools the orchestrator may use (`allow`, `deny`) and what a ticket key looks like (`key_pattern`).
    Anything in machine.json's "tracker" overrides the skill's defaults. No config: tracker-none (no sync)."""
    def read(path):
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            return {}
    cfg = read(MACHINE_FILE).get("tracker") or {}
    skill = cfg.get("skill") or "tracker-none"
    return {"skill": skill, **read(SKILLS_DIR / skill / "tracker.json"), **cfg}


def session_argv(argv):
    """Sessions started with `hc run` do not read the user's shell rc files, so tokens exported there (for example a
    GITHUB_TOKEN that ~/.npmrc needs to install private packages) are missing. machine.json may name a file of
    `export` lines: {"orchestrate": {"env_file": "~/.zshrc.work"}}. The session is then started through a shell that
    sources it first, so the values never appear on a command line."""
    try:
        cfg = json.loads(MACHINE_FILE.read_text()).get("orchestrate") or {}
    except (OSError, ValueError):
        cfg = {}
    env_file = os.path.expanduser(cfg.get("env_file") or "")
    if not env_file or not os.path.isfile(env_file):
        return argv
    # After sourcing, point GH_TOKEN at gh's own login: a token exported in the rc file (GITHUB_TOKEN for private npm
    # packages) would otherwise override it for `gh`, and it often lacks scopes such as read:org.
    script = ('. "$0" >/dev/null 2>&1; '
              't=$(env -u GH_TOKEN -u GITHUB_TOKEN gh auth token 2>/dev/null) && [ -n "$t" ] && export GH_TOKEN="$t"; '
              'unset t; exec "$@"')
    return ["zsh", "-c", script, env_file] + argv


TRACKER = load_tracker()
KEY_RE = re.compile(TRACKER.get("key_pattern") or r"^[A-Z][A-Z0-9]+-\d+$")
NO_TICKET = ("NOTICKET-", "NOJIRA-")  # placeholder keys for work without a ticket: never synced
TRACKER_ALLOW = "".join("," + n for n in TRACKER.get("allow", []))
TRACKER_DENY = "".join("," + n for n in TRACKER.get("deny", []))
ORCH_ALLOW = f"Bash(python3 *),Bash(git *),Bash(gh *),Bash(hc *),Bash(cat *),Bash(ls *){TRACKER_ALLOW}"
# Plain --force / -f and merging stay denied; --force-with-lease (above) is the only allowed force.
DENY = ("Bash(gh pr merge*),Bash(gh pr ready*),Bash(git push --force *),Bash(git push -f *),"
        "Bash(git push origin --delete*),Bash(git branch -D*)")
WORKER_DENY = DENY + ",Bash(gh pr create*)"
VALIDATOR_DENY = DENY + ",Edit,Write,NotebookEdit," + EPHEMERAL_DENY
ORCH_DENY = DENY + ",Edit,Write,NotebookEdit" + TRACKER_DENY


# ---------------------------------------------------------------- helpers
def sh(args, cwd=None, input=None):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, input=input)


def out_json(r):
    try:
        return json.loads(r.stdout)
    except Exception:
        return None


def repo_root(start=None):
    r = sh(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=start)
    if r.returncode:
        sys.exit("not inside a git repo")
    return str(pathlib.Path(r.stdout.strip()).parent)


# ORCH_STATE_DIR points tests at a throwaway folder so they never touch real runs, locks or credentials
STATE_ROOT = pathlib.Path(os.environ.get("ORCH_STATE_DIR") or pathlib.Path.home() / ".local" / "state" / "orchestrate") / "runs"
RUN_ARG = None


def orch_dir(repo):
    """Legacy location: runs started inside one repo live in <repo>/.git/orchestrate2 (name kept on purpose)."""
    return pathlib.Path(repo) / ".git" / "orchestrate2"


def state_file():
    """Which run? --run / $ORCH_RUN, else the run bound to this terminal (the orchestrator's own), else the
    legacy per-repo run of the repo you are standing in."""
    run = RUN_ARG or os.environ.get("ORCH_RUN")
    if run:
        p = STATE_ROOT / run / "state.json"
        if not p.exists():
            sys.exit(f"no run {run}")
        return p
    term = os.environ.get("HC_TERMINAL_ID")
    bind = STATE_ROOT / "by-terminal" / term if term else None
    if bind and bind.exists():
        p = STATE_ROOT / bind.read_text().strip() / "state.json"
        if p.exists():
            return p
    r = sh(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"])
    if r.returncode == 0:
        d = orch_dir(pathlib.Path(r.stdout.strip()).parent)
        if (d / "latest").exists():
            return d / (d / "latest").read_text().strip() / "state.json"
    sys.exit("no run found for this terminal: run `orch.py init` first (or pass --run <id>)")


def load():
    return read_state(state_file())


def read_state(p):
    st = json.loads(p.read_text())
    st["_file"] = str(p)
    for t in st.get("tasks", {}).values():  # runs saved before trackers were generic used jira_* fields
        for old, new in (("jira", "ticket"), ("jira_enabled", "ticket_enabled"), ("jira_failed", "ticket_failed")):
            if old in t and new not in t:
                t[new] = t.pop(old)
    return st


def save(st):
    p = pathlib.Path(st["_file"])
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: v for k, v in st.items() if k != "_file"}, indent=1))
    tmp.replace(p)


@contextlib.contextmanager
def state_lock():
    """Held from load() to save(), so a command run beside a watch cannot lose its change. Not reentrant."""
    with open(pathlib.Path(state_file()).with_suffix(".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def slug(path):
    return re.sub(r"[/.]", "-", str(path))


def trepo(st, t):
    """The task's repo checkout (runs from before multi-repo support have one repo for everything)."""
    return t.get("repo") or st["repo"]


def base_of(st, t):
    return (st.get("bases") or {}).get(trepo(st, t)) or st.get("base", "main")


def wt_path(st, t):
    return f"{trepo(st, t)}/.claude/worktrees/{t['key']}"


def num(key):
    """The numeric part of a ticket key (TU-51204 -> 51204): the only part that matters when reading tabs."""
    m = re.findall(r"\d+", key)
    return m[-1] if m else key.lower()


STOP = {"a", "an", "the", "to", "for", "of", "in", "on", "and", "with", "via", "from", "into"}


def slug_words(t):
    """Up to 3 lowercase words describing the task: the orchestrator's `label`, else the title without filler."""
    base = t.get("label") or ""
    if base:
        words = [w for w in re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-").split("-") if w]
    else:
        words = re.findall(r"[a-z0-9]+", (t.get("title") or "").lower())
        words = [w for w in words if w not in STOP] or words
    if t.get("sub"):  # one ticket in several repos: the repo name leads, so the tabs are told apart
        words = [t["sub"]] + words[:2]
    return words[:3]


def tab_label(t):
    """Tab name: the ticket number, an underscore, then 3 words of the task, dash-separated.
    e.g. 'add acceptance tests' + TU-51204 -> '51204_add-acceptance-tests'."""
    slug = "-".join(slug_words(t))
    return f"{num(t['key'])}_{slug}" if slug else num(t["key"])


ROLE_CODE = {"worker": "w", "validator": "v"}  # short role suffix in terminal names; add new roles here


def tname(t, role):
    """Terminal name (what the sidebar shows): <number>_<task words>_<role code>, e.g. 51204_add-acceptance-tests_w.
    hc limits names to 32 chars of a-z 0-9 - _, so whole words are dropped from the end of the slug until it
    fits. If a live terminal already has the name (same number in two projects) the full lowercase key is used
    instead of the number."""
    key, name = t["key"], None
    code = ROLE_CODE.get(role, role)
    room = max(len(c) for c in list(ROLE_CODE.values()) + [code])
    for n in (num(key), key.lower()):
        budget = 32 - len(n) - 2 - room
        words = []
        for w in slug_words(t):
            if len("-".join(words + [w])) <= budget:
                words.append(w)
            else:
                break
        slug = "-".join(words)
        name = f"{n}_{slug}_{code}" if slug else f"{n}_{code}"
        if hc_get(name) is None:
            return name
    return name


def wname(t):
    """Worker terminal name; adopted tasks keep the name their old session already has."""
    return t.get("worker_name") or f"{t['key'].lower()}-w"  # legacy name of tasks launched before explicit roles


def vname(t):
    return t.get("validator_name") or f"{t['key'].lower()}-v"


# ---------------------------------------------------------------- hc
def hc_get(name):
    r = sh(["hc", "get", name, "--json"])
    return out_json(r) if r.returncode == 0 else None


def hc_live():
    r = sh(["hc", "ls", "--json"])
    d = out_json(r) or {}
    return {t["name"]: t for t in d.get("terminals", []) if t.get("name")}


def hc_labels(name):
    d = hc_get(name)
    return (d or {}).get("labels", {}) or {}


def hc_label(name, **kv):
    if DRY:
        return True
    return sh(["hc", "label", name] + [f"{k}={v}" for k, v in kv.items()]).returncode == 0


def hc_send(name, text):
    if DRY:
        print(f"DRY hc send {name}: {text[:100]!r}")
        return
    return sh(["hc", "send", name, text]).returncode == 0


def hc_start(st, name, cwd, argv, tab_label, beside=None):
    """Start a terminal, show it as a tab (or as a second pane next to `beside`), wait until Claude is ready.
    Returns address."""
    cmd = ["hc", "run", "--bg", "--json", "--name", name, "--cwd", cwd,
           "--outlive-parent", "--no-notify"] + session_argv(argv)
    if DRY:
        print("DRY " + " ".join(cmd))
        return "tDRY"
    r = sh(cmd)
    d = out_json(r)
    if r.returncode or not d:
        raise RuntimeError(f"hc run failed: {r.stderr.strip() or r.stdout.strip()}")
    addr = d["address"]
    try:
        if beside:
            try:
                hc_tab.add_pane(addr, beside)
            except BaseException:  # the worker's tab is gone: fall back to a tab of its own
                hc_tab.add(addr, tab_label, st["anchor"])
        else:
            hc_tab.add(addr, tab_label, st["anchor"])
    except BaseException as e:  # tab is cosmetic; the session still runs
        print(f"warning: could not show {name}: {e}", file=sys.stderr)
    sh(["hc", "wait", name, "--timeout", "60"])
    return addr


def hc_stop(name):
    """Close tab, end and remove the terminal."""
    d = hc_get(name)
    if not d:
        return
    if DRY:
        print(f"DRY stop {name}")
        return
    try:
        hc_tab.remove(d["address"])
    except BaseException as e:
        print(f"warning: could not remove tab for {name}: {e}", file=sys.stderr)
    sh(["hc", "kill", name])
    sh(["hc", "rm", name])


# ---------------------------------------------------------------- github
def prs(st, t):
    r = sh(["gh", "pr", "list", "--state", "all", "--search", f"{t['key']} in:title",
            "--json", "number,title,state,isDraft,baseRefName,headRefName,headRefOid,url,statusCheckRollup",
            "--limit", "20"], cwd=trepo(st, t))
    data = out_json(r)
    if not isinstance(data, list):
        return []
    return [p for p in data if t["key"].lower() in p["headRefName"].lower()
            or t["key"].lower() in (p.get("title") or "").lower()]


def ci_state(pr, ignore=()):
    checks = [c for c in (pr.get("statusCheckRollup") or [])
              if not any(i.lower() in (c.get("name") or c.get("context") or "").lower() for i in ignore)]
    if not checks:
        return "none"
    pend = False
    for c in checks:
        res = (c.get("conclusion") or c.get("state") or "").upper()
        if res in ("FAILURE", "TIMED_OUT", "CANCELLED", "ERROR", "STARTUP_FAILURE", "ACTION_REQUIRED"):
            return "failed"
        if c.get("status", "COMPLETED").upper() != "COMPLETED" or res in ("PENDING", "EXPECTED", ""):
            pend = True
    return "pending" if pend else "passed"


def failing_logs(st, t):
    repo = trepo(st, t)
    r = sh(["gh", "run", "list", "--branch", t["branch"], "--status", "failure", "--limit", "1",
            "--json", "databaseId"], cwd=repo)
    d = out_json(r) or []
    if not d:
        return "(no failed run found; run `gh pr checks` to see what failed)"
    log = sh(["gh", "run", "view", str(d[0]["databaseId"]), "--log-failed"], cwd=repo).stdout
    return "\n".join(log.splitlines()[-60:])


# ---------------------------------------------------------------- prompts
def ticket_block(t):
    url = f"\nLink: {t['url']}" if t.get("url") else ""
    return f"Ticket {t['key']}: {t['title']}{url}\n\n{t.get('description', '').strip()}"


def launch_worker(st, t, base, stacked):
    key, repo = t["key"], trepo(st, t)
    name = t.get("worker_name") or tname(t, "worker")
    t["worker_name"] = name
    if stacked:
        sh(["git", "fetch", "origin", base], cwd=repo)
        t["fork_point"] = sh(["git", "rev-parse", f"origin/{base}"], cwd=repo).stdout.strip()
        t["stacked_on"] = base
    argv = ["claude", "--worktree", key, "--permission-mode", "auto", "--add-dir", repo,
            "--agent", "worker",
            "--allowedTools", WORKER_ALLOW, "--disallowedTools", WORKER_DENY]
    hc_start(st, name, repo, argv, tab_label(t))
    t["woken_at"], t["nudged"] = time.time(), False
    hc_label(name, role="worker", task=key, state="working", round=t["round"])
    hc_send(name, worker_brief(t, name, base, stacked))
    t["base"] = base
    t["unstarted"], t["rebriefed"] = True, False


def worker_brief(t, name, base, stacked):
    return (f"{ticket_block(t)}\n\nBranch (rename your worktree branch to this): {t['branch']}\n"
            f"Base: origin/{base}{' (a parent task branch: stacked)' if stacked else ''}\n"
            f"Your terminal name: {name}\nStart now.")


def check_started(st, t, out, role="worker"):
    """A brief sent before the session could take input can be lost, or left unsubmitted in the input box, and the
    session sits at turn 0. Press Enter first; then send the brief again; then tell the orchestrator."""
    pre = "" if role == "worker" else "validator_"
    name = wname(t) if role == "worker" else vname(t)
    d = hc_get(name) if t.get(pre + "unstarted") else None
    if not d:
        return
    status = (d.get("status") or {}).get("state")
    if d.get("turn") or status == "working":
        t[pre + "unstarted"] = False
    elif status == "idle" and time.time() - t.get(pre + "woken_at", 0) >= IDLE:
        tries = int(t.get(pre + "rebriefed") or 0)
        if tries < 2:
            brief = "" if tries == 0 else (worker_brief(t, name, t["base"], t.get("stacked_on") == t["base"])
                                           if role == "worker" else t["validator_brief"])
            hc_send(name, brief)  # an empty message only presses Enter
            t[pre + "rebriefed"], t[pre + "woken_at"] = tries + 1, time.time()
        else:
            code = "brief-lost" if role == "worker" else "validator-brief-lost"
            notify(out, t, code, f"The {role} of {t['key']} has not started although I pressed Enter and sent its brief again. "
                   f"Look at `hc read {name}`.")


def remote_head(st, t):
    """The pushed head of the task's branch ('' if unknown). The truth about what a worker handed over."""
    if DRY:
        return ""
    r = sh(["git", "ls-remote", "origin", f"refs/heads/{t['branch']}"], cwd=wt_path(st, t))
    return r.stdout.split()[0] if r.returncode == 0 and r.stdout.strip() else ""


def push_settled(st, t):
    """True when the worker pushed something new since its last hand-off and has not pushed again for SETTLE
    seconds. Backs up the `impl_done` label, which a worker can forget or a late reject can overwrite."""
    h = remote_head(st, t)
    if not h or h == t.get("handed_sha"):
        t.pop("head_seen", None)
        return False
    seen = t.get("head_seen")
    if not seen or seen[0] != h:
        t["head_seen"] = [h, time.time()]
        return False
    return time.time() - seen[1] >= SETTLE


def worker_idle(name, since):
    """True if the agent's turn ended (`done`) at least IDLE seconds ago and it was last woken longer ago than that."""
    d = hc_get(name) or {}
    ms = d.get("status_ms")
    if DRY or (d.get("status") or {}).get("state") != "done" or not ms:
        return False
    now = time.time()
    return now - ms / 1000 >= IDLE and now - (since or 0) >= IDLE


def findings_file(worker):
    return STATE_ROOT / "findings" / f"{worker}.txt"


def launch_validator(st, t, out=None, extra=""):
    key = t["key"]
    name = t.get("validator_name") or tname(t, "validator")
    t["validator_name"] = name
    worker = wname(t)
    t["handed_sha"] = remote_head(st, t) or t.get("handed_sha")
    t.pop("head_seen", None)
    if t.get("stacked_on") and not t.get("retargeted"):  # parent merged meanwhile: retarget and rebase before validating
        sent = retarget(st, t, out if out is not None else {"notify": []})
        if t.get("retargeted"):
            t["base"] = base_of(st, t)
        if sent:
            return  # the worker has the branch again: validate once it hands over
    if name in hc_live():  # validators stay alive until the task completes: wake it for the next round
        hc_label(name, state="working", round=t["round"])
        t["validator_unstarted"] = False  # as for the worker: a resend would replace this message with the first brief
        existing = f" The PR already exists ({t['prs']}): do not open another." if t.get("prs") else ""
        hc_send(name, f"[orchestrator] The worker pushed a new commit for {key} (round {t['round']}/{MAX_ROUNDS}). "
                      f"Re-validate from scratch: re-run every check and scenario, do not rely on earlier results, "
                      f"and confirm each finding you raised before is fixed.{existing}{extra} "
                      "Give your verdict the usual way.")
        return
    argv = ["claude", "--permission-mode", "auto", "--add-dir", trepo(st, t),
            "--agent", "validator",
            "--allowedTools", VALIDATOR_ALLOW, "--disallowedTools", VALIDATOR_DENY]
    w = hc_get(worker)
    hc_start(st, name, wt_path(st, t), argv, tab_label(t), beside=(w or {}).get("address"))
    hc_label(name, role="validator", task=key, state="working", round=t["round"])
    existing = f" A PR already exists ({t['prs']}): do not open another, just report." if t.get("prs") else ""
    t["validator_brief"] = (f"{ticket_block(t)}\n\nBranch: {t['branch']}  Base: origin/{t['base']}\n"
                  f"Worker terminal: {worker}   Your terminal: {name}   Round: {t['round']}/{MAX_ROUNDS}.{existing}\n"
                  f"{extra.strip()}\nStart now.")
    hc_send(name, t["validator_brief"])
    t["validator_unstarted"], t["validator_rebriefed"], t["validator_woken_at"] = True, False, time.time()


SIGNAL = "python3 ~/.claude/skills/orchestrate/scripts/orch.py signal impl_done"


def wake_worker(st, t, text):
    """Send text to the task's worker. If its session is gone (restart, adopted run), start a new
    worker in the existing worktree first, so wake-ups never get lost."""
    name = wname(t)
    text = f"{text}\n(When fixed and pushed, run: {SIGNAL})"
    if name not in hc_live() and not DRY:
        wt = wt_path(st, t)
        if not os.path.isdir(wt):
            raise RuntimeError(f"worker {name} is gone and {wt} does not exist")
        argv = ["claude", "--permission-mode", "auto", "--add-dir", trepo(st, t), "--agent", "worker",
                "--allowedTools", WORKER_ALLOW, "--disallowedTools", WORKER_DENY]
        hc_start(st, name, wt, argv, tab_label(t))
        text = (f"{ticket_block(t)}\n\nThis is a continuation: branch {t['branch']} already exists in this worktree "
                f"(base origin/{t.get('base', base_of(st, t))}). Do NOT reset or rename it. Your terminal name: {name}.\n\n{text}")
    t["handed_sha"] = remote_head(st, t) or t.get("handed_sha")  # what the worker starts from; a new push means a fix
    t.pop("head_seen", None)
    t["woken_at"], t["nudged"] = time.time(), False
    hc_label(name, role="worker", task=t["key"], state="fixing", round=t["round"])
    t["unstarted"] = False  # from here on a resend would replace these instructions with the first brief
    if not hc_send(name, text):
        raise RuntimeError(f"could not send to worker {name}")


# ---------------------------------------------------------------- friction log
# Every time the run needs the user, stalls or retries is appended to events.jsonl next to state.json, so it can be
# counted later. The state forgets (a retry clears `notified` and `round`); this file is only ever appended to.
NEEDS_USER = ("human-review-", "review-cap-", "pr-closed", "cleanup-blocked", "env-is-current")
STALLS = ("brief-lost", "validator-brief-lost", "worker-gone", "validator-gone")


def record(out, t, kind, code, reason):
    """Note an event of task `t`; flush_events writes it."""
    out.setdefault("events", []).append({
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "task": t.get("id") or t["key"], "type": kind,
        "code": code, "reason": reason, "status": t.get("status"), "round": t.get("round", 0)})


def flush_events(st, out):
    events = out.pop("events", [])
    if not events or not st.get("_file"):
        return
    try:
        with open(pathlib.Path(st["_file"]).parent / "events.jsonl", "a") as f:
            f.write("".join(json.dumps(e) + "\n" for e in events))
    except OSError as e:  # the log is bookkeeping: losing a line must not stop the run
        print(f"warning: could not write the event log: {e}", file=sys.stderr)


# ---------------------------------------------------------------- engine
def notify(out, t, code, msg, log=True):
    seen = t.setdefault("notified", [])
    if code in seen:
        return
    seen.append(code)
    out["notify"].append({"key": t.get("id") or t["key"], "code": code, "message": msg})
    if log and not code.startswith("stalled-"):  # watch_stall logs a stall once, not at every repeated notice
        kind = "needs_user" if code.startswith(NEEDS_USER) else "stall" if code.startswith(STALLS) else "problem"
        record(out, t, kind, code, msg)


def remind(out, t, code, msg):
    """Something only the user can unblock: say it now, then again every REMIND seconds until it is answered."""
    t.setdefault("asking", []).append(code)
    if code not in t.setdefault("waiting", {}):  # a new question; the reminders about it are not logged
        record(out, t, "needs_user", code, msg)
    since = t["waiting"].setdefault(code, time.time())
    n = int((time.time() - since) // REMIND)
    if n:
        notify(out, t, f"{code}-r{n}", f"Still waiting on you ({n * REMIND // 60} min). {msg}", log=False)
    else:
        notify(out, t, code, msg, log=False)


def forget_answered(t):
    """Drop reminders that were not asked again on this pass, so the same question can be raised again later."""
    asking = t.pop("asking", [])
    for code in [c for c in t.get("waiting", {}) if c not in asking]:
        del t["waiting"][code]
        t["notified"] = [c for c in t.get("notified", []) if c != code and not c.startswith(f"{code}-r")]


def want_ticket(st, out, t, to):
    """Ask for a tracker transition. A ticket can span several repos (several tasks): it goes to In Review only when
    all its tasks are in review, and to Done only when all of them are merged and none is on hold."""
    if not t.get("ticket_enabled", True):
        return
    sib = [x for x in st["tasks"].values() if x["key"] == t["key"]]
    if to == "in_review" and not all(x["status"] in ("in_review", "merged", "completed") for x in sib):
        return
    if to == "done" and (not all(x["status"] in ("merged", "completed") for x in sib) or any(x.get("hold") for x in sib)):
        return
    if TICKET_ORDER.get(t["ticket"], 0) >= TICKET_ORDER[to] or t.get("ticket_failed", {}).get(to):
        return
    if any(j["key"] == t["key"] and j["to"] == to for j in out["ticket"]):
        return
    out["ticket"].append({"key": t["key"], "to": to, "assign": to == "in_progress"})


def stuck(out, t, why):
    t["status"] = "stuck"
    t["stuck_why"] = (f"{t['key']}: {why} (after {t['round']} failed rounds). "
                      f"Use `orch.py retry {t.get('id') or t['key']} \"<guidance>\"` to continue.")
    remind(out, t, f"stuck-{t['round']}", t["stuck_why"])


def parent_state(st, t):
    """-> (ready, base, stacked). Stacks on the single unmerged parent of the same repo; a parent in another
    repo, or a task marked wait_for_merge, must be merged first. Waits if more than one parent is unmerged."""
    unmerged, base = [], base_of(st, t)
    for p in t["parents"]:
        ps = st["tasks"][p]
        if ps["status"] not in PARENT_OK:
            return False, None, False
        merged = ps["status"] in ("merged", "completed")
        if (t.get("wait_for_merge") or trepo(st, ps) != trepo(st, t)) and not merged:
            return False, None, False
        if not merged:
            unmerged.append(ps)
    if len(unmerged) > 1:
        return False, None, False
    if unmerged:
        return True, unmerged[0]["branch"], True
    return True, base, False


def send_rebase(st, t, out, base, base_sha, command):
    """A rebase conflicted: have the task's worker resolve it. Sent once per base commit (catch_up tells the user if
    the branch is still behind that commit afterwards). The round count is kept."""
    wake_worker(st, t, f"[orchestrator] {t['key']} conflicts with {base}. {command} Use the rebase-and-push skill, "
                       f"keep both behaviours, run the checks, push and signal impl_done.")
    t["catchup_base"] = t["rebase_sent"] = base_sha
    t["status"] = "implementing"
    record(out, t, "retry", "rebase-conflict", f"Sent the worker to rebase onto {base}")


def retarget(st, t, out):
    """Parent merged: point the child's PR at the base and rebase it onto it. True when the rebase conflicted and
    the worker was sent to do it."""
    if not t.get("stacked_on") or t.get("retargeted"):
        return
    # the parent it is stacked on is the one whose branch it was forked from (not necessarily the first parent)
    parent = next((st["tasks"][k] for k in t["parents"] if k in st["tasks"] and st["tasks"][k].get("branch") == t["stacked_on"]), None)
    if not parent or parent["status"] not in ("merged", "completed"):
        return
    repo, wt, base = trepo(st, t), wt_path(st, t), base_of(st, t)
    for n in t.get("prs", []):
        sh(["gh", "pr", "edit", str(n), "--base", base], cwd=repo)
    sh(["git", "fetch", "origin"], cwd=wt)
    remote = sh(["git", "rev-parse", f"origin/{t['branch']}"], cwd=wt).stdout.strip()
    head = sh(["git", "rev-parse", "HEAD"], cwd=wt).stdout.strip()
    if head != remote or sh(["git", "status", "--porcelain", "--untracked-files=no"], cwd=wt).stdout.strip():
        notify(out, t, f"retarget-waiting-{remote[:7]}", f"{t['key']}: its parent merged, but the worktree has local or "
               f"unpushed work, so I have not rebased it onto {base} yet.")
        return
    r = sh(["git", "rebase", "--onto", f"origin/{base}", t["fork_point"]], cwd=wt)
    if r.returncode:
        sh(["git", "rebase", "--abort"], cwd=wt)
        base_sha = sh(["git", "rev-parse", f"origin/{base}"], cwd=wt).stdout.strip()
        send_rebase(st, t, out, base, base_sha, f"Your parent's PR was merged and the PR now targets {base}: move only "
                    f"your own commits with `git rebase --onto origin/{base} {t['fork_point']}`.")
        t["retargeted"] = True
        return True
    push = sh(["git", "push", f"--force-with-lease={t['branch']}:{remote}", "origin", t["branch"]], cwd=wt)
    if push.returncode:
        sh(["git", "reset", "--keep", head], cwd=wt)  # undo the rebase, so the next pass can start over
        notify(out, t, f"retarget-push-failed-{remote[:7]}", f"{t['key']} was rebased onto {base} but the push failed: "
               f"{push.stderr.strip()[-200:]}")
        return
    t["retargeted"] = True


CATCHUP_EVERY = 300        # seconds between looks at whether a PR branch fell behind its base


def catch_up(st, t, out, pr):
    """The PR's base moved (another PR merged): rebase the branch onto it and push, so the PR stays mergeable.
    Only for an idle task (pr_open / in_review) that is not waiting on a parent, with a clean worktree and nothing
    unpushed. A clean rebase is pushed with --force-with-lease pinned to the sha we fetched; a conflict is never
    pushed: the user is told once per base commit."""
    if t.get("stacked_on") and not t.get("retargeted"):
        return                              # still stacked on an unmerged parent: its branch may be rebased under us
    now = time.time()
    if now - t.get("catchup_at", 0) < CATCHUP_EVERY:
        return
    t["catchup_at"] = now
    wt, base, br = wt_path(st, t), pr.get("baseRefName") or base_of(st, t), t["branch"]
    if not os.path.isdir(wt):
        return
    sh(["git", "fetch", "origin", base, br], cwd=wt)
    base_sha = sh(["git", "rev-parse", f"origin/{base}"], cwd=wt).stdout.strip()
    remote = sh(["git", "rev-parse", f"origin/{br}"], cwd=wt).stdout.strip()
    if not base_sha or not remote:
        return
    if t.get("catchup_base") == base_sha:
        if t.get("rebase_sent") == base_sha and \
                sh(["git", "merge-base", "--is-ancestor", f"origin/{base}", f"origin/{br}"], cwd=wt).returncode:
            notify(out, t, f"behind-conflict-{base_sha[:7]}",
                   f"{t['key']} still conflicts with {base} after its worker was sent to rebase it. "
                   f"Read why with `hc read {wname(t)}`, then `retry` with guidance.")
        return
    if sh(["git", "merge-base", "--is-ancestor", f"origin/{base}", "HEAD"], cwd=wt).returncode == 0:
        t["catchup_base"] = base_sha
        return                              # not behind
    if sh(["git", "status", "--porcelain"], cwd=wt).stdout.strip() or \
            sh(["git", "rev-parse", "HEAD"], cwd=wt).stdout.strip() != remote:
        return                              # someone has local or unpushed work here: leave it, look again later
    t["catchup_base"] = base_sha
    r = sh(["git", "rebase", f"origin/{base}"], cwd=wt)
    if r.returncode:
        sh(["git", "rebase", "--abort"], cwd=wt)
        send_rebase(st, t, out, base, base_sha, f"Rebase it onto origin/{base}.")
        return
    push = sh(["git", "push", f"--force-with-lease={br}:{remote}", "origin", br], cwd=wt)
    if push.returncode:
        notify(out, t, f"behind-push-failed-{base_sha[:7]}", f"{t['key']} was rebased onto {base} but the push failed: "
               f"{push.stderr.strip()[-200:]}")


REVIEW_ROUNDS = 2          # review rounds handled automatically per PR; more comments than that go to the user
REVIEW_EVERY = 120         # seconds between looks at a PR's review comments


def gh_list(repo_dir, path):
    """All items of a paginated GitHub API list, as a python list (empty on error)."""
    r = sh(["gh", "api", path, "--paginate", "--jq", ".[]"], cwd=repo_dir)
    out = []
    for line in r.stdout.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def nonblocking_note(body):
    """Does the review's summary carry a note of its own ("one non-blocking note: ...")? Deliberately narrow:
    summaries often list descriptive bullets, so only the reviewer's own severity words count."""
    t = re.sub(r"\bno (?:other |further |more )?(?:non-?blocking|blocking)(?: issues?| notes?| concerns?)?", "", (body or "").lower())
    return bool(re.search(r"non-?blocking|\bblocking\b|\bnits?\b|\bsuggest", t))


def review_phase(st, t, out, pr):
    """Claude's CI review of a ready PR. Its comments go to the worker (it fixes or answers each one, once); other
    people's comments only notify the user; after REVIEW_ROUNDS rounds, new comments notify the user too."""
    r = t.setdefault("review", {"seen": [], "rounds": 0, "summary": "", "humans": [], "checked": 0})
    if time.time() - r["checked"] < REVIEW_EVERY:
        return
    first_look, r["checked"] = not r["checked"], time.time()
    checks = [c for c in (pr.get("statusCheckRollup") or [])
              if "claude" in (c.get("workflowName") or "").lower() or (c.get("name") or "").lower() == "review"]
    if any(c.get("status", "COMPLETED").upper() != "COMPLETED" for c in checks):
        return  # the review is still running (a new push cancels and restarts it)
    repo = trepo(st, t)
    if not st.get("me"):
        st["me"] = sh(["gh", "api", "user", "--jq", ".login"]).stdout.strip()
    if not t.get("slug"):
        t["slug"] = sh(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"], cwd=repo).stdout.strip()
    n, bots, me = pr["number"], st.get("review_bots") or ["claude[bot]"], st["me"]
    inline = gh_list(repo, f"repos/{t['slug']}/pulls/{n}/comments")
    issue = gh_list(repo, f"repos/{t['slug']}/issues/{n}/comments")
    answered = {c.get("in_reply_to_id") for c in inline if c.get("in_reply_to_id")}
    new_bot = [c for c in inline if c["user"]["login"] in bots and not c.get("in_reply_to_id") and c.get("line")
               and c["id"] not in r["seen"] and c["id"] not in answered]
    summaries = [c for c in issue if c["user"]["login"] in bots]
    summary = summaries[-1]["body"] if summaries else ""
    shash = hashlib.sha1(summary.encode()).hexdigest()[:12]
    note = summary if (summary and shash != r["summary"] and nonblocking_note(summary)) else ""
    humans = [c for c in inline + issue if c["user"]["type"] != "Bot" and c["user"]["login"] != me and c["id"] not in r["humans"]]
    if humans and first_look:  # what was already there when we started watching is not news
        r["humans"] += [c["id"] for c in humans]
        humans = []
    if humans:  # someone else's review comments are for the user, never the worker
        r["humans"] += [c["id"] for c in humans]
        who = ", ".join(sorted({c["user"]["login"] for c in humans}))
        notify(out, t, f"human-review-{max(c['id'] for c in humans)}",
               f"{t['id']}: {len(humans)} new comment(s) from {who} on PR #{n}: {pr.get('url', '')}. These are yours; I do not act on them.")
    if not (new_bot or note):
        r["summary"] = shash
        return
    r["seen"] += [c["id"] for c in new_bot]
    r["summary"] = shash
    if r["rounds"] >= REVIEW_ROUNDS:
        notify(out, t, f"review-cap-{pr['headRefOid'][:7]}",
               f"{t['id']}: Claude's review left new comments on PR #{n} after {REVIEW_ROUNDS} automatic review rounds, "
               f"so I stopped. Please have a look: {pr.get('url', '')}")
        return
    r["rounds"] += 1
    items = "\n\n".join(f"- comment id {c['id']} on `{c['path']}:{c['line']}`:\n{c['body'][:1500]}" for c in new_bot[:12])
    text = (f"[orchestrator] Claude's CI review left feedback on PR #{n} (review round {r['rounds']}/{REVIEW_ROUNDS}). "
            f"You handle Claude's comments; any person's comments are the user's, never touch them.\n"
            f"For each comment decide whether it is right and in scope for this ticket. If it is, fix it (small and focused). If it is "
            f"wrong, out of scope or already handled, change nothing for it. Reply ONCE to each inline comment, saying what you changed or "
            f"why you did not: `python3 ~/.claude/skills/review-comments/scripts/reply_review.py {n} <comment id> --text \"...\"` "
            f"(it posts as the user, marked as automated, and only works on Claude's comments). If a comment is only about the PR "
            f"description, update it with `gh pr edit` and keep everything between the validation markers untouched. If you are unsure "
            f"whether to apply something, do not guess: `python3 ~/.claude/skills/orchestrate/scripts/orch.py signal needs_user --note \"...\"` and stop.\n"
            f"When done: if you changed code, commit and push, then `... signal impl_done` (the validator re-checks); if you changed "
            f"nothing, `... signal review_handled`.\n\n"
            + (f"Inline comments:\n{items}\n\n" if items else "")
            + (f"Note from the review summary:\n{note[:1500]}" if note else ""))
    t["status"] = "implementing"
    wake_worker(st, t, text)


def pr_phase(st, t, out):
    pl = prs(st, t)
    if not pl:
        return
    t["prs"] = [p["number"] for p in pl]
    open_ = [p for p in pl if p["state"] == "OPEN"]
    merged = [p for p in pl if p["state"] == "MERGED"]
    if not open_ and merged:
        t["status"] = "merged"
        want_ticket(st, out, t, "done")
        return
    if not open_ and not merged:
        notify(out, t, "pr-closed", f"All PRs of {t['key']} were closed without merging.")
        return
    if any(not p["isDraft"] for p in open_):
        if t["status"] == "pr_open":
            t["status"] = "in_review"
        want_ticket(st, out, t, "in_review")
    if t["status"] in ("pr_open", "in_review"):
        if not retarget(st, t, out):
            catch_up(st, t, out, open_[0])
    for p in open_:
        if ci_state(p, st.get("ignore_checks", [])) == "failed" and p["headRefOid"] != t.get("ci_handled") and t["status"] in ("pr_open", "in_review"):
            t["ci_handled"] = p["headRefOid"]
            t["round"] += 1
            if t["round"] >= MAX_ROUNDS:
                stuck(out, t, "CI keeps failing")
                return
            t["status"] = "implementing"
            wake_worker(st, t, f"[orchestrator] CI failed on PR #{p['number']}. Fix it, commit and push. "
                           f"Failing log:\n{failing_logs(st, t)}")
            record(out, t, "retry", "ci", f"CI failed on PR #{p['number']}")
            return
    ready = [p for p in open_ if not p["isDraft"]]
    if ready and t["status"] == "in_review":
        review_phase(st, t, out, ready[0])
    if t["status"] == "pr_open":
        for p in open_:
            notify(out, t, f"pr-open-{p['number']}",
                   f"Draft PR #{p['number']} of {t['key']} is open and waits for the user to review it.", log=False)


def tick(st):
    out = {"ticket": [], "notify": [], "finished": False}
    tasks = st["tasks"]
    live = hc_live()
    running = sum(1 for t in tasks.values() if t["status"] in LIVE)
    for key, t in tasks.items():
        try:
            s = t["status"]
            if s == "pending":
                ok, base, stacked = parent_state(st, t)
                if ok and running < st["cap"]:
                    launch_worker(st, t, base, stacked)
                    t["status"] = "implementing"
                    running += 1
                    want_ticket(st, out, t, "in_progress")
            elif s == "implementing":
                w = wname(t)
                check_started(st, t, out)
                wl = hc_labels(w)
                if wl.get("state") not in ("impl_done", "blocked", "needs_user", "review_handled") and push_settled(st, t):
                    hc_label(w, state="impl_done")  # worker pushed and went quiet without signalling (or the label was overwritten)
                    wl["state"] = "impl_done"
                extra = ""
                if wl.get("state") not in ("impl_done", "blocked", "needs_user", "review_handled") and worker_idle(w, t.get("woken_at")):
                    # The worker ended its turn without signalling and pushed nothing new (a disputed finding, or it forgot).
                    if not t.get("nudged"):
                        t["nudged"] = True
                        hc_send(w, f"[orchestrator] You finished without signalling. If your fix is pushed, run: {SIGNAL}. "
                                   f"If you disagree with a finding, say why in your reply and still run it. "
                                   f"If you cannot proceed, run: python3 ~/.claude/skills/orchestrate/scripts/orch.py signal blocked")
                        t["woken_at"] = time.time()
                    else:  # nudged and idle again: hand over, the validator judges what the worker argued
                        hc_label(w, state="impl_done")
                        wl["state"] = "impl_done"
                        extra = (f" The worker made no new commit after your findings: it may disagree with some of them. "
                                 f"Read its reply with `hc read {w}` and judge it on the merits.")
                if wl.get("state") == "impl_done":
                    t["status"] = "validating"
                    launch_validator(st, t, out, extra=extra)
                elif wl.get("state") == "review_handled":  # answered the review without changing code: back to waiting
                    t["status"] = "in_review"
                    hc_label(w, state="idle")
                elif wl.get("state") == "needs_user":
                    remind(out, t, f"needs-user-{wl.get('ask', '0')}",
                           f"The worker of {key} needs your input: {wl.get('note', '')} (more context: `hc read {w}`). "
                           f"Ask the user, then wake it with the answer: `hc label {w} state=working` and "
                           f"`hc send {w} \"[orchestrator] <answer>\"`.")
                elif w not in live and not DRY:
                    notify(out, t, "worker-gone", f"The worker terminal for {key} is gone without finishing.")
                elif wl.get("state") == "blocked":
                    remind(out, t, f"blocked-{t['round']}", f"The worker of {key} reported it is blocked: read why with `hc read {w}`.")
                want_ticket(st, out, t, "in_progress")
                watch_stall(st, t, out)
            elif s == "validating":
                v = vname(t)
                check_started(st, t, out, "validator")
                labels = hc_labels(v)
                state = labels.get("state")
                if state in ("pr_open", "rejected"):
                    trim_scratch(v)  # its installs are not needed until the next round, and /tmp is small
                if labels.get("env"):
                    t["env"] = labels["env"]  # the task's own ephemeral env, created by its validator
                if state == "needs_creds":
                    remind(out, t, f"needs-creds-{labels.get('ask', '0')}",
                           f"The validator of {key} needs test credentials: {labels.get('note', '')}. "
                           f"Ask the user, store them with `orch.py creds set --stdin`, then wake it: "
                           f"`hc label {v} state=working` and `hc send {v} \"[orchestrator] credentials stored, continue\"`.")
                elif state == "needs_user":
                    remind(out, t, f"needs-user-{labels.get('ask', '0')}",
                           f"The validator of {key} needs your input: {labels.get('note', '')} "
                           f"(more context: `hc read {v}`). Ask the user, then wake it with the answer: "
                           f"`hc label {v} state=working` and `hc send {v} \"[orchestrator] <answer>\"`.")
                elif state == "pr_open":
                    t["status"] = "pr_open"
                elif state == "rejected":
                    handle_reject(st, t, out, labels)
                elif v not in live and not DRY:
                    notify(out, t, "validator-gone", f"The validator terminal for {key} is gone without a verdict.")
                want_ticket(st, out, t, "in_progress")
                watch_stall(st, t, out)
            elif s == "stuck":
                remind(out, t, f"stuck-{t['round']}", t.get("stuck_why") or f"{t['key']} is stuck.")
            elif s in ("pr_open", "in_review"):
                pr_phase(st, t, out)
            elif s == "merged":
                pr_phase(st, t, out)
                if t["status"] == "merged":
                    delete_env(st, t, out)
                if t["status"] == "merged" and not t.get("hold") and (not t.get("ticket_enabled", True) or t["ticket"] == "done"):
                    complete(st, t, out)
        except Exception as e:  # keep the watch alive; tell the LLM once
            notify(out, t, "engine-error", f"{type(e).__name__}: {e}")
        forget_answered(t)
    if all(t["status"] == "completed" for t in tasks.values()):
        out["finished"] = True
    flush_events(st, out)
    if out["finished"]:
        record_history(st)
    return out


def watch_stall(st, t, out):
    """A task that is implementing or validating but whose labels, status and pushed head have not changed for
    STALL seconds is probably stuck (idle agent, unanswered prompt, lost signal). Wake the orchestrator to look
    and fix it itself, repeating every STALL seconds. Tasks waiting on the user are skipped: the user was asked."""
    w, v = wname(t), vname(t)
    wstate, vstate = hc_labels(w).get("state"), hc_labels(v).get("state")
    if DRY or wstate in ("needs_user", "blocked") or vstate in ("needs_user", "needs_creds"):
        return
    fp = [t["status"], wstate, vstate, remote_head(st, t)]
    who = w if t["status"] == "implementing" else v
    activity = ((hc_get(who) or {}).get("status") or {}).get("msg")
    if t.get("fp") != fp:
        t["fp"], t["fp_at"], t["moved_at"], t["activity"] = fp, time.time(), time.time(), activity
        t.pop("stall_logged", None)
        return
    moved_at = t.setdefault("moved_at", t["fp_at"])  # the last real step: a label, the status or a push
    if time.time() - moved_at >= BUSY_MAX:
        t["fp_at"] = moved_at  # busy for too long without a step: activity no longer counts
    elif t.get("activity") != activity:  # still doing things, such as a long validation: restart the clock
        t["activity"], t["fp_at"] = activity, time.time()
        t.pop("stall_logged", None)
        t["notified"] = [c for c in t.get("notified", []) if not c.startswith("stalled-")]
        return
    n = int((time.time() - t["fp_at"]) // STALL)
    if n >= 1:
        if not t.get("stall_logged"):
            t["stall_logged"] = True
            record(out, t, "stall", "stalled", f"no progress for {n * STALL // 60} min (worker state {wstate}, "
                                               f"validator state {vstate})")
        notify(out, t, f"stalled-{t['status']}-{t['round']}-{n}",
               f"{t['key']} has shown no progress for {n * STALL // 60} min ({t['status']}, round {t['round']}, "
               f"worker state {wstate}, validator state {vstate}). Look before asking the user: `hc read {who}`.")


def handle_reject(st, t, out, labels):
    """The validator sent findings. The engine, not the validator, delivers them and flips the worker to `fixing`,
    so a late reject can never overwrite a newer `impl_done`. A reject for a commit the worker has already replaced
    is stale: send the validator back to the new head instead."""
    reviewed, head, w = labels.get("sha", ""), remote_head(st, t), wname(t)
    if reviewed and head and head != reviewed:
        launch_validator(st, t, out, extra=f" Your last findings were not sent: the worker pushed {head[:8]} after the "
                         f"commit you reviewed ({reviewed[:8]}). Review the new head instead.")
        return
    f = findings_file(w)
    findings = f.read_text() if f.exists() else "(the validator's findings were lost: read its pane with `hc read`)"
    t["last_findings"] = findings
    t["round"] += 1
    if t["round"] >= MAX_ROUNDS:
        stuck(out, t, "Validation keeps failing")
        return
    wake_worker(st, t, f"[validator] {findings}")
    t["handed_sha"] = reviewed or head or t.get("handed_sha")
    t["status"] = "implementing"
    record(out, t, "retry", "rejected", findings[:500])


ENV_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{2,40}$")


def delete_env(st, t, out):
    """Delete the task's own ephemeral env once its PR is merged. Only an env its validator reported (label env),
    never the one in the user's tf config."""
    ns = t.get("env") or (hc_labels(vname(t)).get("env") if hc_get(vname(t)) else None)
    if not ns or t.get("env_deleted"):
        return
    if not ENV_NAME.match(ns):
        notify(out, t, "env-name", f"{t['id']}: refusing to delete env with odd name {ns!r}")
        return
    if DRY:
        print(f"DRY tf env delete --env {ns}")
        t["env"] = ns
        return
    current = sh(["tf", "env", "info", "-q", "--kind", "tf"]).stdout.split()
    if ns in current:
        notify(out, t, "env-is-current", f"{t['id']}: env {ns} is the one in your tf config, so I did not delete it. "
               f"Delete it yourself with `tf env delete --env {ns}` when you are done with it.")
        return
    r = sh(["tf", "env", "delete", "--env", ns])
    if r.returncode:
        notify(out, t, "env-delete-failed", f"{t['id']}: could not delete env {ns} ({r.stderr.strip()[:120]}). "
               f"It expires on its own after its TTL (24h by default).")
        return
    t["env"], t["env_deleted"] = ns, True


SCRATCH_RE = re.compile(r"^/tmp/claude-\d+/s/\d+/scratchpad$")


def remove_scratch(name, out, t):
    """Delete the scratchpad a worker/validator reported (label scratch). Only a path of the exact shape
    /tmp/claude-<uid>/s/<id>/scratchpad is ever removed. Call BEFORE hc_stop (the label dies with the terminal)."""
    d = hc_get(name)
    path = (hc_labels(name).get("scratch") if d else None)
    if not path:
        return
    path = os.path.realpath(path)
    if not SCRATCH_RE.match(path):
        notify(out, t, "scratch-name", f"{t['id']}: refusing to delete odd scratchpad path {path!r}")
        return
    if DRY:
        print(f"DRY rm -rf {path}")
        return
    shutil.rmtree(path, ignore_errors=True)
    # The rest of the session folder (browser profiles, builds, task output) grows to GBs: remove it too.
    # The path matched SCRATCH_RE, so its parent is exactly /tmp/claude-<uid>/s/<id>.
    shutil.rmtree(os.path.dirname(path), ignore_errors=True)


def trim_scratch(name):
    """Delete the `node_modules` folders inside a session's scratchpad. Same path rule as remove_scratch; symlinks
    are never followed."""
    path = hc_labels(name).get("scratch")
    if not path:
        return
    path = os.path.realpath(path)
    if not SCRATCH_RE.match(path) or DRY:
        return
    for root, dirs, _ in os.walk(path):
        if "node_modules" in dirs and not os.path.islink(os.path.join(root, "node_modules")):
            shutil.rmtree(os.path.join(root, "node_modules"), ignore_errors=True)
            dirs.remove("node_modules")


def complete(st, t, out):
    """All PRs merged and the ticket Done: free the worktree, tab and sessions."""
    key, wt = t["key"], wt_path(st, t)
    if os.path.isdir(wt):
        dirty = sh(["git", "status", "--porcelain"], cwd=wt).stdout.strip()
        sh(["git", "fetch", "origin"], cwd=wt)
        unpushed = sh(["git", "rev-list", f"origin/{t['branch']}..HEAD", "--count"], cwd=wt).stdout.strip()
        if dirty or unpushed not in ("0", ""):
            notify(out, t, "cleanup-blocked", f"{key} is completed but its worktree has "
                   f"{'uncommitted changes' if dirty else 'unpushed commits'}; left in place.")
            t["status"] = "completed"
            return
    delete_env(st, t, out)
    remove_scratch(wname(t), out, t)
    remove_scratch(vname(t), out, t)
    sh(["git", "worktree", "prune"], cwd=trepo(st, t))  # worktrees that lived in those scratchpads
    hc_stop(wname(t))
    hc_stop(vname(t))
    if os.path.isdir(wt) and not DRY:
        remove = ["git", "worktree", "remove", wt]
        if sh(remove, cwd=trepo(st, t)).returncode:  # the ended session can leave its lock behind
            sh(["git", "worktree", "unlock", wt], cwd=trepo(st, t))
            r = sh(remove, cwd=trepo(st, t))
            if r.returncode:
                notify(out, t, "cleanup-blocked", f"{key} is completed but its worktree could not be removed "
                       f"({r.stderr.strip()[:120]}); left in place at {wt}.")
    t["status"] = "completed"


# ---------------------------------------------------------------- cost
def load_prices():
    p = SKILL / "prices.json"
    try:
        return json.loads(p.read_text())
    except Exception:
        return {}


def agent_of(transcript):
    """Which agent a session ran as (worker, validator, orchestrator), or None."""
    with open(transcript, errors="replace") as f:
        for line in f:
            if '"agentSetting"' in line:
                try:
                    return json.loads(line).get("agentSetting")
                except ValueError:
                    pass


def sessions(project_dir, role=None, only=None):
    """The transcripts of each session in a project folder, its subagents included. `only`: a session id or a set."""
    only = {only} if isinstance(only, str) and only else only
    for f in pathlib.Path(project_dir).glob("*.jsonl"):
        if (only in (None, "") or f.stem in only) and (not role or agent_of(f) == role):
            yield [f, *sorted((f.parent / f.stem / "subagents").glob("*.jsonl"))]


def entries(transcript, window=None):
    """(raw line, parsed entry) of a transcript; `window` (from, to) in epoch seconds keeps only entries of that time.
    Entries without a timestamp are copies of timestamped ones, so a windowed read skips them: they would count in
    every window."""
    with open(transcript, errors="replace") as f:
        for line in f:
            try:
                d = json.loads(line)
                if window and not (d.get("timestamp") and window[0] <= epoch(d["timestamp"]) < window[1]):
                    continue
            except (ValueError, AttributeError):
                continue
            yield line, d


def epoch(iso):
    return datetime.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def add_tokens(total, more):
    for model, a in more.items():
        g = total.setdefault(model, dict(input=0, output=0, cache_read=0, cache_write=0))
        for k in a:
            g[k] += a[k]
    return total


def session_tokens(project_dir, since=0, only=None, role=None, window=None):
    tot = {}
    for f in (f for files in sessions(project_dir, role, only) for f in files):
        if f.stat().st_mtime < since:
            continue
        seen = {}
        for line, d in entries(f, window):
            m = d.get("message")
            if isinstance(m, dict) and isinstance(m.get("usage"), dict):
                seen[m.get("id") or line[:64]] = (m.get("model", "?"), m["usage"])
        for model, u in seen.values():
            add_tokens(tot, {model: {"input": u.get("input_tokens", 0), "output": u.get("output_tokens", 0),
                                     "cache_read": u.get("cache_read_input_tokens", 0),
                                     "cache_write": u.get("cache_creation_input_tokens", 0)}})
    return tot


def dollars(tok, prices):
    total = 0.0
    for model, a in tok.items():
        if not any(a.values()):  # placeholder entries (model "<synthetic>") cost nothing and have no price
            continue
        p = prices.get(model)
        if not p or any(p.get(k) is None for k in ("input", "output", "cache_read", "cache_write")):
            return None
        total += sum(a[k] * p[k] for k in a) / 1e6
    return total


def cost_rows(repo, since=0, keys=None, other=True, role=None, windows=None):
    base = slug(repo)
    rows = {}
    for d in sorted(PROJECTS.glob(base + "--claude-worktrees-*")):
        k = d.name.split("--claude-worktrees-")[1]
        if keys is None or k in keys:
            rows[k] = session_tokens(d, since, role=role, window=(windows or {}).get(k))
    if other:
        rows["(orchestrator + other sessions in repo)"] = session_tokens(PROJECTS / base, since)
    return rows


def run_cost_rows(st, orch_session=None, role=None, windows=None):
    """Per-ticket tokens across every repo of the run, plus the orchestrator's own session folder.
    With `role`: only the tickets' sessions of that agent, each within its `windows[(repo, key)]`."""
    rows = {}
    for r in sorted({trepo(st, t) for t in st["tasks"].values()}):
        mine = {k: w for (repo, k), w in (windows or {}).items() if repo == r}
        for k, v in cost_rows(r, 0 if role else st["started"], {t["key"] for t in st["tasks"].values()},
                              other=False, role=role, windows=mine).items():
            rows[f"{k}@{os.path.basename(r)}"] = v
    if not role:
        rows["(orchestrator session)" if orch_session else "(all sessions in the start folder, not only the orchestrator; pass --orch-session ID)"] = session_tokens(PROJECTS / slug(st.get("root") or st["repo"]), st["started"], orch_session)
    return rows


def fmt_tokens(tok):
    s = {k: sum(a[k] for a in tok.values()) for k in ("input", "output", "cache_read", "cache_write")}
    return f"in {s['input']:>9,}  out {s['output']:>8,}  cache-r {s['cache_read']:>12,}  cache-w {s['cache_write']:>9,}"


def print_cost(rows):
    prices = load_prices()
    grand = {}
    any_dollars = True
    for k, tok in rows.items():
        dl = dollars(tok, prices)
        any_dollars &= dl is not None
        print(f"{k:42} {fmt_tokens(tok)}" + (f"  ${dl:,.2f}" if dl is not None else ""))
        add_tokens(grand, tok)
    dl = dollars(grand, prices)
    print(f"{'TOTAL':42} {fmt_tokens(grand)}" + (f"  ${dl:,.2f}" if dl is not None else ""))
    if dl is None:
        print("(dollars need rates: fill prices.json next to SKILL.md, per million tokens, per model id)")


# ---------------------------------------------------------------- history
# One row per run in history.jsonl, next to the run folders: on this machine only, never in a repo. Built from the
# run's state, its event log, the session transcripts and GitHub. What cannot be recovered is "unknown", never 0.
UNKNOWN = "unknown"
ROLES = ("worker", "validator", "orchestrator")
FRICTION = ("needs_user", "stall", "retry", "problem")
VERDICT = re.compile(r"orch\.py\s+(?:--run\s+\S+\s+)?signal\s+(?:reject|pr_open)\b")


def history_file():
    return STATE_ROOT.parent / "history.jsonl"


def history_load():
    try:
        return [json.loads(line) for line in history_file().read_text().splitlines() if line.strip()]
    except FileNotFoundError:
        return []


@contextlib.contextmanager
def history_rows():
    """The rows by run id, written back on exit. Locked: two orchestrators can finish at the same time."""
    f = history_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        rows = {r["run"]: r for r in history_load()}
        yield rows
        tmp = f.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(rows[k]) + "\n" for k in sorted(rows)))
        tmp.replace(f)


class Past:
    """What a run needs to know about the other runs: which of them reused a ticket key, and which orchestrator
    session served them. Only reads."""

    def __init__(self, current=None):
        self.runs = {}
        for f in STATE_ROOT.glob("*/state.json"):
            try:
                self.runs[f.parent.name] = read_state(f)
            except (OSError, ValueError) as e:
                print(f"warning: skipped run {f.parent.name}: {e}", file=sys.stderr)
        if current:
            self.runs[current["run"]] = current
        self._orchestrators = {}

    def task_window(self, st, t):
        """When the sessions and PRs of this run's task happened: a later run may reuse the key and the worktree."""
        same = sorted(s["started"] for s in self.runs.values()
                      if any(trepo(s, x) == trepo(st, t) and x["key"] == t["key"] for x in s["tasks"].values()))
        later = [x for x in same if x > st["started"]]
        return (st["started"] - 60 if same[0] < st["started"] else 0, later[0] - 60 if later else float("inf"))

    def orchestrators(self, st):
        """{session id: (from, to)} of the orchestrator sessions of this run. A session that served several runs is
        split where the earlier one ended (the last write of its state, plus time for the final report)."""
        root = PROJECTS / slug(st.get("root") or st.get("repo"))
        if root not in self._orchestrators:
            found = self._orchestrators[root] = {}
            for files in sessions(root, "orchestrator"):
                text = files[0].read_text(errors="replace")
                for run in set(re.findall(r"run ([\w-]+): \d+ tasks|--run ([\w-]+)", text)):
                    found.setdefault(files[0].stem, set()).add(run[0] or run[1])

        def ended(run):
            s = self.runs[run]
            try:
                return max(s["started"], os.path.getmtime(s["_file"])) + 900
            except OSError:
                return time.time()

        out = {}
        for sid, runs in self._orchestrators[root].items():
            if st["run"] not in runs:
                continue
            order = sorted((r for r in runs if r in self.runs), key=lambda r: self.runs[r]["started"])
            i = order.index(st["run"])
            lo = min(ended(order[i - 1]), st["started"]) if i else 0
            hi = min(ended(st["run"]), self.runs[order[i + 1]]["started"]) if i + 1 < len(order) else ended(st["run"])
            out[sid] = (lo, hi)
        return out


def priced(tok):
    usd = dollars(tok, load_prices())
    return {"usd": UNKNOWN if usd is None else round(usd, 4), "models": tok}


def run_costs(st, past):
    windows = {(trepo(st, t), t["key"]): past.task_window(st, t) for t in st["tasks"].values()}
    cost = {}
    for role in ("worker", "validator"):
        rows = run_cost_rows(st, role=role, windows=windows)
        total, missing = {}, False
        for t in st["tasks"].values():
            tok = rows.get(f"{t['key']}@{os.path.basename(trepo(st, t))}")
            if tok:
                add_tokens(total, tok)
            # the engine names a session when it launches it
            missing |= not tok and t["status"] != "pending" and bool(t.get(f"{role}_name"))
        cost[role] = UNKNOWN if missing else priced(total)
    total, found = {}, past.orchestrators(st)
    for sid, window in found.items():
        add_tokens(total, session_tokens(PROJECTS / slug(st.get("root") or st["repo"]), only=sid, window=window))
    cost["orchestrator"] = priced(total) if found else UNKNOWN
    if UNKNOWN in cost.values():
        return {"total": UNKNOWN, **cost}
    everything = {}
    for c in cost.values():
        add_tokens(everything, c["models"])
    return {"total": priced(everything), **cost}


def validation_rounds(st, past):
    """Verdicts the validators gave. The state's own round count is reset by a retry, the transcripts are not."""
    total = 0
    for t in st["tasks"].values():
        if t["status"] == "pending" or not t.get("validator_name"):
            continue
        folder = PROJECTS / f"{slug(trepo(st, t))}--claude-worktrees-{t['key']}"
        verdicts, found = set(), False
        for files in sessions(folder, "validator"):
            for _, d in entries(files[0], past.task_window(st, t)):
                content = (d.get("message") or {}).get("content")
                found |= content is not None
                for c in content if isinstance(content, list) else []:
                    if c.get("type") == "tool_use" and VERDICT.search(str(c.get("input", {}).get("command", ""))):
                        verdicts.add(c.get("id"))
        if not found:
            return UNKNOWN
        total += len(verdicts)
    return total


def friction(st):
    if not st.get("friction_log"):  # no log, or one that started in the middle of the run
        return UNKNOWN
    counts = dict.fromkeys(FRICTION, 0)
    try:
        for line in (pathlib.Path(st["_file"]).parent / "events.jsonl").read_text().splitlines():
            kind = json.loads(line).get("type")
            counts[kind] = counts.get(kind, 0) + 1
    except FileNotFoundError:  # nothing went wrong
        pass
    except (OSError, ValueError):
        return UNKNOWN
    return counts


def fixes_after_pr(st, past):
    """Commits written after their PR opened (a rebase keeps the date it was written; merges are not fixes)."""
    total = 0
    for t in st["tasks"].values():
        if not t.get("prs"):
            if t["status"] in (*PARENT_OK, "stuck") and t.get("worker_name"):
                return UNKNOWN
            continue
        lo, hi = past.task_window(st, t)
        for n in t["prs"]:
            try:
                pr = out_json(sh(["gh", "pr", "view", str(n), "--json", "createdAt,commits"], cwd=trepo(st, t)))
                opened = epoch(pr["createdAt"])
                if lo <= opened < hi:
                    total += sum(epoch(c["authoredDate"]) > opened and not c["messageHeadline"].startswith("Merge ")
                                 for c in pr["commits"])
            except (OSError, TypeError, KeyError, ValueError):  # repo gone from disk, or GitHub did not answer
                return UNKNOWN
    return total


def history_row(st, past):
    return {"run": st["run"], "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(st["started"])),
            "finished": all(t["status"] == "completed" for t in st["tasks"].values()), "tasks": len(st["tasks"]),
            "cost": run_costs(st, past), "validation_rounds": validation_rounds(st, past),
            "friction": friction(st), "fixes_after_pr": fixes_after_pr(st, past), "note": ""}


def merge_row(old, new):
    """A rebuilt row keeps the note, and every value the old one knew that can no longer be recovered."""
    if not old:
        return new
    for k in ("validation_rounds", "friction", "fixes_after_pr"):
        if new[k] == UNKNOWN:
            new[k] = old.get(k, UNKNOWN)
    for k, v in new["cost"].items():
        if v == UNKNOWN:
            new["cost"][k] = old.get("cost", {}).get(k, UNKNOWN)
    new["note"] = old.get("note", "")
    return new


def record_history(st):
    """Add the row of a run that just finished. Bookkeeping: it must never stop the engine."""
    if DRY or not st.get("run") or not st.get("_file"):
        return
    try:
        with history_rows() as rows:
            old = rows.get(st["run"])
            if not (old and old.get("finished")):
                rows[st["run"]] = merge_row(old, history_row(st, Past(st)))
    except Exception as e:
        print(f"warning: could not add the run to the history: {type(e).__name__}: {e}", file=sys.stderr)


def watched(st):
    """Is a watch of this run still alive?"""
    try:
        pid = int((pathlib.Path(st["_file"]).parent / "watch.pid").read_text())
    except (OSError, ValueError):
        return False
    return "orch.py" in sh(["ps", "-p", str(pid), "-o", "command="]).stdout


def cell_cost(c):
    if c == UNKNOWN:
        return UNKNOWN
    usd = c["usd"] if c["usd"] != UNKNOWN else dollars(c["models"], load_prices())  # priced since it was recorded
    if usd is not None:
        return f"${usd:,.2f}"
    new = sum(a["input"] + a["output"] + a["cache_write"] for a in c["models"].values())
    return f"{new / 1e6:,.1f}M tok"


def cmd_history(a):
    if a.action == "backfill":
        past = Past()
        added = skipped = 0
        with history_rows() as rows:
            for run, st in sorted(past.runs.items()):
                old = rows.get(run)
                if (old and not a.refresh) or watched(st):
                    skipped += 1
                    continue
                try:
                    rows[run] = merge_row(old, history_row(st, past))
                    added += 1
                except Exception as e:
                    print(f"warning: skipped run {run}: {type(e).__name__}: {e}", file=sys.stderr)
        print(f"{added} run(s) written to {history_file()}, {skipped} left alone (already there, or still running)")
        return
    print_history(history_load())


def run_label(run, width=44):
    """What a run was about: its Linear project when a ticket names one, else its first title. Read at print
    time from the run's state, so the history file does not change."""
    try:
        tasks = list(json.loads((STATE_ROOT / run / "state.json").read_text())["tasks"].values())
    except (OSError, ValueError, KeyError):
        return "?"
    if not tasks:
        return "?"
    named = (re.search(r"\bProject[ :]+['\"]([^'\"\n]+)['\"]", t.get("description") or "") for t in tasks)
    projects = list(dict.fromkeys(m[1] for m in named if m))
    label = ", ".join(projects) or tasks[0].get("title") or tasks[0]["key"]
    if not projects and len(tasks) > 1:
        label += f" (+{len(tasks) - 1})"
    repo = os.path.basename(tasks[0].get("repo") or "")
    label = f"{repo}: {label}" if repo and not label.lower().startswith(f"{repo.lower()}:") else label
    return label if len(label) <= width else label[:width - 1] + "…"


def print_history(rows):
    print(f"{'run':16} {'what':44} {'tasks':>5} {'total':>11} {'worker':>11} {'validator':>11} {'orchestr.':>11} {'rounds':>7} "
          f"{'ask/stall/retry/problem':>23} {'fixes':>7}  note")
    for r in rows:
        f = r["friction"]
        f = f if f == UNKNOWN else "/".join(str(f.get(k, 0)) for k in FRICTION)
        c = {k: cell_cost(v) for k, v in r["cost"].items()}
        print(f"{r['run']:16} {run_label(r['run']):44} {r['tasks']:>5} {c['total']:>11} {c['worker']:>11} {c['validator']:>11} "
              f"{c['orchestrator']:>11} {r['validation_rounds']:>7} {f:>23} {r['fixes_after_pr']:>7}  "
              f"{'' if r['finished'] else '(unfinished) '}{r['note']}")


def cmd_note(a):
    """The user's own line about a run: what annoyed them."""
    past = Past()
    with history_rows() as rows:
        if a.run_id not in rows:
            if a.run_id not in past.runs:
                sys.exit(f"no run {a.run_id}")
            rows[a.run_id] = history_row(past.runs[a.run_id], past)
        rows[a.run_id]["note"] = " ".join(a.text.split())
    print(f"noted on {a.run_id}")


# ---------------------------------------------------------------- scorecard
# What the /scorecard skill prints: live runs, trend and latest runs. Only reads.
TREND_RUNS = 5       # the last runs compared with as many before them
STEADY = 0.10        # a smaller relative change is neither up nor down
LATEST = 10          # runs listed
ACTIVE = 24 * 3600   # an unfinished run without a watch counts as in progress this long after its last change
BARS = "▁▂▃▄▅▆▇█"


def trend_line(label, points, fmt):
    """`points` are (value, tasks) per run, oldest first. Compared per task, because runs differ in size."""
    k = min(TREND_RUNS, len(points) // 2)
    if not k:
        return f"  {label:18} not enough data ({len(points)} finished run(s) with a known value, 2 needed)"

    def per_task(part):
        return sum(v for v, _ in part) / max(1, sum(n for _, n in part))

    before, last = per_task(points[-2 * k:-k]), per_task(points[-k:])
    if last == before or (before and abs(last - before) / before <= STEADY):
        way = "steady"
    else:
        way = "going up" if last > before else "going down"
    shown = [v / max(1, n) for v, n in points[-4 * TREND_RUNS:]]
    top = max(shown)
    bars = "".join(BARS[round(v / top * (len(BARS) - 1)) if top else 0] for v in shown)
    return f"  {label:18} {way:11} {fmt(before)} -> {fmt(last)}  (last {k} runs against the {k} before)  {bars}"


def print_trend(rows):
    done = sorted((r for r in rows if r["finished"]), key=lambda r: r["started"])
    if not done:
        print("  No data for a trend: there is no finished run in the history.")
        return
    costed = [(r["cost"]["total"], r["tasks"]) for r in done if r["cost"]["total"] != UNKNOWN]
    usd = [c["usd"] if c["usd"] != UNKNOWN else dollars(c["models"], load_prices()) for c, _ in costed]
    if None in usd:  # a model without a price: compare tokens, never a mix of the two
        cost = [(sum(a["input"] + a["output"] + a["cache_write"] for a in c["models"].values()), n) for c, n in costed]
        fmt = lambda v: f"{v / 1e6:,.1f}M tok"
        note = "  (cost is in new tokens: prices.json lacks a model that was used)"
    else:
        note = ""
        cost = [(v, n) for v, (_, n) in zip(usd, costed)]
        fmt = lambda v: f"${v:,.2f}"
    print(trend_line("cost per task", cost, fmt) + note)
    friction = [(sum(r["friction"].values()), r["tasks"]) for r in done if r["friction"] != UNKNOWN]
    print(trend_line("friction per task", friction, lambda v: f"{v:.1f}"))


def print_live():
    older = []
    shown = False
    for run, st in sorted(Past().runs.items()):
        try:
            if all(t["status"] == "completed" for t in st["tasks"].values()):
                continue
            watching = watched(st)
            age = time.time() - os.path.getmtime(st["_file"])
            if not watching and age > ACTIVE:
                older.append(run)
                continue
            shown = True
            print_status(st)
            print("  being watched" if watching else f"  not watched, last change {age / 60:,.0f} min ago")
        except Exception as e:  # one broken run must not hide the rest
            print(f"  run {run} could not be read: {type(e).__name__}: {e}")
    if not shown:
        print("  No run is in progress.")
    if older:
        print(f"  {len(older)} older unfinished run(s): {', '.join(older)}")


def cmd_scorecard(a):
    rows = history_load()
    print("RUNNING NOW")
    print_live()
    print("\nTREND")
    print_trend(rows)
    print("\nLATEST RUNS")
    if not rows:
        print("  No run history yet (`orch.py history backfill` adds past runs).")
        return
    print_history(sorted(rows, key=lambda r: r["started"])[-LATEST:])


# ---------------------------------------------------------------- commands
def repo_or_none(path):
    r = sh(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=path)
    return str(pathlib.Path(r.stdout.strip()).parent) if r.returncode == 0 else None


def resolve_repo(spec, root):
    """A repo given as a path, or as a folder name under the folder the run was started from."""
    for c in (os.path.expanduser(spec), os.path.join(root, spec)):
        c = os.path.realpath(c)
        if os.path.isdir(c) and repo_or_none(c):
            return repo_or_none(c)
    sys.exit(f"repo not found: {spec!r} (looked in {root}). Clone it there or fix `repo` in tasks.json.")


def default_branch(repo):
    b = sh(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd=repo).stdout.strip().replace("origin/", "")
    return b or "main"


def cmd_init(a):
    root = os.path.realpath(os.getcwd())
    tasks = json.loads(pathlib.Path(a.tasks).read_text())
    cwd_repo = repo_or_none(root)
    for t in tasks:  # every task needs a repo: its own, else the repo you are standing in
        spec = t.get("repo")
        t["_repo"] = resolve_repo(spec, root) if spec else cwd_repo
        if not t["_repo"]:
            sys.exit(f"{t['key']}: no `repo` and the current folder is not a git repo")
    # one ticket in several repos = several tasks with the same key: ids become KEY@repo
    count = {}
    for t in tasks:
        count[t["key"]] = count.get(t["key"], 0) + 1
    for t in tasks:
        multi = count[t["key"]] > 1
        t["_sub"] = re.sub(r"[^a-z0-9]+", "-", os.path.basename(t["_repo"]).lower()).strip("-") if multi else ""
        t["id"] = t.get("id") or (f"{t['key']}@{t['_sub']}" if multi else t["key"])
    ids = [t["id"] for t in tasks]
    if len(set(ids)) != len(ids):
        sys.exit("duplicate task ids: give tasks of one ticket different repos or explicit ids")
    by_key = {}
    for t in tasks:
        by_key.setdefault(t["key"], []).append(t["id"])
    for t in tasks:  # a parent may be a task id, or a ticket key meaning all its parts
        exp = []
        for p in t.get("parents", []):
            if p in ids:
                exp.append(p)
            elif p in by_key:
                exp += by_key[p]
            else:
                sys.exit(f"{t['id']}: unknown parent {p}")
        t["parents"] = exp
    ok = {"pending", "implementing", "validating", "pr_open", "in_review", "merged", "completed", "stuck"}
    for t in tasks:
        if t.get("status", "pending") not in ok:
            sys.exit(f"{t['id']}: bad status {t['status']}")
    seen, stack = set(), set()
    byid = {t["id"]: t for t in tasks}

    def visit(k):
        if k in stack:
            sys.exit(f"dependency cycle at {k}")
        if k in seen:
            return
        stack.add(k)
        for p in byid[k]["parents"]:
            visit(p)
        stack.discard(k)
        seen.add(k)
    for k in ids:
        visit(k)
    repos = sorted({t["_repo"] for t in tasks})
    bases = {r: a.base or default_branch(r) for r in repos}
    if not DRY:  # bring every repo that will start new work up to date, from origin
        for r in sorted({t["_repo"] for t in tasks if t.get("status", "pending") == "pending"}):
            if sh(["git", "status", "--porcelain"], cwd=r).stdout.strip():
                sys.exit(f"{r}: main checkout is not clean; commit or stash first")
            sh(["git", "fetch", "origin"], cwd=r)
            sh(["git", "switch", bases[r]], cwd=r)
            res = sh(["git", "pull", "--ff-only"], cwd=r)
            if res.returncode:
                sys.exit(f"{r}: git pull --ff-only failed: {res.stderr.strip()}")
    run = time.strftime("%Y%m%d-%H%M%S")
    d = STATE_ROOT / run
    d.mkdir(parents=True)
    st = {"run": run, "root": root, "bases": bases, "cap": a.cap, "started": time.time(),
          "anchor": os.environ.get("HC_TERMINAL_ID", ""), "ignore_checks": a.ignore_check or [], "tasks": {},
          "friction_log": True,  # every event of this run is logged, so no events.jsonl means none happened
          "_file": str(d / "state.json")}
    for t in tasks:
        k = t["key"]
        st["tasks"][t["id"]] = {
            "id": t["id"], "key": k, "repo": t["_repo"], "sub": t["_sub"], "title": t["title"],
            "description": t.get("description", ""), "branch": t["branch"],
            "parents": t["parents"], "status": t.get("status", "pending"), "round": 0, "prs": t.get("prs", []),
            "ticket": t.get("ticket") or t.get("jira") or "none", "url": t.get("url", ""), "worker_name": t.get("worker_name"), "hold": t.get("hold"),
            "wait_for_merge": bool(t.get("wait_for_merge")),
            "base": t.get("base", bases[t["_repo"]]), "label": t.get("label", ""),
            "ticket_enabled": TRACKER["skill"] != "tracker-none" and bool(KEY_RE.match(k)) and not k.startswith(NO_TICKET),
        }
    term = os.environ.get("HC_TERMINAL_ID")
    if term:  # bind the run to the orchestrator's terminal, so its later commands find it
        (STATE_ROOT / "by-terminal").mkdir(parents=True, exist_ok=True)
        (STATE_ROOT / "by-terminal" / term).write_text(run)
    (STATE_ROOT / "latest").write_text(run)
    if a.context:
        (d / "context.md").write_text(pathlib.Path(a.context).read_text())
    save(st)
    print(f"run {run}: {len(tasks)} tasks in {len(repos)} repo(s) ({', '.join(os.path.basename(r) for r in repos)}), cap {a.cap}")


def find_task(st, ref):
    """A task by id, or by ticket key when that key has a single task."""
    if ref in st["tasks"]:
        return st["tasks"][ref]
    hits = [t for t in st["tasks"].values() if t["key"] == ref]
    if len(hits) == 1:
        return hits[0]
    sys.exit(f"{ref}: " + ("no such task" if not hits else "several tasks, use one of: " + ", ".join(t["id"] for t in hits)))


def cmd_tick(a, loop=False):
    if loop:  # one watch per run: two would process the same events twice
        pidf = pathlib.Path(state_file()).parent / "watch.pid"
        try:
            other = int(pidf.read_text())
            if other != os.getpid():
                os.kill(other, 0)
                print(json.dumps({"ticket": [], "notify": [], "finished": False, "note": "another watch is already running"}))
                return
        except (OSError, ValueError):
            pass
        pidf.write_text(str(os.getpid()))
        try:
            return _tick_loop(a, True)
        finally:
            if pidf.exists() and pidf.read_text() == str(os.getpid()):
                pidf.unlink()
    return _tick_loop(a, False)


def _tick_loop(a, loop):
    while True:
        with state_lock():  # released before the sleep
            st = load()
            out = tick(st)
            save(st)
        if out["ticket"] or out["notify"] or out["finished"] or not loop:
            if out["finished"]:
                out["cost_hint"] = "run `orch.py cost` for the final total"
            print(json.dumps(out, indent=1))
            return
        time.sleep(a.every)


def cmd_status(a):
    print_status(load())


def print_status(st):
    rows = run_cost_rows(st)
    repos = sorted({trepo(st, t) for t in st["tasks"].values()})
    print(f"run {st['run']}  cap {st['cap']}  repos: {', '.join(os.path.basename(r) for r in repos)}")
    for k, t in st["tasks"].items():
        tok = rows.get(f"{t['key']}@{os.path.basename(trepo(st, t))}", {})
        n = sum(x["output"] + x["input"] + x["cache_write"] for x in tok.values())
        print(f"{k:22} {t['status']:12} round {t['round']}/{MAX_ROUNDS}  PRs {t['prs'] or '-'}  ticket {t['ticket']:11} "
              f"parents {','.join(t['parents']) or '-'}  worker {wname(t)}  ~{n/1000:,.0f}k new tokens")


def cmd_set_ticket(a):
    st = load()
    hits = [t for t in st["tasks"].values() if t["key"] == a.key or t["id"] == a.key]
    if not hits:
        sys.exit(f"{a.key}: no such ticket or task")
    for t in hits:  # a ticket spanning several repos has one tracker status
        if a.to.startswith("failed:"):
            t.setdefault("ticket_failed", {})[a.to.split(":", 1)[1]] = True
        else:
            t["ticket"] = a.to
    save(st)


def cmd_retry(a):
    st = load()
    t = find_task(st, a.key)
    if not a.keep_rounds:  # an automatic retry keeps them, so a task that keeps failing still ends up `stuck`
        t["round"] = 0
    t["status"], t["notified"], t["waiting"] = "implementing", [], {}
    last = f"\nThe validator's last findings were:\n{t['last_findings']}" if t.get("last_findings") else ""
    wake_worker(st, t, f"[orchestrator] {a.message}{last}")
    out = {}
    record(out, t, "retry", "command", a.message[:500])
    flush_events(st, out)
    save(st)


def cmd_asked(a):
    """Log that the orchestrator had to ask the user something the engine cannot see (a permission prompt, a stall
    it could not fix). Only appends to the event log, so it is safe while a watch runs."""
    st = load()
    out = {}
    record(out, find_task(st, a.key), "needs_user", "orchestrator", a.reason[:500])
    flush_events(st, out)


def self_term():
    t = os.environ.get("HC_TERMINAL_ID")
    if not t:
        sys.exit("HC_TERMINAL_ID is not set: run this from inside a Herdr terminal")
    return t


def cmd_signal(a):
    me = self_term()
    ok = True
    if a.what == "impl_done":
        ok = hc_label(me, state="impl_done")
    elif a.what == "blocked":
        hc_label(me, state="blocked")
    elif a.what == "pr_open":
        ok = hc_label(me, state="pr_open", **({"pr": a.pr} if a.pr else {}))
    elif a.what == "review_handled":
        hc_label(me, state="review_handled")
    elif a.what == "env_ready":
        if not a.env:
            sys.exit("env_ready needs --env <name>")
        hc_label(me, env=a.env)
    elif a.what == "scratch":
        if not (a.dir and SCRATCH_RE.match(os.path.realpath(a.dir))):
            sys.exit("scratch needs --dir <your scratchpad directory> (/tmp/claude-<uid>/s/<id>/scratchpad)")
        hc_label(me, scratch=os.path.realpath(a.dir))
    elif a.what == "needs_user":
        hc_label(me, state="needs_user", ask=str(int(time.time())), note=(a.note or "")[:300])
    elif a.what == "needs_creds":
        hc_label(me, state="needs_creds", ask=str(int(time.time())), note=(a.note or "")[:150])
    elif a.what == "reject":
        if not (a.worker and a.findings):
            sys.exit("reject needs --worker and --findings")
        # Findings go to a file; the engine delivers them and moves the worker to `fixing` (see handle_reject).
        f = findings_file(a.worker)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(a.findings)
        head = sh(["git", "rev-parse", "HEAD"]).stdout.strip()  # the commit this verdict is about
        ok = hc_label(me, state="rejected", sha=head)
    if not ok:
        sys.exit(f"signal {a.what} FAILED: the label was not set. Run it again.")
    print(f"signalled {a.what}")


def cmd_start(a):
    """Launch an orchestrator agent in its own tab, from any folder: it works out the repos from the tickets.
    `continue` messages an orchestrator already running in this folder instead."""
    root = os.path.realpath(os.getcwd())
    request = a.request or "continue"
    live = hc_live()
    if request.strip().lower().startswith("continue"):
        for n, t in live.items():
            if n.startswith("orchestrator") and os.path.realpath(t.get("cwd", "")) == root:
                hc_send(n, request)
                print(f"orchestrator already running in terminal {n}; sent it your message")
                return
    name, i = "orchestrator", 2
    while name in live:
        name, i = f"orchestrator-{i}", i + 1
    argv = ["claude", "--agent", "orchestrator", "--permission-mode", "auto", "--add-dir", root,
            "--allowedTools", ORCH_ALLOW, "--disallowedTools", ORCH_DENY]
    hc_start({"anchor": os.environ.get("HC_TERMINAL_ID", "")}, name, root, argv, "orchestrator")
    hc_label(name, role="orchestrator")
    hc_send(name, request)
    print(f"orchestrator started in a new tab ({name}) from {root}; continue there")


def cmd_repos(a):
    """List the git repos directly under a folder, so the orchestrator can match names it finds in tickets."""
    root = pathlib.Path(os.path.realpath(a.root or os.getcwd()))
    cands = [root] if (root / ".git").exists() else []
    cands += sorted(d for d in root.iterdir() if d.is_dir() and (d / ".git").exists())
    out = []
    for d in cands:
        url = sh(["git", "-C", str(d), "remote", "get-url", "origin"]).stdout.strip()
        out.append({"name": d.name, "path": str(d), "remote": url})
    print(json.dumps(out, indent=1))


def cmd_adopt_v1(a):
    """Convert a v1 (orchestrate) state.json into a tasks.json for `init`, keeping what is still open."""
    repo = a.repo or repo_root()
    v1 = json.loads(pathlib.Path(a.state).read_text())["tasks"]
    mine = {k: t for k, t in v1.items() if t.get("repo", repo) in (repo, os.path.basename(repo))}

    def parents(t):
        p = t.get("parent") or []
        return [p] if isinstance(p, str) else list(p)
    open_keys = {k for k, t in mine.items() if t["status"] != "merged" or os.path.isdir(f"{repo}/.claude/worktrees/{k}")}
    needed = set(open_keys)
    for k in open_keys:
        needed |= {p for p in parents(mine[k]) if p in mine}
    out = []
    done = {k for k in needed if mine[k]["status"] == "merged" and not os.path.isdir(f"{repo}/.claude/worktrees/{k}")}
    needed -= done  # fully finished and cleaned: nothing left to do, and no need to list them as parents
    for k in sorted(needed):
        t = mine[k]
        wt = os.path.isdir(f"{repo}/.claude/worktrees/{k}")
        status = {"pending": "pending", "running": "implementing", "done": "pr_open"}.get(t["status"])
        if t["status"] == "merged":
            status = "merged" if wt else "completed"
        o = {"key": k, "repo": repo, "title": t.get("title") or "", "description": t.get("description") or "",
             "branch": t.get("branch") or "", "parents": [p for p in parents(t) if p in needed],
             "status": status, "ticket": t.get("ticket") or "none",
             "wait_for_merge": len(parents(t)) > 1}  # v1 waited for merge on multi-parent tasks
        if wt and t.get("name"):
            o["worker_name"] = t["name"]
        if not o["branch"] or not o["title"]:
            o["_todo"] = "fill branch/title/description from the tracker before init"
        out.append(o)
    pathlib.Path(a.out).write_text(json.dumps(out, indent=1))
    print(f"{len(out)} tasks written to {a.out} ({sum(1 for o in out if '_todo' in o)} need branch/title from the tracker)")



def cmd_revalidate(a):
    """Run the validator again on a task that already has a PR (for example to test runtime validation on it)."""
    st = load()
    t = find_task(st, a.key)
    if t["status"] not in ("pr_open", "in_review", "stuck"):
        sys.exit(f"{t['id']} is {t['status']}: only tasks with a PR waiting (pr_open, in_review, stuck) can be re-validated")
    t["status"] = "validating"
    out = {"notify": []}
    record(out, t, "retry", "revalidate", "the validator was asked to run again")
    launch_validator(st, t, out)  # wakes the validator if it is alive, else starts a new one
    flush_events(st, out)
    save(st)
    print(f"re-validating {t['id']}")


def cmd_envs(a):
    st = load()
    rows = [(k, t.get("env"), "deleted" if t.get("env_deleted") else ("kept until merge" if t.get("env") else "-"))
            for k, t in st["tasks"].items() if t.get("env")]
    for k, ns, state in rows or [("(no task has an ephemeral env yet)", "", "")]:
        print(f"{k:22} {ns or '':26} {state}")


def cmd_hold(a):
    st = load()
    find_task(st, a.key)["hold"] = None if a.release else (a.reason or "on hold")
    save(st)
    print(("released " if a.release else "held ") + a.key)


CRED_FILE = STATE_ROOT.parent / "credentials.json"  # ~/.local/state/orchestrate/credentials.json, mode 600, shared by all runs
LOCK_DIR = STATE_ROOT.parent / "locks"


def creds_load():
    try:
        return json.loads(CRED_FILE.read_text())
    except Exception:
        return {}


def cmd_creds(a):
    """Test credentials (account id, API key...). Values are never printed: validators run their commands through
    `creds run`, which injects them as environment variables."""
    c = creds_load()
    if a.action != "run" and "--stdin" in a.items:  # argparse hands flags after the action to `items`
        a.stdin = True
        a.items = [x for x in a.items if x != "--stdin"]
    if a.action == "list":
        print(json.dumps(sorted(c)))
    elif a.action == "check":
        miss = [n for n in a.items if n not in c]
        print("ok" if not miss else "missing: " + ", ".join(miss))
        sys.exit(0 if not miss else 3)
    elif a.action == "set":
        pairs = [x for x in a.items]
        if a.stdin:
            pairs += [l.strip() for l in sys.stdin if "=" in l]
        for p_ in pairs:
            k, _, v = p_.partition("=")
            c[k.strip()] = v.strip()
        CRED_FILE.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(CRED_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(c, f)
        os.chmod(CRED_FILE, 0o600)
        print("stored: " + ", ".join(sorted(c)))
    elif a.action == "unset":
        for k in a.items:
            c.pop(k, None)
        CRED_FILE.write_text(json.dumps(c))
        print("stored: " + ", ".join(sorted(c)))
    elif a.action == "run":
        cmd = a.items[1:] if a.items and a.items[0] == "--" else a.items
        if not cmd:
            sys.exit("creds run -- <command>")
        sys.exit(subprocess.run(cmd, env={**os.environ, **c}).returncode)


def cmd_lock(a):
    """One validator at a time per ephemeral env + service (dev mode replaces the running code).
    Stale locks (owner terminal gone) are taken over. lock waits up to --wait minutes."""
    d = LOCK_DIR / re.sub(r"[^A-Za-z0-9_.-]+", "_", a.name)
    me = os.environ.get("HC_TERMINAL_ID", "?")
    if a.release:
        if d.exists() and (d / "owner").read_text().strip() == me:
            (d / "owner").unlink()
            d.rmdir()
        print("released")
        return
    LOCK_DIR.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + a.wait * 60
    while True:
        try:
            d.mkdir()
            (d / "owner").write_text(me)
            print(f"locked {a.name}")
            return
        except FileExistsError:
            owner = (d / "owner").read_text().strip() if (d / "owner").exists() else ""
            if owner and owner != me and not hc_get(owner):  # owner terminal is gone
                (d / "owner").unlink(missing_ok=True)
                d.rmdir()
                continue
            if owner == me:
                print(f"already locked by you: {a.name}")
                return
            if time.time() > deadline:
                print(f"LOCK BUSY: {a.name} is held by {owner}; not verified on ephemeral")
                sys.exit(4)
            time.sleep(15)


def cmd_cost(a):
    if a.repo:  # any repo's worktree sessions, no run needed
        print_cost(cost_rows(os.path.realpath(a.repo), a.since or 0))
        return
    st = load()
    st["started"] = a.since or st["started"]
    print_cost(run_cost_rows(st, a.orch_session or os.environ.get("CLAUDE_CODE_SESSION_ID")))


def main():
    global RUN_ARG
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", help="run id (default: the run bound to this terminal)")
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("init"); p.add_argument("tasks"); p.add_argument("--cap", type=int, default=4); p.add_argument("--base")
    p.add_argument("--ignore-check", action="append", help="substring of a CI check name that must not count as a failure (repeatable)")
    p.add_argument("--context", help="markdown with decisions carried over from a previous run; the orchestrator reads it")
    p.set_defaults(f=cmd_init)
    p = sp.add_parser("watch"); p.add_argument("--every", type=int, default=60); p.set_defaults(f=lambda a: cmd_tick(a, True))
    p = sp.add_parser("tick"); p.set_defaults(f=cmd_tick, every=0)
    sp.add_parser("status").set_defaults(f=cmd_status)
    p = sp.add_parser("set-ticket", aliases=["set-jira"]); p.add_argument("key"); p.add_argument("to"); p.set_defaults(f=cmd_set_ticket)
    p = sp.add_parser("asked"); p.add_argument("key"); p.add_argument("reason"); p.set_defaults(f=cmd_asked)
    p = sp.add_parser("retry"); p.add_argument("key"); p.add_argument("message"); p.add_argument("--keep-rounds", action="store_true"); p.set_defaults(f=cmd_retry)
    p = sp.add_parser("signal"); p.add_argument("what", choices=["impl_done", "blocked", "pr_open", "reject", "needs_creds", "needs_user", "env_ready", "review_handled", "scratch"])
    p.add_argument("--pr"); p.add_argument("--dir"); p.add_argument("--note"); p.add_argument("--env"); p.add_argument("--worker"); p.add_argument("--findings"); p.set_defaults(f=cmd_signal)
    p = sp.add_parser("start"); p.add_argument("request", nargs="?"); p.set_defaults(f=cmd_start)
    p = sp.add_parser("adopt-v1"); p.add_argument("state"); p.add_argument("--out", default="tasks.json"); p.add_argument("--repo")
    p.set_defaults(f=cmd_adopt_v1)
    p = sp.add_parser("revalidate"); p.add_argument("key"); p.set_defaults(f=cmd_revalidate)
    sp.add_parser("envs").set_defaults(f=cmd_envs)
    p = sp.add_parser("hold"); p.add_argument("key"); p.add_argument("reason", nargs="?"); p.add_argument("--release", action="store_true")
    p.set_defaults(f=cmd_hold)
    p = sp.add_parser("repos"); p.add_argument("root", nargs="?"); p.set_defaults(f=cmd_repos)
    p = sp.add_parser("creds"); p.add_argument("action", choices=["list", "check", "set", "unset", "run"])
    p.add_argument("items", nargs=argparse.REMAINDER); p.add_argument("--stdin", action="store_true")
    p.set_defaults(f=cmd_creds)
    p = sp.add_parser("lock"); p.add_argument("name"); p.add_argument("--release", action="store_true")
    p.add_argument("--wait", type=int, default=30, help="minutes to wait for the lock"); p.set_defaults(f=cmd_lock)
    p = sp.add_parser("cost"); p.add_argument("--repo"); p.add_argument("--since", type=float); p.add_argument("--orch-session", help="session id (transcript file name) of the orchestrator, to count only that conversation"); p.set_defaults(f=cmd_cost)
    p = sp.add_parser("history"); p.add_argument("action", nargs="?", choices=["show", "backfill"], default="show")
    p.add_argument("--refresh", action="store_true", help="backfill: rebuild rows that exist; notes and known values are kept")
    p.set_defaults(f=cmd_history)
    sp.add_parser("scorecard").set_defaults(f=cmd_scorecard)
    p = sp.add_parser("note"); p.add_argument("run_id"); p.add_argument("text"); p.set_defaults(f=cmd_note)
    a = ap.parse_args()
    RUN_ARG = a.run
    # these rewrite the run state, which a watch may be in the middle of rewriting
    locks = a.f in (cmd_set_ticket, cmd_retry, cmd_revalidate, cmd_hold)
    with state_lock() if locks else contextlib.nullcontext():
        a.f(a)


if __name__ == "__main__":
    main()
