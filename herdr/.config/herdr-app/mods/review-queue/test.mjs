import { classify, parsePr, parseOrder } from "./model.js";
const ok = (n, e, a) => { if (JSON.stringify(e) !== JSON.stringify(a)) { console.error("FAIL", n, a); process.exit(1); } };
const body = "x\n<!-- validation:start -->\n## Validation\n**Not verified:** none\n<!-- validation:end -->";
const base = { number: 1, state: "OPEN", isDraft: true, mergeable: "MERGEABLE", mergeStateStatus: "CLEAN", body, statusCheckRollup: [{ status: "COMPLETED", conclusion: "SUCCESS" }] };
const st = (o, t = {}) => classify({ status: "pr_open", ...t }, parsePr(JSON.stringify({ ...base, ...o }))).stage;
ok("ready", "ready", st({}));
ok("ci fail", "blocked", st({ statusCheckRollup: [{ status: "COMPLETED", conclusion: "FAILURE" }] }));
ok("ci run", "ci", st({ statusCheckRollup: [{ status: "IN_PROGRESS" }] }));
ok("conflict", "conflict", st({ mergeable: "CONFLICTING" }));
ok("noverif", "unverified", st({ body: "plain" }));
ok("review", "review", st({ isDraft: false }));
ok("partial", ["post-merge steps"], classify({ status: "pr_open" }, parsePr(JSON.stringify({ ...base, body: body.replace("none", "load test: no env") }))).tags);
ok("done", null, classify({ status: "completed" }, null));
ok("work", "working", classify({ status: "implementing" }, null).stage);
const fe = "<!-- validation:start -->\n| # | Check | Kind | Result |\n|---|---|---|---|\n| 1 | list | frontend | pass |\n<!-- validation:end -->";
ok("no shots", "incomplete", st({ body: fe }));
ok("shots", "ready", st({ body: fe.replace("| pass |\n", "| pass |\n![b](/a.png) ![a](/b.png)\n") }));
ok("ui no check", "incomplete", st({ files: [{ path: "src/A.tsx" }] }));
ok("fe not run, no shots", "incomplete", st({ body: body.replace("none", "frontend check in the browser: not run") }));
ok("fe not verified, no front rows", "ready", st({ body: body.replace("none", "frontend note, partial") }));
ok("fe not verified but has shots", "ready", st({ body: body.replace("none", "frontend check in the browser: partial") .replace("<!-- validation:end -->", "![a](/a.png)\n<!-- validation:end -->") }));
ok("post deploy ok", "ready", st({ body: body.replace("none", "LaunchDarkly archive after deploy") }));
ok("order", [95, 86, 91, 87], parseOrder("Order: #95 -> #86 -> #91, then #87"));
import { build } from "./model.js";
const tk = { key: "T-1", repo: "/x/repo", title: "t", status: "pr_open", prs: [5], parents: [] };
const bad = parsePr(JSON.stringify({ ...base, number: 5, headRefOid: "abc", body: "plain" }));
const mp = new Map([["/x/repo#5", bad]]);
ok("no override", "unverified", build([tk], mp)[0].id);
ok("override", "ready", build([tk], mp, [], { "repo#5": "abc" })[0].id);
ok("stale override", "unverified", build([tk], mp, [], { "repo#5": "old" })[0].id);
ok("hold", "held", build([tk], new Map([["/x/repo#5", parsePr(JSON.stringify({ ...base, number: 5, headRefOid: "abc" }))]]), [], { "repo#5": { sha: "abc", to: "hold" } })[0].id);
const ext = build([], new Map(), [], {}, [{ repo: "r", title: "x", pr: parsePr(JSON.stringify({ ...base, number: 9, headRefOid: "z" })) }]);
ok("external ready", "ready", ext[0].id);
const mk = (n, head, baseRef) => ({ repo: "r", title: "x", pr: parsePr(JSON.stringify({ ...base, number: n, headRefOid: "s" + n, headRefName: head, baseRefName: baseRef })) });
const st2 = build([], new Map(), [], {}, [mk(1, "a", "main"), mk(2, "b", "a")]);
ok("stacked", 1, st2.flatMap((g) => g.rows).find((r) => r.number === 2).stackedOn);
ok("stacked stage", ["ready", "stacked"], build([], new Map(), [], {}, [mk(1, "a", "main"), mk(2, "b", "a")]).map((g) => g.id));
const withBlock = (b, extra = {}) => build([], new Map(), [], {}, [{ repo: "r", title: "x", pr: parsePr(JSON.stringify({ ...base, number: 7, headRefOid: "q", body: b, ...extra })) }])[0].id;
ok("external with block, UI files, no shots", "incomplete", withBlock(body, { files: [{ path: "src/A.tsx" }] }));
ok("external with block, front row, no shots", "incomplete", withBlock(fe));
ok("external plain PR", "ready", withBlock("just a PR", { files: [{ path: "src/A.tsx" }] }));
ok("orchestrator-style branch without block", "unverified", withBlock("plain", { headRefName: "chore/TU-1_remove_x" }));
ok("personal branch without block", "ready", withBlock("plain", { headRefName: "feat/live-editor" }));
const tsOnly = { status: "pr_open", repo: "/x/automations", key: "T", title: "t", prs: [1] };
const tsPr = (o) => classify(tsOnly, parsePr(JSON.stringify({ ...base, files: [{ path: "src/flags.ts" }], ...o }))).stage;
ok("frontend repo, .ts only, no shots", "incomplete", tsPr({}));
ok("frontend repo, .ts only, with shot", "ready", tsPr({ body: body.replace("<!-- validation:end -->", "![a](/a.png)\n<!-- validation:end -->") }));
ok("backend repo, .ts only", "ready", classify({ ...tsOnly, repo: "/x/billing" }, parsePr(JSON.stringify({ ...base, files: [{ path: "src/a.ts" }] }))).stage);
ok("stuck task, PR closed", null, classify({ status: "stuck", repo: "/x/r" }, parsePr(JSON.stringify({ ...base, state: "CLOSED" }))));
ok("stuck task, PR open", "stuck", classify({ status: "stuck", repo: "/x/r" }, parsePr(JSON.stringify({ ...base }))).stage);
console.log("ok");
import { byTurn } from "./model.js";
{
  const T = (key, status, extra = {}) => ({ key, repo: "/x/r", title: key, status, prs: [], parents: [], ...extra });
  const tasks = [T("A-1", "implementing"), T("A-2", "pending", { parents: ["A-1"] }), T("A-3", "pending", { parents: ["A-0"] }), T("A-4", "pr_open", { prs: [5] })];
  const prs = new Map([["/x/r#5", parsePr(JSON.stringify({ ...base, number: 5, headRefOid: "a" }))]]);
  const g = build(tasks, prs, [], {}, [{ repo: "r", title: "o", pr: parsePr(JSON.stringify({ ...base, number: 9, headRefOid: "z" })) }]);
  const b = byTurn(g);
  ok("buckets", ["needs", "progress", "waiting"], b.map((x) => x.id));
  ok("PR without task sits with the others by status", true, b[0].rows.some((r) => r.id === "r#9"));
  const rows = b.flatMap((x) => x.rows);
  const f = (id) => rows.find((r) => r.id === id);
  ok("session", "worker", f("A-1").session);
  ok("no session on a ready PR", ["", "ready"], [f("A-4").session, f("A-4").pr.text]);
  ok("waits on open parent", ["Blocked by A-1", "blocked by A-1"], [f("A-2").wait, f("A-2").why]);
  ok("blocker detail", true, f("A-2").waitTip.includes("A-1"));
  ok("unknown parent is not a blocker", "Ready to start", f("A-3").wait);
  ok("first try has no attempt text", "worker", f("A-1").session);
  const retry = build([T("B-1", "implementing", { round: 1 })], new Map())[0].rows[0];
  ok("second attempt", "worker · attempt 2", retry.session);
  ok("attempt tip", true, retry.sessionTip.includes("Attempt 2 of 3"));
  ok("task without PR has no badge", null, f("A-1").pr);
  ok("other PR keeps its badge, no session", [null, "", "ready"], [f("r#9").source === "other" ? null : 1, f("r#9").session, f("r#9").pr.text]);
}
console.log("ok2");
{
  const t = { key: "V-1", repo: "/x/r", title: "t", status: "validating", prs: [5], parents: [] };
  const m = new Map([["/x/r#5", parsePr(JSON.stringify({ ...base, number: 5, headRefOid: "h" }))]]);
  ok("validating stays validating even with a finished PR from an earlier round", "validating", build([t], m)[0].rows[0].stage);
}
console.log("ok3");
{
  const t = { key: "C-1", repo: "/x/r", title: "t", status: "validating", prs: [5], parents: [] };
  const m = new Map([["/x/r#5", parsePr(JSON.stringify({ ...base, number: 5, headRefOid: "h", mergeable: "CONFLICTING" }))]]);
  const r = build([t], m)[0].rows[0];
  ok("validator label with a conflicting PR", ["validator", true], [r.session, r.sessionTip.includes("merge conflicts")]);
}
console.log("ok4");
{
  const sec = "## Validation\n- ran it\n\n**Not verified:** deploy (no staging).\n";
  const p = parsePr(JSON.stringify({ ...base, body: "intro\n" + sec }));
  ok("hand-written section counts", [true, "deploy (no staging)."], [p.verified, p.notVerified]);
  ok("a later heading ends it", false, parsePr(JSON.stringify({ ...base, body: "x\n## Other\nValidation words" })).verified);
  const mk = (key, base_, headRef, o = {}) => ({ t: { key, repo: "/x/r", title: key + " title", status: "pr_open", prs: [key === "P-1" ? 1 : 2], parents: [] }, pr: parsePr(JSON.stringify({ ...base, number: key === "P-1" ? 1 : 2, headRefOid: key, headRefName: headRef, baseRefName: base_, ...o })) });
  const a = mk("P-1", "main", "feat/p1"), b = mk("P-2", "feat/p1", "feat/p2", { mergeable: "CONFLICTING" });
  const g = build([a.t, b.t], new Map([["/x/r#1", a.pr], ["/x/r#2", b.pr]]));
  const rows = byTurn(g).flatMap((x) => x.rows.map((r) => ({ ...r, bucket: x.id })));
  const r2 = rows.find((r) => r.key === "P-2");
  ok("stacked conflict waits for its parent", ["waiting", "Blocked by P-1"], [r2.bucket, r2.wait]);
  const alone = build([mk("P-1", "main", "feat/p1", { mergeable: "CONFLICTING" }).t], new Map([["/x/r#1", mk("P-1", "main", "feat/p1", { mergeable: "CONFLICTING" }).pr]]));
  ok("conflict with main is in progress, for the worker", ["conflict", "progress", "conflicts"], [alone[0].id, byTurn(alone)[0].id, byTurn(alone)[0].rows[0].note]);
  const un = build([{ key: "U", repo: "/x/r", title: "u", status: "pr_open", prs: [3], parents: [] }], new Map([["/x/r#3", parsePr(JSON.stringify({ ...base, number: 3, body: "plain" }))]]));
  ok("no validation at all needs you, nobody on it", ["needs", ""], [byTurn(un)[0].id, byTurn(un)[0].rows[0].session]);
  const fail = build([{ key: "F", repo: "/x/r", title: "f", status: "pr_open", prs: [3], parents: [] }], new Map([["/x/r#3", parsePr(JSON.stringify({ ...base, number: 3, statusCheckRollup: [{ status: "COMPLETED", conclusion: "FAILURE" }] }))]]));
  ok("CI failing: in progress, no worker claimed", ["progress", "", "CI failing"], [byTurn(fail)[0].id, byTurn(fail)[0].rows[0].session, byTurn(fail)[0].rows[0].note]);
}
console.log("ok5");
{
  const t = { key: "R", repo: "/x/r", title: "r", status: "pr_open", prs: [1], parents: [] };
  const stg = (o) => build([t], new Map([["/x/r#1", parsePr(JSON.stringify({ ...base, number: 1, isDraft: false, ...o }))]]))[0].id;
  ok("ready PR, clean: in review", "review", stg({}));
  ok("ready PR with conflicts is not hidden in review", "conflict", stg({ mergeable: "CONFLICTING" }));
}
console.log("ok6");
{
  const { mergeGroups } = await import("./model.js");
  const T = (key, status) => ({ key, repo: "/x/r", title: key, status, prs: [], parents: [] });
  const g = mergeGroups([build([T("A-1", "implementing"), T("A-2", "pending")], new Map()), build([T("B-1", "implementing")], new Map())]);
  ok("two runs, one list", [["working", ["A-1", "B-1"]], ["queued", ["A-2"]]], g.map((x) => [x.id, x.rows.map((r) => r.key)]));
}
console.log("ok7");
