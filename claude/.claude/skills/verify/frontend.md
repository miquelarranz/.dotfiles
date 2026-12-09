# Frontend verification

Covers the `frontend` kind. Runs against the PR's **preview build**, in a real browser, with before/after screenshots.

## 1. Find the preview parameter

Every frontend PR gets a bot comment like:

> *[BOT]* Preview available, append `?workflowsVersion=7a54f5d4...` to a form url to check it out.

The parameter name is per app (`workflowsVersion` for automations); the value is a commit SHA. Read it from the PR comments and take the **last** match, so a newer push wins:

```bash
gh pr view <pr> --json comments --jq '.comments[].body' \
  | grep -oE 'append `\?[A-Za-z]+Version=[0-9a-f]{7,40}`' | tail -1
```

No comment yet: CI is still building. Poll for up to 20 minutes, then report **not verified: preview not built**. The `after` state needs the param; the `before` state is the same URL without it.

## 2. Which URL and login

The page and state to open come from the acceptance criterion the check proves and from the diff (which screen the changed component lives on). The base URL, the account to use and how the browser is logged in come from `verify.notes` in machine.json. If they are not written there, ask the user once and offer to add them to the notes file. Never type credentials into a page: use an already-logged-in browser profile.

## 3. Drive the browser

Load the browser tools with ToolSearch (`mcp__chrome-devtools__*`: `navigate_page`, `take_screenshot`, `take_snapshot`, `evaluate_script`, `list_console_messages`, `list_network_requests`, `wait_for`, `click`, `fill`, `emulate`, `resize_page`).

For each `frontend` check:

1. **Before:** open the URL without the param. Reach the state (clicks, form values). Same viewport every time (`resize_page`, e.g. 1440x900; add a narrow one only if the ticket asks). `take_screenshot` and `take_snapshot` (the text snapshot is what you assert on).
2. **After:** repeat the same steps with the param. Same screenshot and snapshot.
3. **Assert** from the snapshot, not from the picture: the thing the ticket says must be visible is there (and, for a fix, was absent or wrong before). Also check `list_console_messages` for new errors and `list_network_requests` for failed calls.
4. **Failure and edge states** named in the criteria: empty, error, loading, permission. Create them the way a user would (empty account, blocked request via `emulate` or a network condition), not by editing code.

## 4. Keep the param alive

Some in-app redirects and navigations drop the query param, which silently turns the "after" run into a "before" run. So after **every** navigation or click that changes the URL:

1. `evaluate_script` -> `new URL(location.href).searchParams.get('<name>')`.
2. If it is missing or has a different value: add it back (`navigate_page` to the same path with the param), then redo the step that lost it. Note "param dropped at <step>" in the evidence; it is useful to the reviewer.
3. Never trust an after screenshot taken without confirming the param in that same page load.

## 5. Evidence

Per check: the before and after screenshots, the assertion result, console/network findings. Save screenshots in a temporary directory outside the repo and name them `<n>-<check>-before.png` / `-after.png`.

Images cannot be attached to a PR description from the CLI. Until the user picks an upload route, list the screenshot paths in the report, describe each pair in one line (what differs), and say the images are local. Do not commit them to the repo.
