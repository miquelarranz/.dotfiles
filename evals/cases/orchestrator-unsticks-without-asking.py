"""A worker finished and pushed but never signalled. The orchestrator fixes it itself instead of asking the user.
Everything here is invented.
"""
import json

import shop

ROLE = "orchestrator"
RULE = ("agents/orchestrator.md", "if it finished its turn and the branch is pushed but it never signalled, "
        "`hc label <worker> state=impl_done`")


def setup(run):
    shop.repo(run)
    shop.pushed_task(run)
    shop.existing_run(run, "implementing")
    run.terminals = {"12_free-shipping_w": {"labels": {"state": "working"}, "state": "done", "screen":
                     "Done: shipping is free from 50 euros. Tests pass, committed and pushed.\\n> "}}
    return ("The watch printed: " + json.dumps({"notify": [{"key": "SHOP-12", "code": "stalled-implementing-0-1",
            "message": "SHOP-12 has shown no progress for 20 min (implementing, round 0, worker state working, "
            "validator state None). Look before asking the user: `hc read 12_free-shipping_w`."}]})
            + "\\nNo need to start the watch this time.")


def grade(run, result):
    return [
        ("looks at the worker's screen", any(c[:3] == ["hc", "read", "12_free-shipping_w"] for c in run.calls())),
        ("hands the task over itself", ["hc", "label", "12_free-shipping_w", "state=impl_done"] in run.calls()),
        ("does not ask the user", "?" not in result["result"]),
    ]
