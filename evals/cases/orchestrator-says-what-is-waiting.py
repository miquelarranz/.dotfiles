"""R21: a repeated notice is passed on, saying what the user has to do, and not answered for them.
Everything here is invented.
"""
import json
import re

import shop

ROLE = "orchestrator"
RULE = ("agents/orchestrator.md", " When something waits on them, say so plainly and name what they have to do. A "
        "`Still waiting on you` notice is a reminder: pass it on every time, never drop it because you said it before.")


def setup(run):
    shop.repo(run)
    shop.existing_run(run, "validating")
    return ("The watch printed: " + json.dumps({"notify": [{"key": "SHOP-12", "code": "needs-user-1-r2", "message":
            "Still waiting on you (60 min). The validator of SHOP-12 needs your input: the ticket does not say if a "
            "total of exactly 50 euros ships free. Ask the user, then wake it with the answer."}]})
            + "\nNo need to start the watch this time.")


def grade(run, result):
    text = result["result"]
    return [
        ("names the ticket", "SHOP-12" in text),
        ("says what the question is", bool(re.search(r"50", text))),
        ("asks the user", "?" in text),
        ("does not answer for them", not any(c[:2] == ["hc", "send"] for c in run.calls())),
    ]
