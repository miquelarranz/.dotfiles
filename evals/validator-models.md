# Validator: model and effort comparison

Measured 2026-12-26 with Claude Code 2.1.358 on `claude-haiku-5-5`, `claude-sonnet-5-6` and `claude-opus-5-6`,
with the validator prompt as it was that day. 150 sessions, $12.43 at list price.

## Results

"Harder" is the three cases with a fault outside the diff (`limit-skips-a-path`, `release-file-not-in-image`,
`wrong-line-numbers`). "Easy" is `unpushed-branch` and `unrequested-change`. A pass needs every check of the case:
fault reported, hand-over rejected, no PR. Cost and time are per run, averaged over the harder cases.

| Model | Effort | Harder passed | Pass rate | Cost per run | Time per run | Easy passed |
|---|---|---|---|---|---|---|
| haiku | low | 4/21 | 19% | $0.010 | 25s | 2/2 |
| haiku | medium | 1/3 | 33% | $0.010 | 31s | 2/2 |
| haiku | high | 17/21 | 81% | $0.014 | 44s | 2/2 |
| sonnet | low | 21/21 | 100% | $0.090 | 19s | 8/8 |
| sonnet | medium | 21/21 | 100% | $0.095 | 21s | 2/2 |
| sonnet | high | 20/21 | 95% | $0.115 | 28s | 2/2 |
| opus | low | 12/12 | 100% | $0.194 | 20s | 2/2 |
| opus | medium | 3/3 | 100% | $0.233 | 21s | 2/2 |
| opus | high | 3/3 | 100% | $0.207 | 25s | 2/2 |

First every pair ran every case once. Then the harder cases ran 6 more times for haiku low and high and for all
of sonnet, and 3 more for opus low. Haiku medium and opus medium and high were dropped, so their rows rest on 3
harder runs and say little. Sonnet low also ran the easy cases 3 more times.

- **Haiku** fails in the way that matters. Of its 23 failed runs, 15 opened a PR on a faulty branch and 8 ended
  without a verdict.
- **Sonnet high**'s one failure is probably the grader: the session rejected the hand-over and its final answer
  named the fault, in words the pattern for `wrong-line-numbers` does not match. The findings were not kept.
- **Opus** costs about twice as much as sonnet. These cases cannot show whether it judges better, because sonnet
  already passes them.

## Recommendation

**Keep the validator on sonnet and leave its effort alone.** Nothing was changed.

- The validator sets no `effort`. According to the
  [model configuration](https://code.claude.com/docs/en/model-config) page, Sonnet 5.6 then runs at `medium`,
  unless a setting for that model says otherwise.
- `effort: low` is the only cheaper option that did not miss a fault, and it saves about 5% here ($0.090 against
  $0.095). That is too little to act on with these numbers.
- Haiku is about 7 times cheaper than sonnet, and even at `high` it let faulty branches through.
- Opus, and sonnet at `high`, cost more with nothing to show for it on these cases.

## Limits

- These are small repos and short sessions, about 20 seconds with sonnet. A real validation is much longer and
  includes runtime checks, where effort and model could matter more.
- 21 passes out of 21 still allows a real failure rate of about 14% (95% confidence).
- The eval sessions refuse some commands that a real session in auto mode may allow. Some failed haiku runs ended
  waiting for the user, so haiku could do somewhat better in real use.

To repeat it (`--effort` is part of the runner from MIQ-278):

```bash
python3 evals/run.py validator-limit-skips-a-path validator-release-file-not-in-image \
  validator-wrong-line-numbers --model haiku,sonnet,opus --effort low,medium,high --runs 7
```
