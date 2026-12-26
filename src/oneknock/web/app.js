// The dashboard is one more client of the registry API. It decides nothing: every claim is settled by the server.
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const state = { auth: "open", me: null, project: null, projects: [], filter: "all", q: "", busy: false };
  const CHANNEL = { email: "Email", linkedin: "LinkedIn", x: "X", other: "Other" };
  const STATE = { claimed: "Claimed", sent: "Contacted", do_not_contact: "Do not contact", free: "Free", expired: "Claim expired" };
  const LIMIT = 200;        // the server's default page: the latest 200

  function el(tag, props = {}, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (k === "class") n.className = v; else if (k === "text") n.textContent = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v); else n.setAttribute(k, v);
    }
    for (const k of kids) if (k != null) n.append(k);
    return n;
  }

  // ---- talking to the server
  function creds() {
    if (state.auth === "email") return state.project ? { "X-OneKnock-Project": state.project.id } : {};   // the session is a cookie
    if (state.auth === "token") return { Authorization: "Bearer " + (sessionStorage.getItem("oneknock.token") || "") };
    return { "X-OneKnock-Operator": localStorage.getItem("oneknock.name") || "" };
  }
  async function api(path, body) {
    const r = await fetch(path, {
      method: body ? "POST" : "GET",
      headers: { ...creds(), ...(body ? { "Content-Type": "application/json" } : {}) },
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok && !data.outcome) {
      let msg = data.error || "The registry answered " + r.status;
      msg = msg.charAt(0).toUpperCase() + msg.slice(1) + (/[.!?]$/.test(msg) ? "" : ".");
      const e = new Error(msg); e.status = r.status; throw e;
    }
    return data;
  }
  function conn(text, cls) { const c = $("conn"); c.textContent = text; c.className = "conn " + (cls || ""); }

  // ---- who you are
  async function identify() {
    const input = $("who-input");
    try {
      const h = await (await fetch("/api/health")).json();
      state.auth = h.auth; state.health = h;
    } catch { conn("Can't reach the registry", "bad"); state.down = true; return; }
    state.down = false;
    if (state.auth === "email") {
      $("agree").hidden = !state.health.hosted;
      return enter();
    }
    $("who").hidden = false; $("main").hidden = false;
    if (state.auth === "token") {
      $("who-label").textContent = "Your token";
      input.type = "password"; input.placeholder = "ok_…";
      input.value = sessionStorage.getItem("oneknock.token") || "";
    } else {
      $("who-label").textContent = "You are";
      input.type = "text"; input.placeholder = "your name";
      input.value = localStorage.getItem("oneknock.name") || "";
    }
    try {
      state.me = (await api("/api/me")).operator;
      conn(state.auth === "token" ? "Signed in as " + state.me : "This machine only · " + state.me, "ok");
    } catch (e) {
      state.me = null;
      const tried = input.value.trim() !== "";      // say so when what was typed is wrong, not just missing
      conn(state.auth === "token" ? (tried ? "That token didn't work" : "Enter your operator token")
        : (tried ? "That name can't be used" : "Say who you are to start"), "bad");
    }
    $("knock").querySelector(".primary").disabled = !state.me;
    $("btn-check").disabled = $("btn-import").disabled = !state.me;
    refresh();
  }
  // ---- email sign-in, projects, people and agents (state.auth === "email")
  const SCREENS = ["signin", "first", "main"];
  function screen(name) { for (const s of SCREENS) $(s).hidden = s !== name; }
  function say(box, text) { box.textContent = text || ""; box.hidden = !text; }
  async function enter(pick) {
    let me;
    try { me = await api("/api/me"); } catch (e) {
      state.me = null; state.project = null; $("account").hidden = true;
      conn(e.status === 401 ? "Signed out" : "Can't reach the registry", e.status === 401 ? "" : "bad");
      state.down = e.status !== 401;
      if (e.status === 401) {
        screen("signin"); for (const d of document.querySelectorAll("dialog[open]")) d.close();
        if ($("f-code").hidden && waiting()) codeStep(waiting(), true);       // a reload, or the link in the email
      }
      return;
    }
    state.down = false;
    state.me = me.operator; state.projects = me.projects; state.plan = me.plan;
    const want = pick || localStorage.getItem("oneknock.project");
    state.project = me.projects.find((p) => p.id === want) || me.projects[0] || null;
    if (state.project) localStorage.setItem("oneknock.project", state.project.id);
    $("me").textContent = state.me;
    $("project").replaceChildren(...me.projects.map((p) => el("option", { value: p.id, text: p.name })), el("option", { value: "", text: "New project…" }));
    if (state.project) $("project").value = state.project.id;
    $("account").hidden = false; $("project").hidden = $("btn-team").hidden = !state.project;
    conn("Signed in", "ok");
    screen(state.project ? "main" : "first");
    $("knock").querySelector(".primary").disabled = $("btn-check").disabled = $("btn-import").disabled = false;
    if (state.project) refresh();
  }
  function onSubmit(form, box, fn) {
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault(); say(box, "");
      const b = form.querySelector("[type=submit]"); b.disabled = true;
      try { await fn(new FormData(form)); } catch (e) { say(box, e.message); if (e.status === 401 && state.me) enter(); }
      b.disabled = false;
    });
  }
  let email = "";
  // The address a code was asked for, kept for the code's ten minutes. The email's link opens a new tab, and a
  // reload starts the page again: either way the person lands where the code goes, not back at the start.
  const WAITING = "oneknock.code";
  function waiting() {
    try {
      const w = JSON.parse(localStorage.getItem(WAITING) || "null");
      if (w && typeof w.email === "string" && Date.now() - w.at < 10 * 60 * 1000) return w.email;
    } catch { /* not ours to read */ }
    localStorage.removeItem(WAITING);
    return "";
  }
  function codeStep(to, asked) {
    email = to;
    const who = el("b", { text: email });
    $("sent").replaceChildren(...(!asked ? ["Enter the code that was emailed to ", who, ". It works for 10 minutes, in the browser that asked for it."]
      : state.health.signup === "open" ? ["We sent a code to ", who, ". It works for 10 minutes, in this browser. Check spam too."]
        : ["If ", who, " has been added to OneKnock, a code is on its way. It works for 10 minutes, in this browser. Check spam too."]));
    $("f-email").hidden = true; $("f-code").hidden = false; $("f-code").elements.code.focus();
  }
  onSubmit($("f-email"), $("signin-msg"), async (f) => {
    const to = f.get("email").trim();
    await api("/auth/code", { email: to });
    localStorage.setItem(WAITING, JSON.stringify({ email: to, at: Date.now() }));
    codeStep(to, true);
    // The answer is the same whether or not a code went out. But when the server's emails are failing altogether,
    // say so: otherwise the page promises a code that will never come.
    setTimeout(async () => {
      try {
        const h = await (await fetch("/api/health")).json();
        if (h.mail === "failing" && !$("f-code").hidden) say($("signin-msg"), "The email with your code could not be sent just now. Try again in a few minutes. If it keeps happening, tell whoever runs this server.");
      } catch { /* the next action will say the server can't be reached */ }
    }, 2500);
  });
  function backToEmail() {
    localStorage.removeItem(WAITING);
    $("f-code").reset(); $("f-code").hidden = true; $("f-email").hidden = false; say($("signin-msg"), "");
  }
  onSubmit($("f-code"), $("signin-msg"), async (f) => { await api("/auth/login", { email, code: f.get("code") }); backToEmail(); $("f-email").reset(); await enter(); });
  $("btn-back").addEventListener("click", () => {
    const box = $("f-email").elements.email;
    backToEmail(); if (!box.value) box.value = email;      // after a reload the box is empty: the address is known
    box.focus();
  });
  $("btn-have").addEventListener("click", () => {       // the code is in the inbox already: after a reload, or "too many requests"
    const box = $("f-email").elements.email;
    if (!box.value.trim() || !box.checkValidity()) { box.focus(); box.reportValidity(); return; }
    say($("signin-msg"), ""); codeStep(box.value.trim(), false);
  });
  $("btn-out").addEventListener("click", async () => {
    try { await api("/auth/logout", {}); } finally { clearForm(); backToEmail(); $("f-email").reset(); email = ""; enter(); }
  });

  function clearForm() { $("knock").reset(); $("q").value = state.q = ""; state.sig = null; $("rows").replaceChildren(); }
  for (const b of document.querySelectorAll("[data-close]")) b.addEventListener("click", () => b.closest("dialog").close());
  const newProject = () => { $("f-project").reset(); say($("f-project").querySelector(".msg"), ""); $("d-project").showModal(); };
  $("btn-first").addEventListener("click", newProject);
  $("project").addEventListener("change", (ev) => {
    if (!ev.target.value) { ev.target.value = state.project.id; newProject(); return; }
    clearForm(); enter(ev.target.value);
  });
  onSubmit($("f-project"), $("f-project").querySelector(".msg"), async (f) => {
    const out = await api("/api/projects", { name: f.get("name") });
    $("d-project").close(); clearForm(); await enter(out.project.id);
  });

  async function team() {
    const owner = state.project.role === "owner";
    const [m, t] = await Promise.all([api("/api/members"), api("/api/tokens")]);
    const act = (text, ask, path, body, after) => el("button", { class: "quiet", type: "button", text, onclick: async () => {
      if (!confirm(ask)) return;
      try { await api(path, body); await (after || team)(); } catch (e) { say($("team-msg"), e.message); }
    } });
    $("members").replaceChildren(...m.members.map((p) => el("li", {}, el("span", { text: p.email + (p.email === state.me ? " (you)" : "") }),
      p.role === "owner" ? el("small", { text: "Owner" })
        : p.email === state.me ? act("Leave", "Leave this project? Your agents' tokens for it stop working.", "/api/members/remove", { email: p.email }, () => { $("d-team").close(); clearForm(); return enter(); })
        : owner ? act("Remove", `Remove ${p.email} from this project? Their agents' tokens for it stop working. People they've claimed or contacted stay in the list.`, "/api/members/remove", { email: p.email }) : null)));
    $("f-member").hidden = $("danger").hidden = !owner;
    $("plan").hidden = !(owner && state.plan);
    $("plan").replaceChildren(state.plan === "team" ? "You're on the Team plan." : "Free plan: 1 project and 3 people. ",
      ...(state.plan === "free" ? [el("a", { href: "/#pricing", text: "See the Team plan" })] : []));
    $("tokens").replaceChildren(...(t.tokens.length ? t.tokens.map((k) => el("li", {}, el("span", { text: k.label }),
      act("Revoke", `Revoke "${k.label}"? The agent using it stops working right away.`, "/api/tokens/revoke", { id: k.id })))
      : [el("li", { class: "none", text: "No agents connected yet." })]));
  }
  $("btn-team").addEventListener("click", async () => {
    say($("team-msg"), ""); $("f-delete").reset(); $("danger").open = false; $("made").hidden = true; $("made-cmd").textContent = "";
    $("h-team").textContent = "People and agents in " + state.project.name;
    try { await team(); $("d-team").showModal(); } catch (e) { conn(e.message, "bad"); if (e.status === 401 || e.status === 404) enter(); }
  });
  $("d-team").addEventListener("close", () => { $("made").hidden = true; $("made-cmd").textContent = ""; made = ""; });
  onSubmit($("f-member"), $("team-msg"), async (f) => { await api("/api/members", { email: f.get("email") }); $("f-member").reset(); await team(); });
  onSubmit($("f-delete"), $("team-msg"), async (f) => {
    await api("/api/projects/delete", { name: f.get("name").trim() });
    $("d-team").close(); clearForm(); await enter();
  });
  let made = "";
  onSubmit($("f-token"), $("team-msg"), async (f) => {
    made = (await api("/api/tokens", { label: f.get("label") })).token;
    $("made-cmd").textContent = `claude mcp add --scope user --transport http oneknock ${location.origin}/mcp --header "Authorization: Bearer ${made}"`;
    $("made").hidden = false; $("f-token").reset(); await team(); $("made").scrollIntoView({ block: "nearest" });
  });
  const copy = (btn, text) => $(btn).addEventListener("click", async () => {
    const was = $(btn).textContent;
    try { await navigator.clipboard.writeText(text()); $(btn).textContent = "Copied"; } catch { $(btn).textContent = "Select it and copy by hand"; }
    setTimeout(() => { $(btn).textContent = was; }, 1800);
  });
  copy("copy-cmd", () => $("made-cmd").textContent); copy("copy-token", () => made);

  // ---- bringing in past outreach: the server reads the file, so the dashboard and the command line agree
  const COUNTS = [
    ["imported", "will be recorded as contacted by you", "recorded as contacted by you"],
    ["updated", "already yours: will be brought up to date", "already yours: brought up to date"],
    ["unchanged", "already in the list: nothing to change", "already in the list: nothing changed"],
    ["conflict", "already claimed or contacted by a teammate: left as they are", "already claimed or contacted by a teammate: left as they are"],
    ["review", "look like somebody already here: claim them one by one, so you can decide", "look like somebody already here: claim them one by one, so you can decide"],
    ["do_not_contact", "asked not to be contacted: nobody will be able to claim them", "asked not to be contacted: nobody can claim them"],
    ["invalid", "can't be used", "couldn't be used"],
  ];
  let picked = null;
  function importForm() {
    picked = null; $("f-import").reset(); say($("f-import").querySelector(".msg"), ""); say($("import-msg"), "");
    $("f-import").hidden = false; $("import-out").hidden = true;
  }
  async function base64(file) {
    const bytes = new Uint8Array(await file.arrayBuffer());
    let text = "";
    for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(text);
  }
  function importResult(out) {
    const n = (k) => out.summary[k] || 0, done = out.applied;
    $("import-title").textContent = done ? "Done" : n("imported") + n("updated") ? "Nothing is saved yet. This is what would happen:" : "Nothing in this file would change the list";
    const counts = COUNTS.filter(([k]) => n(k)).map(([k, will, did]) => el("li", {}, el("b", { text: String(n(k)) }), el("span", { text: done ? did : will })));
    if (out.skipped.length) counts.push(el("li", {}, el("b", { text: String(out.skipped.length) }), el("span", { text: "not a sent message (queued, draft and the like): left out" })));
    $("import-counts").replaceChildren(...(counts.length ? counts : [el("li", { class: "none", text: "The file has no rows." })]));
    const told = out.rows.filter((r) => ["conflict", "review", "invalid"].includes(r.outcome) || (r.notes && r.notes.length));
    const line = (r) => el("li", {}, el("b", { text: "Line " + r.line + ": " }),
      [["conflict", "review", "invalid"].includes(r.outcome) ? (r.reason || r.outcome) : "", ...(r.notes || [])].filter(Boolean).join("; "));
    $("import-lines").replaceChildren(...told.slice(0, 50).map(line),
      ...(told.length > 50 ? [el("li", { text: `… and ${told.length - 50} more lines like these.` })] : []));
    const save = n("imported") + n("updated");
    $("btn-apply").hidden = done || !save;
    $("btn-apply").textContent = `Import ${save} ${save === 1 ? "person" : "people"}`;
    $("btn-again").textContent = done ? "Import another file" : "Pick another file";
    $("f-import").hidden = true; $("import-out").hidden = false; $("import-title").focus();
  }
  $("btn-import").addEventListener("click", () => { importForm(); $("d-import").showModal(); });
  $("btn-again").addEventListener("click", importForm);
  onSubmit($("f-import"), $("f-import").querySelector(".msg"), async (f) => {
    const file = f.get("file");
    if (!file || !file.size) throw new Error("That file is empty.");
    if (file.size > 1400000) throw new Error("That file is too big for the dashboard (1.4 MB at most). Split it in two, or use the command line.");
    picked = { file: await base64(file), channel: f.get("channel"), labels: f.get("labels") === "on" };
    importResult(await api("/api/import/csv", { ...picked, apply: false }));
  });
  $("btn-apply").addEventListener("click", async () => {
    if (!picked) return;
    $("btn-apply").disabled = true; say($("import-msg"), "");
    try { importResult(await api("/api/import/csv", { ...picked, apply: true })); state.sig = null; refresh(); }
    catch (e) { say($("import-msg"), e.message + " Nothing was imported."); if (e.status === 401 && state.auth === "email") enter(); }
    $("btn-apply").disabled = false;
  });

  $("who").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const v = $("who-input").value.trim();
    if (state.auth === "token") sessionStorage.setItem("oneknock.token", v); else localStorage.setItem("oneknock.name", v);
    identify();
  });

  // ---- the list
  function describe(p) {
    const hints = [...new Set(p.known_by.map((k) => k.hint || k.kind.replace("name_org", "name")))].join("  ·  ");
    if (p.state === "do_not_contact") return { title: "Details erased", sub: "Record " + p.person_id + ": only fingerprints are kept", erased: true };
    return { title: p.label || hints || "Record " + p.person_id, sub: p.label ? hints : "" };
  }
  function when(p, long) {
    const fmt = (s) => new Date(s).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    const day = (s) => new Date(s).toLocaleDateString(undefined, { day: "numeric", month: "short" });
    if (p.state === "sent") return long ? fmt(p.sent_at) : day(p.sent_at);
    if (p.state === "claimed") return "until " + (long ? fmt(p.expires_at) : day(p.expires_at));
    return "";
  }
  async function act(kind, p, btn) {
    if (kind === "suppress" && !confirm("Mark this person do not contact? Nobody on the team will be able to claim them again, and their label is erased. This can't be undone here.")) return;
    const buttons = btn ? [...btn.closest("td").querySelectorAll("button")] : [];
    for (const b of buttons) b.disabled = true;          // one click, one request
    try {
      const out = await api("/api/" + kind, { person_id: p.person_id });
      if (out.outcome === "not_yours" || out.outcome === "already_sent") show("stop", "That didn't go through", "This record is no longer yours to change. The list has been refreshed.");
      else $("result").hidden = true;                    // what the last claim said is no longer the latest news
    } catch (e) { show("stop", "That didn't go through", e.message); for (const b of buttons) b.disabled = false; }
    state.sig = null; refresh();
  }
  function row(p) {
    const d = describe(p), mine = state.me && p.owner === state.me && (p.state === "claimed" || p.state === "sent");
    const acts = el("td", { class: "acts" });
    if (mine && p.state === "claimed") {
      acts.append(el("button", { class: "primary", type: "button", text: "Mark sent", onclick: (ev) => act("sent", p, ev.currentTarget) }),
                  el("button", { class: "ghost", type: "button", text: "Release", onclick: (ev) => act("release", p, ev.currentTarget) }));
    }
    if (state.me && p.state !== "do_not_contact") {
      acts.append(el("button", { class: "quiet", type: "button", text: "Said stop", onclick: (ev) => act("suppress", p, ev.currentTarget) }));
    }
    const held = p.state === "claimed" || p.state === "sent";
    acts.setAttribute("role", "cell");
    return el("tr", { class: mine ? "me" : "", role: "row" },
      el("td", { class: "person" + (d.erased ? " erased" : ""), role: "cell" }, el("b", { text: d.title }), d.sub ? el("small", { text: d.sub }) : null),
      el("td", { class: "status", role: "cell" }, el("span", { class: "pill " + p.state, text: STATE[p.state] || p.state })),
      el("td", { class: "held", role: "cell" }, held ? el("b", { text: p.owner === state.me ? "You" : p.owner, title: p.owner }) : null,
        held ? el("small", { text: "on " + (CHANNEL[p.channel] || p.channel) }) : null),
      el("td", { class: "when", text: when(p), title: when(p, true), role: "cell" }), acts);
  }
  async function refresh() {
    if (!state.me) {
      state.sig = null; $("rows").replaceChildren(); $("empty").hidden = false; $("more").hidden = true;
      $("empty").textContent = (state.auth === "token" ? "Enter your token" : "Say who you are") + " (top right) to see the registry.";
      return;
    }
    try {
      const qs = new URLSearchParams();
      if (state.filter === "mine") qs.set("owner", state.me); else if (state.filter !== "all") qs.set("state", state.filter);
      if (state.q) qs.set("q", state.q);
      const [people, st] = await Promise.all([api("/api/people?" + qs), api("/api/stats")]);
      const sig = JSON.stringify([people.people, state.me]);
      if (sig !== state.sig) { state.sig = sig; $("rows").replaceChildren(...people.people.map(row)); }   // leave buttons alone when nothing changed
      $("empty").hidden = people.people.length > 0;
      $("empty").textContent = state.q ? "Nobody matches that search." : "Nobody here yet.";
      $("more").hidden = people.people.length < LIMIT;
      $("n-claimed").textContent = st.states.claimed; $("n-sent").textContent = st.states.sent; $("n-dnc").textContent = st.states.do_not_contact;
      const names = Object.keys(st.owners).sort();
      $("owners").replaceChildren(...(names.length ? names.map((n) => el("span", {}, el("strong", { text: n }), el("i", { text: `  ${st.owners[n].claimed} claimed · ${st.owners[n].sent} contacted` }))) : [el("i", { text: "No claims yet" })]));
      const dbl = $("double");
      dbl.hidden = !st.double_holds;
      dbl.textContent = st.double_holds ? `${st.double_holds} person(s) had been cleared for two operators before the registry learned they were the same person. Check the event log.` : "";
      conn(state.auth === "email" ? "Signed in" : state.auth === "token" ? "Signed in as " + state.me : "This machine only · " + state.me, "ok");
    } catch (e) {
      if (state.auth === "email" && (e.status === 401 || e.status === 404)) enter();      // signed out, or removed from the project
      else if (e.status === 401) { state.me = null; identify(); } else conn("Can't reach the registry", "bad");
    }
  }
  $("tabs").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-f]"); if (!b) return;
    state.filter = b.dataset.f;
    for (const t of $("tabs").children) t.setAttribute("aria-selected", String(t === b));
    refresh();
  });
  let typing; $("q").addEventListener("input", (ev) => { clearTimeout(typing); typing = setTimeout(() => { state.q = ev.target.value.trim(); refresh(); }, 200); });

  // ---- check and claim
  function show(kind, title, text, extra) {
    const box = $("result");
    box.className = "result " + kind; box.hidden = false;
    box.setAttribute("role", kind === "stop" ? "alert" : "status");     // refusals and errors interrupt a screen reader
    box.replaceChildren(el("h3", { text: title }), el("p", { text }), ...(extra || []));
    // The outcome must never be below the fold: bring it into view and move focus to it, so the next Tab
    // lands on its buttons and a keyboard or screen-reader user is told what happened.
    box.focus({ preventScroll: true });
    // The header's height changes with the screen and the sign-in mode, so measure it: a fixed margin once hid the
    // whole answer behind it on a phone. Below a header that has scrolled away, the top of the window is the edge.
    const r = box.getBoundingClientRect(), top = Math.max(0, document.querySelector(".top").getBoundingClientRect().bottom);
    let dy = 0;
    if (r.top < top + 8) dy = r.top - top - 8;
    else if (r.bottom > innerHeight - 8) dy = Math.min(r.bottom - innerHeight + 8, r.top - top - 8);
    if (dy) scrollBy({ top: dy, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }
  function matchLine(m) {
    const d = describe(m);
    const what = m.state === "do_not_contact" ? "do not contact" : `${m.state === "sent" ? "contacted" : "claimed"} by ${m.owner === state.me ? "you" : m.owner} on ${CHANNEL[m.channel] || m.channel}`;
    return `#${m.person_id}  ${d.title}: ${what}`;
  }
  function form() {
    const f = new FormData($("knock")), ids = {};
    for (const k of ["email", "linkedin", "x", "name", "org"]) ids[k] = (f.get(k) || "").trim();
    return { identifiers: ids, channel: f.get("channel"), label: (f.get("label") || "").trim() || null };
  }
  const ignored = (out) => (out.ignored && out.ignored.length ? ` Not usable and ignored: ${out.ignored.join(", ")}.` : "");

  async function claim(extra) {
    if (state.busy) return; state.busy = true;
    try {
      const out = await api("/api/claim", { ...form(), ...(extra || {}) });
      const p = out.person;
      if (["granted", "already_yours", "already_contacted"].includes(out.outcome)) for (const k of ["email", "linkedin", "x", "name", "org", "label"]) $("knock").elements[k].value = "";
      if (out.outcome === "granted") show("go", "Granted. They're yours.", `Go ahead on ${CHANNEL[p.channel]}, then press Mark sent in the list. Unused, the claim frees itself ${when(p, true).replace("until ", "on ")}.` + ignored(out));
      else if (out.outcome === "already_yours") show("go", "Already yours", "You hold this claim; it has been refreshed." + ignored(out));
      else if (out.outcome === "already_contacted") show("stop", "You've already contacted them", `You messaged this person on ${CHANNEL[p.channel] || p.channel} (${when(p, true)}). Don't send a first message again.`);
      else if (out.outcome === "taken") show("stop", "Taken. Don't contact them.", `${p.owner} ${p.state === "sent" ? "contacted" : "claimed"} this person on ${CHANNEL[p.channel] || p.channel}${p.state === "sent" ? " (" + when(p, true) + ")" : ""}.`);
      else if (out.outcome === "do_not_contact") show("stop", "Do not contact", "This person asked not to be contacted.");
      else if (out.outcome === "possible_match") {
        const list = el("ul", {}, ...out.matches.map((m) => el("li", {}, matchLine(m),
          el("div", { class: "row" }, el("button", { class: "ghost", type: "button", text: "Same person", onclick: () => claim({ same_as: m.person_id }) })))));
        show("ask", "Possible match. Nothing reserved yet.", "Someone who looks like this person is already in the registry, but nothing proves it's them. Look, then decide:", [list,
          el("div", { class: "row" }, el("button", { class: "ghost", type: "button", text: "None of these: a different person", onclick: () => claim({ override_weak: true }) }))]);
      }
    } catch (e) { show("stop", "Couldn't claim", e.message + " Don't contact anyone until this works."); }
    state.busy = false; refresh();
  }
  $("knock").addEventListener("submit", (ev) => { ev.preventDefault(); claim(); });
  $("knock").addEventListener("reset", () => { $("result").hidden = true; });
  $("btn-check").addEventListener("click", async () => {
    try {
      const out = await api("/api/check", { identifiers: form().identifiers });
      const lines = out.matches.filter((m) => m.state !== "free" && m.state !== "expired").map((m) => el("li", { text: matchLine(m) }));
      const list = lines.length ? [el("ul", {}, ...lines)] : [];
      const note = " Checking reserves nothing: press Claim before you contact them." + ignored(out);
      if (out.verdict === "free") show("note", "Free", "Nobody has claimed or contacted this person." + note);
      else if (out.verdict === "yours") show("go", "Yours", "You already hold this person.", list);
      else if (out.verdict === "already_contacted") show("stop", "Already contacted", "You've already messaged this person.", list);
      else if (out.verdict === "taken") show("stop", "Taken", "A teammate holds or has contacted this person.", list);
      else if (out.verdict === "do_not_contact") show("stop", "Do not contact", "This person asked not to be contacted.");
      else show("ask", "Possible match", "Someone who looks like this person is in the registry, but nothing proves it's them." + note, list);
    } catch (e) { show("stop", "Couldn't check", e.message); }
  });

  identify();
  setInterval(() => {
    if (document.hidden) return;
    if (state.down) identify();                    // the first load failed: keep trying, don't wait for a reload
    else if (state.me && (state.auth !== "email" || state.project)) refresh();
  }, 4000);
})();
