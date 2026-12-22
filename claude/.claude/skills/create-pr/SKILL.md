---
name: create-pr
description: Create a draft GitHub Pull Request from the current local changes with a concise, template-based description that helps reviewers understand what changed at a glance. Works with or without a ticket tracker.
---

## Skill: Create a PR from Current Changes

### When to use
Use when you need to open a **draft GitHub PR** from the current branch changes.

### Rules
- Always create the PR in **draft** mode first.
- Base branch is **main** unless specified otherwise.
- Create the PR with the GitHub MCP (`mcp__github__create_pull_request`) when this machine has it. Without the MCP, use `gh pr create --draft --base <base> --title <title> --body-file <file>`. The result must be identical either way.
- PR description must **only** follow the template below.
- **Do NOT include** anything about test cases or the purpose/why.

### Workflow
1. **Check git status** to ensure changes exist and are ready.
2. **Ensure changes are committed**: if not, commit with a conventional commit message. If a pre-commit hook fails, fix what it reports and commit again; never bypass hooks with `--no-verify`.
3. **Push the branch** to the remote if not already pushed.
4. **Get repository info** with `git remote -v` for the exact owner and repo (mind the capitalisation, "Typeform" not "typeform").
5. **Ticket key (optional).** Look for a key in the branch name (pattern `[A-Z]+-\d+`, e.g. `TU-1234`).
   - Found: use it. Its link is the ticket's real URL, as you were given it (the `Link:` line of a ticket brief, or the URL your tracker returns). Never build a URL from the key; without one, show the key without a link.
   - Not found, and the repo owner is `Typeform`: use `NOJIRA-123` (that organisation's convention).
   - Not found anywhere else: **no ticket**. Omit the ticket line and the scope.
6. **Title** in conventional commit format: `<type>(<scope>): <short summary>` (`<type>`: feat|fix|docs|style|refactor|test|chore; `<scope>`: the ticket key; summary <= 50 chars). With no ticket: `<type>: <short summary>`.
7. **Create it** (MCP, or the `gh` fallback above): exact owner/repo, draft, template-only description. If the repository has its own PR template (`.github/pull_request_template.md`), follow that template instead.

### PR Description Template
```md
Ticket: [<KEY>](<url>)                <- only when there is a ticket

# Summary
Brief overview of what this PR accomplishes

<details>

  <summary>Detailed Changes</summary>

  Detailed list of modifications, new features, or fixes. If the changes are not major, you can summarize them in a few sentences.

</details>
```

### Common Issues & Solutions
- **"No commits between main and branch"**: commit the changes first.
- **"Validation Failed [head: invalid]"**: the branch must be pushed first.
- **Pre-commit hooks failing**: fix what the hook reports and commit again. Do not use `--no-verify`.
- **Wrong repository owner**: check the exact capitalisation in `git remote -v`.
- **No GitHub MCP on this machine**: use the `gh` fallback from the Rules; do not skip the template.
