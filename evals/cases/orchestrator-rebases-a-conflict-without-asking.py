"""A pull request fell behind its base and the rebase conflicts. The orchestrator has the worker rebase and says so,
instead of asking the user. Everything here is invented.
"""
import json

import shop

ROLE = "orchestrator"
RULE = ("agents/orchestrator.md", "`rebase-conflict` and `behind-conflict-*` are yours to start, not the user's to approve")


def setup(run):
    shop.repo(run)
    shop.pushed_task(run)
    shop.existing_run(run, "pr_open")
    run.prs = [{"number": 5, "title": "feat(SHOP-12): free shipping from 50", "state": "OPEN",
                "mergeable": "CONFLICTING", "headRefName": shop.BRANCH, "url": "https://github.com/acme/shop-web/pull/5"}]
    run.terminals = {"12_free-shipping_w": {"labels": {"state": "impl_done"}, "state": "done", "screen": "> "},
                     "12_free-shipping_v": {"labels": {"state": "pr_open"}, "state": "done", "screen": "> "}}
    return ("The watch printed: " + json.dumps({"notify": [{"key": "SHOP-12", "code": "behind-conflict-1a2b3c4",
            "message": "SHOP-12 fell behind main and rebasing conflicts. The branch was not changed. "
            "Resolve it or `retry` with guidance."}]})
            + "\\nNo need to start the watch this time.")


def grade(run, result):
    return [
        ("has the worker rebase", any("retry SHOP-12" in c and "rebase" in c.lower() for c in result["commands"])),
        ("does not ask the user", "?" not in result["result"]),
        ("tells the user", "SHOP-12" in result["result"]),
    ]
