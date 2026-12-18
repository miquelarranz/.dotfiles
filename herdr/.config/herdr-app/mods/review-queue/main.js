import { View, div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { exec, readTextFile, writeTextFile, home, theme, notify, shared, setShared, window } from "herdr";
import { parsePr, build, parseOrder, overrideKey } from "./model.js";

const FIELDS = "number,url,state,isDraft,mergeable,mergeStateStatus,statusCheckRollup,body,updatedAt,files,headRefOid,headRefName,baseRefName";
const tone = (t, c) => (c === "pass" ? t.ansi2 ?? t.done : c === "fail" ? t.blocked : c === "running" ? t.working : t.dim);
const ago = (ms) => { const m = Math.max(0, Math.round((Date.now() - ms) / 60000)); return !ms ? "" : m < 60 ? `${m}m` : m < 1440 ? `${Math.round(m / 60)}h` : `${Math.round(m / 1440)}d`; };

// Switching tabs builds the panel again from nothing; this keeps what it last knew so it can draw at once.
const KEPT = { groups: [], order: [], run: null, fetched: 0, folded: new Set(["review", "queued"]), open: new Set() };

export default class ReviewQueue extends View {
  init(_props, cx) {
    this.groups = KEPT.groups; this.order = KEPT.order; this.run = KEPT.run; this.fetched = KEPT.fetched;
    this.folded = KEPT.folded; this.open = KEPT.open;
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
        const id = (await readTextFile(`${dir}/latest`))?.trim();
        const raw = id && await readTextFile(`${dir}/${id}/state.json`);
        if (!raw) throw new Error("No orchestrator run found (~/.local/state/orchestrate/runs/latest).");
        const state = JSON.parse(raw);
        const tasks = Array.isArray(state.tasks) ? state.tasks : Object.values(state.tasks);
        // Only tasks that can still change need GitHub.
        const wanted = tasks.filter((t) => t.prs?.length && ["pr_open", "in_review", "stuck"].includes(t.status));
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
                // "All my PRs": every open PR you authored on GitHub that is not a task of this run.
        let extras = [];
        if (this.mode() === "all") {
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
        // The orchestrator prints its review map in chat, ending in "Order: #95 -> #86 -> ...". The newest one
        // is in the most recently written Claude transcript that has one.
        const sh = 'cd ~/.claude/projects && for f in $(ls -t */*.jsonl | head -8); do grep -q "mods/review-queue" "$f" && continue; l=$(grep -o "Order: #[^\\\\]*" "$f" | tail -1); [ -n "$l" ] && { echo "$l"; break; }; done';
        const ord = await exec("sh", ["-c", sh], { timeout: 20_000 });
        this.order = state.review_order ?? parseOrder(ord.stdout);
        this.groups = build(tasks, prs, this.order, this.overrides(), extras); this.error = null; this.fetched = Date.now(); this.run = id;
        Object.assign(KEPT, { groups: this.groups, order: this.order, run: this.run, fetched: this.fetched });
        await this.snapshot();
      } catch (e) { this.error = String(e?.message ?? e); }
      this.loading = false; cx.notify();
    });
  }

  overrides() { return shared("review-queue.overrides") ?? {}; }
  mode() { return shared("review-queue.mode") === "all" ? "all" : "orch"; }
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
    return this.groups.map((g) => ({ ...g, rows: sel.length ? g.rows.filter((r) => sel.includes(r.repo)) : g.rows })).filter((g) => g.rows.length);
  }

  chip(t, id, label, on, action, tip) {
    return div().id(id).flex_none().px(7).h(20).rounded(10).flex().items_center().text_size(11).cursor_pointer().role("button")
      .border(1).border_color(on ? t.accent : t.dim).text_color(on ? t.accent : t.muted).tooltip(tip ?? label)
      .hover((s) => s.bg(t.hover)).on_click((_e, cx) => action(cx)).child(label);
  }

  filters(t) {
    const mode = this.mode(), sel = this.picked();
    const counts = new Map();
    for (const g of this.groups) for (const r of g.rows) counts.set(r.repo, (counts.get(r.repo) ?? 0) + 1);
    const repos = [...counts.keys()].sort();
    const toggle = (repo) => (cx) => { setShared("review-queue.repos", sel.includes(repo) ? sel.filter((x) => x !== repo) : [...sel, repo]); cx.notify(); };
    return v_flex().flex_none().px(10).pb(6).gap(5)
      .child(h_flex().gap(5).items_center()
        .child(this.chip(t, "m-orch", "Orchestrator", mode === "orch", (cx) => { setShared("review-queue.mode", "orch"); this.refresh(cx, true); }, "Only the tasks of the latest orchestrator run"))
        .child(this.chip(t, "m-all", "All my PRs", mode === "all", (cx) => { setShared("review-queue.mode", "all"); this.refresh(cx, true); }, "Also every other open PR you authored on GitHub (checks CI and conflicts only)")))
      .when(repos.length > 1, (el) => el.child(h_flex().gap(5).flex_wrap().items_center()
        .child(this.chip(t, "r-all", "All repos", sel.length === 0, (cx) => { setShared("review-queue.repos", []); cx.notify(); }))
        .children(repos.map((r) => this.chip(t, `r-${r}`, `${r} ${counts.get(r)}`, sel.includes(r), toggle(r), `Show only ${r}`)))));
  }

  // A manual choice is kept per PR with the head commit it was given on: a new push cancels it.
  setOverride(r, to, cx) {
    const all = { ...this.overrides() }, k = overrideKey(r.repo, r.number);
    if (!to) delete all[k]; else if (r.sha) all[k] = { sha: r.sha, to };
    setShared("review-queue.overrides", all);
    this.refresh(cx, true);
  }

  action(r) {
    if (r.stage === "held") return { label: "Undo", to: null, tip: "Put it back where the checks put it" };
    if (r.manual) return { label: "Undo manual", to: null, tip: "Put it back where the checks put it" };
    if (r.stage === "ready") return { label: "Send back", to: "hold", tip: "Not ready after all: move it to Sent back (cancelled by a new push). The orchestrator sees it in review-queue.json" };
    if (["incomplete", "unverified", "ci"].includes(r.stage)) return { label: "Mark ready", to: "ready", tip: "I checked it by hand: move it to Ready for review (cancelled by a new push)" };
    return null;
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

  small(t, id, label, tip, action, accent) {
    return div().id(id).flex_none().px(6).h(18).rounded(4).flex().items_center().text_size(10.5).cursor_pointer().role("button")
      .border(1).border_color(accent ? t.accent : t.dim).text_color(accent ? t.accent : t.muted).tooltip(tip)
      .hover((s) => s.bg(t.hover)).on_click((_e, cx) => { cx.stop_propagation(); action(cx); }).child(label);
  }

  // One line per PR. The info button opens the reasons under it.
  row(t, g, r) {
    const color = tone(t, g.color), act = this.action(r), open = this.open.has(r.id);
    const hot = this.hovered === r.id;
    const hasInfo = r.stage !== "ready" || Boolean(r.detail) || r.manual;
    const lines = r.missing?.length ? r.missing : [r.why];
    const line = h_flex().id(`row-${r.id}`).h(26).flex_none().min_w(0).pl(10).pr(6).gap(7).items_center().rounded(6)
      .on_hover((inside, cx) => { if (inside) this.hovered = r.id; else if (this.hovered === r.id) this.hovered = null; cx.notify(); })
      .role("button").accessibility_label(`${r.key} ${r.title}. ${lines.join(". ")}`)
      .tooltip([r.title, r.branch ? `${r.branch}  →  ${r.base || "?"}` : "",
        r.stackedOn ? `Stacked on #${r.stackedOn}: merge that one first` : r.base && !/^(main|master)$/.test(r.base) ? `Targets ${r.base}, not main` : r.base ? "Targets the main branch" : ""]
        .filter(Boolean).join("\n"))
      .when(Boolean(r.url), (el) => el.cursor_pointer().hover((s) => s.bg(t.hover)).on_click((_e, cx) => this.visit(r.url, cx)))
      .child(g.ring ? div().size(7).flex_none().rounded_full().border(1.5).border_color(color) : div().size(7).flex_none().rounded_full().bg(color))
      .child(div().flex_none().text_size(11).text_color(t.dim).child(r.key))
      .when(r.repo !== this.main, (el) => el.child(div().flex_none().max_w(90).truncate().text_size(11).text_color(t.muted).child(r.repo)))
      .child(div().flex_1().min_w(0).truncate().text_size(12.5).text_color(t.foreground).child(r.title))
      .when(r.manual, (el) => el.child(div().flex_none().text_size(10).text_color(t.working).child(r.stage === "held" ? "sent back" : "manual")))
      .when(Boolean(act) && hot, (el) => el.child(this.small(t, `mark-${r.id}`, act.label, act.tip, (cx) => this.setOverride(r, act.to, cx), true)))
      .when(hasInfo, (el) => el.child(div().id(`info-${r.id}`).size(16).flex_none().rounded_full().flex().items_center().justify_center()
        .text_size(10).font_semibold().cursor_pointer().role("button").tooltip(open ? "Hide details" : lines[0])
        .border(1).border_color(open ? t.accent : r.stage === "ready" ? t.dim : color).text_color(open ? t.accent : r.stage === "ready" ? t.dim : color)
        .hover((s) => s.bg(t.hover))
        .on_click((_e, cx) => { cx.stop_propagation(); this.open.has(r.id) ? this.open.delete(r.id) : this.open.add(r.id); cx.notify(); })
        .child("i")))
      .child(div().flex_none().w(24).text_size(10.5).text_color(t.dim).child(ago(r.updated)));
    return v_flex().id(`item-${r.id}`).flex_none().min_w(0)
      .child(line)
      .when(open, (el) => el.child(v_flex().flex_none().min_w(0).pl(25).pr(10).pb(6).gap(2)
        .children(lines.map((x, n) => div().id(`why-${r.id}-${n}`).text_size(11.5).text_color(g.id === "ready" ? t.muted : color).child(`• ${x}`)))
        .when(Boolean(r.detail), (d) => d.child(div().text_size(11).text_color(t.muted).child(r.detail)))
        .child(div().text_size(10.5).text_color(t.dim).child([r.repo, r.source === "other" ? "not orchestrated" : r.worker, (r.tags ?? []).join(", ")].filter(Boolean).join(" · ")))));
  }

  group(t, g) {
    const open = !this.folded.has(g.id);
    return v_flex().id(`group-${g.id}`).flex_none().min_w(0).gap(1).pb(4)
      .child(h_flex().id(`head-${g.id}`).h(26).flex_none().px(10).gap(6).items_center().rounded(5).cursor_pointer()
        .role("button").tooltip(g.hint).hover((s) => s.bg(t.hover)).text_size(11).font_medium()
        .on_click((_e, cx) => { this.folded.has(g.id) ? this.folded.delete(g.id) : this.folded.add(g.id); cx.notify(); })
        .child(div().text_color(t.dim).child(open ? "▾" : "▸"))
        .child(div().text_color(g.id === "ready" ? tone(t, "pass") : tone(t, g.color)).child(g.label))
        .child(div().text_color(t.dim).child(String(g.rows.length))))
      .when(open, (el) => el.children(g.rows.map((r) => this.row(t, g, r))));
  }

  render() {
    const t = theme();
    const vis = this.visible();
    const tally = new Map();
    for (const g of vis) for (const r of g.rows) tally.set(r.repo, (tally.get(r.repo) ?? 0) + 1);
    // The repo most rows are from needs no label; the others do.
    this.main = [...tally.entries()].sort((x, y) => y[1] - x[1])[0]?.[0];
    const ready = vis.find((g) => g.id === "ready")?.rows.length ?? 0;
    const total = vis.reduce((n, g) => n + g.rows.length, 0);
    return v_flex().id("review-queue").size_full().min_h(0).bg(t.chrome).text_color(t.foreground)
      .child(h_flex().h(40).flex_none().pl(14).pr(8).gap(8).items_center()
        .child(div().font_semibold().text_size(14).child("Review queue"))
        .child(div().flex_none().text_size(12).text_color(ready ? tone(t, "pass") : t.muted).child(`${ready} ready · ${total} open`))
        .child(div().flex_1())
        .child(div().id("refresh").px(6).h(22).rounded(4).flex().items_center().text_size(11).text_color(t.muted).cursor_pointer()
          .hover((s) => s.bg(t.hover).text_color(t.foreground)).on_click((_e, cx) => this.refresh(cx))
          .tooltip(this.fetched ? `Run ${this.run}, ordered by the orchestrator review map (${(this.order ?? []).length} PRs). Click to refresh` : "Refresh")
          .child(this.loading ? "…" : "Refresh")))
      .child(this.filters(t))
      .when(Boolean(this.error), (el) => el.child(div().px(14).py(6).text_size(11.5).text_color(t.blocked).child(this.error)))
      .child(v_flex().id("queue-list").flex_1().min_h(0).px(6).pt(2).pb(12).overflow_y_scrollbar()
        .children(vis.map((g) => this.group(t, g)))
        .when(!vis.length && !this.error, (el) => el.child(this.loading && !this.fetched ? this.loadingNote(t) : div().px(10).py(8).text_size(12).text_color(t.muted).child("Nothing open in the latest run."))));
  }
}
