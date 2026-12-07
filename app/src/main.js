// The app's start page. It asks the app what this machine has, sets up what
// is missing (its machine, the image) from one button, starts the backend, and
// hands the window to the hub. It is the only page that can call the app's
// commands, and it sends them nothing but a step's name, a mode, a folder and,
// where the image holds a toolkit in more than one version, which one: a name
// and a version from the list the app read from the image, checked there again.
(() => {
  const invoke = window.__TAURI__.core.invoke;
  const $ = (s) => document.querySelector(s);
  const DESC = {
    container: "Agents see only the project folder.",
    native: "Uses the programs installed on this machine; agents are held to the project by their harness's sandbox.",
    remote: "",
  };
  let mode = "container";
  let last = null;   // what the app found
  let job = null;    // the step being carried out, while it runs
  let busy = false;  // checking, or starting the hub
  let picked = {};   // toolkit -> version: the project's remembered choice, then the page's
  let pickedFor = null;  // the project folder `picked` was read for
  let nat = null;        // "This machine": the Python and the toolkit, as the app last found them
  let natBusy = false;   // the Python is being asked, or chosen
  let upd = null;        // the Updates row: { automatic, fixed, state }
  let updBusy = false;   // "Check now" is asking
  let updSaid = null;    // what the last press said that the state alone does not: "failed"

  function row(mark, name, what, button) {
    const li = document.createElement("li");
    const m = document.createElement("span"); m.className = `mark ${mark}`;
    const n = document.createElement("span"); n.textContent = name;
    const w = document.createElement("span"); w.className = "what"; w.textContent = what;
    li.append(m, n, w);
    if (button !== undefined) {
      // A container row: one line. The place at its right, where each row once had a button of
      // its own, is kept empty, so the rows are where they were.
      li.className = "step"; w.title = what;
      const cell = document.createElement("span"); cell.className = "act";
      li.append(cell);
    }
    return li;
  }

  // A toolkit the image holds in more than one version: a row like a step's,
  // with the versions where a step says what was found. The default is first.
  function choice(toolkit, disabled) {
    const li = row("", toolkit.name, "", null);
    const select = document.createElement("select");
    select.setAttribute("aria-label", `${toolkit.name} version`);
    for (const [i, version] of toolkit.versions.entries()) {
      const option = document.createElement("option");
      option.value = version; option.textContent = i ? version : `${version} (default)`;
      select.append(option);
    }
    select.value = toolkit.versions.includes(picked[toolkit.name]) ? picked[toolkit.name] : toolkit.versions[0];
    select.disabled = !!disabled;
    select.addEventListener("change", () => { picked[toolkit.name] = select.value; });
    const cell = li.querySelector(".what");
    cell.removeAttribute("title"); cell.classList.add("pick"); cell.append(select);
    return li;
  }

  // The versions this project folder was last started on, for the selects to
  // start from. Only the values change: the rows are the image's.
  async function remember() {
    const project = $("#project").value;
    let found = {};
    if (last && last.toolkits.length) {
      try { found = await invoke("remembered", { project }) || {}; } catch (e) { found = {}; }
    }
    picked = found; pickedFor = project;
    paint();
  }

  // The one thing the first button does now: what it says, and whether it can be pressed.
  //   Start       everything is here (or This machine was chosen)
  //   Set up      a runtime is here and something else is missing: every remaining step, in order
  //   Get Podman  there is no runtime: its download page, then Check again
  //   Cancel      a step is being carried out
  function primary() {
    const running = !!job && job.running;
    if (running) return { label: "Cancel", run: cancel, disabled: job.cancelled };
    if (!last || mode !== "container") {
      return { label: "Start", run: start, disabled: busy || !last || natBusy || !(nat && nat.ready) };
    }
    if (last.ready) return { label: "Start", run: start, disabled: busy };
    const next = last.steps.find((s) => s.action);
    if (!next) return { label: "Start", run: start, disabled: true };
    if (next.action === "install") return { label: "Get Podman", run: () => act(next), disabled: busy };
    return { label: "Set up", run: () => act(next), disabled: busy };
  }

  function paint() {
    for (const b of document.querySelectorAll("#mode button")) {
      const on = b.dataset.mode === mode;
      b.classList.toggle("active", on);
      b.setAttribute("aria-checked", on ? "true" : "false");
    }
    $("#mode-desc").textContent = DESC[mode];
    const box = $("#checks");
    box.replaceChildren();
    const running = !!job && job.running;
    $("#recheck").disabled = running || busy;
    if (!last) { $("#start").textContent = "Start"; $("#start").disabled = true; return; }
    box.classList.toggle("three", last.steps.length > 2 || mode === "native");
    // The list keeps room for every container row, the toolkits' included, in either mode.
    const rows = last.steps.length + last.toolkits.length;
    box.style.minHeight = last.toolkits.length ? `${45 * rows + 1}px` : "";
    if (mode === "container") {
      for (const s of last.steps) {
        const active = running && job.step === s.id;
        box.append(row(active ? "maybe" : s.mark, s.name, active ? `${s.text} \u00b7 working` : s.text, null));
      }
      for (const t of last.toolkits) box.append(choice(t, running || busy));
    } else {
      nativeRows(box);
    }
    box.classList.toggle("native", mode === "native");
    const first = primary();
    $("#start").textContent = first.label;
    $("#start").disabled = !!first.disabled;
    $("#start").onclick = first.run;
    progress();
    // Why Start waits, in this mode, in the line beside it (the line is always there).
    if (mode === "native" && !busy && !running && !$("#status").classList.contains("spin")) {
      $("#status").textContent = natBusy || !nat ? "" : (nat.reason || "");
    }
  }

  // ---------- "This machine": the Python and the toolkit ----------
  // Rows in the place of the container's steps, in the room the list keeps for them: the Python in use
  // (shortened; whole in the tooltip) with what it holds, Choose and Detect; the toolkit; and, when either
  // lacks something, the one command that fixes it, with Copy. The app runs nothing of it.
  function nativeRows(box) {
    const p = nat && nat.python, k = nat && nat.kit;
    const py = row(natBusy || !nat ? "maybe" : p && p.ok ? "ok" : "no", "Python", "", null);
    const what = py.querySelector(".what");
    if (natBusy || !nat) what.textContent = "checking…";
    else if (!p) what.textContent = "none found: choose one with hylo and toolbase";
    else { what.textContent = `${p.text} · ${p.shown}`; what.title = `${p.path}${p.source === "environment" ? " (PHENOMATON_PYTHON in the environment)" : p.source === "chosen" ? " (chosen)" : " (found)"}`; }
    const fixedByEnv = !!(p && p.source === "environment");
    const choose = document.createElement("button"); choose.type = "button"; choose.textContent = "Choose…";
    choose.disabled = natBusy || busy || fixedByEnv;
    choose.title = fixedByEnv ? "Set by PHENOMATON_PYTHON in the environment" : "Choose from the Pythons on this machine";
    choose.id = "choose-python";
    choose.setAttribute("aria-haspopup", "menu");
    choose.setAttribute("aria-expanded", Menu.open ? "true" : "false");
    choose.addEventListener("click", () => (Menu.open ? Menu.close() : Menu.show()));
    choose.addEventListener("keydown", (e) => { if (e.key === "ArrowDown" && !Menu.open) { e.preventDefault(); Menu.show(); } });
    // "Detect" gives up the chosen Python for the one found on its own, so it is offered only
    // when there is one: with none, it would leave this mode with no Python at all.
    const reset = document.createElement("button"); reset.type = "button"; reset.textContent = "Detect";
    const canDetect = !!(nat && nat.found);
    reset.disabled = natBusy || busy || !(p && p.source === "chosen") || !canDetect;
    reset.title = !(p && p.source === "chosen") ? "The Python in use was found on its own"
      : canDetect ? "Use the Python found on its own (the hylo command on PATH) in place of the chosen one"
      : "No other Python with hylo was found on this machine";
    reset.addEventListener("click", resetPython);
    py.querySelector(".act").append(choose, reset);
    box.append(py);

    const kit = row(natBusy || !nat ? "maybe" : k.ok ? "ok" : "no", "Toolkit", "", null);
    const kw = kit.querySelector(".what");
    if (natBusy || !nat) kw.textContent = "checking…";
    else if (k.ok) { kw.textContent = `${k.text} · ${k.shown}`; kw.title = k.path; }
    else {
      kw.append("not installed · ");
      const a = document.createElement("a"); a.href = k.release; a.target = "_blank"; a.rel = "noopener noreferrer";
      a.textContent = `download phenomaton-${last.version}.tar.gz`; a.title = "The release this app belongs to, on GitHub";
      kw.append(a);
    }
    box.append(kit);

    const fix = nat && !natBusy ? (p && p.fix) || (!k.ok && k.fix) : null;
    if (fix) {
      const li = row("", "To fix", "", null);
      li.classList.add("fix");
      const cmd = document.createElement("code"); cmd.className = "cmd"; cmd.textContent = fix; cmd.title = fix; cmd.tabIndex = 0;
      cmd.setAttribute("aria-label", "The command that fixes it");
      li.querySelector(".what").append(cmd);
      const copy = document.createElement("button"); copy.type = "button"; copy.textContent = "Copy";
      copy.addEventListener("click", async () => { copy.textContent = (await copyText(fix)) ? "Copied" : "Select it"; setTimeout(() => { copy.textContent = "Copy"; }, 1600); });
      li.querySelector(".act").append(copy);
      box.append(li);
    }
  }

  // The clipboard where the webview allows it, else the older copy command.
  async function copyText(text) {
    try { if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return true; } } catch { /* the older way */ }
    const ta = document.createElement("textarea"); ta.value = text; ta.setAttribute("readonly", "");
    ta.style.position = "fixed"; ta.style.left = "-9999px"; document.body.append(ta); ta.select();
    let ok = false; try { ok = document.execCommand("copy"); } catch { ok = false; }
    ta.remove(); return ok;
  }

  async function loadNative() {
    natBusy = true; paint();
    try { nat = await invoke("native"); } catch (e) { fail(e, "check"); }
    natBusy = false; paint();
    // Nothing chosen and nothing found: look for the machine's Pythons now, in the background. When exactly one
    // can run the hub it is then found (nothing is written), and the list is ready for Choose either way.
    if (nat && !nat.python && !Menu.scan && !Menu.scanning) {
      await Menu.look(false);
      if (Menu.scan && Menu.scan.found.some((f) => f.group === 0)) {
        try { nat = await invoke("native"); } catch { /* the row stays */ }
        paint();
      }
    }
  }

  // ---------- Choose: the Pythons on this machine ----------
  // A menu over the page, anchored to Choose…: the Pythons the app found (scan.rs), those that can run the hub
  // first, then those one command away, then the rest; the one in use marked; then Look again and Browse… (the
  // file dialog). The machine is looked over once for the page's life. Its entries come all at once: they are
  // sorted by what each one answers, and entries that moved as answers came would move under the pointer.
  const GROUPS = ["Ready", "Needs hylo and toolbase", "Unsupported Python version"];
  const Menu = {
    open: false, scan: null, scanning: null, el: null,
    async look(again) {
      if (this.scanning) return this.scanning;
      this.scanning = (async () => {
        try { this.scan = await invoke("pythons", { project: $("#project").value || null, again }); }
        catch { this.scan = this.scan || { found: [], in_use: null, unanswered: 0, skipped: 0, caps: [64, 15] }; }
        this.scanning = null;
        if (this.open) this.fill();
      })();
      if (this.open) this.fill();
      return this.scanning;
    },
    button() { return $("#choose-python"); },
    show() {
      const btn = this.button();
      if (!btn || btn.disabled) return;
      this.open = true;
      btn.setAttribute("aria-expanded", "true");
      const el = document.createElement("div");
      el.className = "py-menu"; el.setAttribute("role", "menu"); el.setAttribute("aria-label", "Pythons on this machine");
      el.addEventListener("keydown", (e) => this.key(e));
      document.body.append(el);
      this.el = el;
      this.away = (e) => { if (!el.contains(e.target) && !(this.button() && this.button().contains(e.target))) this.close(false); };
      this.onResize = () => this.close(false);
      document.addEventListener("mousedown", this.away, true);
      window.addEventListener("resize", this.onResize);
      this.fill();
      if (!this.scan) this.look(false);
    },
    close(refocus = true) {
      if (!this.open) return;
      this.open = false;
      this.el.remove(); this.el = null;
      document.removeEventListener("mousedown", this.away, true);
      window.removeEventListener("resize", this.onResize);
      const btn = this.button();
      if (btn) { btn.setAttribute("aria-expanded", "false"); if (refocus) btn.focus(); }
    },
    items() { return [...this.el.querySelectorAll('[role="menuitem"]')]; },
    key(e) {
      const items = this.items(), i = items.indexOf(document.activeElement);
      const go = (j) => { e.preventDefault(); items[(j + items.length) % items.length].focus(); };
      if (e.key === "ArrowDown") go(i + 1);
      else if (e.key === "ArrowUp") go(i < 0 ? items.length - 1 : i - 1);
      else if (e.key === "Home") go(0);
      else if (e.key === "End") go(items.length - 1);
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); this.close(); }
      else if (e.key === "Tab") this.close(false);
    },
    item(cls, run) {
      const b = document.createElement("button"); b.type = "button"; b.className = `pm-item ${cls}`;
      b.setAttribute("role", "menuitem"); b.tabIndex = -1;
      b.addEventListener("click", run);
      return b;
    },
    fill() {
      const el = this.el, focused = this.items ? this.items().indexOf(document.activeElement) : -1;
      el.replaceChildren();
      const add = (...n) => el.append(...n);
      const span = (cls, text) => { const x = document.createElement("span"); x.className = cls; x.textContent = text; return x; };
      if (this.scanning || !this.scan) {
        const wait = span("pm-wait", "Looking for Pythons…"); wait.setAttribute("role", "status"); add(wait);
      } else {
        const s = this.scan;
        if (!s.found.length) add(span("pm-empty", "No Python was found in the usual places."));
        for (const [g, title] of GROUPS.entries()) {
          const here = s.found.map((f, i) => [f, i]).filter(([f]) => f.group === g);
          if (!here.length) continue;
          const head = span("pm-head", title); head.setAttribute("role", "presentation"); add(head);
          for (const [f, i] of here) {
            const b = this.item(i === s.in_use ? "in-use" : "", () => this.pick(f.path));
            const label = f.name || f.kind;
            const top = document.createElement("span"); top.className = "pm-top";
            top.append(span("pm-name", label), span("pm-kind", f.name ? f.kind : ""), span("pm-ver", `Python ${f.python}`));
            const bottom = document.createElement("span"); bottom.className = "pm-bottom";
            bottom.append(span("pm-has", f.text.replace(/^Python [0-9.]+; /, "").replace(/^Python [0-9.]+ is /, "")), span("pm-path", f.shown));
            b.append(span("pm-mark", i === s.in_use ? "✓" : ""), top, bottom);
            b.title = f.path;
            b.setAttribute("aria-label", `${label}${f.name ? `, ${f.kind}` : ""}, Python ${f.python}, ${f.text}${i === s.in_use ? ", in use" : ""}, ${f.shown}`);
            add(b);
          }
        }
        const notes = [];
        if (s.unanswered) notes.push(`${s.unanswered} did not answer`);
        if (s.skipped) notes.push(`${s.skipped} more not asked (at most ${s.caps[0]})`);
        if (notes.length) add(span("pm-note", notes.join(" · ")));
      }
      const sep = document.createElement("span"); sep.className = "pm-sep"; sep.setAttribute("role", "separator"); add(sep);
      const again = this.item("pm-action", () => this.look(true)); again.textContent = "Look again";
      again.setAttribute("aria-disabled", this.scanning ? "true" : "false");
      const browse = this.item("pm-action", () => { this.close(); choosePython(); }); browse.textContent = "Browse…";
      add(again, browse);
      this.place();
      const items = this.items();
      const target = items[Math.max(0, Math.min(focused, items.length - 1))] || items[0];
      if (focused >= 0 || document.activeElement === this.button() || !el.contains(document.activeElement)) target.focus({ preventScroll: true });
    },
    // Under the button, its right edge at the button's, inside the window: above it when there is more room there.
    place() {
      const btn = this.button(); if (!btn || !this.el) return;
      const r = btn.getBoundingClientRect(), el = this.el, gap = 6, margin = 8;
      const width = Math.min(580, innerWidth - 2 * margin);
      el.style.width = `${width}px`;
      const below = innerHeight - r.bottom - gap - margin, above = r.top - gap - margin;
      const down = below >= 240 || below >= above;
      const room = Math.max(120, Math.min(380, down ? below : above));
      el.style.maxHeight = `${room}px`;
      el.style.left = `${Math.max(margin, Math.min(r.right - width, innerWidth - width - margin))}px`;
      const h = Math.min(el.scrollHeight, room);
      el.style.top = `${down ? r.bottom + gap : r.top - gap - h}px`;
    },
    async pick(path) {
      this.close();
      $("#error").hidden = true;
      natBusy = true; paint();
      try { nat = await invoke("use_python", { path }); } catch (e) { fail(e, "check"); }
      natBusy = false; paint();
      if (this.scan) this.look(false);   // the mark of the one in use moves with it
    },
  };

  async function choosePython() {
    $("#error").hidden = true;
    natBusy = true; paint();
    try { nat = await invoke("choose_python"); } catch (e) { fail(e, "check"); }
    natBusy = false; paint();
  }
  async function resetPython() {
    natBusy = true; paint();
    try { nat = await invoke("reset_python"); } catch (e) { fail(e, "check"); }
    natBusy = false; paint();
  }

  // ---------- Updates ----------
  // The row is the control: Automatic (the app asks GitHub once a day) or Manual (only on Check now), and what
  // was last learned. The top bar announces a newer release, with its Download; the row only says so.
  const UPD_TIP = "Automatic: once a day the app asks GitHub's public releases API whether a newer release is out; "
    + "nothing of yours is sent. Manual: only when you press Check now, at most once every 30 seconds.";
  function ago(at) {
    const s = Math.max(0, Math.round(Date.now() / 1000 - at));
    if (s < 60) return `${s} s ago`;
    if (s < 3600) return `${Math.round(s / 60)} min ago`;
    const then = new Date(at * 1000), now = new Date();
    if (then.toDateString() === now.toDateString()) return "today";
    if (new Date(now - 864e5).toDateString() === then.toDateString()) return "yesterday";
    return `${Math.round((now - then) / 864e5)} days ago`;
  }
  function paintUpdates() {
    const auto = upd ? upd.automatic : null;
    for (const b of document.querySelectorAll("#updates button")) {
      const on = auto !== null && String(auto) === b.dataset.auto;
      b.classList.toggle("active", on); b.setAttribute("aria-checked", on ? "true" : "false");
      b.disabled = !upd || upd.fixed || updBusy;
    }
    $("#updates").title = upd && upd.fixed ? "Set by PHENOMATON_UPDATE_CHECK in the environment" : UPD_TIP;
    $("#check-now").disabled = !upd || updBusy;
    const st = upd && upd.state;
    let text = "";
    if (updBusy) text = "Checking…";
    else if (st) {
      const when = st.checked ? ` · checked ${ago(st.checked)}` : "";
      if (updSaid === "failed") text = `Could not check${st.checked ? ` · last answer ${ago(st.checked)}` : ""}`;
      else if (st.release) text = `${st.release.version} is available${when}`;
      else if (st.checked) text = `Up to date${when}`;
      else text = "Never checked";
    }
    $("#updates-desc").textContent = text;
    $("#updates-desc").title = UPD_TIP;
    paintUpdate(st ? st.release : null);
  }
  async function updates(check) {
    try { upd = await invoke("update", { check }); } catch { /* the row stays as it was */ }
    paintUpdates();
  }
  async function checkNow() {
    updBusy = true; updSaid = null; paintUpdates();
    try { upd = await invoke("update", { check: "now" }); updSaid = upd.state.failed ? "failed" : null; } catch { updSaid = "failed"; }
    updBusy = false; paintUpdates();
  }
  async function setUpdates(automatic) {
    if (!upd || upd.fixed || upd.automatic === automatic) return;
    updBusy = true; updSaid = null; paintUpdates();
    try { upd = await invoke("set_updates", { automatic }); } catch (e) { fail(e, "check"); }
    updBusy = false; paintUpdates();
  }

  // The bar and the line beside the buttons: how far the step has come.
  function progress() {
    const bar = $("#bar"), fill = bar.firstElementChild;
    const running = !!job && job.running;
    bar.classList.toggle("on", running);
    if (!running) { bar.classList.remove("wait"); fill.style.width = "0"; return; }
    const p = job.progress;
    const known = p.total > 0 && p.done > 0;
    bar.classList.toggle("wait", !known);
    fill.style.width = known ? `${Math.round(100 * p.done / p.total)}%` : "";
    const line = job.line.replace(/sha256:([0-9a-f]{12})[0-9a-f]+/g, "$1");
    const count = job.step === "image" && p.total > 0 ? `${p.done}/${p.total} layers` : "";
    $("#status").textContent = job.cancelled ? "cancelling" : [count, line].filter(Boolean).join("  ") || "working";
  }

  // ---------- reporting a problem ----------
  // The app builds the address of a new GitHub issue, filled in and scrubbed of paths, names and keys
  // (report.rs); the link opens it in the system browser, where the user reads it and submits it, or not.
  // The top bar's link carries no error; the error's own link carries that error and the step it came from.
  const TIP = "Opens a new GitHub issue, filled in, in your browser. Nothing is sent until you submit it there.";
  let errorAt = 0;   // which error the error's link is for: a newer one replaces it

  // The checklist's rows that are not in place, as the page shows them.
  function openRows() {
    if (!last) return [];
    if (mode !== "container") {
      if (!nat) return [];
      return [["Python", nat.python && nat.python.ok, nat.python ? `${nat.python.text} · ${nat.python.shown}` : "none found"],
        ["Toolkit", nat.kit.ok, nat.kit.text]].filter(([, ok]) => !ok).map(([name, , text]) => ({ name, text }));
    }
    return last.steps.filter((s) => s.mark !== "ok" && !(s.id === "machine" && s.text === "not needed"))
      .map((s) => ({ name: s.name, text: s.text }));
  }

  async function reportLink(extra = {}) {
    try { return await invoke("report_link", { ask: { mode, rows: openRows(), ...extra } }); } catch { return null; }
  }

  // The top bar's link, with what the page knows now.
  async function reportPlain() {
    const url = await reportLink();
    if (url) $("#report").href = url;
  }

  // An error, and its own link once its address is ready (its line is kept for it meanwhile).
  // `step` is what was being done: machine, image, start or check.
  async function fail(e, step) {
    const text = String(e);
    $("#error-text").textContent = text;
    $("#error-report").removeAttribute("href");
    $("#error").hidden = false;
    const at = ++errorAt;
    const url = await reportLink({ step: step || null, error: text });
    if (url && at === errorAt && !$("#error").hidden) $("#error-report").href = url;
  }

  // ---------- a newer release ----------
  // One line in the top bar when GitHub says a newer release is out, asked by the app at most once a day and
  // never waited for. The addresses are the app's own (the release's page and its changelog).
  function paintUpdate(release) {
    if (!release) { if ($("#update").childElementCount) $("#update").replaceChildren(); return; }
    if ($("#update").dataset.version === release.version) return;
    $("#update").dataset.version = release.version;
    const what = document.createElement("span"); what.className = "what";
    what.textContent = `${release.version} is available`;
    const notes = document.createElement("a"); notes.className = "notes"; notes.textContent = "What's new";
    const get = document.createElement("a"); get.className = "download"; get.textContent = "Download";
    notes.href = release.notes; get.href = release.page;
    for (const a of [notes, get]) { a.target = "_blank"; a.rel = "noopener noreferrer"; }
    notes.title = `The changes in ${release.version}, on GitHub`;
    get.title = `The ${release.version} release on GitHub, with its downloads`;
    if (!release.install) { $("#update").replaceChildren(what, notes, get); return; }
    // Where the app can replace itself: one button that downloads and installs the release, then
    // offers the restart. If that fails, the link to the release takes its place.
    const go = document.createElement("button"); go.type = "button"; go.className = "download"; go.textContent = "Update";
    go.title = `Download ${release.version} and install it in place of this version`;
    go.addEventListener("click", () => installUpdate(release, what, go, get));
    $("#update").replaceChildren(what, notes, go);
  }
  async function installUpdate(release, what, go, get) {
    if (go.dataset.ready) { go.disabled = true; invoke("restart_app"); return; }
    go.disabled = true; go.textContent = "Downloading";
    const tick = setInterval(async () => {
      try {
        const p = await invoke("update_progress");
        if (p.total > 0) go.textContent = `Downloading ${Math.min(99, Math.floor(100 * p.done / p.total))}%`;
      } catch { /* the button keeps its last text */ }
    }, 300);
    try {
      await invoke("install_update", { version: release.version });
      what.textContent = `${release.version} is installed`;
      go.textContent = "Restart"; go.dataset.ready = "1"; go.disabled = false;
      go.title = `Restart Phenomaton to run ${release.version}; this stops the backend`;
    } catch (e) {
      what.textContent = `${release.version} could not be installed here`;
      what.title = String(e);
      go.replaceWith(get);
    } finally { clearInterval(tick); }
  }

  async function check() {
    busy = true; paint();
    $("#status").textContent = "checking";
    try { last = await invoke("status"); } catch (e) { fail(e, "check"); }
    if (last && !last.toolkits) last.toolkits = [];
    if (last && last.version) $("#version").textContent = last.version;
    if (last && !$("#project").value) $("#project").value = last.project;
    if (last && (pickedFor !== $("#project").value || !last.toolkits.length)) await remember();
    $("#status").textContent = "";
    busy = false; paint();
    reportPlain();
  }

  // Follow the step being carried out to its end. On success go on: to the
  // next step that is missing, and when none is, to the hub. A failure or a
  // Cancel stops there, with what is left still offered.
  async function follow() {
    for (;;) {
      job = await invoke("job");
      paint();
      if (!job.running) break;
      await new Promise((r) => setTimeout(r, 250));
    }
    const end = job; job = null;
    await check();
    if (end.error) { fail(end.error, end.step); return; }
    if (end.cancelled) { $("#status").textContent = "cancelled"; return; }
    if (!end.ok || !last || mode !== "container") return;
    if (last.ready) { start(); return; }
    const next = last.steps.find((s) => s.action);
    // The step that just ended well is offered again: it did not do what it said. Stop, and say so.
    if (next && next.action !== "install" && next.action !== end.step) act(next);
    else if (next && next.action === end.step) fail(`${next.name}: the step finished, but it is still not done (${next.text}).`, end.step);
  }

  async function act(step) {
    $("#error").hidden = true;
    try {
      if (step.action === "install") { await invoke("open_installer"); return; }
      await invoke("setup_step", { step: step.action });
    } catch (e) { fail(e, step.action); return; }
    follow();
  }

  async function cancel() {
    await invoke("cancel");
  }

  async function start() {
    $("#error").hidden = true;
    busy = true; paint();
    // While the hub starts: a spinner, what the launcher says it is doing, and how long it has been.
    const what = mode === "container" ? "starting the container" : "starting";
    const began = Date.now();
    const tick = async () => {
      let step = null;
      try { step = await invoke("progress"); } catch { /* an older backend: no step */ }
      $("#status").textContent = `${step || what} · ${Math.round((Date.now() - began) / 1000)} s`;
    };
    $("#status").textContent = what;
    $("#status").classList.add("spin");
    const timer = setInterval(tick, 500);
    try {
      const project = $("#project").value;
      const versions = {};
      if (mode === "container" && last) {
        if (pickedFor !== project) await remember();   // a folder typed and started at once: its own remembered versions
        for (const t of last.toolkits) versions[t.name] = t.versions.includes(picked[t.name]) ? picked[t.name] : t.versions[0];
      }
      const url = await invoke("start", { mode, project, versions });
      window.location.replace(url);
    } catch (e) {
      $("#status").textContent = "";
      fail(e, "start");
      busy = false; paint();
    } finally {
      clearInterval(timer);
      $("#status").classList.remove("spin");
    }
  }

  for (const b of document.querySelectorAll("#mode button")) {
    b.addEventListener("click", () => {
      if (b.disabled) return;
      mode = b.dataset.mode;
      if (mode !== "native") $("#status").textContent = "";
      paint(); reportPlain();
      if (mode === "native") loadNative();
    });
  }
  for (const a of [$("#report"), $("#error-report")]) a.title = TIP;
  $("#version").title = "This app's version";
  // Asked apart from everything else: Start never waits for it, and a failure says nothing.
  for (const b of document.querySelectorAll("#updates button")) b.addEventListener("click", () => setUpdates(b.dataset.auto === "true"));
  $("#check-now").addEventListener("click", checkNow);
  $("#check-now").title = "Ask GitHub now whether a newer release is out";
  paintUpdates();
  // What is known at once, then, if it is on and a day has passed, the day's question. Start never waits for it.
  updates(null).then(() => updates("auto"));
  $("#choose").addEventListener("click", async () => {
    const folder = await invoke("choose_folder");
    if (folder) { $("#project").value = folder; remember(); }
  });
  $("#project").addEventListener("change", remember);
  $("#recheck").addEventListener("click", () => { $("#error").hidden = true; check(); if (mode === "native") loadNative(); });
  // After an update the earlier version's image was removed at the last start: said once, in the line beside
  // Start, which is always there (nothing moves), and gone at the next thing that line says.
  function sayRemoved(r) {
    if (!r || !r.tags || !r.tags.length || $("#status").textContent) return;
    const size = r.bytes ? ` · ${(r.bytes / 1e9).toFixed(1)} GB` : "";
    $("#status").textContent = `Removed the ${r.tags.join(", ")} image${r.tags.length > 1 ? "s" : ""} after the update${size}`;
  }
  check().then(async () => {
    invoke("removed_images").then(sayRemoved, () => {});
    const now = await invoke("job");
    if (now.running) { follow(); return; }
    if (last && last.autostart && !last.running) {
      mode = last.autostart; paint();
      if (mode === "native") await loadNative();
      const first = primary(); if (first.label === "Start" && !first.disabled) start();
    }
  });
})();
