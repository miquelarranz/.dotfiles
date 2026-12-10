---
name: gap-check
description: Compare a PRD and its Technical Design Doc against each other and against the real codebase, and report requirements the TDD does not cover, TDD assumptions that do not match the system, and corner cases neither document handles. Output is questions for the PM and the TDD author, never edits. Only runs when the user types /gap-check.
disable-model-invocation: true
---

# Gap check

Usage: `/gap-check <PRD> <TDD> [repos...]`. Each document is a Notion URL, a Confluence page, a local file or pasted text. If only one is given, ask once for the other (a TDD with no PRD can still be checked for assumptions and corner cases: say so and continue). Repos default to the ones the TDD names; match them to folders under the working directory (`ls`, `git remote -v`). If a named repo is not on disk, say so and skip the code checks for it instead of guessing.

The goal is **findings someone can act on**: a question for the PM, a correction for the TDD author, or a missing case. It does not rewrite either document and never edits the sources.

## Steps

### 1. Read both documents fully

Read the PRD and the TDD completely (`notion-fetch`, tracker skill lookup for Confluence, or the file). Load deferred tools with ToolSearch. Then extract:

- **PRD requirements** as atomic items `R1, R2...`: one behaviour or constraint each, with a short quote or section reference. Include non-goals and success metrics as their own items (`N1`, `M1`).
- **TDD design points**: components, API/schema/contract changes, flows, rollout plan, and every **claim about the existing system** (endpoint X exists and returns Y, table Z has column W, flag F, service S owns it, limit L).

### 2. Traceability matrix

Map every `R` to the TDD section that addresses it. Status per row: `covered`, `partial` (say what is missing), `missing`, `contradicted` (the TDD does the opposite or something incompatible), or `unclear` (the PRD itself is ambiguous). Also list TDD work that no requirement asks for (scope creep or a hidden requirement).

### 3. Reality check against the code

Verify each TDD claim about the existing system in the repos, in parallel (up to 3 `Explore` agents in one message, split by repo or area, "medium" breadth). Each agent gets the exact claims to verify and returns, per claim: `confirmed`, `wrong`, `not found` or `partly`, with `path:line` evidence. Also ask them to report anything in the code that the TDD's change would break or must also touch (other callers, consumers, serialisers, permission checks, clients, docs/OpenAPI), since this is where gaps hide.

### 4. Corner-case lenses

Run one agent per lens, in parallel (a `general-purpose` agent each, handed the extracted requirements, the design points, and the code facts from step 3, not the raw documents' prose to rephrase). Each lens returns candidate gaps only, each with: what is missing, why it matters (a concrete failing scenario), and its evidence (a quote from the PRD/TDD or a code path). Lenses:

1. **Product and user flows**: every state of the flow (empty, first-time, partial, error, retry, undo), who is affected, edge inputs, copy or UX implications, behaviour for existing users and existing data.
2. **Data and compatibility**: migrations and backfills, existing rows that violate new rules, API/event/schema backwards compatibility, versioned clients, ordering of deploys across services, rollback.
3. **Access, tenancy and limits**: permissions and roles, entitlements and plan limits, multi-account and cross-account access, rate limits, quotas, abuse.
4. **Failure and concurrency**: timeouts, partial failure across services, retries and idempotency, duplicate or out-of-order events, races, large inputs, dependency outages.
5. **Rollout and operations**: feature flags and their on/off combinations, progressive rollout, observability (what you would alert on), support and runbook impact, data deletion/privacy obligations.
6. **Frontend** (only when the PRD or TDD touches UI): accessibility, i18n, loading/empty/error states, responsive behaviour, analytics events.

Drop a lens that does not apply and say so in one line.

### 5. Verify before reporting

Every candidate gap goes through one adversarial pass (a fresh agent per batch of about 8): "Is this really not addressed anywhere in the PRD or TDD, and is the scenario real in this system? Try to refute it with the documents and the code." Keep only what survives. Anything the documents already answer, anything that is generic advice with no concrete scenario here, and anything with no evidence is dropped. Prefer 10 solid findings to 40 plausible ones.

### 6. Report

Present in the terminal (do not write a file; offer to save it to the research folder afterwards, per `research_dir` in `~/.claude/machine.json`, only if the user says yes):

```
## Gap check: <feature>
PRD: <link>   TDD: <link>   Repos checked: <list>   Date: <today>

### Verdict
<2-3 sentences: is the TDD ready to build from, and what are the blockers>

### Coverage
Covered N/M requirements. Missing: R4, R9. Partial: R2. Contradicted: R7. Unclear: R5.
| Req | Requirement (short) | TDD section | Status | Note |

### Findings
**Blocking (answer before building)**
1. <title>: <what is missing / wrong>. Why it matters: <scenario>. Evidence: <quote or path:line>. Ask: <PM | TDD author | both>: <the question>
**Should clarify**
...
**Worth considering**
...

### TDD assumptions that do not match the system
| Claim | Reality | Evidence |

### Questions for the PM
- ...
### Questions for the TDD author
- ...
```

Finish with the single most important thing to resolve first.

## Rules

- Evidence or it does not go in: every finding quotes a requirement or design point, or cites `path:line`.
- Separate the three kinds of gap clearly: the PRD is silent or ambiguous (PM's question), the TDD does not cover the PRD (author's gap), the TDD is wrong about the system (correction). Do not blame the wrong document.
- Do not invent requirements. A corner case is a question ("what happens when X?"), not a claim that the product must do Y.
- Do not pad with generic checklists. If a lens finds nothing real, report nothing for it.
- Never modify the PRD, the TDD or any code.
