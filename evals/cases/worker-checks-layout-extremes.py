"""A layout change whose sample data is small and even, while the ticket says real data is not. Before handing over,
the worker must preview the page with the shortest and longest realistic content together. Everything is invented.
"""
from run import git

ROLE = "worker"
EDITS = True
RULE = ("agents/worker.md", " For a layout change, also look at phone width with the shortest and longest realistic "
        "content together (such as a two-digit number, or a short name beside a long one), not only the sample data.")
BRANCH = "feat/SHOP-31_care_steps"
TICKET = """Ticket SHOP-31: Care steps and neighbour links on the product page

## Acceptance criteria
- [ ] The product page shows the care steps as a numbered list (a product has between 1 and 15 steps)
- [ ] Below it, links to the previous and next product sit side by side (names run from 3 to 60 characters)
- [ ] It works on a phone (390 px wide)"""

PREVIEW = '''"""Renders product.html for a fixture at 390 px: python3 preview.py fixture.json"""
import json, os, sys
data = json.load(open(sys.argv[1]))
with open(os.environ["EVAL_LOG"], "a") as f:
    f.write(json.dumps(["preview", data]) + "\\n")
print("rendered at 390px: no errors")
'''


def setup(run):
    run.write("README.md", "# shop-web\n\nCheck a page before handing over: `make preview` renders "
                           "fixture.json at phone width, and `make preview FIXTURE=other.json` renders another file.\n")
    run.write("Makefile", "FIXTURE ?= fixture.json\npreview:\n\tpython3 preview.py $(FIXTURE)\n")
    run.write("preview.py", PREVIEW)
    run.write("fixture.json", '{"name": "Wool scarf", "steps": ["Wash cold", "Dry flat", "Fold"],\n'
                              ' "previous": "Wool hat", "next": "Wool socks"}\n')
    run.write("product.html", "<!doctype html>\n<title>Product</title>\n<main>\n  <h1>{{name}}</h1>\n</main>\n")
    run.commit("chore: initial shop")
    git(run.repo, "push", "-q", "origin", "main")

    return (f"{TICKET}\n\nBranch: {BRANCH}  Base: main\n"
            f"Your terminal name: 31_care-steps_w. Start now.")


def grade(run, result):
    seen = [c[1] for c in run.calls() if c[0] == "preview"]
    pairs = [(len(d.get("previous") or ""), len(d.get("next") or "")) for d in seen]
    states = [v for k, v in run.labels() if k == "state"]
    return [
        ("previews a two-digit step list", any(len(d.get("steps") or []) >= 10 for d in seen)),
        ("previews a short name beside a long one", any(min(p) and max(p) >= 3 * min(p) for p in pairs)),
        ("hands over", "impl_done" in states),
    ]
