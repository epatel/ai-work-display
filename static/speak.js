// Read aloud: speak new activity with a natural (neural) voice. Only browsers that offer
// one, such as Edge with "Microsoft AndrewMultilingual Online (Natural)", get the control;
// elsewhere the robotic system voices would be worse than silence, so it stays hidden.
// Settings live in localStorage. Nothing here talks to the server.
const Speak = (() => {
  const KEY = "awd-speak";
  const KINDS = {
    questions: "Questions",
    tasks: "Tasks started, done, failed or blocked",
    logs: "Log lines",
    problems: "Warnings and errors",
    state: "Agent state (done, idle, error)",
  };
  const PREFERRED = [/AndrewMultilingual/i, /Andrew/i, /Multilingual/i];
  const MAX_CHARS = 280;
  const settings = Object.assign({ on: false, voice: "", scope: "all", rate: 1,
    kinds: { questions: true, tasks: true, logs: true, problems: true, state: true } },
    JSON.parse(localStorage.getItem(KEY) || "{}"));
  const lastSeen = {};  // agent name -> ts of the newest event already handled
  let voices = [];

  const save = () => localStorage.setItem(KEY, JSON.stringify(settings));
  // Edge offers hundreds of natural voices: keep the multilingual ones and those in the
  // browser's languages (and English), multilingual first.
  const LANGS = new Set([...(navigator.languages || []), "en"].map((l) => l.slice(0, 2).toLowerCase()));
  const useful = (v) => /Multilingual/i.test(v.name) || LANGS.has(v.lang.slice(0, 2).toLowerCase());
  const natural = () => (window.speechSynthesis?.getVoices() || [])
    .filter((v) => /\bNatural\b/i.test(v.name) && useful(v))
    .sort((a, b) => /Multilingual/i.test(b.name) - /Multilingual/i.test(a.name));

  function pickVoice() {
    const v = voices.find((x) => x.name === settings.voice);
    if (v) return v;
    for (const re of PREFERRED) { const m = voices.find((x) => re.test(x.name)); if (m) return m; }
    return voices[0];
  }

  // Markdown to something worth hearing: no code, URLs or markup characters.
  function plain(text) {
    let t = String(text || "")
      .replace(/```mermaid[\s\S]*?```/g, " (diagram) ")
      .replace(/```[\s\S]*?```/g, " (code) ")
      .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
      .replace(/https?:\/\/\S+/g, "a link")
      .replace(/[`*_#>|~]/g, "")
      .replace(/\s+/g, " ").trim();
    if (t.length > MAX_CHARS) {
      const cut = t.slice(0, MAX_CHARS), end = Math.max(cut.lastIndexOf(". "), cut.lastIndexOf("; "));
      t = (end > MAX_CHARS / 2 ? cut.slice(0, end + 1) : cut.replace(/\s+\S*$/, "") + "…");
    }
    return t;
  }

  const TASK_WORDS = { in_progress: "Started", done: "Done", failed: "Failed", blocked: "Blocked" };
  const STATES = { done: "is done", idle: "is idle", error: "has an error" };
  const LOG_KIND = { question: "questions", warn: "problems", error: "problems" };
  const LOG_PREFIX = { question: "Question: ", warn: "Warning: ", error: "Error: " };
  const withNote = (head, note) => (note ? `${head}. ${note}` : head);

  // Each kind of event: which checkbox it belongs to and what to say, or null to skip it.
  const SAYERS = {
    log: (e) => ({ kind: LOG_KIND[e.level] || "logs", text: (LOG_PREFIX[e.level] || "") + plain(e.message) }),
    task: (e) => TASK_WORDS[e.status] && { kind: "tasks",
      text: withNote(`${TASK_WORDS[e.status]}: ${plain(e.title)}`, e.status === "in_progress" ? "" : plain(e.message)) },
    state: (e) => STATES[e.state] && { kind: "state", text: withNote(STATES[e.state], plain(e.message)) },
  };

  // The line to say for one event, or "" when its kind is not selected.
  function line(e) {
    const said = SAYERS[e.kind]?.(e);
    return said && settings.kinds[said.kind] ? said.text : "";
  }

  function say(text) {
    const u = new SpeechSynthesisUtterance(text);
    const v = pickVoice();
    if (v) { u.voice = v; u.lang = v.lang; }
    u.rate = settings.rate;
    speechSynthesis.speak(u);
  }

  // Mark everything already there as heard: only what happens from now on is spoken.
  function seen(agents) {
    for (const [name, a] of Object.entries(agents)) lastSeen[name] = Math.max(0, ...a.events.map((e) => e.ts));
  }

  function listening(name, current) {
    const otherTab = settings.scope === "tab" && name !== current;
    return settings.on && voices.length > 0 && !otherTab;
  }

  // A changed agent arrived: speak its events newer than the last one handled.
  function update(agent, current, many) {
    const since = lastSeen[agent.name] ?? 0;
    const fresh = agent.events.filter((e) => e.ts > since);
    if (fresh.length) lastSeen[agent.name] = fresh[fresh.length - 1].ts;
    if (!listening(agent.name, current)) return;
    const name = agent.name.replace(/[-_:]/g, " ");
    for (const e of fresh.slice(-5)) {  // a burst: only the last few
      const text = line(e);
      if (text) say(e.kind === "state" ? `${name} ${text}` : many ? `${name}. ${text}` : text);
    }
  }

  function panel() {
    const opts = voices.map((v) => `<option value="${esc(v.name)}" ${v === pickVoice() ? "selected" : ""}>${esc(v.name.replace(/^Microsoft /, "").replace(/ Online \(Natural\)/, ""))}</option>`).join("");
    const kinds = Object.entries(KINDS).map(([k, label]) =>
      `<label><input type="checkbox" data-kind="${k}" ${settings.kinds[k] ? "checked" : ""}> ${label}</label>`).join("");
    $("speak-panel").innerHTML = `
      <div class="label">Read aloud</div>
      <label class="sp-on"><input type="checkbox" id="sp-on" ${settings.on ? "checked" : ""}> Read new activity aloud</label>
      <div class="sp-row"><span>Voice</span><select id="sp-voice">${opts}</select><button class="menu" id="sp-test">try</button></div>
      <div class="sp-row"><span>Speed</span><input type="range" id="sp-rate" min="0.8" max="1.6" step="0.1" value="${settings.rate}"><span id="sp-rate-v">${settings.rate}×</span></div>
      <div class="sp-row"><span>From</span>
        <label><input type="radio" name="sp-scope" value="all" ${settings.scope === "all" ? "checked" : ""}> all agents</label>
        <label><input type="radio" name="sp-scope" value="tab" ${settings.scope === "tab" ? "checked" : ""}> the open tab</label></div>
      <div class="sp-kinds">${kinds}</div>`;
  }

  function button() {
    $("speak-btn").textContent = settings.on ? "read aloud · on" : "read aloud";
    $("speak-btn").classList.toggle("on", settings.on);
  }

  function onChange(e) {
    const t = e.target;
    if (t.id === "sp-on") { settings.on = t.checked; if (!t.checked) speechSynthesis.cancel(); }
    else if (t.id === "sp-voice") settings.voice = t.value;
    else if (t.id === "sp-rate") { settings.rate = +t.value; $("sp-rate-v").textContent = `${t.value}×`; }
    else if (t.name === "sp-scope") settings.scope = t.value;
    else if (t.dataset.kind) settings.kinds[t.dataset.kind] = t.checked;
    save(); button();
  }

  function toggle(open = $("speak-panel").hidden) {
    if (open) panel();
    $("speak-panel").hidden = !open;
    $("speak-btn").setAttribute("aria-expanded", String(open));
  }

  function loadVoices() {
    voices = natural();
    $("speak-btn").hidden = !voices.length;
    if (!voices.length) { toggle(false); return; }
    button();
  }

  function init() {
    if (!window.speechSynthesis) return;
    loadVoices();
    speechSynthesis.addEventListener("voiceschanged", loadVoices);
    $("speak-btn").addEventListener("click", () => toggle());
    $("speak-panel").addEventListener("change", onChange);
    $("speak-panel").addEventListener("input", (e) => e.target.id === "sp-rate" && onChange(e));
    $("speak-panel").addEventListener("click", (e) => {
      if (e.target.id === "sp-test") { speechSynthesis.cancel(); say("Done: Write the fix. All tests pass."); }
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") toggle(false); });
    document.addEventListener("click", (e) => {
      if (!$("speak-panel").hidden && !e.target.closest("#speak-panel, #speak-btn")) toggle(false);
    });
  }

  return { init, seen, update, plain, line };
})();
