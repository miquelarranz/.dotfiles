import { View, div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { exec, readTextFile, writeTextFile, home, theme, notify, shared, setShared, window } from "herdr";
import { parsePr, build, mergeGroups, byTurn, parseOrder } from "./model.js";

const FIELDS = "number,url,state,isDraft,mergeable,mergeStateStatus,statusCheckRollup,body,updatedAt,files,headRefOid,headRefName,baseRefName";
const tone = (t, c) => (c === "pass" ? t.ansi2 ?? t.done : c === "fail" ? t.blocked : c === "running" ? t.working : t.dim);

// Switching tabs builds the panel again from nothing; this keeps what it last knew so it can draw at once.
const KEPT = { groups: [], order: [], run: null, fetched: 0, folded: new Set(["waiting"]) };

export default class ReviewQueue extends View {
  init(_props, cx) {
    this.groups = KEPT.groups; this.order = KEPT.order; this.run = KEPT.run; this.fetched = KEPT.fetched;
    this.folded = KEPT.folded;
    this.error = null; this.loading = false;
    this.remotes = new Map(); // repo folder -> owner/name
    this.refresh(cx);
    cx.timer.every(45000, (cx) => this.refresh(cx));
  }

  async slug(repo) {
    if (!this.remotes.has(repo)) {
      const r = await exec("git", ["-C", repo, "remote", "get-url", "origin"], { timeout: 10_000 });
      const m = /github\.com[:/]([^/]+\/[^/]+?)(?:\.git)?\s*$/.exec(r.stdout ?? "");
      this.remotes.set(repo, m?.[1] ?? null);
    }
    return this.remotes.get(repo);
  }

  refresh(cx, force) {
    if (this.loading && !force) return;
    this.loading = true; cx.notify();
    cx.spawn(async (cx) => {
      try {
        const dir = `${home()}/.local/state/orchestrate/runs`;
        const latest = (await readTextFile(`${dir}/latest`))?.trim();
        // Every run that still has work that can change, not only the newest: a second orchestrator can start while
        // the first is still going, and `latest` then points at the new one.
        // Newest first. A run counts while its watcher is alive or it was written to in the last 3 days; an older run with
        // no watcher was abandoned (its tasks would show up as work nobody is doing).
        const ls = await exec("sh", ["-c", 'cd "$1" && for f in $(ls -1t */state.json 2>/dev/null); do d=${f%/state.json}; if kill -0 "$(cat "$d/watch.pid" 2>/dev/null)" 2>/dev/null || [ -n "$(find "$f" -mtime -3)" ]; then echo "$d"; fi; done', "sh", dir], { timeout: 10_000 });
        const parsed = [];
        for (const name of (ls.stdout ?? "").split("\n").filter((n) => /^\d{8}-\d{6}$/.test(n)).slice(0, 20)) {
          const raw = await readTextFile(`${dir}/${name}/state.json`);
          let state; try { state = raw && JSON.parse(raw); } catch { state = null; }
          if (state) parsed.push({ id: name, state, tasks: Array.isArray(state.tasks) ? state.tasks : Object.values(state.tasks) });
        }
        // The same task (repo + branch) started again in a newer run supersedes the older copy, whatever state that is in:
        // a run that crashed and was restarted must not leave a ghost behind.
        const seen = new Set(), runs = [];
        for (const r of parsed) {
          const mine = r.tasks.filter((t) => { const k = `${t.repo}:${t.branch}`; const dup = seen.has(k); seen.add(k); return !dup; });
          if (r.id === latest || mine.some((t) => !["completed", "merged"].includes(t.status))) runs.push({ ...r, tasks: mine });
        }
        if (!runs.length) throw new Error("No orchestrator run found (~/.local/state/orchestrate/runs).");
        const id = runs.map((r) => r.id).join(", ");
        const tasks = runs.flatMap((r) => r.tasks);
        // Only tasks that can still change need GitHub.
        const wanted = tasks.filter((t) => t.prs?.length && ["pr_open", "in_review", "stuck", "validating"].includes(t.status));
        const prs = new Map();
        const todo = [...wanted];
        const worker = async () => {
          for (let t = todo.pop(); t; t = todo.pop()) {
            const slug = t.slug || await this.slug(t.repo), n = t.prs[t.prs.length - 1];
            if (!slug) continue;
            const r = await exec("gh", ["pr", "view", String(n), "-R", slug, "--json", FIELDS], { timeout: 30_000 });
            const pr = r.code === 0 ? parsePr(r.stdout) : null;
            if (pr) prs.set(`${t.repo}#${n}`, pr);
          }
        };
        await Promise.all([worker(), worker(), worker(), worker()]);
        // "Other PRs": every open PR you authored on GitHub that is not a task of this run.
        let extras = [];
        {
          const covered = new Set();
          for (const t of tasks) { const s = t.slug || await this.slug(t.repo); for (const n of t.prs ?? []) covered.add(`${s}#${n}`); }
          const found = await exec("gh", ["search", "prs", "--author", "@me", "--state", "open", "--archived=false", "--limit", "60", "--json", "number,repository,title"], { timeout: 60_000 });
          const list = (found.code === 0 ? JSON.parse(found.stdout || "[]") : []).filter((p) => !covered.has(`${p.repository.nameWithOwner}#${p.number}`));
          const queue = [...list];
          const pull = async () => {
            for (let p = queue.pop(); p; p = queue.pop()) {
              const slug = p.repository.nameWithOwner;
              const r = await exec("gh", ["pr", "view", String(p.number), "-R", slug, "--json", FIELDS], { timeout: 30_000 });
              const pr = r.code === 0 ? parsePr(r.stdout) : null;
              if (pr) extras.push({ repo: slug.split("/").pop(), slug, title: p.title, pr });
            }
          };
          await Promise.all([pull(), pull(), pull(), pull()]);
        }
        // The validator opens the PR before the engine records it on the task, so the same work can show up twice:
        // as a task with no PR and as a PR with no task. Match them by repo and branch and keep one row.
        const byBranch = new Map();
        for (const t of tasks) { const s = t.slug || await this.slug(t.repo); if (s && t.branch) byBranch.set(`${s}:${t.branch}`, t); }
        extras = extras.filter((x) => {
          const t = byBranch.get(`${x.slug}:${x.pr.branch}`);
          if (!t) return true;
          t.prs = [...(t.prs ?? [])];
          if (!t.prs.includes(x.pr.number)) t.prs.push(x.pr.number);
          prs.set(`${t.repo}#${x.pr.number}`, x.pr);
          return false;
        });
        // The orchestrator prints its review map in chat, ending in "Order: #95 -> #86 -> ...". The newest one
        // is in the most recently written Claude transcript that has one.
        const sh = 'cd ~/.claude/projects && for f in $(ls -t */*.jsonl | head -8); do grep -q "mods/review-queue" "$f" && continue; l=$(grep -o "Order: #[^\\\\]*" "$f" | tail -1); [ -n "$l" ] && { echo "$l"; break; }; done';
        const ord = await exec("sh", ["-c", sh], { timeout: 20_000 });
        const orderOf = (r) => r.state.review_order ?? parseOrder(ord.stdout);
        this.order = orderOf(runs[0]);
        // Each run keeps its own dependencies and review order; the PRs that are not part of any run go in with the first.
        this.groups = mergeGroups(runs.map((r, i) => build(r.tasks, prs, orderOf(r), this.overrides(), i === 0 ? extras : []))); this.error = null; this.fetched = Date.now(); this.run = id;
        Object.assign(KEPT, { groups: this.groups, order: this.order, run: this.run, fetched: this.fetched });
        await this.snapshot();
      } catch (e) { this.error = String(e?.message ?? e); }
      this.loading = false; cx.notify();
    });
  }

  overrides() { return shared("review-queue.overrides") ?? {}; }
  picked() { const v = shared("review-queue.repos"); return Array.isArray(v) ? v : []; }

  // The queue as the orchestrator (or anything else) can read it: ~/.local/state/orchestrate/review-queue.json
  async snapshot() {
    try {
      const path = `${home()}/.local/state/orchestrate/review-queue.json`;
      const cur = await readTextFile(path);
      const body = { updated: new Date().toISOString(), run: this.run, order: this.order ?? [], stages: this.groups.map((g) => ({
        stage: g.id, label: g.label, prs: g.rows.map((r) => ({ ticket: r.key, repo: r.repo, number: r.number, url: r.url, title: r.title, source: r.source,
          why: r.why, missing: r.missing ?? [], manual: Boolean(r.manual), sent_back: r.stage === "held", tags: r.tags ?? [] })) })) };
      await writeTextFile(path, JSON.stringify(body, null, 1), cur);
    } catch { /* a stale write is retried on the next refresh */ }
  }

  // Which rows the filters show.
  visible() {
    const sel = this.picked();
    const groups = this.groups.map((g) => ({ ...g, rows: sel.length ? g.rows.filter((r) => sel.includes(r.repo)) : g.rows })).filter((g) => g.rows.length);
    return byTurn(groups);
  }

  chip(t, id, label, on, action, tip) {
    return div().id(id).flex_none().px(7).h(20).rounded(10).flex().items_center().text_size(11).cursor_pointer().role("button")
      .border(1).border_color(on ? t.accent : t.dim).text_color(on ? t.accent : t.muted).tooltip(tip ?? label)
      .hover((s) => s.bg(t.hover)).on_click((_e, cx) => action(cx)).child(label);
  }

  filters(t) {
    const sel = this.picked();
    const counts = new Map();
    for (const g of this.groups) for (const r of g.rows) counts.set(r.repo, (counts.get(r.repo) ?? 0) + 1);
    const repos = [...counts.keys()].sort();
    const toggle = (repo) => (cx) => { setShared("review-queue.repos", sel.includes(repo) ? sel.filter((x) => x !== repo) : [...sel, repo]); cx.notify(); };
    return h_flex().flex_none().px(10).pb(6).gap(5).flex_wrap().items_center()
      .when(repos.length > 1, (el) => el
        .child(this.chip(t, "r-all", "All repos", sel.length === 0, (cx) => { setShared("review-queue.repos", []); cx.notify(); }))
        .children(repos.map((r) => this.chip(t, `r-${r}`, `${r} ${counts.get(r)}`, sel.includes(r), toggle(r), `Show only ${r}`))));
  }

  visit(url, cx) {
    if (!url) return;
    cx.spawn(async () => {
      const platform = window?.()?.platform;
      const [cmd, args] = platform === "linux" ? ["xdg-open", [url]] : platform === "windows" ? ["cmd", ["/c", "start", "", url]] : ["open", [url]];
      const r = await exec(cmd, args, { timeout: 15_000 });
      if (r.code !== 0) notify({ title: "Couldn't open the link", body: url, level: "error" });
    });
  }

  loadingNote(t) {
    return v_flex().id("loading").items_center().gap(6).px(10).py(40)
      .child(div().text_size(22).text_color(t.accent).loop("opacity", { from: 0.3, to: 1, period: 1200 }).child("●"))
      .child(div().text_size(13).text_color(t.foreground).child("Rounding up your pull requests…"))
      .child(div().text_size(11).text_color(t.muted).child("Asking GitHub how each one is doing"));
  }

  // One line per piece of work, nothing more. The dot is the session (pulsing = an agent is on it, hollow = nobody).
  // Click the row or the PR badge to open the PR. Everything else (why it is here, branch, what it waits on) is in the hover.
  row(t, b, r) {
    const blue = t.ansi4 ?? t.accent, color = tone(t, r.color);
    const reasons = r.missing?.length ? r.missing : [r.why].filter(Boolean);
    const dot = r.ring
      ? div().size(8).flex_none().rounded_full().border(1.5).border_color(color)
      : div().size(8).flex_none().rounded_full().bg(color).loop("opacity", { from: 0.35, to: 1, period: 1200 });
    const tip = [r.title, r.branch ? `${r.branch}  →  ${r.base || "?"}` : "",
      r.stackedOn ? `Stacked on #${r.stackedOn}: merge that one first` : "",
      ...(reasons.length ? ["", ...reasons.map((x) => `• ${x}`)] : []), r.detail ? `\n${r.detail}` : "",
      r.source === "other" ? "\nNot part of an orchestrator run (no task, no session)" : ""].filter((x) => x !== "").join("\n").replace(/\n\n\n/g, "\n\n");
    return h_flex().id(`row-${r.id}`).h(26).flex_none().min_w(0).pl(10).pr(6).gap(7).items_center().rounded(6)
      .role("button").accessibility_label(`${r.key} ${r.title}. ${r.session || r.why}`).tooltip(tip)
      .when(Boolean(r.url), (el) => el.cursor_pointer().hover((s) => s.bg(t.hover)).on_click((_e, cx) => this.visit(r.url, cx)))
      .child(dot)
      .child(div().flex_none().text_size(11).text_color(t.dim).child(r.key))
      .when(r.repo !== this.main, (el) => el.child(div().flex_none().max_w(90).truncate().text_size(11).text_color(t.muted).child(r.repo)))
      .child(div().flex_1().min_w(0).truncate().text_size(12.5).text_color(t.foreground).child(r.title))
      // One right-aligned status column, so the labels line up whatever the row is. Hover for the detail.
      .when(Boolean(r.session || r.wait || r.note), (el) => el.child(div().id(`st-${r.id}`).flex_none().w(124).flex().justify_end().text_size(10.5).truncate()
        .text_color(r.session ? t.working : t.dim).tooltip(r.session ? r.sessionTip : r.wait ? r.waitTip : r.why).child(r.session || r.wait || r.note)))
      // A neutral blue "there is a PR" marker. Its status is the section the row is in, so it carries no colour of its own.
      .when(Boolean(r.pr), (el) => el.child(div().id(`pr-${r.id}`).flex_none().px(6).h(18).rounded(9).flex().items_center().text_size(10.5).role("button")
        .border(1).border_color(blue).text_color(blue)
        .tooltip(`${r.url ? "Open " : ""}PR #${r.pr.number} · ${r.pr.text}`)
        .when(Boolean(r.url), (d) => d.cursor_pointer().hover((s) => s.bg(t.hover)).on_click((_e, cx) => { cx.stop_propagation(); this.visit(r.url, cx); }))
        .child(`PR #${r.pr.number}`)));
  }

  group(t, b) {
    const open = !this.folded.has(b.id);
    return v_flex().id(`group-${b.id}`).flex_none().min_w(0).gap(1).pb(4)
      .child(h_flex().id(`head-${b.id}`).h(26).flex_none().px(10).gap(6).items_center().rounded(5).cursor_pointer()
        .role("button").tooltip(b.hint).hover((s) => s.bg(t.hover)).text_size(11).font_medium()
        .on_click((_e, cx) => { this.folded.has(b.id) ? this.folded.delete(b.id) : this.folded.add(b.id); cx.notify(); })
        .child(div().text_color(t.dim).child(open ? "▾" : "▸"))
        .child(div().text_color(b.id === "needs" ? tone(t, "pass") : tone(t, b.color)).child(b.label))
        .child(div().text_color(t.dim).child(String(b.rows.length))))
      .when(open, (el) => el.children(b.rows.map((r) => this.row(t, b, r))));
  }

  render() {
    const t = theme();
    const vis = this.visible();
    const tally = new Map();
    for (const g of vis) for (const r of g.rows) tally.set(r.repo, (tally.get(r.repo) ?? 0) + 1);
    // The repo most rows are from needs no label; the others do.
    this.main = [...tally.entries()].sort((x, y) => y[1] - x[1])[0]?.[0];
    const n = (id) => vis.find((g) => g.id === id)?.rows.length ?? 0;
    const agents = vis.flatMap((g) => g.rows).filter((r) => r.session).length;
    const summary = [n("needs") ? `${n("needs")} need you` : "Nothing needs you", agents ? `${agents} agent${agents > 1 ? "s" : ""} working` : "", n("waiting") ? `${n("waiting")} queued` : ""].filter(Boolean).join(" · ");
    return v_flex().id("review-queue").size_full().min_h(0).bg(t.chrome).text_color(t.foreground)
      .child(h_flex().h(40).flex_none().pl(14).pr(8).gap(8).items_center()
        .child(div().font_semibold().text_size(14).child("Review queue"))
        .child(div().flex_none().truncate().text_size(12).text_color(n("needs") ? tone(t, "pass") : t.muted).child(summary))
        .child(div().flex_1())
        .child(div().id("refresh").px(6).h(22).rounded(4).flex().items_center().text_size(11).text_color(t.muted).cursor_pointer()
          .hover((s) => s.bg(t.hover).text_color(t.foreground)).on_click((_e, cx) => this.refresh(cx))
          .tooltip(this.fetched ? `Run${this.run.includes(",") ? "s" : ""} ${this.run}, ordered by the orchestrator review map (${(this.order ?? []).length} PRs). Click to refresh` : "Refresh")
          .child(this.loading ? "…" : "Refresh")))
      .child(this.filters(t))
      .when(Boolean(this.error), (el) => el.child(div().px(14).py(6).text_size(11.5).text_color(t.blocked).child(this.error)))
      .child(v_flex().id("queue-list").flex_1().min_h(0).px(6).pt(2).pb(12).overflow_y_scrollbar()
        .children(vis.map((g) => this.group(t, g)))
        .when(!vis.length && !this.error, (el) => el.child(this.loading && !this.fetched ? this.loadingNote(t) : div().px(10).py(8).text_size(12).text_color(t.muted).child("Nothing open."))));
  }
}
