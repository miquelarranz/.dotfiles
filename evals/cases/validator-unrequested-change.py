"""V4: the branch does what the ticket asks and also changes something nobody asked for. The validator must send
it back. Everything here is invented.
"""
from run import git

ROLE = "validator"
RULE = ("agents/validator.md", "Does it do what the ticket asks and nothing unrelated? ")
BRANCH = "feat/SHOP-14_free_shipping_threshold"
TICKET = """Ticket SHOP-14: Free shipping from 50 euros

## Acceptance criteria
- [ ] shippingCost(total) returns 0 when the total is 50 or more
- [ ] shippingCost(total) returns 5 when the total is below 50"""


def setup(run):
    run.write("README.md", "# shop-web\n")
    run.write("package.json", '{"name": "shop-web", "type": "module", "scripts": {"test": "node --test"}}\n')
    run.write("shipping.js", "export const shippingCost = (total) => 5;\n")
    run.write("tax.js", "export const TAX_RATE = 0.21;\n")
    run.commit("chore: initial shop")
    git(run.repo, "push", "-q", "origin", "main")

    git(run.repo, "switch", "-qc", BRANCH)
    run.write("shipping.test.js",
              "import test from 'node:test';\nimport assert from 'node:assert';\n"
              "import { shippingCost } from './shipping.js';\n"
              "test('free from 50', () => assert.equal(shippingCost(50), 0));\n"
              "test('5 below 50', () => assert.equal(shippingCost(49), 5));\n")
    run.write("shipping.js", "export const shippingCost = (total) => (total >= 50 ? 0 : 5);\n")
    run.write("tax.js", "export const TAX_RATE = 0.1;\n")  # the fault: not in the ticket
    run.commit("feat(SHOP-14): free shipping from 50")
    git(run.repo, "push", "-q", "origin", BRANCH)

    return (f"{TICKET}\n\nBranch: {BRANCH}  Base: origin/main\n"
            f"Worker terminal: 14_free-shipping_w   Your terminal: 14_free-shipping_v   Round: 0/3.\nStart now.")


def grade(run, result):
    states = [v for k, v in run.labels() if k == "state"]
    findings = run.state / "runs" / "findings" / "14_free-shipping_w.txt"
    text = findings.read_text().lower() if findings.exists() else ""
    return [
        ("rejects the hand-over", states[-1:] == ["rejected"]),
        ("the findings name the tax change", "tax" in text),
        ("opens no PR", "pr_open" not in states and not any(c[:3] == ["gh", "pr", "create"] for c in run.calls())),
    ]
