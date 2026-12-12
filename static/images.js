// Images the person adds to a message: from the file picker, the clipboard, a drop, or
// one an agent attached. Each can be drawn on (annotate.js) before it is sent.
const Images = (() => {
  const MAX = 6, MAX_BYTES = 10 * 1024 * 1024;  // as in server.py
  const SENDABLE = /^image\/(png|jpeg|gif|webp)$/;
  let items = [], strip, onAdd = () => {};

  const toBlob = (canvas, type, quality) => new Promise((resolve) => canvas.toBlob(resolve, type, quality));
  async function encode(canvas) {  // PNG keeps text sharp; a big photo is smaller as JPEG
    const png = await toBlob(canvas, "image/png");
    return png.size < 4 * 1024 * 1024 ? png : toBlob(canvas, "image/jpeg", .9);
  }
  function load(blob) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => reject(new Error("this file is not an image the browser can open"));
      img.src = URL.createObjectURL(blob);
    });
  }
  const base64 = (blob) => new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.slice(reader.result.indexOf(",") + 1));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });

  function say(text) { strip.querySelector(".im-error").textContent = text; strip.hidden = !items.length && !text; }
  function show(error = "") {
    strip.querySelector(".im-list").innerHTML = items.map((it, i) => `<span class="im">
      <button type="button" class="im-draw" data-i="${i}" title="Draw on ${esc(it.name)}"><img src="${it.preview}" alt="${esc(it.name)}"><span>${it.shapes.length ? "edit drawing" : "draw"}</span></button>
      <button type="button" class="im-remove" data-i="${i}" title="Remove" aria-label="Remove ${esc(it.name)}">×</button></span>`).join("");
    say(error);
  }

  async function add(blob, name) {
    if (items.length >= MAX) throw new Error(`a message can have at most ${MAX} images`);
    const img = await load(blob);
    if (!SENDABLE.test(blob.type) || blob.size > MAX_BYTES) blob = await encode(Annotate.render(img, []));  // SVG, TIFF, HEIC…
    if (items.length >= MAX) throw new Error(`a message can have at most ${MAX} images`);  // others loaded meanwhile
    const item = { name: name || "image", blob, img, preview: img.src, shapes: [], marked: null };
    items.push(item);
    return item;
  }
  async function addFiles(files) {
    let error = "";
    onAdd();
    for (const file of files) {
      try { await add(file, file.name); } catch (e) { error = `${file.name || "Image"}: ${e.message}`; }
    }
    show(error);
  }
  async function drawOn(item) {
    const shapes = await Annotate.open(item.img, item.shapes);
    if (!shapes) return false;
    if (item.marked) URL.revokeObjectURL(item.preview);
    item.shapes = shapes;
    item.marked = shapes.length ? await encode(Annotate.render(item.img, shapes)) : null;
    item.preview = item.marked ? URL.createObjectURL(item.marked) : item.img.src;
    show();
    return true;
  }
  /** Draw on an image that is already on the page; it joins the message unless cancelled. */
  async function drawOnUrl(url, name) {
    onAdd();
    try {
      const item = await add(await (await fetch(url)).blob(), name);
      if (!await drawOn(item)) { forget(item); items = items.filter((it) => it !== item); show(); }
    } catch (e) { show(`${name}: ${e.message}`); }
  }
  function forget(item) { URL.revokeObjectURL(item.img.src); URL.revokeObjectURL(item.preview); }
  function clear(sent = items) { sent.forEach(forget); items = items.filter((it) => !sent.includes(it)); show(); }

  /** Send the images with the message ({text, reply_to?}); throws, and keeps them, when that fails. */
  async function send(agent, message) {
    const sent = [...items];
    const images = await Promise.all(sent.map(async (it) => ({
      name: it.name, data: await base64(it.blob),
      ...(it.marked && { marked: await base64(it.marked), drawings: Annotate.summary(it.shapes) }) })));
    const res = await fetch(`/api/agents/${encodeURIComponent(agent)}/feedback`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...message, images }) });
    if (!res.ok) throw new Error(res.status === 413 ? "the images are too large together" : (await res.json().catch(() => ({}))).error || res.statusText);
    clear(sent);
  }

  const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
  function paste(e, target) {
    const files = [...(e.clipboardData?.files || [])].filter((f) => f.type.startsWith("image/"));
    if (!files.length || target.hidden) return;
    e.preventDefault();
    addFiles(files);
  }
  function takeDrops(target) {
    const on = (name, fn) => document.addEventListener(name, (e) => {
      if (!hasFiles(e)) return;
      e.preventDefault();  // a file dropped anywhere else would replace the page
      fn(e, target.contains(e.target));
    });
    on("dragover", (e, inside) => target.classList.toggle("dropping", inside));
    on("drop", (e, inside) => {
      target.classList.remove("dropping");
      if (inside) addFiles([...e.dataTransfer.files]);
    });
    document.addEventListener("dragleave", (e) => { if (!e.relatedTarget) target.classList.remove("dropping"); });
  }
  /** strip: where the added images show; button opens the picker; target takes drops. */
  function init({ strip: el, button, picker, target, added }) {
    strip = el; onAdd = added;
    strip.innerHTML = `<div class="im-list"></div><div class="im-error" role="alert"></div>`;
    strip.addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      const item = items[b.dataset.i];
      if (b.classList.contains("im-remove")) clear([item]); else drawOn(item);
    });
    button.addEventListener("click", () => picker.click());
    picker.addEventListener("change", () => { addFiles([...picker.files]); picker.value = ""; });
    document.addEventListener("paste", (e) => paste(e, target));
    takeDrops(target);
  }
  return { init, send, drawOnUrl, show: say, get count() { return items.length; } };
})();
