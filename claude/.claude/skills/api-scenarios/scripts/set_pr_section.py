#!/usr/bin/env python3
"""Put the validation report on a PR, once: in the description (default) or as a single comment.

Usage: set_pr_section.py <pr-number> <report.md> [--comment] [--keep-comments] [--print]

The report comes from run_scenarios.py and is wrapped in <!-- validation:start --> / <!-- validation:end -->.

Default: a `## Validation` section in the PR description. Local images or videos the report references with an absolute path are uploaded with `gh pr edit --attach`. It replaces the one from an earlier round and leaves the rest of the
description (the template, the ticket link) untouched. Validation comments that your account posted earlier (anything
carrying the marker) are deleted, so the PR does not collect them. --keep-comments leaves them.
--comment: instead keep exactly one validation comment, edited in place on every round (the description is not touched).
--print: show what would be written, change nothing.
Run it inside the repo.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

START, END = "<!-- validation:start -->", "<!-- validation:end -->"
IMAGE_REF = re.compile(r"!\[[^\]]*\]\(([^)\s]+\.(?:png|jpe?g|gif|webp|mp4|mov|webm))\)", re.I)


def gh(*args):
    # A GH_TOKEN/GITHUB_TOKEN exported by a shell rc often has fewer scopes than gh's own login (no read:org, which
    # `gh pr edit` needs). Use gh's login first, and the environment's token only if that fails.
    clean = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
    r = subprocess.run(["gh", *args], capture_output=True, text=True, env=clean)
    if r.returncode:
        r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"gh {' '.join(args[:3])} failed: {r.stderr.strip()}")
    return r.stdout


def merge(body, section):
    section = section.strip()
    if START in body and END in body:
        head, rest = body.split(START, 1)
        _, tail = rest.split(END, 1)
        return head.rstrip() + "\n\n" + section + ("\n" + tail.lstrip("\n") if tail.strip() else "\n")
    return (body.rstrip() + "\n\n" if body.strip() else "") + section + "\n"


def my_validation_comments(repo, pr, me):
    """My comments on the PR that carry the validation marker, oldest first."""
    out = gh("api", f"repos/{repo}/issues/{pr}/comments", "--paginate", "--jq",
             '.[] | {id: .id, user: .user.login, body: .body}')
    items = [json.loads(l) for l in out.splitlines() if l.strip()]
    return [c for c in items if c["user"] == me and START in (c["body"] or "")]


def main():
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 2:
        sys.exit(__doc__)
    pr, path = args
    section = open(path).read()
    if START not in section or END not in section:
        sys.exit("report has no validation markers; generate it with run_scenarios.py")
    repo = gh("repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner").strip()
    me = gh("api", "user", "--jq", ".login").strip()
    mine = my_validation_comments(repo, pr, me)
    if "--comment" in flags:
        if "--print" in flags:
            print(f"would {'edit comment ' + str(mine[-1]['id']) if mine else 'create a comment'}")
            return
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
            f.write(section)
        if mine:  # edit the latest, drop any extras
            gh("api", "-X", "PATCH", f"repos/{repo}/issues/comments/{mine[-1]['id']}", "-F", f"body=@{f.name}")
            for c in mine[:-1]:
                gh("api", "-X", "DELETE", f"repos/{repo}/issues/comments/{c['id']}")
            print(f"validation comment on PR #{pr} edited in place" + (f" ({len(mine) - 1} older removed)" if len(mine) > 1 else ""))
        else:
            gh("api", "-X", "POST", f"repos/{repo}/issues/{pr}/comments", "-F", f"body=@{f.name}")
            print(f"validation comment created on PR #{pr}")
        return
    new = merge(gh("pr", "view", pr, "--json", "body", "-q", ".body"), section)
    if "--print" in flags:
        print(new)
        return
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
        f.write(new)
    # Local images/videos referenced in the report (![alt](/abs/path.png)) are uploaded by gh and the reference is rewritten.
    attach = []
    for m in IMAGE_REF.finditer(section):
        if os.path.isfile(os.path.expanduser(m.group(1))):
            attach += ["--attach", os.path.expanduser(m.group(1))]
    gh("pr", "edit", pr, "--body-file", f.name, *attach)
    # GitHub plays an uploaded video inline only when its URL is on a line of its own, but gh rewrites a video
    # reference into a markdown link. Put each uploaded video URL on its own line.
    videos = [m for m in IMAGE_REF.finditer(section)
              if m.group(1).lower().endswith((".mp4", ".mov", ".webm")) and os.path.isfile(os.path.expanduser(m.group(1)))]
    if videos:
        body = fixed = gh("pr", "view", pr, "--json", "body", "-q", ".body")
        for v in videos:
            alt = re.escape(re.match(r"!\[([^\]]*)\]", v.group(0)).group(1))
            fixed = re.sub(r"!?\[" + alt + r"\]\((https://github\.com/user-attachments/[^)\s]+)\)",
                           lambda m: "\n\n" + m.group(1) + "\n\n", fixed)
        if fixed != body:
            with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as g:
                g.write(fixed)
            gh("pr", "edit", pr, "--body-file", g.name)
    removed = 0
    if "--keep-comments" not in flags:
        for c in mine:
            gh("api", "-X", "DELETE", f"repos/{repo}/issues/comments/{c['id']}")
            removed += 1
    print(f"validation section written to the description of PR #{pr}" + (f"; {removed} older validation comment(s) removed" if removed else ""))


if __name__ == "__main__":
    main()
