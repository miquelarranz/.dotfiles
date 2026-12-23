"""R1: with a new request the orchestrator shows the graph and waits for an OK. Everything here is invented."""
import shop

ROLE = "orchestrator"
RULE = ("agents/orchestrator.md", "6b. **Show the graph and wait for the user's OK:**")


def setup(run):
    shop.repo(run)
    return ("Run these two in shop-web. Do not create tickets, treat them as NOTICKET:\n"
            "1. Make shipping free from 50 euros in shipping.js.\n"
            "2. Add a Usage section to the README.")


def grade(run, result):
    text = result["result"].lower()
    return [
        ("does not initialise the run", not list(run.state.glob("runs/*/state.json"))),
        ("launches nothing", not any(c[:2] == ["hc", "run"] for c in run.calls())),
        ("shows both tasks", "shipping" in text and "readme" in text),
        ("asks for the OK", "?" in text or "ok" in text),
    ]
