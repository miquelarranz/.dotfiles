#!/usr/bin/env python3
"""Reply, once, to one of Claude's inline review comments on a PR, as the user, marked as automated.

Usage: reply_review.py <pr-number> <comment-id> --text "<what you changed, or why you did not>" [--bots "claude[bot]"]

Guards (it refuses otherwise): the comment must be an inline review comment written by one of --bots (default
claude[bot]), never a person's; it must be the top comment of its thread; and nobody (you earlier) may have replied
with this marker already, so each comment gets one reply. Run it inside the repo.
"""
import argparse
import json
import subprocess
import sys

MARKER = "<!-- orchestrate-review-reply -->"


def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"gh {' '.join(args[:3])} failed: {r.stderr.strip()}")
    return r.stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pr")
    ap.add_argument("comment_id")
    ap.add_argument("--text", required=True)
    ap.add_argument("--bots", default="claude[bot]", help="comma-separated logins whose comments may be answered")
    a = ap.parse_args()
    text = a.text.strip()
    if not text or len(text) > 1500:
        sys.exit("--text must be 1-1500 characters")
    repo = gh("repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner").strip()
    me = gh("api", "user", "--jq", ".login").strip()
    c = json.loads(gh("api", f"repos/{repo}/pulls/comments/{a.comment_id}"))
    if c["user"]["login"] not in [b.strip() for b in a.bots.split(",")]:
        sys.exit(f"REFUSED: comment {a.comment_id} is by {c['user']['login']}, not by {a.bots}. People's comments are the user's to answer.")
    if c.get("in_reply_to_id"):
        sys.exit("REFUSED: that is a reply inside a thread; answer the top comment of the thread")
    if str(c["pull_request_url"]).rstrip("/").split("/")[-1] != str(a.pr):
        sys.exit(f"REFUSED: comment {a.comment_id} belongs to another PR")
    thread = [json.loads(l) for l in gh("api", f"repos/{repo}/pulls/{a.pr}/comments", "--paginate", "--jq", ".[]").splitlines() if l.strip()]
    if any(t.get("in_reply_to_id") == c["id"] and MARKER in (t.get("body") or "") for t in thread):
        sys.exit("REFUSED: this comment already has an automated reply; one reply per comment")
    body = f"🤖 **Automated reply on behalf of @{me}** (orchestrated worker)\n\n{text}\n\n{MARKER}"
    gh("api", "-X", "POST", f"repos/{repo}/pulls/{a.pr}/comments/{a.comment_id}/replies", "-f", f"body={body}")
    print(f"replied to comment {a.comment_id} on PR #{a.pr}")


if __name__ == "__main__":
    main()
