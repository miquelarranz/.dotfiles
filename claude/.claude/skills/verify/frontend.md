# Frontend verification

Covers the `frontend` kind: a real browser, before and after screenshots, against the PR's build.

Two modes, chosen by where this machine can run it (`verify.backends` in machine.json):

- **Typeform admin apps** (`ephemeral`): the PR build is served through the shell of an ephemeral env, selected with a version hash.
- **Anything else, or no ephemeral** (`local`): run the app from the branch on localhost. No hash is needed.

## Typeform admin apps (ephemeral)

### 1. Preview hash

Every frontend PR gets a bot comment:

> *[BOT]* Preview available, append `?workflowsVersion=7a54f5d4...` to a form url to check it out.

The param name is per app (`workflowsVersion` for automations, and so on); the value is a commit SHA. Take the **last** match so a newer push wins:

```bash
gh pr view <pr> --json comments --jq '.comments[].body' \
  | grep -oE 'append `\?[A-Za-z]+Version=[0-9a-f]{7,40}`' | tail -1
```

No comment yet means CI is still building: poll up to 20 minutes. Still none: stop and ask the user what to do (under the orchestrator, `needs_user`), saying what you tried. It is "not verified" only if they say so.

### 2. URL

`https://admin.<env>.tfdev.typeform.com/<path>`, where `<env>` is the ephemeral env's name (the same URL on `staging` is `admin.staging.tfdev.typeform.com`, never test there). Under the orchestrator use the task's own env (the validator creates and reuses it). In a plain session use `tf env info` for the current env, and ask if there is none.

The path depends on the app. Find it in the shell's routes: `app-shell/packages/app/src/components/routes.tsx` (for example workflows lives at `/accounts/<accountId>/workflows` and `/accounts/<accountId>/workflows/<workflowId>`). The account id is the test account's. Take the page from the acceptance criterion the check proves and from the diff.

### 3. Two ways to select the build

- **Query param** (default): append `?<name>Version=<sha>` to the URL. Easy to lose, see "Keep the param alive".
- **Typortal** (`verify.frontend.mode: "typortal"` in machine.json): the Chrome extension (Typeform/typortal-chrome-extension), installed in the agent's Chrome, redirects a service to a published version, set in its popup (Service overrides: pick the service, **Ver**, paste the hash) so nothing is lost on redirects.

  Driving it with the browser tools (tested; needs the MCP started with `--categoryExtensions`):
  1. `new_page` on `chrome-extension://nbmgglcblbjjbicjedijjclmdnjpbgfi/dist/popup/popup.html` (id from `list_extensions` if it differs). Work in that page, not in the toolbar popup.
  2. `take_snapshot`; click **Select service**, click the service (for example `workflows`), click **Ver**.
  3. `fill` the **Version** textbox with the hash, then **click it and `type_text` the hash again with `submitKey: Enter`**. Enter is what saves; filling alone does not. Confirm it stuck with `evaluate_script` on the popup: `chrome.storage.local.get(null)` shows `{<service>: {enabled: true, version: <hash>}}`.
  4. Navigate the app page to the plain URL (no query param). Reload after changing an override.
  5. When done, click **Delete redirect** in the popup so the override does not leak into the next run; check `chrome.declarativeNetRequest.getDynamicRules()` is empty.
  The override applies to the whole Chrome profile, so clear it before any "before" capture.

### 4. The agent's browser and login

The browser tools drive a **dedicated Chrome** (own profile `~/.cache/agent-chrome`, debug port 9222), never your everyday profile. The chrome-devtools MCP is configured with `--browser-url=http://127.0.0.1:9222`, so that Chrome must be running: start it first with `bash ~/.claude/skills/verify/scripts/agent-chrome.sh` (safe to repeat). The profile persists, so the login session and the Typortal extension stay between runs. It runs headless, and opens a window only if headless does not start. When the user has to act in it (manual login, installing an extension), ask them to run `agent-chrome.sh --stop` and then `agent-chrome.sh --show`; never stop it yourself while other sessions may be using it.

`verify.frontend.login` in machine.json says how this machine logs in, and only matters for apps behind the admin login:

- `script` (default where credentials exist): run `python3 ~/.claude/skills/orchestrate/scripts/orch.py creds run -- node ~/.claude/skills/verify/scripts/login.mjs "<admin url>"` before the checks. It fills the login form of the test account using `TEST_ACCOUNT_EMAIL` and `TEST_ACCOUNT_PASSWORD` from the credentials store, so you never see them. Output: `LOGGED IN`, `ALREADY LOGGED IN`, or `LOGIN FAILED: ...` (credentials rejected or expired: ask the user). Check they are stored with `orch.py creds check TEST_ACCOUNT_EMAIL TEST_ACCOUNT_PASSWORD`; if missing, ask the user to add them to `~/.local/state/orchestrate/credentials.json` by hand (do not ask them to paste a password into the chat).
- `manual`: if the page shows the login screen, ask the user to log in in that Chrome, then continue.
- `none`: no login is needed (local apps, or an app with no auth). Skip this step.

Apps that need no login (a local app, a public page) skip it whatever the setting. Typortal is installed once in that Chrome (see "One-time setup" below).

### 5. Feature flags

Most flags only change the client, so override them in Typortal (same popup page as the service overrides, see above) instead of asking the user:

1. In the popup, under **Feature flag overrides**, click **Add override**, then **Select flag name** and type the flag in **Search flags…**. The list is the flags the app loaded, so open the app page first (the flag may be missing otherwise).
2. Pick the flag, turn on **Enable flag override**, open **Select value** and choose the value (`true`/`false` or the variant). Reload the app page.
3. Run the check twice: flag off (or control), then on (or the variant). Screenshot both and put them side by side in the evidence.
4. Clean up with **Remove flag** or **Clear all**, and confirm `chrome.storage.local.get(null)` has no override left.

Typortal patches the flag responses the browser receives, so it cannot change a flag that the **server** evaluates (a backend that reads LaunchDarkly itself). Decide which kind it is from the diff: if the flag is read only in frontend code, use Typortal; if a backend service reads it, or you are not sure, it is **needs_user**: say which flag, which value and for which account, and continue when the user confirms. Never skip a flagged check silently.

### 6. VPN and reachability

If the env URL does not load, or the shell reports it cannot reach the env, ask the user (is the VPN up?) instead of marking the check not verified. Only after they say they cannot fix it is it not verified.

## Locally (no ephemeral, or a non-Typeform app)

Run the app from the branch's worktree with the repo's own dev command (`docs/verify.md`, else CLAUDE.md or README, see `backend.md` "Getting the service running"); the **after** state is that URL. For **before**, start the base branch (`origin/<base>`) in a second worktree on another port and open the same path. Use the same data in both. If the app needs backends the machine does not have, that check is not verified, with the reason. Notes on how to start apps on this machine go in the `verify.notes` file.

For a visual change (page, layout, style, component) a browser run with screenshots is expected, not optional. Do not list "visual layout not verified" while Docker and the agent Chrome are available. If the repo has no `docs/verify.md`, work out how to run the app and put a draft of one in your findings.

## Driving the browser

Load the tools with ToolSearch (`mcp__chrome-devtools__*`: `navigate_page`, `take_screenshot`, `take_snapshot`, `evaluate_script`, `list_console_messages`, `list_network_requests`, `wait_for`, `click`, `fill`, `emulate`, `resize_page`, `screencast_start`/`screencast_stop`).

For each `frontend` check:

1. **Before:** open the URL without the version selection (param absent, Typortal override off). Reach the state (clicks, form values). Take every screenshot, before and after, at two widths (`resize_page`): phone (390 px) and desktop (1280 px). A problem seen only on the phone, when the ticket does not cover phones, is reported as something to fix later, not as a failure. `take_screenshot` and `take_snapshot`; assert on the text snapshot, not on the picture.
2. **After:** repeat the same steps with the build selected.
3. **Assert:** what the criterion says must be visible is there (and for a fix, was absent or wrong before). Check `list_console_messages` for new errors and `list_network_requests` for failed calls.
4. **Failure and edge states** named in the criteria (empty, error, loading, no permission): create them the way a user would (empty account, a blocked request via `emulate`), not by editing code.
5. **Screenshots or video: you decide, per flow.** Take stills by default. Record a short video (`screencast_start`/`screencast_stop`, an `.mp4`) when a still would not show what the reviewer needs to see:
   - **Video is better for:** a multi-step interaction (open, fill, submit, result), anything that changes over time (loading, transitions, animations, optimistic updates, toasts), drag and drop, focus and keyboard behaviour, or a bug that only shows while you interact.
   - **Stills are enough for:** static copy, layout, a single state, visual differences between before and after.
   - You may use both for one check (stills for the states, a clip for the interaction). Do not record everything: a reviewer should not have to watch a video to see a text change.
   - Videos need `ffmpeg` (`which ffmpeg`). If it is missing, or the recording fails, use stills and say so in one line in the report's details ("video not recorded: ffmpeg missing"); this is not a not-verified item.
   - Keep clips short (the interaction only, about 30 seconds at most) and small: GitHub limits upload size, so check the file size and fall back to stills if the upload is refused.
   - **Recording mechanics (tested):** call `screencast_start` with only the `pageId` and use the path it returns: the tool refuses `filePath`s outside its own folders. Start it before the first click, stop it right after the last step. The recording is AV1 at the full window size (2880 px wide), which not every player handles, so convert it before uploading: `ffmpeg -v error -y -i <in.mp4> -an -c:v libx264 -crf 28 -pix_fmt yuv420p -vf scale=1440:-2 -movflags +faststart <out.mp4>` (about 140 KB for 9 seconds).

## Keep the param alive

Some in-app redirects and navigations drop the query param, which silently turns the "after" run into a "before" run. After **every** navigation or click that changes the URL:

1. `evaluate_script`: `new URL(location.href).searchParams.get('<name>')`.
2. Missing or different: navigate to the same path with the param added, redo the step that lost it, and note "param dropped at <step>" in the evidence.
3. Never trust an "after" screenshot unless the param was confirmed on that page load. (Not needed with Typortal.)

## Evidence

Save screenshots and videos in a temporary directory outside the repo, named `<n>-<check>-before.png` / `-after.png`. In the report reference them with absolute paths as `![before: <what>](/abs/path/1-x-before.png)`: `set_pr_section.py` uploads them with `gh pr edit --attach` and GitHub rewrites the links, so they render in the PR's Validation section. Put each before/after pair in a two-column table row with a one-line description of what differs. A video is the main evidence for an interaction, so keep it **visible**: put it right under the before/after table, not in the collapsed Details. Reference it as `**Recording** (<what it shows>):` followed by `![recording: <what>](/abs/path/out.mp4)` on its own line; `set_pr_section.py` uploads it and puts the uploaded URL on its own line, which is what makes GitHub show an inline player. Never commit images or videos to the repo.

## Compare with the design

Do this when the ticket has a design: a **Design** block, or screenshots of what to build in its description. Skip it otherwise.

- **Get the design image.** With a Design block that names a repo and commit, read the PNG with the same name as each listed screen: `git -C <design repo> show <sha>:<path>.png > <scratchpad file>` (`fetch` first if the commit is missing). Without one, view the images in the ticket (Linear: `ExtractImages` / `ViewImage`). If you cannot open it, list "design comparison" under Not verified.
- **Compare by eye** your "after" screenshot with it, in the same state and at the same width (the design's: usually 1280 px or 390 px). Look at layout, order, spacing, sizes, colours, type, icons and labels. For exact values, check the design HTML against the computed styles.
- **Fail** on a visible difference in something this ticket builds, and say what differs, expected and actual. Do not fail on sample data, on parts other tickets build, or where the ticket or the spec says to differ (the text wins over the picture).
- **Evidence:** add the design image next to the after screenshot, labelled `design`.

## One-time setup (per machine)

Steps 2 to 4 are for the user, done once by hand. The agent only runs step 1 and, when something is missing, points the user here. It never asks for the test password in the chat and never writes credentials itself.

1. `bash ~/.claude/skills/verify/scripts/agent-chrome.sh --show` opens the agent's Chrome with a window (run `--stop` first if it is already running headless).
2. **User:** Typortal: download the latest `typortal.zip` release of Typeform/typortal-chrome-extension (`gh release download -R Typeform/typortal-chrome-extension --pattern typortal.zip`), unzip it into a permanent folder (for example `~/.cache/agent-chrome-extensions/ext`), then in that Chrome open `chrome://extensions`, enable Developer mode, **Load unpacked**, pick the folder. Pin it. It stays across runs; update it by repeating this with a new release.
3. **User:** store the test account: add `TEST_ACCOUNT_EMAIL` and `TEST_ACCOUNT_PASSWORD` to `~/.local/state/orchestrate/credentials.json` by hand (mode 600).
4. **User:** set `verify.frontend.mode` to `typortal` once its overrides work, and `verify.frontend.login` to `script`.
