// Draw on an image: arrows, boxes, circles, freehand and text, in a dialog.
// Shapes are kept in the image's own pixels, so the result is as sharp as the image.
// Adapted from the annotation canvas in epatel/claude-agents-dashboard.
//
//   const shapes = await Annotate.open(img, shapes);   // null when cancelled
//   Annotate.render(img, shapes)                       // a canvas with both
//   Annotate.summary(shapes)                           // '1 arrow, 1 text ("bigger")'
const Annotate = (() => {
  const TOOLS = [["select", "Move"], ["arrow", "Arrow"], ["rect", "Box"], ["circle", "Circle"], ["pen", "Pen"], ["text", "Text"]];
  const COLORS = [["#ff3b30", "red"], ["#ffcc00", "yellow"], ["#34c759", "green"], ["#0a84ff", "blue"], ["#ffffff", "white"], ["#000000", "black"]];
  const WIDTHS = [["2", "Thin"], ["4", "Medium"], ["8", "Thick"]];
  const NAMES = { arrow: "arrow", rect: "box", circle: "circle", pen: "freehand line", text: "text" };
  const FONT = "-apple-system, 'Segoe UI', system-ui, sans-serif";
  const HANDLE = 9;  // how near, in screen pixels, a click must be

  let dialog, canvas, stage, img, finish;
  let shapes = [], history = [], selected = null, drawing = null, moving = null, editor = null;
  let tool = "arrow", color = COLORS[0][0], width = 4;
  let unit = 1;  // image pixels per screen pixel: keeps lines and text readable on big images

  // ---- geometry
  const box = (s) => s.type === "pen" ? pointsBox(s.points)
    : s.type === "text" ? { x: s.x, y: s.y, ...textSize(s) }
    : { x: Math.min(s.x1, s.x2), y: Math.min(s.y1, s.y2), w: Math.abs(s.x2 - s.x1), h: Math.abs(s.y2 - s.y1) };
  function pointsBox(points) {
    const xs = points.map((p) => p.x), ys = points.map((p) => p.y);
    const x = Math.min(...xs), y = Math.min(...ys);
    return { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y };
  }
  const measure = document.createElement("canvas").getContext("2d");
  function textSize(s) {
    measure.font = `600 ${s.size}px ${FONT}`;
    const lines = s.text.split("\n");
    return { w: Math.max(...lines.map((l) => measure.measureText(l).width)), h: lines.length * s.size * 1.3 };
  }
  const inBox = (p, b, pad) => p.x >= b.x - pad && p.x <= b.x + b.w + pad && p.y >= b.y - pad && p.y <= b.y + b.h + pad;
  function toLine(p, a, b) {
    const dx = b.x - a.x, dy = b.y - a.y, len = dx * dx + dy * dy;
    const t = len ? Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / len)) : 0;
    return Math.hypot(p.x - a.x - t * dx, p.y - a.y - t * dy);
  }
  const HITS = {
    text: (s, p, pad) => inBox(p, box(s), pad),
    rect: (s, p, pad) => inBox(p, box(s), pad) && !inBox(p, box(s), -pad),
    arrow: (s, p, pad) => toLine(p, { x: s.x1, y: s.y1 }, { x: s.x2, y: s.y2 }) < pad,
    pen: (s, p, pad) => s.points.some((q, i) => i && toLine(p, s.points[i - 1], q) < pad),
    circle(s, p, pad) {
      const b = box(s), rx = b.w / 2 || 1, ry = b.h / 2 || 1;
      const d = Math.hypot((p.x - b.x - rx) / rx, (p.y - b.y - ry) / ry);
      return Math.abs(d - 1) * Math.min(rx, ry) < pad;
    },
  };
  const hit = (p) => shapes.findLast((s) => HITS[s.type](s, p, HANDLE * unit + (s.width || 0) / 2));
  function shift(s, dx, dy) {
    if (s.type === "pen") return { ...s, points: s.points.map((p) => ({ x: p.x + dx, y: p.y + dy })) };
    if (s.type === "text") return { ...s, x: s.x + dx, y: s.y + dy };
    return { ...s, x1: s.x1 + dx, y1: s.y1 + dy, x2: s.x2 + dx, y2: s.y2 + dy };
  }

  // ---- painting
  const PAINT = {
    arrow(c, s) {
      const angle = Math.atan2(s.y2 - s.y1, s.x2 - s.x1), head = s.width * 4.5;
      const side = (a) => c.lineTo(s.x2 - head * Math.cos(angle + a), s.y2 - head * Math.sin(angle + a));
      c.beginPath(); c.moveTo(s.x1, s.y1);
      c.lineTo(s.x2 - head * .7 * Math.cos(angle), s.y2 - head * .7 * Math.sin(angle)); c.stroke();
      c.beginPath(); c.moveTo(s.x2, s.y2); side(-.45); side(.45); c.closePath(); c.fill();
    },
    rect(c, s) { const b = box(s); c.strokeRect(b.x, b.y, b.w, b.h); },
    circle(c, s) {
      const b = box(s);
      c.beginPath(); c.ellipse(b.x + b.w / 2, b.y + b.h / 2, b.w / 2, b.h / 2, 0, 0, Math.PI * 2); c.stroke();
    },
    pen(c, s) { c.beginPath(); s.points.forEach((p) => c.lineTo(p.x, p.y)); c.stroke(); },
    text(c, s) {
      c.font = `600 ${s.size}px ${FONT}`; c.textBaseline = "middle";
      c.strokeStyle = ["#ffffff", "#ffcc00"].includes(s.color) ? "#000" : "#fff"; c.lineWidth = s.size / 6;  // readable on any image
      s.text.split("\n").forEach((line, i) => {
        const y = s.y + (i + .5) * s.size * 1.3;
        c.strokeText(line, s.x, y); c.fillText(line, s.x, y);
      });
    },
  };
  function paint(c, list) {
    for (const s of list) {
      c.save();
      c.strokeStyle = c.fillStyle = s.color; c.lineWidth = s.width; c.lineCap = c.lineJoin = "round";
      PAINT[s.type](c, s);
      c.restore();
    }
  }
  const sizeOf = (image) => ({ w: image.naturalWidth || 800, h: image.naturalHeight || 600 });  // an SVG may have no size
  function render(image, list) {
    const out = document.createElement("canvas"), s = sizeOf(image);
    out.width = s.w; out.height = s.h;
    out.getContext("2d").drawImage(image, 0, 0, s.w, s.h);
    paint(out.getContext("2d"), list);
    return out;
  }
  function draw() {
    const c = canvas.getContext("2d");
    c.clearRect(0, 0, canvas.width, canvas.height);
    c.drawImage(img, 0, 0, canvas.width, canvas.height);
    paint(c, drawing ? [...shapes, drawing] : shapes);
    if (selected) {
      const b = box(selected), pad = 6 * unit;
      c.strokeStyle = "#0a84ff"; c.lineWidth = 1.5 * unit; c.setLineDash([5 * unit, 4 * unit]);
      c.strokeRect(b.x - pad, b.y - pad, b.w + pad * 2, b.h + pad * 2);
      c.setLineDash([]);
    }
    dialog.querySelector(".an-undo").disabled = !history.length;
    dialog.querySelector(".an-delete").disabled = !selected;
  }
  function fit() {
    const s = sizeOf(img), w = Math.min(1400, innerWidth - 64), h = innerHeight - 170;
    const scale = Math.min(w / s.w, h / s.h, Math.max(1, Math.min(3, 360 / Math.max(s.w, s.h))));  // small icons grow
    canvas.style.width = `${s.w * scale}px`; canvas.style.height = `${s.h * scale}px`;
    unit = 1 / scale;
  }

  // ---- changes: each one can be undone
  function change(next, select = null) { history.push(shapes); shapes = next; selected = select; draw(); }
  function undo() { if (history.length) { shapes = history.pop(); selected = null; draw(); } }
  function remove() { if (selected) change(shapes.filter((s) => s !== selected)); }

  // ---- text is typed into a box on top of the image
  function typeText(at, old = null) {
    const size = old ? old.size : (12 + width * 2) * unit, area = document.createElement("textarea");
    area.className = "an-text"; area.value = old ? old.text : ""; area.rows = 1; area.placeholder = "Type, then click outside";
    area.style.cssText = `left:${canvas.offsetLeft + at.x / unit}px;top:${canvas.offsetTop + at.y / unit}px;` +
      `font-size:${size / unit}px;color:${old ? old.color : color}`;
    const grow = () => { area.style.height = "0"; area.style.height = `${area.scrollHeight}px`; };
    area.addEventListener("input", grow);
    area.addEventListener("keydown", (e) => {
      e.stopPropagation();
      if (e.key === "Escape") { e.preventDefault(); closeText(false); }
    });
    stage.append(area);
    editor = { area, at, old, size };
    setTimeout(() => { area.focus(); grow(); });
  }
  function closeText(keep = true) {
    if (!editor) return;
    const { area, at, old, size } = editor, text = area.value.trim();
    editor = null; area.remove();
    const changed = text && text !== old?.text;
    if (!keep || !changed) return;
    const made = { type: "text", x: at.x, y: at.y, text, size, color: old ? old.color : color };
    change(old ? shapes.map((s) => (s === old ? made : s)) : [...shapes, made]);
  }

  // ---- pointer
  const point = (e) => { const r = canvas.getBoundingClientRect(); return { x: (e.clientX - r.left) * unit, y: (e.clientY - r.top) * unit }; };
  function down(e) {
    if (e.button) return;
    e.preventDefault();
    if (editor) return closeText();
    const p = point(e);
    if (tool === "text") return typeText(p);
    canvas.setPointerCapture(e.pointerId);
    if (tool === "select") {
      selected = hit(p) || null;
      moving = selected && { from: p, shape: selected };
    } else if (tool === "pen") drawing = { type: "pen", points: [p], color, width: width * unit };
    else drawing = { type: tool, x1: p.x, y1: p.y, x2: p.x, y2: p.y, color, width: width * unit };
    draw();
  }
  function move(e) {
    const p = point(e);
    if (moving) {
      const at = shapes.indexOf(selected);
      selected = shift(moving.shape, p.x - moving.from.x, p.y - moving.from.y);
      shapes = shapes.with(at, selected);
    } else if (drawing?.type === "pen") drawing.points.push(p);
    else if (drawing) { drawing.x2 = p.x; drawing.y2 = p.y; }
    else return;
    draw();
  }
  function up() {
    if (moving && selected !== moving.shape) history.push(shapes.map((s) => (s === selected ? moving.shape : s)));
    const made = drawing;
    moving = drawing = null;
    if (made) {
      const b = box(made);
      if (Math.max(b.w, b.h) > 4 * unit) return change([...shapes, made]);  // smaller is a slip
    }
    draw();
  }

  // ---- the dialog
  function pick(group, value) {
    dialog.querySelectorAll(`[data-${group}]`).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset[group] === String(value))));
  }
  function choose(b) {
    closeText();
    if (b.dataset.tool) { tool = b.dataset.tool; selected = null; pick("tool", tool); canvas.dataset.tool = tool; }
    if (b.dataset.color) { color = b.dataset.color; pick("color", color); restyle({ color }); }
    if (b.dataset.width) { width = +b.dataset.width; pick("width", width); if (selected?.width) restyle({ width: width * unit }); }
    draw();
  }
  function restyle(style) {  // a colour or width picked while a shape is selected changes that shape
    if (!selected) return;
    const next = { ...selected, ...style };
    change(shapes.map((s) => (s === selected ? next : s)), next);
  }
  function close(result) { const done = finish; finish = null; dialog.close(); done?.(result); }
  const save = () => { closeText(); close(shapes); };
  function keydown(e) {
    const undoKey = (e.metaKey || e.ctrlKey) && e.key === "z", deleteKey = ["Delete", "Backspace"].includes(e.key);
    if (undoKey || deleteKey) e.preventDefault();
    if (undoKey) undo();
    if (deleteKey) remove();
  }
  function editText(e) {
    const s = hit(point(e));
    if (tool === "select" && s?.type === "text") typeText({ x: s.x, y: s.y }, s);
  }
  function listen() {
    const on = (name, fn) => dialog.querySelector(name).addEventListener("click", fn);
    on(".an-undo", () => { closeText(); undo(); });
    on(".an-delete", remove);
    on(".an-cancel", () => { closeText(false); close(null); });
    on(".an-done", save);
    const events = { pointerdown: down, pointermove: move, pointerup: up, pointercancel: up, dblclick: editText };
    for (const [name, fn] of Object.entries(events)) canvas.addEventListener(name, fn);
    // Escape cancels, but never throws drawings away
    dialog.addEventListener("cancel", (e) => { e.preventDefault(); if (!history.length) close(null); });
    dialog.addEventListener("keydown", keydown);
    addEventListener("resize", () => { if (dialog.open) { closeText(); fit(); draw(); } });
  }
  function build() {
    const button = (group, value, label, extra = "") => `<button type="button" data-${group}="${value}" ${extra}>${label}</button>`;
    dialog = document.createElement("dialog");
    dialog.id = "annotate";
    dialog.setAttribute("aria-label", "Draw on the image");
    dialog.innerHTML = `<div class="an-bar">
        <span>${TOOLS.map(([v, l]) => button("tool", v, l)).join("")}</span>
        <span>${COLORS.map(([v, l]) => button("color", v, "", `class="an-color" style="--c:${v}" title="${l}" aria-label="${l}"`)).join("")}</span>
        <span>${WIDTHS.map(([v, l]) => button("width", v, l)).join("")}</span>
        <span><button type="button" class="an-undo">Undo</button><button type="button" class="an-delete">Delete</button></span>
        <span class="an-end"><button type="button" class="an-cancel">Cancel</button><button type="button" class="an-done">Done</button></span>
      </div><div class="an-stage"><canvas></canvas></div>`;
    document.body.append(dialog);
    canvas = dialog.querySelector("canvas"); stage = dialog.querySelector(".an-stage");
    dialog.querySelector(".an-bar").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (b && Object.keys(b.dataset).length) choose(b);
    });
    listen();
    pick("tool", tool); pick("color", color); pick("width", width); canvas.dataset.tool = tool;
  }
  function open(image, old = []) {
    if (!dialog) build();
    const s = sizeOf(image);
    img = image; shapes = old; history = []; selected = drawing = moving = null;
    canvas.width = s.w; canvas.height = s.h;
    dialog.showModal(); fit(); draw();
    return new Promise((resolve) => (finish = resolve));
  }

  function summary(list) {
    return Object.entries(NAMES).map(([type, name]) => {
      const found = list.filter((s) => s.type === type);
      if (!found.length) return "";
      const words = type === "text" ? ` (${found.map((s) => JSON.stringify(s.text)).join(", ")})` : "";
      return `${found.length} ${name}${found.length > 1 ? (name === "box" ? "es" : "s") : ""}${words}`;
    }).filter(Boolean).join(", ");
  }
  return { open, render, summary };
})();
