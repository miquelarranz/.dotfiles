// Pure logic for the review queue: no Herdr or GPUI calls, so Node can test it.

// Stages in the order they are shown. `ready` is the queue you pick from.
export const STAGES = [
  { id: "ready",      label: "Ready for review", color: "pass",    hint: "Draft PR, CI green, no conflicts, verification done" },
  { id: "stacked",    label: "Ready, waiting for parent", color: "pass", ring: true, hint: "Passes every check, but targets another branch: merge the parent first, the worker rebases this one" },
  { id: "stuck",      label: "Needs you",        color: "fail",    hint: "Stuck after 3 rounds, or the PR was closed" },
  { id: "held",       label: "Sent back",        color: "fail",    hint: "You sent it back: it needs another look or a fix" },
  { id: "blocked",    label: "Fixing",           color: "fail",    hint: "CI failing or conflicts: the worker is on it" },
  { id: "incomplete", label: "Missing evidence", color: "fail",   hint: "CI is green, but the validation block does not meet the verify skill's evidence rules" },
  { id: "unverified", label: "Verification",     color: "running", hint: "CI is fine, but the PR has no validation block yet" },
  { id: "ci",         label: "CI running",       color: "running", hint: "Checks are still running" },
  { id: "validating", label: "Validating",       color: "running", hint: "The validator is checking the branch" },
  { id: "working",    label: "Implementing",     color: "dim",     hint: "A worker is writing it" },
  { id: "queued",     label: "Waiting",          color: "dim",     hint: "Not started, or held" },
  { id: "review",     label: "In review",        color: "dim",     hint: "Marked ready, waiting for a human to merge" },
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
  const block = /<!--\s*validation:start\s*-->([\s\S]*?)<!--\s*validation:end\s*-->/.exec(body)?.[1] ?? null;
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
  if (s === "validating") return { ...base, stage: "validating", why: round(task) };
  if (!pr) return { ...base, stage: "ci", why: "loading PR…" };
  if (pr.state === "CLOSED") return { ...base, stage: "stuck", why: "PR closed" };
  if (!pr.draft || s === "in_review") return { ...base, stage: "review", why: "marked ready" };
  if (pr.failing) return { ...base, stage: "blocked", why: `${pr.failing} check${pr.failing > 1 ? "s" : ""} failing` };
  if (pr.conflicts) return { ...base, stage: "blocked", why: "merge conflicts" };
  if (pr.running) return { ...base, stage: "ci", why: `${pr.running} check${pr.running > 1 ? "s" : ""} running` };
  if (pr.behind) return { ...base, stage: "ci", why: "behind base, catching up" };
  if (!pr.verified) return { ...base, stage: "unverified", why: "no validation block in the PR" };
  const g = gaps(pr, String(task.repo ?? "").split("/").pop());
  if (g.missing.length) return { ...base, stage: "incomplete", why: g.missing[0], missing: g.missing };
  const tags = g.notes.length ? ["post-merge steps"] : [];
  return { stage: "ready", why: "CI green · no conflicts · evidence complete", detail: g.notes.length ? `Not verified (allowed): ${g.notes.join("; ")}` : "", tags, missing: [] };
}

const round = (t) => (t.round ? `round ${t.round + 1}` : "");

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
  if (pr.conflicts) return { stage: "blocked", why: "merge conflicts", tags: [], missing: [] };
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
      repo, number, url: pr?.url ?? null, label: t.label, worker: t.worker_name, sha: pr?.sha ?? "", branch: pr?.branch ?? t.branch ?? "", base: pr?.base ?? t.base ?? "", source: "orchestrator", ...c, updated: pr?.updated ?? 0 });
  }
  for (const x of extras) {
    let c = classifyExternal(x.pr, x.repo);
    if (!c) continue;
    c = withOverride(c, overrides[overrideKey(x.repo, x.pr.number)], x.pr);
    rows.push({ id: `${x.repo}#${x.pr.number}`, key: `#${x.pr.number}`, sub: "", title: x.title, repo: x.repo, number: x.pr.number, url: x.pr.url,
      sha: x.pr.sha, branch: x.pr.branch, base: x.pr.base, source: "other", ...c, updated: x.pr.updated });
  }
  const byBranch = new Map(rows.filter((r) => r.branch).map((r) => [`${r.repo}:${r.branch}`, r]));
  for (const r of rows) { const p = r.base && byBranch.get(`${r.repo}:${r.base}`); if (p && p !== r) r.stackedOn = p.number; }
  // Ready means ready to go straight to main. One that targets another branch waits for its parent.
  for (const r of rows) {
    if (r.stage !== "ready" || !r.base || /^(main|master)$/.test(r.base)) continue;
    r.stage = "stacked";
    r.why = r.stackedOn ? `waiting for #${r.stackedOn} to merge` : `targets ${r.base}, not main`;
    r.detail = [r.detail, "Passes every check. Merge the parent first; the worker rebases this one."].filter(Boolean).join(" ");
  }
  return STAGES.map((s) => ({
    ...s,
    rows: rows.filter((r) => r.stage === s.id).sort((a, b) => (s.id === "ready" || s.id === "stacked" ? (rank(a) - rank(b) || depth(a) - depth(b) || a.updated - b.updated) : a.key.localeCompare(b.key, "en", { numeric: true }))),
  })).filter((s) => s.rows.length);
}

/** PR numbers, in order, from the orchestrator's "Order: #95 -> #86 -> ..." line. */
export function parseOrder(line) {
  return [...String(line ?? "").matchAll(/#(\d+)/g)].map((x) => Number(x[1]));
}
