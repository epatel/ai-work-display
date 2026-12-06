// Markdown for the Agent Work Display page: esc() and the markdown renderer.
// No dependencies, no build step. index.html loads this before its own script;
// rich() there adds ``` code blocks and mermaid diagrams on top of blocks().
"use strict";

// Safe in text and in quoted attributes: escapes quotes too, not only < > &.
const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
function esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ESC[c]); }

// Inline markdown. Escape first, then add tags, so text can never become markup.
// Code spans and links are set aside as tokens so later rules do not touch them.
const SAFE_URL = /^(https?:\/\/|mailto:|\/(?!\/))/i;
const link = (href, label) => SAFE_URL.test(href)
  ? `<a href="${href}" target="_blank" rel="noopener noreferrer">${label}</a>` : label;
function inline(text) {
  const tokens = [];
  const keep = (html) => `\u0000${tokens.push(html) - 1}\u0000`;
  return esc(text)
    .replace(/`([^`\n]+)`/g, (_, c) => keep(`<code>${c}</code>`))
    .replace(/\[([^\]\n]+)\]\(([^()\s]+)\)/g, (_, label, href) => keep(link(href, label)))
    .replace(/(^|[\s(])(https?:\/\/[^\s<]*[^\s<.,;:!?)\]'&])/g, (_, pre, url) => pre + keep(link(url, url)))
    .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^\w*])\*([^*\n]+)\*(?![\w*])/g, "$1<em>$2</em>")
    .replace(/(^|[^\w])_([^_\n]+)_(?!\w)/g, "$1<em>$2</em>")
    .replace(/~~([^~\n]+)~~/g, "<del>$1</del>")
    .replace(/\u0000(\d+)\u0000/g, (_, i) => tokens[i]);
}

// Block markdown: headings, lists (nested, numbered, [ ] / [x]), tables, quotes, rules.
// Paragraphs stay plain inline text (the containers keep line breaks), so a short
// message renders exactly as before and can follow a "#3 " task reference.
const MD = {
  heading: /^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$/,
  rule: /^ {0,3}([-*_])(?: *\1){2,} *$/,
  quote: /^ {0,3}> ?/,
  item: /^( *)([-*+]|\d{1,9}[.)]) +/,
  tableSep: /^ *\|? *:?-+:? *(\| *:?-+:? *)*\|? *$/,
};
const indentOf = (line) => line.match(/^ */)[0].length;
const blank = (line) => !line.trim();

// Each reader looks at lines[i]: it returns { html, next } for its kind of block, or null.
// Order matters: a rule only starts a block outside a paragraph.
function readHeading(lines, i) {
  const m = MD.heading.exec(lines[i]);
  return m && { next: i + 1, html: `<div class="md-h md-h${m[1].length}">${inline(m[2])}</div>` };
}
function readRule(lines, i, para) {
  return !para.length && MD.rule.test(lines[i]) ? { next: i + 1, html: "<hr>" } : null;
}
function readQuote(lines, i) {
  if (!MD.quote.test(lines[i])) return null;
  const inner = [];
  while (i < lines.length && MD.quote.test(lines[i])) inner.push(lines[i++].replace(MD.quote, ""));
  return { next: i, html: `<blockquote>${blocks(inner.join("\n"))}</blockquote>` };
}
function readTable(lines, i) { return isTableStart(lines, i) ? table(lines, i) : null; }
function readList(lines, i) { return MD.item.test(lines[i]) ? list(lines, i) : null; }
const READERS = [readHeading, readRule, readQuote, readTable, readList];

function readBlock(lines, i, para) {
  for (const read of READERS) {
    const hit = read(lines, i, para);
    if (hit) return hit;
  }
  return null;
}

function blocks(src) {
  const lines = src.split("\n"), out = [];
  let para = [];
  const flush = () => { if (para.length) out.push({ p: inline(para.join("\n")) }); para = []; };
  for (let i = 0; i < lines.length;) {
    if (blank(lines[i])) { flush(); i++; continue; }
    const hit = readBlock(lines, i, para);
    if (hit) { flush(); out.push({ b: hit.html }); i = hit.next; }
    else para.push(lines[i++]);
  }
  flush();
  // two paragraphs in a row were split by a blank line: keep it; blocks bring their own margins
  return out.map((x, k) => x.b ?? ((k && out[k - 1].p !== undefined) ? "\n\n" : "") + x.p).join("");
}

function cells(line) {
  return line.trim().replace(/^\|/, "").replace(/(?<!\\)\|$/, "")
    .split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));
}
function isTableStart(lines, i) {
  const sep = lines[i + 1] ?? "";
  if (!lines[i].includes("|")) return false;
  return MD.tableSep.test(sep) && sep.includes("-");
}
const isTableRow = (line) => line !== undefined && !blank(line) && line.includes("|");
const ALIGN = { "::": "center", "-:": "right", ":-": "left" };
const alignOf = (c) => ALIGN[(c.startsWith(":") ? ":" : "-") + (c.endsWith(":") ? ":" : "-")] ?? "";
function table(lines, i) {
  const head = cells(lines[i]);
  const align = cells(lines[i + 1]).map(alignOf);
  const cell = (tag, c, k) => `<${tag}${align[k] ? ` style="text-align:${align[k]}"` : ""}>${inline(c)}</${tag}>`;
  const rows = [];
  for (i += 2; isTableRow(lines[i]); i++) rows.push(cells(lines[i]));
  const body = rows.map((r) => `<tr>${head.map((_, k) => cell("td", r[k] ?? "", k)).join("")}</tr>`).join("");
  return { next: i, html: `<div class="md-table"><table><thead><tr>${head.map((c, k) => cell("th", c, k)).join("")}</tr></thead><tbody>${body}</tbody></table></div>` };
}

// Lists: items at one indent and of one kind (bullets or numbers); deeper lines belong
// to the item above; a blank line ends the list unless the list goes on after it.
const isOrdered = (m) => /\d/.test(m[2]);
const sameLevel = (m, indent, ordered) => !!m && m[1].length === indent && isOrdered(m) === ordered;
function nextNonBlank(lines, i) {
  while (i < lines.length && blank(lines[i])) i++;
  return i;
}
function goesOnAfterBlank(next, indent) {
  if (next === undefined) return false;
  if (indentOf(next) > indent) return true;
  const m = MD.item.exec(next);
  return !!m && m[1].length === indent;
}
function collectItems(lines, i, indent, ordered) {
  const items = [];
  while (i < lines.length) {
    const line = lines[i], m = MD.item.exec(line);
    if (sameLevel(m, indent, ordered)) { items.push({ pad: m[0].length, lines: [line.slice(m[0].length)] }); i++; continue; }
    if (blank(line)) {
      const j = nextNonBlank(lines, i);
      if (!goesOnAfterBlank(lines[j], indent)) break;
      i = j; continue;
    }
    if (indentOf(line) <= indent) break;
    const it = items.at(-1);
    it.lines.push(line.slice(Math.min(indentOf(line), it.pad))); i++;
  }
  return { items, next: i };
}
function listItem(it) {
  let body = it.lines.join("\n"), cls = "";
  const box = /^\[([ xX])\] +/.exec(body);
  if (box) { cls = box[1] === " " ? ' class="md-todo"' : ' class="md-todo md-checked"'; body = body.slice(box[0].length); }
  return `<li${cls}>${blocks(body)}</li>`;
}
function list(lines, i) {
  const first = MD.item.exec(lines[i]);
  const ordered = isOrdered(first), number = parseInt(first[2], 10);
  const { items, next } = collectItems(lines, i, first[1].length, ordered);
  const tag = ordered ? "ol" : "ul";
  const start = ordered && number !== 1 ? ` start="${number}"` : "";
  return { next, html: `<${tag}${start}>${items.map(listItem).join("")}</${tag}>` };
}
