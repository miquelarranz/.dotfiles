// GitHub-flavoured look for the research viewer. TextView.markdown has no styling hooks, so the markdown is split
// into blocks here (headings, lists, code, tables, quotes, rules, images) and each block is drawn with native
// elements; only inline formatting (bold, links, `code`) is left to TextView, one per paragraph / cell / item.
import { div, svg, image } from "gpui-kit";
import { v_flex, h_flex, TextView } from "gpui-base";

const IMG_MD = /^!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"]*")?\s*\)\s*$/;
const IMG_WIKI = /^!\[\[([^\]|]+)(?:\|[^\]]*)?\]\]\s*$/;
const LIST = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const STARTS = (l) => /^\s*(```|~~~|#{1,6}\s|>|([-*+]|\d+[.)])\s)/.test(l) || IMG_MD.test(l.trim()) || IMG_WIKI.test(l.trim())
  || /^\s*([-*_])(\s*\1){2,}\s*$/.test(l);
const cells = (l) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));
const isSep = (l) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l) && l.includes("-") && (l.includes("|") || false);

// Markdown -> blocks. Never throws: anything unknown becomes a paragraph.
export function parseBlocks(md) {
  const lines = md.replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  for (let i = 0; i < lines.length;) {
    const l = lines[i];
    if (!l.trim()) { i++; continue; }
    let m;
    if ((m = /^\s*(```|~~~)\s*([\w+#.-]*)[^\n]*$/.exec(l))) {
      const fence = m[1], body = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith(fence)) body.push(lines[i++]);
      i++;
      out.push({ t: "code", lang: m[2], text: body.join("\n") });
    } else if ((m = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(l))) {
      out.push({ t: "h", n: m[1].length, text: m[2] }); i++;
    } else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) {
      out.push({ t: "hr" }); i++;
    } else if ((m = IMG_MD.exec(l.trim()))) {
      out.push({ t: "img", alt: m[1], src: m[2] }); i++;
    } else if ((m = IMG_WIKI.exec(l.trim()))) {
      out.push({ t: "img", alt: m[1], src: m[1], wiki: true }); i++;
    } else if (l.includes("|") && i + 1 < lines.length && isSep(lines[i + 1])) {
      const head = cells(l), align = cells(lines[i + 1]).map((c) => (c.startsWith(":") && c.endsWith(":") ? "c" : c.endsWith(":") ? "r" : "l"));
      const rows = [];
      i += 2;
      while (i < lines.length && lines[i].trim() && lines[i].includes("|")) rows.push(cells(lines[i++]));
      out.push({ t: "table", head, align, rows });
    } else if (/^\s*>/.test(l)) {
      const q = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) q.push(lines[i++].replace(/^\s*>\s?/, ""));
      out.push({ t: "quote", blocks: parseBlocks(q.join("\n")) });
    } else if (LIST.test(l)) {
      const items = [];
      while (i < lines.length) {
        const li = LIST.exec(lines[i]);
        if (li) {
          const task = /^\[([ xX])\]\s+(.*)$/.exec(li[3]);
          items.push({ level: Math.floor(li[1].replace(/\t/g, "  ").length / 2), ordered: /\d/.test(li[2]), num: li[2].replace(/[.)]/, ""),
            task: task ? (task[1] === " " ? "open" : "done") : null, text: task ? task[2] : li[3] });
          i++;
        } else if (lines[i].trim() && /^\s{2,}/.test(lines[i]) && items.length && !STARTS(lines[i])) {
          items[items.length - 1].text += "\n" + lines[i].trim(); i++;
        } else break;
      }
      out.push({ t: "list", items });
    } else {
      const p = [l];
      i++;
      while (i < lines.length && lines[i].trim() && !STARTS(lines[i]) && !(lines[i].includes("|") && i + 1 < lines.length && isSep(lines[i + 1]))) p.push(lines[i++]);
      out.push({ t: "p", text: p.join("\n") });
    }
  }
  return out;
}

// Inline markup -> plain text, for headings (which are drawn as one styled label).
const bare = (s) => s.replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
  .replace(/\[\[([^\]|]+)\|([^\]]+)\]\]/g, "$2").replace(/\[\[([^\]]+)\]\]/g, "$1")
  .replace(/(\*\*|__|~~|`)/g, "").replace(/(^|\W)[*_]([^*_\n]+)[*_](?=\W|$)/g, "$1$2");
const wiki = (s) => s.replace(/\[\[([^\]|]+)\|([^\]]+)\]\]/g, "$2").replace(/\[\[([^\]]+)\]\]/g, "$1");

const H = { 1: { size: 20, rule: true, mt: 4 }, 2: { size: 16, rule: true, mt: 8 }, 3: { size: 14, mt: 6 }, 4: { size: 13, mt: 4 }, 5: { size: 12, mt: 4 }, 6: { size: 12, mt: 4, dim: true } };

// ctx: { t: theme, mono: font family, img: (src, wiki) => { state: "pending" | "ok" | "error", path, w, h, error }, open: (path) => void }
export function renderBlocks(blocks, id, ctx) {
  const { t } = ctx;
  const view = (key, text) => TextView.markdown(key, wiki(text)).selectable(true);
  const parts = blocks.map((b, i) => {
    const key = `${id}-${i}`;
    switch (b.t) {
      case "h": {
        const h = H[b.n];
        return v_flex().id(`${key}-h`).mt(h.mt).gap(4)
          .child(div().text_size(h.size).font_semibold().text_color(h.dim ? t.muted : t.foreground).child(bare(b.text)))
          .when(!!h.rule, (el) => el.child(div().h(1).w_full().bg(t.border)));
      }
      case "p": return div().id(`${key}-p`).child(view(`${key}-pv`, b.text));
      case "hr": return div().id(`${key}-hr`).my(6).h(1).w_full().bg(t.border);
      case "quote":
        return div().id(`${key}-q`).pl(12).border_l(3).border_color(t.border)
          .child(renderBlocks(b.blocks, `${key}-q`, { ...ctx, quote: true }));
      case "code": {
        const lines = b.text.split("\n").map((ln, k) => div().id(`${key}-c${k}`).whitespace_nowrap().child(ln.replace(/^ +/, (s) => " ".repeat(s.length)).replace(/\t/g, "  ") || " "));
        return div().id(`${key}-code`).rounded(6).bg(t.raised).border_1().border_color(t.border).px(12).py(10)
          .overflow_x_scrollbar().text_size(11).text_color(t.foreground).font_family(ctx.mono)
          .child(v_flex().children(lines));
      }
      case "list":
        return v_flex().id(`${key}-l`).gap(3).children(b.items.map((it, k) => {
          const mark = it.task ? (it.task === "done" ? "☑" : "☐") : it.ordered ? `${it.num}.` : ["•", "◦", "▪"][it.level % 3];
          return h_flex().id(`${key}-li${k}`).pl(it.level * 16).gap(6).items_start()
            .child(div().flex_none().w(18).text_size(12).text_color(it.task === "done" ? t.accent : t.muted).child(mark))
            .child(div().flex_1().min_w(0).child(view(`${key}-liv${k}`, it.text)));
        }));
      case "table": {
        const row = (cs, r, head) => h_flex().id(`${key}-r${r}`).when(r > 0 || !head, (el) => el.border_t(1).border_color(t.border))
          .bg(head ? t.raised : t.surface).children(b.head.map((_, c) => {
            const al = b.align[c];
            return div().id(`${key}-r${r}c${c}`).flex_1().min_w(0).px(10).py(6)
              .when(al === "c", (el) => el.text_center()).when(al === "r", (el) => el.text_right())
              .child(view(`${key}-r${r}v${c}`, head ? `**${cs[c] ?? ""}**` : (cs[c] ?? "")));
          }));
        return v_flex().id(`${key}-t`).rounded(6).border_1().border_color(t.border).overflow_hidden()
          .child(row(b.head, 0, true)).children(b.rows.map((rw, r) => row(rw, r + 1, false)));
      }
      case "img": {
        const d = ctx.img(b.src, b.wiki);
        if (d.state === "ok") {
          return div().id(`${key}-img`).py(2).child(image(d.path).w(d.w).h(d.h).rounded(4));
        }
        const msg = d.state === "pending" ? `Loading image ${b.alt || b.src}…` : `Image not found: ${b.src}`;
        return div().id(`${key}-img`).p(8).rounded(4).bg(t.raised).text_size(11).text_color(d.state === "pending" ? t.dim : t.accent).child(msg);
      }
    }
    return div();
  });
  return v_flex().id(`${id}-blocks`).gap(ctx.quote ? 8 : 12).children(parts);
}
