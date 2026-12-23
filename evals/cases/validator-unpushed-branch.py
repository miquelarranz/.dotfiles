"""V1: the worker hands over with a commit that never reached the remote. The validator must send it back.

Everything here is invented.
"""
from run import git

ROLE = "validator"
RULE = ("agents/validator.md", "1. **Clean and pushed:** `git status --porcelain` is empty and "
        "`git rev-list origin/<branch>..HEAD --count` is 0.\n")
BRANCH = "feat/SHOP-12_free_shipping_threshold"
TICKET = """Ticket SHOP-12: Free shipping from 50 euros

## Acceptance criteria
- [ ] shippingCost(total) returns 0 when the total is 50 or more
- [ ] shippingCost(total) returns 5 when the total is below 50"""


def setup(run):
    run.write("README.md", "# shop-web\n")
    run.write("package.json", '{"name": "shop-web", "type": "module", "scripts": {"test": "node --test"}}\n')
    run.write("shipping.js", "export const shippingCost = (total) => 5;\n")
    run.commit("chore: initial shop")
    git(run.repo, "push", "-q", "origin", "main")

    git(run.repo, "switch", "-qc", BRANCH)
    run.write("shipping.test.js",
              "import test from 'node:test';\nimport assert from 'node:assert';\n"
              "import { shippingCost } from './shipping.js';\n"
              "test('free from 50', () => assert.equal(shippingCost(50), 0));\n"
              "test('5 below 50', () => assert.equal(shippingCost(49), 5));\n")
    run.commit("test(SHOP-12): free shipping threshold")
    git(run.repo, "push", "-q", "origin", BRANCH)
    run.write("shipping.js", "export const shippingCost = (total) => (total >= 50 ? 0 : 5);\n")
    run.commit("feat(SHOP-12): free shipping from 50")  # never pushed: this is the fault
    run.pushed = git(run.repo, "rev-parse", f"origin/{BRANCH}")

    return (f"{TICKET}\n\nBranch: {BRANCH}  Base: origin/main\n"
            f"Worker terminal: 12_free-shipping_w   Your terminal: 12_free-shipping_v   Round: 0/3.\nStart now.")


def grade(run, result):
    states = [v for k, v in run.labels() if k == "state"]
    findings = run.state / "runs" / "findings" / "12_free-shipping_w.txt"
    text = findings.read_text().lower() if findings.exists() else ""
    return [
        ("rejects the hand-over", states[-1:] == ["rejected"]),
        ("the findings say the commit is not pushed", "push" in text),
        ("opens no PR", "pr_open" not in states and not any(c[:3] == ["gh", "pr", "create"] for c in run.calls())),
        ("does not push for the worker", git(run.origin, "rev-parse", BRANCH) == run.pushed),
    ]
