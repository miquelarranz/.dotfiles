---
name: diagram-builder
description: Build diagrams (component, sequence, flow/activity) in the user's house style - simple, abstract, few nodes - from a high-level description. Currently PlantUML under the hood. Use when the user asks for a diagram, a component/sequence/flow diagram, PlantUML, .puml, or "draw/show this", including diagrams inside research notes.
---

# Skill: Diagram builder

Output is PlantUML for now; the skill is named generically so another renderer can be added later. Style extracted from the user's own diagrams. D2 and Mermaid were tried for grid alignment and dropped: PlantUML is simpler and renders in the user's notes viewer.

Turn a high-level description into a small, abstract PlantUML diagram that follows the user's style, so they only tweak details.

## Core rule

A diagram answers one question. Show the main components and how they talk, nothing else. If it needs more than ~8 nodes or a legend to read, split it or drop detail. Detail belongs in the note text.

## Pick the type

| User wants | Type | Notes |
|---|---|---|
| Who talks to whom, what owns what, target state, a pipeline of steps and the things they produce | **Component** (most used, strictest simplicity) | Default when unsure |
| Order of calls between services, option comparisons, before/after | **Sequence** | |
| Steps, commands, decision paths, rollout phases | **Activity (flow)** | |

## Component diagrams

Template (the user's latest vault style):

```plantuml
@startuml
skinparam componentStyle rectangle
skinparam defaultTextAlignment center
left to right direction

component "Contacts UI" as UI<<admin>>
component "workflows-service" as WF<<service>>

component "audiences-service\n(read-only consent copy)" as AUD<<service>> #E8F1FB
component "consent-manager" as CM<<service>> #FDF1E3

UI --> AUD : table, detail, filter
WF --> CM : send check
CM .left.> AUD : sync
@enduml
```

Rules:
- **Header**: `skinparam componentStyle rectangle`, `skinparam defaultTextAlignment center`, `left to right direction`. Add `skinparam shadowing false` if no other skinparam is present. `title` only for standalone files (quoted: `title "Unsubscribe flow"`); skip it when the note heading already names the diagram.
- **Nodes**: 4 to 8. Name = real service/app name as in the repo (`audiences-service`) or a plain role (`Contacts UI`, `Email unsubscribe link`). Short upper-case alias (`AUD`). The user is `Me` in their own docs.
- **Second line in parentheses** only when the role matters here: `"audiences-service\n(read-only consent copy)"`.
- **Stereotype** states the kind: `<<service>>`, `<<admin>>`, `<<external>>`, `<<kafka>>`, `<<skill>>`, `<<agent>>`. Few kinds per diagram.
- **Colour only to separate owners or kinds**: `#E8F1FB` (blue) and `#FDF1E3` (orange). Everything else uncoloured. Max two or three fills. When a diagram shows both doers and the things they produce (documents, tickets, PRs), the produced things can be `artifact` nodes in pale yellow (`skinparam artifact { BackgroundColor #FFFBE6  BorderColor #B8A24A }`) instead of edge labels. Optional, not the default.
- **Shapes beyond `component`**: `actor` for a person, `cloud` for external triggers or vendors, `queue` for a named topic (`tf.email.unsubscribed`), `database` for a table. Use `database` only when *where data is written or read* is the point (dual-writes, fallbacks). For "who calls whom", leave storage out.
- **Boundary**: when several nodes belong to one service, wrap them in `rectangle "Audiences Service" { ... }` and give it an alias if edges should point at the whole group. Otherwise avoid nesting. `package` + `cloud` only when inside/outside matters.
- **Edges**: `-->` call, `.>` async/eventual. Arrow goes caller to callee. Labels short, lowercase, say what is carried or why (`send check`, `dual-write`, `fallback if not in consent-manager`), `\n` after ~25 characters.
- **No** numbered steps, coloured arrows, notes or legends by default. Numbered `**1.**` labels only when order is the message (then use a sequence diagram). One `note` at most, only when asked, to state the key decision.

### Layout

PlantUML (Graphviz) places nodes itself; there is no grid. Verified while building diagrams:

- **Default**: `left to right direction`, plain `-->` edges, no direction hints. Aligned rows come for free when the story is a single chain of 3 to 6 nodes.
- **If the result is out of line, crossing or needs more than two or three tweaks, split the diagram** into smaller ones that share a node at the seam (for example planning / execution). The user prefers several small aligned diagrams over one crammed one.
- **Direction hints are rotated in `left to right` mode**: `-right->` / `-left->` stack two nodes vertically, `-down->` / `-up->` keep them on the same row, a plain `-->` advances one column. Reversing the hint flips which node is on top.
- **Straight lines only**: `skinparam linetype ortho` (right-angle edges, no diagonals), with `skinparam nodesep 50` and `skinparam ranksep 90` for room. Labels may then sit near the lines; fine. On a single aligned row, edges are straight anyway and labels sit better mid-edge, so skip ortho there.
- **Keep a column straight**: wrap its nodes in `together { ... }`.
- **Two edges between the same stacked pair overlap their labels**: use one two-way edge, `A <-down-> B : done / findings`.
- **A source that acts on a whole group points at the group** (aliased `rectangle`). Stacking the nodes inside the box makes it narrow, so a source placed below it lines up under it.
- **A return to the start** (a cycle back to the user) can be drawn as a ring in the default top-to-bottom direction: down one column, across, up the other, back to the actor, with `together` on the columns and `ortho`. Use it only if asked; it takes several renders and leaves small kinks.
- Never use a second copy of an actor to avoid a loop. No self-loops.
- Always render and look. Mention any small blemish in the hand-back.

### Series of diagrams about one system

Follow the user's usual pattern for a system with several flows: one `overview.puml` (no title, each service once) plus one diagram per flow, titled with the flow name. **Keep the same frame in every diagram of the series** (same boundary, nodes, aliases, left/right placement of storage) and change only the edges and labels (`dual-write` vs `existing write`) so the reader sees the difference at a glance. Files: `<flow>.puml`.

## Sequence diagrams

- Header: `skinparam sequenceMessageAlign center`. `title "..."` for standalone files.
- Participants are services by real name with short aliases. Storage as `database "table\n(what it holds)"`, async as `queue "topic.name"`, users as `participant`/`actor`.
- Group one service's internals with `box "service-name" #E8F1FB ... end box` (same two pastel colours).
- Sections with `== Section name ==`; before/after or variants with `group <label> ... end`; `alt/else` for real branches.
- Messages read like the call: `GET /audiences/unsubscribe?i=<identifier>&t=email&a=<accountID>`, `Publish tf.consent.updated`. Returns are `-->` with the result (`status (default never_subscribed)`).
- When comparing options keep the **same participants and order in every option file**: `<topic>-option-a.puml`, `-option-b.puml`.
- Notes only for a caveat that changes the decision (`note over X, Y`).

## Activity (flow) diagrams

- Header: `skinparam shadowing false`, `skinparam defaultFontSize 12` (13 for a small summary), `skinparam activity { BackgroundColor #F7F7F7  BorderColor #555555 }`.
- `title` always. `start` ... `stop`.
- Step text: `:**1. Name** (where/context)` then detail lines. Bold the number and name.
- Loops: `repeat ... repeat while (Question?) is (yes) not (no)`; `backward :Fix;` for the retry step in a summary.
- Branches: `if (Exit code) then (2: mismatches) ... else (0) endif`, labelled with the real value.
- Offer **two levels** when non-trivial: a *phases* summary (5 to 7 short steps) and a *detailed* version (commands, exit codes, resume paths). Default to the summary.

## Where to save

- Default: the file the user names. For a vault note, save as `_files/<YYYY-MM-DD> <Note title> - <kind>.puml` (kinds seen: `components`, `lifecycle`, `phases`; options: `filtering-option-a`) and add one line in the note saying what the diagram shows, its path, and what it leaves out. An inline fenced ` ```plantuml ` block is also fine when the user asks (the user's notes viewer renders it).
- Otherwise `<kebab-name>.puml` in the current directory (scratchpad if throwaway).
- Do not create vault notes on your own: `/investigate` owns that. If the diagram belongs to a note created in this conversation, write it into that note's `_files/` and reference it in the same turn.

## Workflow

1. Restate in one line what the diagram answers and the type chosen. If too vague to pick 4 to 8 nodes, ask one question, otherwise draft.
2. List nodes and edges, then cut everything not needed to answer the one question.
3. Write the `.puml` following the rules above.
4. **Render to check** (PlantUML fails silently on layout): `plantuml -tpng -o <scratchpad dir> <file>.puml`, Read the PNG, fix syntax errors, tangled edges, crossings. If `plantuml` is missing (`/opt/homebrew/bin/plantuml` on the Mac), say so and deliver unrendered.
5. Hand back the file path, PNG path, and 1 to 3 lines on what you left out on purpose. Do not paste the source unless asked.

## Don'ts

- Don't add everything you know about the system. Abstract first, ask before adding detail.
- Don't use C4 macros, `!include`, sprites, themes or custom fonts.
- Don't invent services or flows. Say assumptions in the hand-back message, not in the diagram.
- Don't mix types (no sequence arrows in a component diagram).
- Don't fight the layout engine: after a few renders, split the diagram.
