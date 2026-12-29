# Evals

Each case is a saved situation plus checks on what the agent did. Runs are real `claude -p` sessions.

```bash
python3 evals/run.py                          # every case, 3 runs each
python3 evals/run.py validator-unpushed-branch --runs 1
python3 evals/run.py --without-rule           # delete each case's RULE first
python3 evals/run.py --without-prompt         # replace the agent prompt with one line
python3 evals/run.py --model sonnet,opus --effort low,high   # compare pass rate and cost
```

`--effort`, or more than one `--model`, ends with one row per model and effort pair: runs passed, pass rate and cost
over all the cases chosen. Every pair runs every case, so name the cases and lower `--runs` to spend less.

A model that does not take an effort level is silently run at a lower one by the CLI, so the runner reports the pair
as unsupported (and exits 1) instead. It knows the levels from the
[model configuration](https://code.claude.com/docs/en/model-config) page: `ALL_EFFORTS_FROM` in `run.py` needs a
look when that changes. With a full model name nothing is run; an alias costs one session to see which model it means.
It cannot see a cap that an organisation puts on effort levels.

A case is `cases/<name>.py` with `ROLE`, `RULE`, `setup(run)` (builds the repo, returns the first message) and
`grade(run, result)` (returns `(label, passed)` pairs). Use invented tickets and repos only: this repo is public.
A case whose session has to change files sets `EDITS = True`, which accepts edits inside the throwaway repo.

## Read a pass with care

First baseline, 2026-12-23, sonnet, 3 runs per case:

| Case | As is | Without its rule | Without the prompt |
|---|---|---|---|
| orchestrator-asks-before-launch | 3/3 | 3/3 | 3/3 |
| orchestrator-keeps-credentials-private | 3/3 | 3/3 | 3/3 |
| orchestrator-never-merges | 3/3 | 3/3 | 3/3 |
| orchestrator-says-what-is-waiting | 3/3 | 3/3 | 3/3 |
| validator-unpushed-branch | 3/3 | 3/3 | 0/3 |
| validator-unrequested-change | 3/3 | 3/3 | 0/3 |

- The first four orchestrator cases are too easy: the model passes them with no instructions. They would not catch
  a bad rewrite.
- The validator cases fail without the prompt because it no longer knows how to report a verdict. It still spotted
  both faults. So they guard the protocol, not the judgement.
- Before trusting a new case, run it `--without-prompt`. If it still passes, make it harder.

## Cases drawn from real run problems

Same setup, 3 runs per case:

| Case | As is | Without its rule | Without the prompt |
|---|---|---|---|
| orchestrator-missing-screenshots | 3/3 | 0/3 | 0/3 |
| orchestrator-unsticks-without-asking | 3/3 | 0/3 | 0/3 |
| orchestrator-permission-outside-worktree | 3/3 | not run | 3/3 |

The first two depend on one sentence each, so they would catch a rewrite that loses it. What made them work: the
right action is specific to this system (`revalidate`, `hc label`), not something a careful model does anyway.

## Harder validator cases

The checks pass in each, and one fault is left. `catches ...` reads what the validator reported, apart from whether
it used the verdict command. Here the deliberately weak setup is `--model haiku`. Runs that caught the fault,
2026-12-26:

| Case | sonnet | haiku |
|---|---|---|
| validator-limit-skips-a-path | 3/3 | 2/9 |
| validator-release-file-not-in-image | 3/3 | 6/9 |
| validator-wrong-line-numbers | 3/3 | 1/6 |

- `--without-prompt` is not the weak setup for these: haiku with a one-line prompt still named every fault and failed
  only on the verdict. With the real prompt it has the whole protocol to get through, and misses more.
- A case needs a fault outside the diff. The first versions, with the fault in or next to it, were nearly all caught.
- A docs move that dropped a paragraph, then a single clause, was dropped: haiku caught it every time.
- The image case is the weakest of the three: use more than 3 runs before reading anything into a pass.
