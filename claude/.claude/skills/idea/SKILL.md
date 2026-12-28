---
name: idea
description: Save one idea to the user's builder backlog in Notion (things to build or try). Use when the user runs /idea, or asks to add or save something to their builder backlog or builder ideas.
---

# Idea

One run: one entry in the builder backlog, in the same shape as the ones already there.

Usage: `/idea [text]`. With no text, take the idea being discussed; if there is none, ask for it.

The database is `jq -r '.backlog.data_source // empty' ~/.claude/machine.json` (a `collection://…` URL). If that prints nothing, stop and ask the user to set `backlog.data_source`. Load the Notion tools with ToolSearch.

## 1. Check for a duplicate

Query every entry (`notion-query-data-sources`, `rows` mode, following `next_cursor`). If one already covers the idea, show it and ask whether to add to its notes or create a new one.

## 2. Write the entry

| Property | Content |
|---|---|
| `Idea` | short title starting with a verb, sentence case, no full stop ("Build my own small coding agent") |
| `Notes` | one or two plain sentences: what it is, and what is still undecided. Only what the user said or the conversation established |
| `Type` | `Build` (make something) or `Try` (try something that exists) |
| `Area` | `Agent setup`, `Career` or `Learning`; leave empty if none fits |
| `Status` | `Idea`, unless the user says otherwise (`Later`, `Building`, `Done`, `Dropped`) |
| `Source` | the URL the idea came from, if there is one; otherwise empty |

No page body. Ideas can come from work: keep company, customer and colleague names out of the entry.

## 3. Save

Create the page with `notion-create-pages`, parent `{"type": "data_source_id", "data_source_id": "<the URL without collection://>"}`, without asking first. If the idea is too unclear to title, ask one question instead.

Reply with the title, type, area and link, on one or two lines. If saving fails, say so and leave the entry in the chat.
