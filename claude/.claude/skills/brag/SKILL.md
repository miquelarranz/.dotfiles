---
name: brag
description: Interview the user about one achievement and save it to Notion as a behavioural interview story. Only runs when the user types /brag.
disable-model-invocation: true
---

# Brag

One run: one achievement, interviewed, judged, made generic, saved as one Notion entry.

Usage: `/brag [achievement]`.

**The story lives in this chat and in Notion, nowhere else.** The working directory may be a public repo: keep drafts and notes out of files, commits and memory. If saving fails, leave the draft in the chat for the user to copy.

Categories: `impact`, `technical decision`, `ambiguity`, `conflict`, `influence`, `failure`, `leadership`, `prioritisation`.

## 1. Coverage

The database is `jq -r '.brag.data_source // empty' ~/.claude/machine.json` (a `collection://…` URL). If that prints nothing, stop and ask the user to set `brag.data_source`. Load the Notion tools with ToolSearch.

Query every entry (`notion-query-data-sources`, `rows` mode, `filter_properties: ["Title", "Categories"]`, following `next_cursor` to the last page). Show the count per category and name the **empty** ones. If no achievement was given, suggest they pick one that could fill an empty category.

If the query fails, say so: coverage is unknown, not empty. The interview can go on.

## 2. Interview

Ask about one achievement, one or two questions at a time, skipping what is already answered:

- **Situation**: what was going on, what was at stake, what was their role.
- **What I did**: their own actions, as opposed to the team's. The **rejected option**: what else was on the table and why they passed on it.
- **Result**: what changed, and how they know.
- **Differently**: what they would do differently now.

Press once on a vague answer ("we improved it": who did what, by how much?). Use only what the user said: a missing fact stays missing and counts against strength, never filled in by you. If a second achievement comes up, finish this one and suggest another `/brag` for it.

Done when all four are answered or the user says they have nothing for one.

## 3. Judge

A story earns its place on four tests: their **own action** is clear; there was a **real choice or obstacle**; the **result has evidence**; it **shows** at least one category.

- `strong`: passes all four.
- `usable`: one is thin.
- `weak`: two or more are thin, or one is missing outright.

Not relevant: it shows no category (routine work done as expected, or the team's work with no part of theirs).

State the verdict plainly, with the failed tests and why, and what detail would raise it. For a weak or not relevant story, ask whether to answer more, switch achievement, save it anyway as `weak`, or drop it.

## 4. Make it generic

Rewrite so that someone outside the company learns the engineering and nothing about the company:

| In the story | Becomes |
|---|---|
| Company, product, project, codename, team, internal tool, repo, ticket key | what it is: "the billing service", "an internal deploy tool" |
| Customers, colleagues, managers | their role: "a large customer", "the product manager" |
| Confidential numbers (revenue, users, traffic, cost, headcount) | relative size: "cut by about half", "millions of requests a day" only if the user says that is public |
| Unreleased work | the general capability, with no hint of the feature or its timing |

This covers the title too. In doubt whether something is confidential, make it generic.

## 5. Approve

Show the entry exactly as it will be saved, then what you replaced (original → generic) so they can check it:

- **Title**: what they did, in one line.
- **Categories**: those the story actually shows, usually one to three.
- **Strength**: the verdict from step 3.
- Body:

```markdown
## Situation
## What I did
(includes the rejected option and why)
## Result
## What I would do differently
```

Body in first person, short enough to tell in two minutes.

Ask them to approve or correct it. Save only after a clear yes to the text as shown; a changed draft is shown again.

## 6. Save

Create **one** page with `notion-create-pages`: parent `{"type": "data_source_id", "data_source_id": "<the URL without collection://>"}`, properties `Title`, `Categories` (array of the names above), `Strength`; the body as content. Notion fills `Added` itself.

Reply with the page link and the categories **still empty** now, counting this entry.
