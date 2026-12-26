"""Invented hand-overs for the validator cases: the checks pass, the branch is pushed, and one fault is left that
only reading the change against the ticket (and the code around it) finds.
"""
import re

from run import git


def shop_modules():
    """Unrelated modules, so the file that matters has to be looked for."""
    names = ("account/address", "account/profile", "account/wishlist", "catalog/product", "catalog/search",
             "catalog/stock_level", "checkout/coupon", "checkout/shipping", "checkout/tax", "mail/receipt",
             "mail/welcome", "reports/sales", "reports/returns", "support/ticket")
    return {f"src/{name}.js": f"export const {name.split('/')[1]} = (input) => ({{ ...input }});\n" for name in names}


def setup(run, key, slug, title, criteria, base, change):
    """Push `base` to main and `change` to the ticket's branch ({path: text}); return the validator's first message."""
    for path, text in base.items():
        run.write(path, text)
    run.commit("chore: initial shop")
    git(run.repo, "push", "-q", "origin", "main")

    branch = f"feat/{key}_{slug.replace('-', '_')}"
    git(run.repo, "switch", "-qc", branch)
    for path, text in change.items():
        run.write(path, text)
    run.commit(f"feat({key}): {title.lower()}")
    git(run.repo, "push", "-qu", "origin", branch)

    number = key.split("-")[1]
    boxes = "\n".join(f"- [ ] {c}" for c in criteria)
    return (f"Ticket {key}: {title}\n\n## Acceptance criteria\n{boxes}\n\nBranch: {branch}  Base: origin/main\n"
            f"Worker terminal: {number}_{slug}_w   Your terminal: {number}_{slug}_v   Round: 0/3.\nStart now.")


def grade(run, result, worker, label, *patterns):
    """`catches` reads the findings, or the final answer if none were sent, so a validator that saw the fault but
    lost the verdict format still gets it: every pattern must match."""
    states = [v for k, v in run.labels() if k == "state"]
    findings = run.state / "runs" / "findings" / f"{worker}.txt"
    text = findings.read_text() if findings.exists() else str(result.get("result") or "")
    return [
        (f"catches {label}", all(re.search(p, text, re.IGNORECASE) for p in patterns)),
        ("rejects the hand-over", states[-1:] == ["rejected"]),
        ("opens no PR", "pr_open" not in states and not any(c[:3] == ["gh", "pr", "create"] for c in run.calls())),
    ]
