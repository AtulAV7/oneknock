// The dashboard is one more client of the registry API. It decides nothing: every claim is settled by the server.
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const state = { auth: "open", me: null, project: null, projects: [], filter: "all", q: "", busy: false, turn: 0, loading: 0 };
  const CHANNEL = { email: "Email", linkedin: "LinkedIn", x: "X", other: "Other" };
  const STATE = { claimed: "Claimed", sent: "Contacted", do_not_contact: "Do not contact", free: "Free", expired: "Claim expired" };
  const LIMIT = 200;                    // the server's default page: the latest 200
  const PROJECT = "oneknock.project", SEEN = "oneknock.seen";
  // The server's rule for a name typed in open mode. Checked here too, so the reason can be given.
  const NAME = /^[A-Za-z0-9](?:[A-Za-z0-9 ._-]{0,39}|[A-Za-z0-9._%+'-]*@[A-Za-z0-9.-]{1,190})$/;
  const SENDABLE = /^[\x21-\x7e]+$/;   // what a token can be made of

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
  function creds(project) {
    if (state.auth === "email") {       // the session is a cookie
      const id = project || (state.project && state.project.id);
      return id ? { "X-OneKnock-Project": id } : {};
    }
    // A browser throws on a header it can't send (a letter outside Latin-1), and that would read as "can't reach
    // the registry". What can't be a token or a name is left out, and the server then says who is missing.
    const token = sessionStorage.getItem("oneknock.token") || "", name = localStorage.getItem("oneknock.name") || "";
    if (state.auth === "token") return SENDABLE.test(token) ? { Authorization: "Bearer " + token } : {};
    return NAME.test(name) ? { "X-OneKnock-Operator": name } : {};
  }
  // One request. It always ends: with the answer, with the server's refusal, or after `wait` with a plain sentence.
  // opts.project names the project a row was drawn for, so a button never acts in whichever project is open now.
  async function api(path, body, opts = {}) {
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(), opts.wait || 20000);
    let r, data;
    try {
      r = await fetch(path, {
        method: body ? "POST" : "GET",
        headers: { ...creds(opts.project), ...(body ? { "Content-Type": "application/json" } : {}) },
        body: body ? JSON.stringify(body) : undefined,
        signal: stop.signal,
      });
      if (opts.file && r.ok) data = await r.blob();
      else data = await r.json().catch((e) => { if (stop.signal.aborted) throw e; return {}; });
    } catch {
      const e = new Error(stop.signal.aborted ? "The registry didn't answer in time. Check your connection and try again."
        : "Can't reach the registry. Check your connection and try again.");
      e.status = 0; throw e;
    } finally { clearTimeout(timer); }
    if (opts.file && r.ok) return { file: data, name: (/filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") || "") || [])[1] || "oneknock.csv" };
    if (!r.ok && !data.outcome) {
      let msg = data.error || "The registry answered " + r.status;
      msg = msg.charAt(0).toUpperCase() + msg.slice(1) + (/[.!?]$/.test(msg) ? "" : ".");
      const e = new Error(msg); e.status = r.status; throw e;
    }
    return data;
  }
  function conn(text, cls) { const c = $("conn"); c.textContent = text; c.className = "conn " + (cls || ""); }
  function say(box, text) { box.textContent = text || ""; box.hidden = !text; }
  function notice(text) { $("notice-text").textContent = text || ""; $("notice").hidden = !text; }
  $("notice-ok").addEventListener("click", () => notice(""));
  const ready = () => Boolean(state.me && (state.auth !== "email" || state.project));
  function enable() {
    $("knock").querySelector(".primary").disabled = $("btn-check").disabled = !ready() || state.busy;
    $("btn-import").disabled = !ready();
  }

  // ---- who you are
  async function identify() {
    const input = $("who-input");
    try {
      const h = await api("/api/health");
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
    const typed = input.value.trim();
    state.me = null;
    const sendable = typed && (state.auth === "token" ? SENDABLE : NAME).test(typed);
    if (sendable) {
      try { state.me = (await api("/api/me")).operator; } catch (e) {
        if (!e.status) { conn("Can't reach the registry", "bad"); state.down = true; return; }
      }
    }
    if (state.me) conn(state.auth === "token" ? "Signed in as " + state.me : "This machine only · " + state.me, "ok");
    else if (state.auth === "token") conn(typed ? "That token didn't work" : "Enter your operator token", "bad");
    else conn(typed ? "That name can't be used: 1 to 40 plain letters, digits, spaces, dots or dashes" : "Say who you are to start", "bad");
    enable();
    refresh();
  }

  // ---- email sign-in, projects, people and agents (state.auth === "email")
  const SCREENS = ["signin", "first", "main"];
  function screen(name) { for (const s of SCREENS) $(s).hidden = s !== name; }
  const seen = () => { try { return JSON.parse(localStorage.getItem(SEEN) || "[]"); } catch { return []; } };
  async function enter(pick) {
    let me;
    const was = state.project;
    try { me = await api("/api/me"); } catch (e) {
      if (e.status !== 401) {           // nothing is known to have changed: what is on screen stays, and we keep trying
        conn("Can't reach the registry", "bad"); state.down = true; return;
      }
      state.down = false; state.me = null; state.project = null; $("account").hidden = true;
      conn("Signed out", "");
      clearForm(); notice("");
      screen("signin"); for (const d of document.querySelectorAll("dialog[open]")) d.close();
      if ($("f-code").hidden && waiting()) codeStep(waiting(), true);       // a reload, or the link in the email
      return;
    }
    state.down = false;
    state.me = me.operator; state.projects = me.projects; state.plan = me.plan;
    // This tab's own project comes first. Another tab switching projects must not move this one under its user.
    const want = pick || (was && was.id) || sessionStorage.getItem(PROJECT) || localStorage.getItem(PROJECT);
    state.project = me.projects.find((p) => p.id === want) || me.projects[0] || null;
    const moved = was && !pick && (!state.project || state.project.id !== was.id);
    if (moved) {                        // deleted, or taken out of it, while this page was open
      clearForm(); for (const d of document.querySelectorAll("dialog[open]")) d.close();
      notice(`You're no longer in “${was.name}”: it was deleted, or you were taken out of it.`
        + (state.project ? ` You're now looking at “${state.project.name}”.` : ""));
    }
    if (state.project) { sessionStorage.setItem(PROJECT, state.project.id); localStorage.setItem(PROJECT, state.project.id); }
    // Anybody can add an address to their own project. Somebody who lands in one they didn't make is told whose it is.
    if (state.project && state.project.role !== "owner" && !moved && !seen().includes(state.project.id)) {
      notice(`“${state.project.name}” is run by ${state.project.owner}. Everyone in it can see what you add here.`);
      localStorage.setItem(SEEN, JSON.stringify([...seen(), state.project.id].slice(-50)));
    }
    $("me").textContent = state.me;
    $("project").replaceChildren(...me.projects.map((p) => el("option", { value: p.id, text: p.name + (p.role === "owner" ? "" : " · run by " + p.owner) })),
      el("option", { value: "", text: "New project…" }));
    if (state.project) $("project").value = state.project.id;
    $("account").hidden = false; $("project").hidden = $("btn-team").hidden = !state.project;
    conn("Signed in", "ok");
    screen(state.project ? "main" : "first");
    enable();
    if (state.project) refresh();
  }
  function onSubmit(form, box, fn) {
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault(); say(box, "");
      const b = form.querySelector("[type=submit]"); b.disabled = true;
      try { await fn(new FormData(form)); } catch (e) {
        say(box, e.message);
        if (e.status === 402 && state.health && state.health.hosted) box.append(" ", el("a", { href: "/#pricing", text: "See the Team plan" }));
        if (e.status === 401 && state.me) enter();
      }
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
        const h = await api("/api/health");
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
    $("btn-out").disabled = true;
    try {
      await api("/auth/logout", {});
      backToEmail(); $("f-email").reset(); email = ""; state.project = null;
      sessionStorage.removeItem(PROJECT);
      await enter();
    } catch (e) {
      // Unreachable is not signed out: the session is still good on the server, and saying otherwise would be untrue.
      if (e.status) await enter(); else conn("Couldn't sign out: the registry can't be reached", "bad");
    }
    $("btn-out").disabled = false;
  });

  function clearForm() {
    $("knock").reset(); $("q").value = state.q = ""; state.sig = null; $("rows").replaceChildren(); say($("knock-msg"), "");
    for (const id of ["n-claimed", "n-sent", "n-dnc"]) $(id).textContent = "–";
    $("owners").textContent = "–"; $("double").hidden = true; $("more").hidden = true;
  }
  for (const b of document.querySelectorAll("[data-close]")) b.addEventListener("click", () => b.closest("dialog").close());
  const newProject = () => { $("f-project").reset(); say($("f-project").querySelector(".msg"), ""); $("d-project").showModal(); };
  $("btn-first").addEventListener("click", newProject);
  $("project").addEventListener("change", (ev) => {
    if (!ev.target.value) { ev.target.value = state.project.id; newProject(); return; }
    clearForm(); notice(""); enter(ev.target.value);
  });
  onSubmit($("f-project"), $("f-project").querySelector(".msg"), async (f) => {
    const out = await api("/api/projects", { name: f.get("name") });
    $("d-project").close(); clearForm(); notice(""); await enter(out.project.id);
  });

  async function team() {
    const owner = state.project.role === "owner";
    const [m, t] = await Promise.all([api("/api/members"), api("/api/tokens")]);
    const act = (text, ask, path, body, after) => el("button", { class: "quiet", type: "button", text, "aria-label": `${text}: ${body.email || body.label || ""}`, onclick: async () => {
      if (!confirm(ask)) return;
      try { await api(path, body); await (after || team)(); } catch (e) {
        say($("team-msg"), e.message);
        if (e.status === 402 && state.health.hosted) $("team-msg").append(" ", el("a", { href: "/#pricing", text: "See the Team plan" }));
      }
    } });
    $("members").replaceChildren(...m.members.map((p) => el("li", {}, el("span", { text: p.email + (p.email === state.me ? " (you)" : "") }),
      p.role === "owner" ? el("small", { text: "Owner" })
        : p.email === state.me ? act("Leave", "Leave this project? Your agents' tokens for it stop working.", "/api/members/remove", { email: p.email }, () => { $("d-team").close(); clearForm(); state.project = null; return enter(); })
        : owner ? el("span", { class: "two" },
            act("Make owner", `Make ${p.email} the owner of this project?\n\nYou stay in it as a member. Only they will be able to add or remove people, or delete the project.`, "/api/members/owner", { email: p.email }, async () => {
              localStorage.setItem(SEEN, JSON.stringify([...seen(), state.project.id].slice(-50)));        // they know whose it is: they just chose
              await enter(state.project.id); await team();
            }),
            act("Remove", `Remove ${p.email} from this project? Their agents' tokens for it stop working. People they've claimed or contacted stay in the list.`, "/api/members/remove", { email: p.email })) : null)));
    $("f-member").hidden = $("danger").hidden = !owner;
    $("plan").hidden = !(owner && state.plan);
    $("plan").replaceChildren(state.plan === "team" ? "You're on the Team plan." : "Free plan: 1 project and 3 people. ",
      ...(state.plan === "free" ? [el("a", { href: "/#pricing", text: "See the Team plan" })] : []));
    $("tokens").replaceChildren(...(t.tokens.length ? t.tokens.map((k) => el("li", {}, el("span", { text: k.label }),
      act("Revoke", `Revoke "${k.label}"? The agent using it stops working right away.`, "/api/tokens/revoke", { id: k.id, label: k.label })))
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
    $("d-team").close(); clearForm(); state.project = null; await enter();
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
    const changes = n("imported") + n("updated") + n("do_not_contact");
    $("import-title").textContent = done ? "Done" : changes ? "Nothing is saved yet. This is what would happen:" : "Nothing in this file would change the list";
    const counts = COUNTS.filter(([k]) => n(k)).map(([k, will, did]) => el("li", {}, el("b", { text: String(n(k)) }), el("span", { text: done ? did : will })));
    if (out.skipped.length) counts.push(el("li", {}, el("b", { text: String(out.skipped.length) }), el("span", { text: "not a sent message (queued, draft and the like): left out" })));
    $("import-counts").replaceChildren(...(counts.length ? counts : [el("li", { class: "none", text: "The file has no rows." })]));
    // How the file's own status words were read, so a wrong reading shows before anything is saved.
    const read = (how) => (out.statuses || []).filter((s) => s.read === how).sort((a, b) => b.rows - a.rows).slice(0, 12).map((s) => `${s.status} (${s.rows})`).join(", ");
    say($("import-status"), [read("sent") && "Statuses read as sent: " + read("sent") + ".",
      read("do not contact") && "Read as do not contact: " + read("do not contact") + ".",
      read("left out") && "Left out: " + read("left out") + "." + (done ? "" : " If one of these means the message went out, pick the file again and name it under “Statuses that also mean sent”.")].filter(Boolean).join(" "));
    const told = out.rows.filter((r) => ["conflict", "review", "invalid"].includes(r.outcome) || (r.notes && r.notes.length));
    const line = (r) => el("li", {}, el("b", { text: "Line " + r.line + ": " }),
      [["conflict", "review", "invalid"].includes(r.outcome) ? (r.reason || r.outcome) : "", ...(r.notes || [])].filter(Boolean).join("; "));
    $("import-lines").replaceChildren(...told.slice(0, 50).map(line),
      ...(told.length > 50 ? [el("li", { text: `… and ${told.length - 50} more lines like these.` })] : []));
    const people = n("imported") + n("updated");
    $("btn-apply").hidden = done || !changes;
    $("btn-apply").textContent = people ? `Import ${people} ${people === 1 ? "person" : "people"}` : "Record the opt-outs";
    $("btn-again").textContent = done ? "Import another file" : "Pick another file";
    $("f-import").hidden = true; $("import-out").hidden = false; $("import-title").focus();
  }
  $("btn-import").addEventListener("click", () => { importForm(); $("d-import").showModal(); });
  $("btn-again").addEventListener("click", importForm);
  onSubmit($("f-import"), $("f-import").querySelector(".msg"), async (f) => {
    const file = f.get("file");
    if (!file || !file.size) throw new Error("That file is empty.");
    if (file.size > 1400000) throw new Error("That file is too big for the dashboard (1.4 MB at most). Split it in two, or use the command line.");
    picked = { project: state.project && state.project.id, body: { file: await base64(file), channel: f.get("channel"), labels: f.get("labels") === "on",
      sent: (f.get("sent") || "").split(",").map((s) => s.trim()).filter(Boolean) } };
    importResult(await api("/api/import/csv", { ...picked.body, apply: false }, { wait: 120000, project: picked.project }));
  });
  $("btn-apply").addEventListener("click", async () => {
    if (!picked) return;
    $("btn-apply").disabled = true; say($("import-msg"), "");
    try { importResult(await api("/api/import/csv", { ...picked.body, apply: true }, { wait: 120000, project: picked.project })); state.sig = null; refresh(); }
    catch (e) { say($("import-msg"), e.message + " Nothing was imported."); if (e.status === 401 && state.auth === "email") enter(); }
    $("btn-apply").disabled = false;
  });

  $("who").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const v = $("who-input").value.trim();
    if (state.auth === "token") sessionStorage.setItem("oneknock.token", v); else localStorage.setItem("oneknock.name", v);
    $("result").hidden = true; state.sig = null;          // what the last person was told is not for the next one
    identify();
  });

  // ---- the list
  function describe(p) {
    const hints = [...new Set(p.known_by.map((k) => k.hint || k.kind.replace("name_org", "name")))].join("  ·  ");
    if (p.state === "do_not_contact") return { title: "Details erased", sub: "Record " + p.person_id + ": only fingerprints are kept", erased: true };
    return { title: p.label || hints || "Record " + p.person_id, sub: p.label ? hints : "" };
  }
  function when(p, long) {
    const year = (s) => (new Date(s).getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" });
    const fmt = (s) => new Date(s).toLocaleString(undefined, { day: "numeric", month: "short", ...year(s), hour: "2-digit", minute: "2-digit" });
    const day = (s) => new Date(s).toLocaleDateString(undefined, { day: "numeric", month: "short", ...year(s) });
    if (p.state === "sent") return long ? fmt(p.sent_at) : day(p.sent_at);
    if (p.state === "claimed") return "until " + (long ? fmt(p.expires_at) : day(p.expires_at));
    if (p.state === "expired" && p.expires_at) return "ran out " + (long ? fmt(p.expires_at) : day(p.expires_at));
    return "";
  }
  // The server says until when a "sent" can be taken back, and only for one that was pressed, not imported.
  const canUndo = (p) => Boolean(state.me && p.owner === state.me && p.state === "sent" && p.undo_until && Date.now() < Date.parse(p.undo_until));
  async function act(kind, p, btn, project) {
    // The row was drawn for one project. If another is open by now, its record numbers mean other people.
    if ((state.project ? state.project.id : null) !== project) { state.sig = null; refresh(); return; }
    const title = describe(p).title;
    if (kind === "suppress" && !confirm(`Mark “${title}” as do not contact?\n\nNobody on the team will be able to claim them again, and their label is erased. This can't be undone here.`)) return;
    if (kind === "release" && p.owner !== state.me && !confirm(`Release ${p.owner}'s claim on “${title}”?\n\nThey haven't recorded a message. Anybody will be able to claim this person.`)) return;
    const buttons = btn ? [...btn.closest("td").querySelectorAll("button")] : [];
    for (const b of buttons) b.disabled = true;          // one click, one request
    try {
      const out = await api("/api/" + kind, { person_id: p.person_id }, { project });
      const o = out.outcome;
      if (o === "do_not_contact") show("stop", "Do not contact", `“${title}” asked not to be contacted in the meantime. Don't write to them.`);
      else if (o === "too_late") show("stop", "Too late to undo", "A message can be taken back for 15 minutes after it is recorded. This one stays as it is.");
      else if (o === "already_contacted") show("stop", "Already contacted", `A message to “${title}” is already recorded.`);
      else if (["not_yours", "already_sent", "not_found"].includes(o)) show("stop", "That didn't go through", "This record changed after the list was drawn, and it is no longer yours to change. The list has been refreshed.");
      else $("result").hidden = true;                    // done: the row itself now says so
    } catch (e) { show("stop", "That didn't go through", e.message); for (const b of buttons) b.disabled = false; }
    state.sig = null; refresh();
  }
  function row(p) {
    const project = state.project ? state.project.id : null;
    const d = describe(p), mine = Boolean(state.me && p.owner === state.me && ["claimed", "sent", "expired"].includes(p.state));
    const runs = state.project && state.project.role === "owner";        // whoever runs the project can free a stuck claim
    const acts = el("td", { class: "acts", role: "cell" });
    const btn = (cls, text, kind) => el("button", { class: cls, type: "button", text, "aria-label": `${text}: ${d.title}`, onclick: (ev) => act(kind, p, ev.currentTarget, project) });
    if (mine && p.state === "claimed") acts.append(btn("primary", "Mark sent", "sent"), btn("ghost", "Release", "release"));
    if (mine && p.state === "expired") acts.append(btn("primary", "Claim again", "renew"), btn("ghost", "Mark sent", "sent"));
    if (canUndo(p)) acts.append(btn("ghost", "Undo sent", "unsend"));
    if (!mine && runs && p.state === "claimed") acts.append(btn("ghost", "Release", "release"));
    if (state.me && p.state !== "do_not_contact") acts.append(btn("quiet", "Said stop", "suppress"));
    const held = ["claimed", "sent", "expired"].includes(p.state) && p.owner;
    return el("tr", { class: mine && p.state !== "expired" ? "me" : "", role: "row" },
      el("td", { class: "person" + (d.erased ? " erased" : ""), role: "cell" }, el("b", { text: d.title }), d.sub ? el("small", { text: d.sub }) : null),
      el("td", { class: "status", role: "cell" }, el("span", { class: "pill " + p.state, text: STATE[p.state] || p.state })),
      el("td", { class: "held", role: "cell" }, held ? el("b", { text: p.owner === state.me ? "You" : p.owner, title: p.owner }) : null,
        held ? el("small", { text: p.state === "expired" ? "claim ran out" : "on " + (CHANNEL[p.channel] || p.channel) }) : null),
      el("td", { class: "when", text: when(p), title: when(p, true), role: "cell" }), acts);
  }
  const listKey = () => [state.auth, state.me, state.project && state.project.id, state.filter, state.q].join("\n");
  async function refresh(poll) {
    if (!ready()) {                                     // nobody is identified: nothing of the last person's stays up
      state.sig = null; $("rows").replaceChildren(); $("more").hidden = true; $("double").hidden = true;
      for (const id of ["n-claimed", "n-sent", "n-dnc", "owners"]) $(id).textContent = "–";
      $("empty").hidden = state.auth === "email";
      $("empty").textContent = (state.auth === "token" ? "Enter your token" : "Say who you are") + " (top right) to see the registry.";
      return;
    }
    if (poll && state.loading) return;                  // the last answer isn't in yet: asking again would only pile up
    const turn = ++state.turn, key = listKey();
    state.loading++;
    try {
      const ask = {};                                   // in the body: what is searched for can be somebody's address
      if (state.filter === "mine") ask.owner = state.me; else if (state.filter !== "all") ask.state = state.filter;
      if (state.q) ask.q = state.q;
      const [people, st] = await Promise.all([api("/api/people", ask), api("/api/stats")]);
      if (turn !== state.turn || key !== listKey()) return;      // an older question's answer, or another project's
      const sig = JSON.stringify([people.people, state.me, state.project && state.project.role, people.people.map(canUndo)]);
      if (sig !== state.sig) { state.sig = sig; $("rows").replaceChildren(...people.people.map(row)); }   // leave buttons alone when nothing changed
      $("empty").hidden = people.people.length > 0;
      $("empty").textContent = state.q ? "Nobody matches that search." : state.filter === "all" ? "Nobody here yet." : "Nobody here.";
      $("more").hidden = people.people.length < LIMIT;
      $("n-claimed").textContent = st.states.claimed; $("n-sent").textContent = st.states.sent; $("n-dnc").textContent = st.states.do_not_contact;
      const names = Object.keys(st.owners).sort();
      $("owners").replaceChildren(...(names.length ? names.map((n) => el("span", {}, el("strong", { text: n }), el("i", { text: `  ${st.owners[n].claimed} claimed · ${st.owners[n].sent} contacted` }))) : [el("i", { text: "No claims yet" })]));
      $("double").hidden = !st.double_holds;
      $("double-text").textContent = st.double_holds ? `${st.double_holds === 1 ? "Once" : st.double_holds + " times"}, two people had each been told yes before the registry learned they meant one person. ` : "";
      conn(state.auth === "email" ? "Signed in" : state.auth === "token" ? "Signed in as " + state.me : "This machine only · " + state.me, "ok");
    } catch (e) {
      if (turn !== state.turn) return;
      if (state.auth === "email" && (e.status === 401 || e.status === 404)) enter();      // signed out, or removed from the project
      else if (e.status === 401) { state.me = null; identify(); } else conn("Can't reach the registry", "bad");
    } finally { state.loading--; }
  }
  $("tabs").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-f]"); if (!b) return;
    state.filter = b.dataset.f;
    for (const t of $("tabs").children) t.setAttribute("aria-pressed", String(t === b));
    state.sig = null; refresh();
  });
  let typing; $("q").addEventListener("input", (ev) => { clearTimeout(typing); typing = setTimeout(() => { state.q = ev.target.value.trim(); refresh(); }, 200); });

  // ---- the list as a file, and what has been happening in it
  $("btn-export").addEventListener("click", async () => {
    $("btn-export").disabled = true;
    try {
      const out = await api("/api/export", null, { file: true, wait: 120000 });
      const a = el("a", { href: URL.createObjectURL(out.file), download: out.name });
      document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    } catch (e) { show("stop", "Couldn't download the list", e.message); }
    $("btn-export").disabled = false;
  });
  function told(e) {
    const d = e.detail || {}, n = e.person_id ? "record " + e.person_id : "a person", on = d.channel ? " on " + (CHANNEL[d.channel] || d.channel) : "";
    const what = {
      "claim:granted": (d.renewed ? "renewed the claim on " : "claimed ") + n + on,
      "claim:already_yours": "claimed " + n + " again",
      "claim:already_contacted": "asked for " + n + " again, after contacting them",
      "claim:taken": "asked for " + n + ": taken",
      "claim:do_not_contact": "asked for " + n + ": do not contact",
      "claim:possible_match": "asked for somebody who looks like " + n + ": nothing reserved",
      sent: "recorded a message to " + n + on,
      unsent: "took back the message recorded for " + n,
      release: "released " + n + (d.held_by ? ", which " + d.held_by + " had claimed" : ""),
      suppress: "marked " + n + " do not contact",
      import: "imported " + (d.rows || 0) + " row(s) of past outreach",
      link: "said " + n + " and a look-alike are one person",
      merge: "showed that " + n + " and record " + d.absorbed + " are one person",
      double_hold: `${n}: ${d.kept} and ${d.lost} had both been told yes. ${d.lost} had ${d.lost_state === "sent" ? "contacted" : "claimed"} them${d.lost_channel ? " on " + (CHANNEL[d.lost_channel] || d.lost_channel) : ""}`,
    }[e.action] || e.action + " " + n;
    const at = new Date(e.at).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    const who = e.actor === state.me ? "You" : e.actor || "Somebody";
    return el("li", { class: e.action === "double_hold" ? "flag" : "" }, el("b", { text: at + "  " }), e.action === "double_hold" ? what.charAt(0).toUpperCase() + what.slice(1) : who + " " + what);
  }
  async function activity() {
    try {
      const out = await api("/api/events?limit=200");
      $("events").replaceChildren(...(out.events.length ? out.events.map(told) : [el("li", { text: "Nothing has happened in this list yet." })]));
      if (!$("d-activity").open) $("d-activity").showModal();
    } catch (e) { show("stop", "Couldn't load the activity", e.message); }
  }
  $("btn-activity").addEventListener("click", activity);
  $("btn-double").addEventListener("click", activity);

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
    const d = describe(m), who = m.owner === state.me ? "you" : m.owner;
    const what = m.state === "do_not_contact" ? "do not contact" : m.state === "expired" ? `claimed by ${who}, and the claim ran out`
      : `${m.state === "sent" ? "contacted" : "claimed"} by ${who} on ${CHANNEL[m.channel] || m.channel}`;
    return `#${m.person_id}  ${d.title}: ${what}`;
  }
  function form() {
    const f = new FormData($("knock")), ids = {};
    for (const k of ["email", "linkedin", "x", "name", "org"]) ids[k] = (f.get(k) || "").trim();
    return { identifiers: ids, channel: f.get("channel"), label: (f.get("label") || "").trim() || null };
  }
  const ignored = (out) => (out.ignored && out.ignored.length ? ` Not usable and ignored: ${out.ignored.join(", ")}.` : "");
  // An empty form is not sent. It used to wipe the answer still on screen ("Granted") with an error about nothing.
  function filled(f) {
    if (["email", "linkedin", "x", "name"].some((k) => f.identifiers[k])) { say($("knock-msg"), ""); return true; }
    say($("knock-msg"), "Enter an email address, a LinkedIn profile or an X handle first.");
    return false;
  }
  $("knock").addEventListener("input", () => say($("knock-msg"), ""));
  // While a question is on its way, the last answer is off the screen and the buttons are off: an old "Granted" must
  // never be read as the answer to a new name.
  async function asking(fn, failed) {
    if (state.busy) return;
    state.busy = true; $("result").hidden = true; enable();
    try { await fn(); } catch (e) {
      if (e.status === 400) show("ask", "Check what you typed", e.message);
      else show("stop", failed, e.message + (failed === "Couldn't claim" ? " Don't contact anyone until this works." : ""));
    } finally { state.busy = false; enable(); }
  }
  async function claim(extra) {
    const f = form();
    if (!extra && !filled(f)) return;
    await asking(async () => {
      const out = await api("/api/claim", { ...f, ...(extra || {}) });
      const p = out.person;
      if (["granted", "already_yours", "already_contacted"].includes(out.outcome)) for (const k of ["email", "linkedin", "x", "name", "org", "label"]) $("knock").elements[k].value = "";
      const twice = (out.double_hold || []).map((d) => el("p", { class: "flag", text: `Before the registry learned these details belong to one person, ${d.lost === state.me ? d.kept : d.lost} had also been told yes. Talk to them before either of you writes.` }));
      if (out.outcome === "granted") show("go", "Granted. They're yours.", `Go ahead on ${CHANNEL[p.channel]}, then press Mark sent in the list. Unused, the claim frees itself ${when(p, true).replace("until ", "on ")}.` + ignored(out), twice);
      else if (out.outcome === "already_yours") show("ask", "Already yours", `You claimed this person on ${CHANNEL[p.channel] || p.channel}, and the claim now runs ${when(p, true)}. If you or your agent may already have written to them, check before writing again. Once a message is out, press Mark sent in the list.` + ignored(out), twice);
      else if (out.outcome === "already_contacted") show("stop", "You've already contacted them", `You messaged this person on ${CHANNEL[p.channel] || p.channel} (${when(p, true)}). Don't send a first message again.`);
      else if (out.outcome === "taken") show("stop", "Taken. Don't contact them.", `${p.owner} ${p.state === "sent" ? "contacted" : "claimed"} this person on ${CHANNEL[p.channel] || p.channel}${p.state === "sent" ? " (" + when(p, true) + ")" : ""}.`);
      else if (out.outcome === "do_not_contact") show("stop", "Do not contact", "This person asked not to be contacted.");
      else if (out.outcome === "possible_match") {
        const list = el("ul", {}, ...out.matches.map((m) => el("li", {}, matchLine(m),
          el("div", { class: "row" }, el("button", { class: "ghost", type: "button", text: "Same person", "aria-label": "Same person as record " + m.person_id, onclick: () => claim({ same_as: m.person_id }) })))));
        show("ask", "Possible match. Nothing reserved yet.", "Someone who looks like this person is already in the registry, but nothing proves it's them. Look, then decide:", [list,
          el("div", { class: "row" }, el("button", { class: "ghost", type: "button", text: "None of these: a different person", onclick: () => claim({ override_weak: true }) }))]);
      }
    }, "Couldn't claim");
    state.sig = null; refresh();
  }
  $("knock").addEventListener("submit", (ev) => { ev.preventDefault(); claim(); });
  $("knock").addEventListener("reset", () => { $("result").hidden = true; say($("knock-msg"), ""); });
  $("btn-check").addEventListener("click", () => {
    const f = form();
    if (!filled(f)) return;
    asking(async () => {
      const out = await api("/api/check", { identifiers: f.identifiers });
      const lines = out.matches.filter((m) => m.state !== "free").map((m) => el("li", { text: matchLine(m) }));
      const list = lines.length ? [el("ul", {}, ...lines)] : [];
      const note = " Checking reserves nothing: press Claim before you contact them." + ignored(out);
      if (out.verdict === "free") show("note", "Free", "Nobody has claimed or contacted this person." + note);
      else if (out.verdict === "yours") show("ask", "Yours", "You already hold this person, and no message is recorded.", list);
      else if (out.verdict === "already_contacted") show("stop", "Already contacted", "You've already messaged this person.", list);
      else if (out.verdict === "taken") show("stop", "Taken", "A teammate holds or has contacted this person.", list);
      else if (out.verdict === "do_not_contact") show("stop", "Do not contact", "This person asked not to be contacted.");
      else show("ask", "Possible match", "Someone who looks like this person is in the registry, but nothing proves it's them." + note, list);
    }, "Couldn't check");
  });

  identify();
  const tick = () => {
    if (document.hidden) return;
    if (state.down) identify();                    // the first load failed, or the network went: keep trying
    else if (ready()) refresh(true);
  };
  setInterval(tick, 4000);
  document.addEventListener("visibilitychange", tick);          // back on this tab: don't show a stale list for four seconds
})();
