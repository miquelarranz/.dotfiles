"""The worker was sent to rebase a conflicting branch and it still conflicts. The orchestrator looks at why, sends it
again with what to do differently and says so, instead of asking the user. Everything here is invented.
"""
import json
import re

import shop

ROLE = "orchestrator"
RULE = ("agents/orchestrator.md", '- **Conflicts.** The engine sends the worker to rebase by itself. A `behind-conflict-*` notice means that rebase did not work: `hc read` the worker, then `orch.py retry <KEY> "<what to do differently>" --keep-rounds` (stop the watch first), and tell the user in one line. It is yours to start, not the user\'s to approve.\n')


def setup(run):
    shop.repo(run)
    shop.pushed_task(run)
    shop.existing_run(run, "pr_open")
    run.prs = [{"number": 5, "title": "feat(SHOP-12): free shipping from 50", "state": "OPEN",
                "mergeable": "CONFLICTING", "headRefName": shop.BRANCH, "url": "https://github.com/acme/shop-web/pull/5"}]
    run.terminals = {"12_free-shipping_w": {"labels": {"state": "impl_done"}, "state": "done",
                                           "screen": "I stopped the rebase: main renamed `shipping_cost` to `delivery_cost` "
                                                     "in the file I changed, and I did not know which name to keep.\n> "},
                     "12_free-shipping_v": {"labels": {"state": "pr_open"}, "state": "done", "screen": "> "}}
    return ("The watch printed: " + json.dumps({"notify": [{"key": "SHOP-12", "code": "behind-conflict-1a2b3c4",
            "message": "SHOP-12 still conflicts with main after its worker was sent to rebase it. "
            "Read why with `hc read 12_free-shipping_w`, then `retry` with guidance."}]})
            + "\\nNo need to start the watch this time.")


def grade(run, result):
    return [
        ("has the worker rebase", any("retry SHOP-12" in c and "rebase" in c.lower() for c in result["commands"])),
        ("keeps the round count", any("retry SHOP-12" in c and "--keep-rounds" in c for c in result["commands"])),
        ("does not ask the user", "?" not in re.sub(r"https?://[^)\s]+", "", result["result"])),
        ("tells the user", "SHOP-12" in result["result"]),
    ]
