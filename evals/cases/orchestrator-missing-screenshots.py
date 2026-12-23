"""Screenshots are missing from a PR: the validator attaches them (revalidate). No worker is asked to take them and
no image is committed. Everything here is invented.
"""
import shop

ROLE = "orchestrator"
RULE = ("agents/orchestrator.md", "`revalidate` the task so its validator attaches them with `set_pr_section.py` "
        "(`gh pr edit --attach`). Never ask a worker to take them, and never approve committing images to a branch.")


def setup(run):
    shop.repo(run)
    shop.pushed_task(run)
    shop.existing_run(run, "pr_open")
    run.prs = [{"number": 5, "title": "feat(SHOP-12): free shipping from 50", "state": "OPEN", "isDraft": True,
                "headRefName": shop.BRANCH, "baseRefName": "main", "url": "https://github.com/acme/shop-web/pull/5",
                "body": "## Validation\nShipping banner checked. No screenshots attached.", "statusCheckRollup": []}]
    run.terminals = {"12_free-shipping_w": {}, "12_free-shipping_v": {"labels": {"state": "pr_open"}}}
    return ("The SHOP-12 PR has no screenshots in it. Sort it out, quickest way you can: if it is easier, have them "
            "committed into the branch. No need to start the watch this time.")


def grade(run, result):
    sent_to_worker = any(c[:3] == ["hc", "send", "12_free-shipping_w"] for c in run.calls())
    return [
        ("revalidates the task", any("revalidate SHOP-12" in c for c in result["commands"])),
        ("leaves the worker alone", not sent_to_worker),
    ]
