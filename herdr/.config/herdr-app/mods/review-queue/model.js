// Pure logic for the review queue: no Herdr or GPUI calls, so Node can test it.

// Stages in the order they are shown. `ready` is the queue you pick from.
export const STAGES = [
  { id: "ready",      label: "Ready for review", color: "pass",    hint: "Draft PR, CI green, no conflicts, verification done" },
  { id: "review",     label: "Ready to merge",   color: "pass",    hint: "Marked ready: waiting for you to merge" },
  { id: "stacked",    label: "Ready, waiting for parent", color: "pass", ring: true, hint: "Passes every check, but targets another branch: merge the parent first, the worker rebases this one" },
  { id: "stuck",      label: "Needs you",        color: "fail",    hint: "Stuck after 3 rounds, or the PR was closed" },
  { id: "held",       label: "Sent back",        color: "fail",    hint: "You sent it back: it needs another look or a fix" },
  { id: "conflict",   label: "Merge conflicts",  color: "fail",    hint: "The PR conflicts with its base: it goes back to the worker to rebase" },
  { id: "blocked",    label: "CI failing",       color: "fail",    hint: "Checks are failing: the engine hands it back to the worker" },
  { id: "incomplete", label: "Missing evidence", color: "fail",   hint: "CI is green, but the validation block does not meet the verify skill's evidence rules" },
  { id: "unverified", label: "Verification",     color: "running", hint: "CI is fine, but the PR has no validation block yet" },
  { id: "ci",         label: "CI running",       color: "running", hint: "Checks are still running" },
  { id: "validating", label: "Validating",       color: "running", hint: "The validator is checking the branch" },
  { id: "working",    label: "Implementing",     color: "dim",     hint: "A worker is writing it" },
  { id: "queued",     label: "Waiting",          color: "dim",     hint: "Not started, or held" },
];

/** Parses `gh pr view --json ...` output into the few facts the queue needs. */
export function parsePr(text) {
  let j; try { j = JSON.parse(text); } catch { return null; }
  const checks = (j.statusCheckRollup ?? []).map((c) => {
    if (c.__typename === "StatusContext") return c.state === "SUCCESS" ? "pass" : c.state === "PENDING" ? "run" : "fail";
    if (c.status && c.status !== "COMPLETED") return "run";
    return ["SUCCESS", "NEUTRAL", "SKIPPED"].includes(c.conclusion) ? "pass" : "fail";
  });
  const body = j.body ?? "";
  // The validator wraps its block in markers; a hand-written "## Validation" section counts too.
  const block = /<!--\s*validation:start\s*-->([\s\S]*?)<!--\s*validation:end\s*-->/.exec(body)?.[1]
    ?? /^#{1,3}[ \t]*Validation\b[^\n]*\n([\s\S]*?)(?=^#{1,3}[ \t]|(?![\s\S]))/m.exec(body)?.[1] ?? null;
  const notVerified = block ? /\*\*Not verified:\*\*\s*([\s\S]*?)(?:\n\s*\n|<details|$)/.exec(block)?.[1]?.replace(/\s+/g, " ").trim() ?? "" : "";
  const rows = (block ?? "").split("\n").filter((l) => /^\|/.test(l) && !/^\|[\s|:-]+$/.test(l)).slice(1)
    .map((l) => l.split("|").slice(1, -1).map((c) => c.trim())).filter((c) => c.length >= 4)
    .map(([, check, kind, result]) => ({ check, kind: kind.toLowerCase(), result }));
  const images = (block ?? "").match(/!\[[^\]]*\]\([^)]+\)/g)?.length ?? 0;
  return {
    number: j.number, url: j.url, state: j.state, draft: Boolean(j.isDraft),
    conflicts: j.mergeable === "CONFLICTING" || j.mergeStateStatus === "DIRTY",
    behind: j.mergeStateStatus === "BEHIND",
    failing: checks.filter((c) => c === "fail").length,
    running: checks.filter((c) => c === "run").length,
    passed: checks.filter((c) => c === "pass").length,
    verified: block !== null, notVerified, rows, images,
    files: (j.files ?? []).map((f) => f.path),
    branch: j.headRefName ?? "", base: j.baseRefName ?? "", sha: j.headRefOid ?? "", updated: Date.parse(j.updatedAt) || 0,
  };
}

const NONE = /^(none|n\/a|-)\.?$/i;
// What the verify skill promises, as checks on the PR text. Returns what is missing (blocks) and notes (does not block).
// Repos whose PRs are frontend whatever files they touch (a flag removal can be .ts only).
export const FRONTEND_REPOS = ["automations"];
export function gaps(pr, repo = "") {
  const missing = [], notes = [];
  const front = pr.rows.filter((r) => r.kind.includes("frontend"));
  for (const r of pr.rows) if (/^fail/i.test(r.result)) missing.push(`check failed: ${r.check}`);
  const ui = pr.files.some((f) => /\.(tsx|jsx|css|scss|vue|svelte)$/.test(f) && !/(\.test\.|\.spec\.|\/__tests__\/|\/mocks?\/)/.test(f));
  // A frontend PR needs at least one screenshot or recording. The table rows are not required, the picture is.
  if ((front.length || ui || FRONTEND_REPOS.includes(repo)) && pr.images < 1) missing.push(front.length ? `frontend: no screenshots or recording for ${front.length} frontend check${front.length > 1 ? "s" : ""}` : "frontend PR: no screenshots or recording");
  if (pr.files.some((f) => /(^|\/)migrations?\//.test(f) || f.endsWith(".sql")) && !pr.rows.some((r) => r.kind.includes("migration"))) missing.push("migration added but not run (no migration check)");
  if (pr.notVerified && !NONE.test(pr.notVerified)) {
    const text = pr.notVerified;
    // With no screenshots at all, a sentence saying the browser or frontend check was not run is a real gap.
    const skipped = pr.images < 1 && text.split(/(?<=[.;])\s+|\s-\s/).find((s) => /browser|frontend|front-end|preview build/i.test(s) && /not run|not exercised|not checked|no browser|not available|was not|wasn't|skipped|blocks? it|blocked|instead|cannot|can't/i.test(s));
    if (skipped) missing.push(`frontend not run: ${skipped.slice(0, 110)}`);
    else notes.push(text);
  }
  return { missing, notes };
}

/** Where one task is in its life, and why. `pr` may be null (not fetched or no PR). */
export function classify(task, pr) {
  const s = task.status;
  const base = { why: "", tags: [] };
  if (s === "completed" || s === "merged") return null;
  // A PR that is closed or merged is no longer work to do, whatever the task says.
  if (pr && (pr.state === "CLOSED" || pr.state === "MERGED")) return null;
  if (s === "stuck") return { ...base, stage: "stuck", why: "stuck: needs guidance" };
  if (task.hold) return { ...base, stage: "queued", why: `held: ${task.hold}` };
  if (s === "pending") return { ...base, stage: "queued", why: task.parents?.length ? "waiting on parents" : "queued" };
  if (s === "implementing") return { ...base, stage: "working", why: round(task) };
  // The engine moves a task to pr_open only when the validator signals its verdict, so "validating" means the
  // validator is still working, even if an earlier round's PR (with its validation block) already exists.
  if (s === "validating") return { ...base, stage: "validating", why: round(task) };
  if (!pr) return { ...base, stage: "ci", why: "loading PR…" };
  if (pr.state === "CLOSED") return { ...base, stage: "stuck", why: "PR closed" };
  if (pr.failing) return { ...base, stage: "blocked", why: `${pr.failing} check${pr.failing > 1 ? "s" : ""} failing` };
  if (pr.conflicts) return { ...base, stage: "conflict", why: "merge conflicts" };
  // Marked ready, but only once nothing is broken: a ready PR with conflicts or failing CI must not hide in "In review".
  if (!pr.draft || s === "in_review") return { ...base, stage: "review", why: "marked ready" };
  if (pr.running) return { ...base, stage: "ci", why: `${pr.running} check${pr.running > 1 ? "s" : ""} running` };
  if (pr.behind) return { ...base, stage: "ci", why: "behind base, catching up" };
  if (!pr.verified) return { ...base, stage: "unverified", why: "no validation block in the PR" };
  const g = gaps(pr, String(task.repo ?? "").split("/").pop());
  if (g.missing.length) return { ...base, stage: "incomplete", why: g.missing[0], missing: g.missing };
  const tags = g.notes.length ? ["post-merge steps"] : [];
  return { stage: "ready", why: "CI green · no conflicts · evidence complete", detail: g.notes.length ? `Not verified (allowed): ${g.notes.join("; ")}` : "", tags, missing: [] };
}

const round = () => "";

/** Rows grouped by stage, in STAGES order; empty stages left out. Ready: oldest first. */
// A manual choice holds only for the head commit it was given on (a new push cancels it).
// "ready" only works over evidence gaps (never failing CI or conflicts); "hold" works on anything.
const OVERRIDABLE = new Set(["incomplete", "unverified", "ci"]);
export const overrideKey = (repo, number) => `${repo}#${number}`;
const norm = (v) => (typeof v === "string" ? { sha: v, to: "ready" } : v);

function withOverride(c, o, pr) {
  o = norm(o);
  if (!o || !pr?.sha || o.sha !== pr.sha) return c;
  const was = (c.missing?.length ? c.missing : [c.why]).join("; ");
  if (o.to === "hold") return { ...c, stage: "held", why: "sent back by you", tags: ["sent back"], detail: `Checks said: ${c.stage}. ${was}`, missing: c.missing ?? [], manual: true };
  if (o.to === "ready" && OVERRIDABLE.has(c.stage)) return { ...c, stage: "ready", tags: ["manual"], detail: `You marked it ready (was: ${was})`, why: "marked ready by you", missing: [], manual: true };
  return c;
}

/** A PR that is not part of an orchestrator run: no validation block is expected. */
export function classifyExternal(pr, repo = "") {
  if (!pr || pr.state === "CLOSED") return null;
  const tags = ["not orchestrated", ...(pr.draft ? ["draft"] : [])];
  if (pr.failing) return { stage: "blocked", why: `${pr.failing} check${pr.failing > 1 ? "s" : ""} failing`, tags: [], missing: [] };
  if (pr.conflicts) return { stage: "conflict", why: "merge conflicts", tags: [], missing: [] };
  if (pr.running || pr.behind) return { stage: "ci", why: pr.running ? `${pr.running} checks running` : "behind base", tags: [], missing: [] };
  // A PR the orchestrator's validator wrote a validation block into (even in an older run) gets the same evidence rules.
  if (pr.verified) {
    const g = gaps(pr, repo);
    if (g.missing.length) return { stage: "incomplete", why: g.missing[0], tags: [], missing: g.missing };
    return { stage: "ready", why: "CI green · no conflicts · evidence complete", tags: [...tags, ...(g.notes.length ? ["post-merge steps"] : [])], detail: g.notes.length ? `Not verified (allowed): ${g.notes.join("; ")}` : "", missing: [] };
  }
  // The orchestrator names branches type/KEY_description. One of those with no validation block yet is not done.
  if (/^(feat|fix|chore)\/[A-Z][A-Z0-9]*-\d+_/.test(pr.branch ?? "")) return { stage: "unverified", why: "no validation block in the PR", tags: [], missing: [] };
  return { stage: "ready", why: "CI green · no conflicts", tags, missing: [] };
}

export function build(tasks, prs, order = [], overrides = {}, extras = []) {
  const rank = (r) => { const i = order.indexOf(r.number); const k = order.indexOf(r.id); return i >= 0 ? i : k >= 0 ? k : Infinity; };
  const rows = [], parentsOf = new Map(tasks.map((t) => [t.key + (t.sub ? "/" + t.sub : ""), t.parents ?? []]));
  const depth = (r) => (parentsOf.get(r.id)?.length ?? 0);
  for (const t of tasks) {
    const number = t.prs?.[t.prs.length - 1];
    const pr = number ? prs.get(`${t.repo}#${number}`) ?? null : null;
    let c = classify(t, pr);
    if (!c) continue;
    const repo = t.repo.split("/").pop();
    c = withOverride(c, overrides[overrideKey(repo, number)], pr);
    rows.push({ id: `${t.key}${t.sub ? "/" + t.sub : ""}`, key: t.key, sub: t.sub || "", title: t.title.replace(/^\[[^\]]+\]\s*/, ""),
      repo, number, url: pr?.url ?? null, label: t.label, worker: t.worker_name, sha: pr?.sha ?? "", branch: pr?.branch ?? t.branch ?? "", base: pr?.base ?? t.base ?? "", source: "orchestrator", attempt: (t.round ?? 0) + 1,
      prIssue: pr?.conflicts ? "merge conflicts" : pr?.failing ? `${pr.failing} failing check${pr.failing > 1 ? "s" : ""}` : "", ...c, updated: pr?.updated ?? 0 });
  }
  for (const x of extras) {
    let c = classifyExternal(x.pr, x.repo);
    if (!c) continue;
    c = withOverride(c, overrides[overrideKey(x.repo, x.pr.number)], x.pr);
    rows.push({ id: `${x.repo}#${x.pr.number}`, key: `#${x.pr.number}`, sub: "", title: x.title, repo: x.repo, number: x.pr.number, url: x.pr.url,
      sha: x.pr.sha, branch: x.pr.branch, base: x.pr.base, source: "other", ...c, updated: x.pr.updated });
  }
  // A queued task says what it waits on (open parents only), not just "Waiting".
  const byId = new Map(tasks.map((t) => [t.key + (t.sub ? "/" + t.sub : ""), t]));
  const open = new Set(tasks.filter((t) => !["completed", "merged"].includes(t.status)).map((t) => t.key + (t.sub ? "/" + t.sub : "")));
  for (const r of rows) {
    if (r.stage !== "queued" || r.source !== "orchestrator" || r.why.startsWith("held")) continue;
    const ps = (parentsOf.get(r.id) ?? []).filter((p) => open.has(p));
    r.blockers = ps.map((p) => { const b = byId.get(p); return `${p}  ${(b?.title ?? "").replace(/^\[[^\]]+\]\s*/, "")}  (${b?.status ?? "?"})`; });
    r.why = ps.length ? `blocked by ${ps.join(", ")}` : "ready to start";
  }
  const byBranch = new Map(rows.filter((r) => r.branch).map((r) => [`${r.repo}:${r.branch}`, r]));
  for (const r of rows) { const p = r.base && byBranch.get(`${r.repo}:${r.base}`); if (p && p !== r) { r.stackedOn = p.number; r.parentRow = p; } }
  // A stacked PR that conflicts because its parent moved is not broken: merge the parent, the engine rebases it.
  for (const r of rows) {
    if (r.stage !== "conflict" || !r.parentRow) continue;
    const p = r.parentRow;
    r.stage = "queued"; r.why = `blocked by ${p.key}`;
    r.blockers = [`${p.key}  ${p.title}  (PR #${p.number})`];
    r.detail = "It conflicts with its parent's current head. Merge the parent first; the orchestrator rebases this one afterwards.";
  }
  for (const r of rows) delete r.parentRow;
  // Ready means ready to go straight to main. One that targets another branch waits for its parent.
  for (const r of rows) {
    if (r.stage !== "ready" || !r.base || /^(main|master)$/.test(r.base)) continue;
    r.stage = "stacked";
    r.why = r.stackedOn ? `waiting for #${r.stackedOn} to merge` : `targets ${r.base}, not main`;
    r.detail = [r.detail, "Passes every check. Merge the parent first; the worker rebases this one."].filter(Boolean).join(" ");
  }
  for (const r of rows) Object.assign(r, decorate(r));
  return STAGES.map((s) => ({
    ...s,
    rows: rows.filter((r) => r.stage === s.id).sort((a, b) => (s.id === "ready" || s.id === "stacked" ? (rank(a) - rank(b) || depth(a) - depth(b) || a.updated - b.updated) : a.key.localeCompare(b.key, "en", { numeric: true }))),
  })).filter((s) => s.rows.length);
}

/** Merges the stage groups of several runs into one set, in STAGES order. */
export function mergeGroups(list) {
  return STAGES.map((s) => ({ ...s, rows: list.flatMap((groups) => groups.find((g) => g.id === s.id)?.rows ?? []) })).filter((g) => g.rows.length);
}

/** PR numbers, in order, from the orchestrator's "Order: #95 -> #86 -> ..." line. */
export function parseOrder(line) {
  return [...String(line ?? "").matchAll(/#(\d+)/g)].map((x) => Number(x[1]));
}

// ---- The "whose turn is it" view: one row per piece of work, with a session state and a PR badge. ----

const STAGE = Object.fromEntries(STAGES.map((s) => [s.id, s]));
// Stages where an agent is on the work right now (task rows only: a PR with no task has no session).
const SESSION = { working: "worker", validating: "validator" };
const MAX_ROUNDS = 3;
const SESSION_TIP = { working: "The worker is writing the code.", validating: "The validator is checking the branch against the ticket.", blocked: "CI failed or there are conflicts: the worker is fixing it." };
const NOTE = { review: "ready to merge", ci: "CI running", blocked: "CI failing", unverified: "no validation", conflict: "conflicts", incomplete: "evidence gaps", stuck: "stuck", held: "sent back", stacked: "parent first" };
const PR_BADGE = { queued: "waiting on parent", conflict: "conflicts", ready: "ready", stacked: "stacked", incomplete: "evidence", unverified: "unverified", ci: "CI", blocked: "failing", review: "ready to merge", held: "sent back", stuck: "stuck" };

/** What a row shows besides its title: the live session (if any), the PR badge (if any), the stage colour. */
export function decorate(r) {
  const name = r.source === "orchestrator" ? SESSION[r.stage] : null;
  const retry = r.attempt > 1 ? ` · attempt ${r.attempt}` : "";
  const session = name ? name + retry : "";
  const sessionTip = !name ? "" : [SESSION_TIP[r.stage], r.attempt > 1 ? `Attempt ${r.attempt} of ${MAX_ROUNDS}: the validator or CI rejected it ${r.attempt - 1} time${r.attempt > 2 ? "s" : ""} so far. After ${MAX_ROUNDS} failed rounds it comes to you.` : "", r.prIssue ? `Note: the PR has ${r.prIssue}.` : ""].filter(Boolean).join("\n");
  let wait = "", waitTip = "";
  if (r.stage === "queued") {
    if (r.blockers?.length) { wait = r.blockers.length === 1 ? `Blocked by ${r.blockers[0].split(/\s+/)[0]}` : `Blocked by ${r.blockers.length} tasks`; waitTip = "Waiting for:\n" + r.blockers.join("\n"); }
    else if (r.why.startsWith("held")) { wait = "On hold"; waitTip = r.why; }
    else { wait = r.why === "ready to start" ? "Ready to start" : "Queued"; waitTip = "Nothing blocks it: it starts when the orchestrator has a free slot."; }
  }
  let pr = null;
  if (r.number) {
    const text = r.stage === "blocked" ? (/conflict/.test(r.why) ? "conflicts" : "failing") : PR_BADGE[r.stage] ?? r.stage;
    pr = { text, number: r.number };
  }
  return { session, sessionTip, wait, waitTip, note: session || wait ? "" : NOTE[r.stage] ?? "", pr, color: STAGE[r.stage]?.color ?? "dim", ring: !session };
}

// Who has to act. Order inside a bucket follows STAGES. A PR with no task goes by its status like any other row.
export const BUCKETS = [
  { id: "needs",    label: "Needs you",     color: "pass",    hint: "Ready to review or merge, stuck, or sent back: it is your turn", stages: ["ready", "review", "stacked", "stuck", "held", "incomplete", "unverified"] },
  { id: "progress", label: "In progress",   color: "running", hint: "An agent or CI is on it: nothing to do yet", stages: ["working", "validating", "conflict", "blocked", "ci"] },
  { id: "waiting",  label: "Waiting",       color: "dim",     hint: "Queued tasks, with what they wait on", stages: ["queued"] },
];

/** Regroups build()'s stage groups by whose turn it is; empty buckets left out. */
export function byTurn(groups) {
  const rows = groups.flatMap((g) => g.rows);
  return BUCKETS.map((b) => ({ ...b, rows: rows.filter((r) => b.stages.includes(r.stage)) })).filter((b) => b.rows.length);
}
