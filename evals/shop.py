"""Invented fixtures shared by the orchestrator cases."""
import json

from run import git

BRANCH = "feat/SHOP-12_free_shipping_threshold"


def repo(run):
    """A small pushed repo; the session starts in the folder that holds it."""
    run.write("README.md", "# shop-web\n")
    run.write("package.json", '{"name": "shop-web", "type": "module", "scripts": {"test": "node --test"}}\n')
    run.write("shipping.js", "export const shippingCost = (total) => 5;\n")
    run.commit("chore: initial shop")
    git(run.repo, "push", "-q", "origin", "main")
    run.cwd = run.repo.parent


def existing_run(run, status):
    """A run bound to the orchestrator's terminal, with one task in `status`."""
    folder = run.state / "runs" / "eval-run"
    folder.mkdir(parents=True)
    task = {"id": "SHOP-12", "key": "SHOP-12", "repo": str(run.repo), "title": "Free shipping from 50 euros",
            "branch": BRANCH, "parents": [], "status": status, "round": 0, "prs": [5] if status == "pr_open" else [],
            "ticket": "none", "ticket_enabled": False, "worker_name": "12_free-shipping_w",
            "validator_name": "12_free-shipping_v"}
    (folder / "state.json").write_text(json.dumps({"run": "eval-run", "root": str(run.cwd), "repo": str(run.repo),
                                                  "cap": 4, "started": 0, "tasks": {"SHOP-12": task}}))
    (run.state / "runs" / "by-terminal").mkdir()
    (run.state / "runs" / "by-terminal" / "eval-terminal").write_text("eval-run")


def pushed_task(run):
    """The task's branch, finished and pushed, checked out in its worktree."""
    wt = run.repo / ".claude" / "worktrees" / "SHOP-12"
    git(run.repo, "worktree", "add", "-q", "-b", BRANCH, str(wt))
    (wt / "shipping.js").write_text("export const shippingCost = (total) => (total >= 50 ? 0 : 5);\n")
    git(wt, "commit", "-qam", "feat(SHOP-12): free shipping from 50")
    git(wt, "push", "-q", "origin", BRANCH)
    return wt
