// The dashboard is one more client of the registry API. It decides nothing: every claim is settled by the server.
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const state = { auth: "open", me: null, project: null, projects: [], filter: "all", q: "", page: 0, busy: false, turn: 0, loading: 0,
    entering: 0, drawn: 0, acting: new Set(), skew: 0, gone: null, answer: null, ticks: 0, doubles: 0 };
  const CHANNEL = { email: "Email", linkedin: "LinkedIn", x: "X", other: "Other" };
  const REPLY = { none: "No reply", replied: "Replied", signed_up: "Signed up" };        // of somebody already contacted
  const STATE = { claimed: "Claimed", sent: "Contacted", do_not_contact: "Do not contact", free: "Free", expired: "Claim expired" };
  const PAGE = 25;                      // people shown at a time
  const PROJECT = "oneknock.project", SEEN = "oneknock.seen", DOUBLES = "oneknock.doubles.";
  // The server's rule for a name typed in open mode. Checked here too, so the reason can be given.
  const NAME = /^[A-Za-z0-9](?:[A-Za-z0-9 ._-]{0,39}|[A-Za-z0-9._%+'-]*@[A-Za-z0-9.-]{1,190})$/;
  const SENDABLE = /^[\x21-\x7e]+$/;   // what a token can be made of
  const now = () => Date.now() + state.skew;       // the server's clock, as near as its answers tell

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
    // Both are this tab's own: a name set in another tab must not change who this one claims as.
    const token = sessionStorage.getItem("oneknock.token") || "", name = sessionStorage.getItem("oneknock.name") || "";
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
      const date = Date.parse(r.headers.get("Date") || "");
      if (date) state.skew = date - Date.now();
      if (opts.file && r.ok) data = await r.blob();
      else data = await r.json().catch((e) => { if (stop.signal.aborted) throw e; return null; });
    } catch {
      const e = new Error(stop.signal.aborted ? "The registry didn't answer in time. Check your connection and try again."
        : "Can't reach the registry. Check your connection and try again.");
      e.status = 0; throw e;
    } finally { clearTimeout(timer); }
    if (opts.file && r.ok) return { file: data, name: (/filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") || "") || [])[1] || "oneknock.csv" };
    if (data === null || typeof data !== "object") {
      if (r.ok) {       // a sign-in page or a proxy's own page in the way: never read as "nothing to say"
        const e = new Error("That answer didn't come from the registry. A sign-in page or a proxy may be in the way: reload the page.");
        e.status = 0; throw e;
      }
      data = {};
    }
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
  const here = () => (state.project ? state.project.id : null);
  function enable() {
    $("knock").querySelector(".primary").disabled = $("btn-check").disabled = !ready() || state.busy;
    $("btn-import").disabled = $("btn-export").disabled = $("btn-activity").disabled = !ready();
  }
  // The server said no, or nothing came back: the header pill says which.
  const trouble = (e) => conn(e.status ? e.message : "Can't reach the registry", "bad");

  // ---- who you are
  async function identify() {
    const input = $("who-input");
    try {
      const h = await api("/api/health");
      state.auth = h.auth; state.health = h;
    } catch (e) { trouble(e); state.down = true; return; }
    state.down = false;
    $("brand").setAttribute("href", state.health.hosted ? "/app" : "/");     // the logo must not lead out of the list
    if (state.auth === "email") {
      $("agree").hidden = !state.health.hosted;
      return enter();
    }
    $("who").hidden = false; screen("main");
    if (state.auth === "token") {
      $("who-label").textContent = "Your token";
      input.type = "password"; input.placeholder = "ok_…";
      input.value = sessionStorage.getItem("oneknock.token") || "";
    } else {
      $("who-label").textContent = "You are";
      input.type = "text"; input.placeholder = "your name";
      // a new tab starts with the name last used on this machine, and from then on keeps its own
      if (sessionStorage.getItem("oneknock.name") === null) sessionStorage.setItem("oneknock.name", localStorage.getItem("oneknock.name") || "");
      input.value = sessionStorage.getItem("oneknock.name");
    }
    const typed = input.value.trim();
    state.me = null;
    const sendable = typed && (state.auth === "token" ? SENDABLE : NAME).test(typed);
    if (sendable) {
      try { state.me = (await api("/api/me")).operator; } catch (e) {
        if (e.status !== 401) { trouble(e); state.down = !e.status; enable(); refresh(); return; }
      }
    }
    if (state.me) conn(state.auth === "token" ? "Signed in as " + state.me : "On this machine only, as " + state.me, "ok");
    else if (state.auth === "token") conn(typed ? "That token didn't work" : "Enter your operator token", "bad");
    else conn(typed ? "That name can't be used: 1 to 40 plain letters, digits, spaces, dots or dashes" : "Say who you are to start", "bad");
    enable();
    refresh();
  }

  // ---- email sign-in, projects, people and agents (state.auth === "email")
  const SCREENS = ["signin", "first", "main"];
  function screen(name) { for (const s of SCREENS) $(s).hidden = s !== name; $("ask").hidden = name !== "main"; }      // the claim form is on the door, the list beside it
  const seen = () => { try { return JSON.parse(localStorage.getItem(SEEN) || "[]"); } catch { return []; } };
  const closeDialogs = () => { for (const d of document.querySelectorAll("dialog[open]")) d.close(); };
  async function enter(pick) {
    let me, was = state.project;
    const turn = ++state.entering;
    try { me = await api("/api/me"); } catch (e) {
      if (turn !== state.entering) return;
      if (e.status !== 401) {           // nothing is known to have changed: what is on screen stays, and we keep trying
        trouble(e); state.down = !e.status; return;
      }
      state.down = false; state.me = null; state.project = null; state.listed = ""; $("account").hidden = true;
      conn("Signed out", "");
      clearForm(); notice("");
      screen("signin"); closeDialogs();
      if ($("f-code").hidden && waiting()) codeStep(waiting(), true);       // a reload, or the link in the email
      return;
    }
    if (turn !== state.entering) return;            // a later question about who we are is already on its way
    state.down = false;
    if (state.me && me.operator !== state.me) {     // somebody else signed in to this browser, in another tab
      clearForm(); closeDialogs(); was = null; state.project = null;
      notice(`This browser is now signed in as ${me.operator}.`);
    }
    state.me = me.operator; state.projects = me.projects; state.plan = me.plan;
    // This tab's own project comes first. Another tab switching projects must not move this one under its user.
    const want = pick || (was && was.id) || sessionStorage.getItem(PROJECT) || localStorage.getItem(PROJECT);
    state.project = me.projects.find((p) => p.id === want) || me.projects[0] || null;
    const moved = was && (!state.project || state.project.id !== (pick || was.id));
    if (moved) {                        // deleted, or taken out of it, while this page was open
      clearForm(); closeDialogs();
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
    const listed = JSON.stringify(me.projects);         // drawn again only when it changed: an open menu is left alone
    if (listed !== state.listed) {
      state.listed = listed;
      $("project").replaceChildren(...me.projects.map((p) => el("option", { value: p.id, text: p.name + (p.role === "owner" ? "" : ", run by " + p.owner) })),
        el("option", { value: "", text: "New project…" }));
    }
    if (state.project) $("project").value = state.project.id;
    $("account").hidden = false; $("project").hidden = $("btn-team").hidden = !state.project;
    conn("Signed in", "ok");
    screen(state.project ? "main" : "first");
    enable();
    if (!state.project) return;
    if (state.gone === state.project.id) {
      // Asked again, the server still lists this project, and its list still can't be read. Asking in a circle
      // would only hammer the server: say so and leave it to the next look in a few seconds.
      clearRows("This project's list can't be read on the server just now. If that doesn't pass, tell whoever runs it.");
      conn("This project's list can't be read", "bad");
      return;
    }
    refresh();
  }
  function onSubmit(form, box, fn) {
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault(); say(box, "");
      const b = form.querySelector("[type=submit]"); b.disabled = true;
      try { await fn(new FormData(form)); } catch (e) {
        say(box, e.message);
        box.scrollIntoView({ block: "nearest" });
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
        if (h.mail === "failing" && !$("f-code").hidden) {
          $("sent").replaceChildren("A code was asked for ", el("b", { text: email }), ".");
          say($("signin-msg"), "The email with your code could not be sent just now. Try again in a few minutes. If it keeps happening, tell whoever runs this server.");
        } else if (h.signups === "paused" && !$("f-code").hidden) {
          // said to everybody alike, so it gives nothing away about this address
          say($("signin-msg"), "A great many new sign-ups were asked for in the last hour, so new ones are paused for now. If you already have an account, your code is on its way. If you are new, try again in an hour.");
        }
      } catch { /* the next action will say the server can't be reached */ }
    }, 2500);
  });
  function backToEmail() {
    localStorage.removeItem(WAITING);
    $("f-code").reset(); $("f-code").hidden = true; $("f-email").hidden = false; say($("signin-msg"), "");
  }
  onSubmit($("f-code"), $("signin-msg"), async (f) => {
    await api("/auth/login", { email, code: f.get("code") });
    await enter();
    if (!state.me) await enter();       // the first look can be overtaken by the one a timer started
    if (state.me) { backToEmail(); $("f-email").reset(); return; }
    // The code was right and the server signed us in, yet the very next question was "who are you?"
    throw new Error("You were signed in, but this browser didn't keep the sign-in cookie. Allow cookies for this site, then ask for a new code.");
  });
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

  function clearRows(why) {
    state.sig = null; $("rows").replaceChildren(); $("pager").hidden = true; $("double").hidden = true; say($("list-msg"), "");
    for (const id of ["n-all", "n-mine", "n-claimed", "n-sent", "n-none", "n-replied", "n-signed", "n-dnc", "owners"]) $(id).textContent = "–";
    $("empty").hidden = !why; $("empty").textContent = why || "";
  }
  function clearForm() {
    $("knock").reset(); $("q").value = state.q = ""; state.page = 0; say($("knock-msg"), ""); clearRows("");
  }
  for (const b of document.querySelectorAll("[data-close]")) b.addEventListener("click", () => b.closest("dialog").close());
  const newProject = () => { $("f-project").reset(); say($("f-project").querySelector(".msg"), ""); if (!$("d-project").open) $("d-project").showModal(); };
  $("btn-first").addEventListener("click", newProject);
  $("project").addEventListener("change", (ev) => {
    if (!ev.target.value) { ev.target.value = state.project.id; newProject(); return; }
    const picked = state.projects.find((p) => p.id === ev.target.value);
    if (!picked) return;
    // The switch is made here and now, from what is already known. Waiting for the server first left a moment in
    // which the menu said one project and a claim went to the other.
    state.project = picked; state.gone = null;
    sessionStorage.setItem(PROJECT, picked.id); localStorage.setItem(PROJECT, picked.id);
    clearForm(); notice(""); enable(); refresh();
    enter(picked.id);                   // and then it is checked that we are still in it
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
      say($("team-msg"), "");            // what an earlier press said is not about this one
      try {
        await api(path, body); await (after || team)();
        if ($("d-team").open && !$("d-team").contains(document.activeElement)) $("h-team").focus();      // the button went with its row
      } catch (e) {
        say($("team-msg"), e.message);
        $("team-msg").scrollIntoView({ block: "nearest" });
      }
    } });
    $("members").replaceChildren(...m.members.map((p) => el("li", {}, el("span", { text: p.email + (p.email === state.me ? " (you)" : "") }),
      p.role === "owner" ? el("small", { text: "Owner" })
        : p.email === state.me ? act("Leave", "Leave this project? Your agents' tokens for it stop working.", "/api/members/remove", { email: p.email }, () => { $("d-team").close(); clearForm(); notice(""); state.project = null; return enter(); })
        : owner ? el("span", { class: "two" },
            act("Make owner", `Make ${p.email} the owner of this project?\n\nYou stay in it as a member. Only they will be able to add or remove people, or delete the project.`, "/api/members/owner", { email: p.email }, async () => {
              localStorage.setItem(SEEN, JSON.stringify([...seen(), state.project.id].slice(-50)));        // they know whose it is: they just chose
              await enter(state.project.id); await team();
            }),
            act("Remove", `Remove ${p.email} from this project? Their agents' tokens for it stop working. People they've claimed or contacted stay in the list.`, "/api/members/remove", { email: p.email })) : null)));
    $("f-member").hidden = $("danger").hidden = !owner;
    $("plan").hidden = !(owner && state.plan);
    $("plan").textContent = state.plan === "free" ? "You can own 1 project, with up to 3 people in it." : "You can own 20 projects, with up to 25 people in each.";
    $("tokens").replaceChildren(...(t.tokens.length ? t.tokens.map((k) => el("li", {}, el("span", { text: k.label }),
      act("Revoke", `Revoke "${k.label}"? The agent using it stops working right away.`, "/api/tokens/revoke", { id: k.id, label: k.label })))
      : [el("li", { class: "none", text: "No agents connected yet." })]));
  }
  $("btn-team").addEventListener("click", async () => {
    if ($("d-team").open) return;
    say($("team-msg"), ""); $("f-delete").reset(); $("danger").open = false; $("made").hidden = true; $("made-cmd").textContent = "";
    $("h-team").textContent = "People and agents in " + state.project.name;
    try { await team(); if (!$("d-team").open) $("d-team").showModal(); } catch (e) { trouble(e); if (e.status === 401 || e.status === 404) enter(); }
  });
  $("d-team").addEventListener("close", () => { $("made").hidden = true; $("made-cmd").textContent = ""; made = ""; });
  onSubmit($("f-member"), $("team-msg"), async (f) => { await api("/api/members", { email: f.get("email") }); $("f-member").reset(); await team(); });
  onSubmit($("f-delete"), $("team-msg"), async (f) => {
    await api("/api/projects/delete", { name: f.get("name").trim() });
    $("d-team").close(); clearForm(); notice(""); state.project = null; await enter();
  });
  let made = "";
  onSubmit($("f-token"), $("team-msg"), async (f) => {
    made = (await api("/api/tokens", { label: f.get("label") })).token;
    $("made-cmd").textContent = `claude mcp add --scope user --transport http oneknock ${location.origin}/mcp --header "Authorization: Bearer ${made}"`;
    $("made").hidden = false; $("f-token").reset(); await team(); $("made").scrollIntoView({ block: "nearest" });
  });
  const copy = (btn, text) => {
    const was = $(btn).textContent;     // read once: pressed twice, "Copied" must not become the button's name
    let back;
    $(btn).addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(text()); $(btn).textContent = "Copied"; } catch { $(btn).textContent = "Select it and copy by hand"; }
      clearTimeout(back); back = setTimeout(() => { $(btn).textContent = was; }, 1800);
    });
  };
  copy("copy-cmd", () => $("made-cmd").textContent); copy("copy-token", () => made);

  // ---- bringing in past outreach: the server reads the file, so the dashboard and the command line agree
  const COUNTS = [
    ["imported", "will be recorded as contacted", "recorded as contacted"],
    ["updated", "already yours: will be brought up to date", "already yours: brought up to date"],
    ["unchanged", "already in the list: nothing to change", "already in the list: nothing changed"],
    ["conflict", "already contacted by a teammate: left as they are", "already contacted by a teammate: left as they are"],
    ["review", "look like somebody already here: claim them one by one, so you can decide", "look like somebody already here: claim them one by one, so you can decide"],
    ["do_not_contact", "asked not to be contacted: nobody will be able to claim them", "asked not to be contacted: nobody can claim them"],
    ["invalid", "can't be used", "couldn't be used"],
  ];
  let picked = null;
  function importForm() {
    picked = null; $("f-import").reset(); say($("f-import").querySelector(".msg"), ""); say($("import-msg"), "");
    $("f-import").hidden = false; $("import-out").hidden = true;
  }
  // The wrong file, or a file read the wrong way: for an hour the whole import can be taken back. They are listed
  // in the import dialog each time it opens, so the way back is still there after the dialog was closed.
  async function recentImports(keep) {
    const project = here();
    if (!keep) { say($("import-recent-done"), ""); say($("import-recent-msg"), ""); }
    let list = [];
    try { list = (await api("/api/imports", null, { project })).imports || []; } catch { /* the list itself says what is wrong */ }
    if (project !== here()) return;
    const clock = (s) => new Date(s).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
    $("import-recent-list").replaceChildren(...list.map((it) => {
      const b = el("button", { class: "quiet", type: "button", text: "Take back" });
      b.addEventListener("click", () => takeBack(it, project, b));
      return el("li", {}, el("span", { text: `${clock(it.at)}: an import of ${it.rows} ${it.rows === 1 ? "row" : "rows"}` }),
        el("small", { text: "until " + clock(it.until) }), b);
    }));
    $("import-recent").hidden = !list.length && $("import-recent-done").hidden && $("import-recent-msg").hidden;
  }
  async function takeBack(it, project, button) {
    if (!confirm(`Take back the import of ${it.rows} ${it.rows === 1 ? "row" : "rows"}?\n\nEverybody it recorded goes back to how they were before it. Anybody something has happened to since stays as they are, and so does everybody on do not contact.`)) return;
    button.disabled = true; say($("import-recent-done"), ""); say($("import-recent-msg"), "");
    try {
      const out = await api("/api/import/undo", { import_id: it.import_id }, { project, wait: 120000 });
      if (out.outcome === "undone") {
        const n = (k, one, many) => `${k} ${k === 1 ? one : many}`;
        say($("import-recent-done"), `Taken back. ${n(out.undone, "person is", "people are")} as they were before it.`
          + (out.left ? ` ${n(out.left, "person has", "people have")} had something recorded since, and stay as they are.` : ""));
        if (!$("import-out").hidden) importForm();          // what the dialog still showed as "Done" is no longer so
        $("import-recent-done").focus();
      } else say($("import-recent-msg"), out.outcome === "too_late" ? "An import can be taken back for an hour, and once. This one stays."
        : out.outcome === "not_yours" ? "This import was made by somebody else." : "That import isn't in this list.");
    } catch (e) {
      say($("import-recent-msg"), e.status ? e.message : "No answer came back, so it isn't known whether the import was taken back. Look at the list before you try again.");
    }
    state.sig = null; refresh(); recentImports(true);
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
    const mine = state.auth === "open" ? "" : " by you";       // on one machine without sign-in a file may name other owners
    const counts = COUNTS.filter(([k]) => n(k)).map(([k, will, did]) => el("li", {}, el("b", { text: String(n(k)) }), el("span", { text: (done ? did : will) + (k === "imported" ? mine : "") })));
    if (out.skipped.length) counts.push(el("li", {}, el("b", { text: String(out.skipped.length) }), el("span", { text: "not a sent message (queued, draft and the like): left out" })));
    $("import-counts").replaceChildren(...(counts.length ? counts : [el("li", { class: "none", text: "The file has no rows." })]));
    // How the file's own status words were read, so a wrong reading shows before anything is saved.
    const read = (how) => {
      const all = (out.statuses || []).filter((s) => s.read === how).sort((a, b) => b.rows - a.rows);
      return all.slice(0, 12).map((s) => `${s.status} (${s.rows})`).join(", ") + (all.length > 12 ? `, and ${all.length - 12} more` : "");
    };
    say($("import-status"), [read("sent") && "Statuses read as sent: " + read("sent") + ".",
      read("do not contact") && "Read as do not contact: " + read("do not contact") + ".",
      read("left out") && "Left out: " + read("left out") + "." + (done ? "" : " If one of these means the message went out, pick the file again and name it under “Statuses that also mean sent”.")].filter(Boolean).join(" "));
    // Which column was read as what: a column of addresses or of "sent: no" that went unread shows here, before
    // anything is saved.
    const cols = out.columns || [], unread = cols.filter((c) => !c.read).map((c) => c.name);
    say($("import-columns"), [cols.length && "Read: " + cols.filter((c) => c.read).map((c) => `${c.name} (${c.read})`).join(", ") + ".",
      unread.length && "Not read: " + unread.slice(0, 15).join(", ") + (unread.length > 15 ? `, and ${unread.length - 15} more` : "") + ".",
      out.name_only && `${out.name_only} ${out.name_only === 1 ? "row has" : "rows have"} a name but no address or profile. A name never blocks anybody: a teammate claiming that person by their address would be told they are free.`].filter(Boolean).join(" "));
    const told = out.rows.filter((r) => ["conflict", "review", "invalid"].includes(r.outcome) || (r.notes && r.notes.length));
    const spoken = (note) => note.replace(/^not usable and left out: (.+)$/, (_, keys) => "not usable, and left out: " + keys.split(", ").map((k) => FIELD[k] || k).join(", "));
    const line = (r) => el("li", {}, el("b", { text: "Line " + r.line + ": " }),
      [["conflict", "review", "invalid"].includes(r.outcome) ? (r.reason || r.outcome) : "", ...(r.notes || []).map(spoken)].filter(Boolean).join("; "));
    $("import-lines").replaceChildren(...told.slice(0, 50).map(line),
      ...(told.length > 50 ? [el("li", { text: `… and ${told.length - 50} more lines like these.` })] : []));
    const people = n("imported") + n("updated");
    $("btn-apply").hidden = done || !changes;
    $("btn-apply").textContent = people ? `Import ${people} ${people === 1 ? "person" : "people"}` : "Record the opt-outs";
    if (done) recentImports();
    $("btn-again").textContent = done ? "Import another file" : "Pick another file";
    $("f-import").hidden = true; $("import-out").hidden = false; $("import-title").focus();
  }
  $("btn-import").addEventListener("click", () => { importForm(); recentImports(); if (!$("d-import").open) $("d-import").showModal(); });
  $("btn-again").addEventListener("click", importForm);
  onSubmit($("f-import"), $("f-import").querySelector(".msg"), async (f) => {
    const file = f.get("file");
    if (!file || !file.size) throw new Error("That file is empty.");
    if (file.size > 1400000) throw new Error("That file is too big for the dashboard (1.4 MB at most). Split it in two, or use the command line.");
    const mine = picked = { project: here(), body: { file: await base64(file), channel: f.get("channel"), labels: f.get("labels") === "on",
      sent: (f.get("sent") || "").split(",").map((s) => s.trim()).filter(Boolean) } };
    const out = await api("/api/import/csv", { ...mine.body, apply: false }, { wait: 120000, project: mine.project });
    if (picked === mine) importResult(out);            // not if the dialog was closed and opened again meanwhile
  });
  $("btn-apply").addEventListener("click", async () => {
    const mine = picked;
    if (!mine) return;
    $("btn-apply").disabled = true; say($("import-msg"), "");
    try {
      const out = await api("/api/import/csv", { ...mine.body, apply: true }, { wait: 120000, project: mine.project });
      if (picked === mine) importResult(out);
      state.sig = null; refresh();
    } catch (e) {
      // A refusal means nothing was written. Silence doesn't: the server may have finished after we stopped waiting.
      say($("import-msg"), e.status ? e.message + " Nothing was imported." : "No answer came back, so it isn't known whether the import went through. Look at the list before you try again.");
      if (e.status === 401 && state.auth === "email") enter();
      state.sig = null; refresh();
    }
    $("btn-apply").disabled = false;
  });

  $("who").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const v = $("who-input").value.trim();
    if (state.auth === "token") sessionStorage.setItem("oneknock.token", v);
    else { sessionStorage.setItem("oneknock.name", v); localStorage.setItem("oneknock.name", v); }
    $("result").hidden = true; state.answer = null; state.sig = null;       // what the last person was told is not for the next one
    say($("list-msg"), "");
    identify();
  });

  // ---- the list
  function describe(p) {
    const hints = [...new Set(p.known_by.map((k) => k.hint || k.kind.replace("name_org", "name")))].join(", ");
    if (p.state === "do_not_contact") return { title: "Details erased", sub: "Only fingerprints are kept", erased: true };
    return { title: p.label || hints || "Record " + p.person_id, sub: p.label ? hints : "" };
  }
  // Everybody has a door of their own: always the same paint, with their record's number on it. That number is what
  // Recent activity and a "possible match" call them by.
  const paint = (id) => "p" + id % 12;
  const door = (p) => el("i", { class: `mini ${p.state} ${paint(p.person_id)}${p.person_id > 9999 ? " long" : ""}`, text: String(p.person_id), title: "Record " + p.person_id });
  const numbered = (text) => text.split(/(#\d+)/).map((t) => (/^#\d+$/.test(t) ? el("span", { class: "no " + paint(Number(t.slice(1))) }, el("span", { class: "sr", text: "#" }), t.slice(1)) : t));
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
  const canUndo = (p) => Boolean(state.me && p.owner === state.me && p.state === "sent" && p.undo_until && now() < Date.parse(p.undo_until));
  const DONE = {
    sent: (t) => `Recorded: you contacted ${t}. Pressed it on the wrong person? “Undo sent” is on their row for 15 minutes.`,
    release: (t) => `Released ${t}. Anybody can claim them now.`,
    renew: (t) => `${t} is yours again.`,
    unsend: (t) => `Taken back: ${t} is a claim of yours again, with no message recorded.`,
    reply: (t, p) => `Recorded: ${t}, ${REPLY[p.said].toLowerCase()}.`,
    suppress: () => "Marked do not contact. Their label and hints are erased, and nobody can claim them.",
  };
  async function act(kind, p, btn, project, more = {}) {
    // The row was drawn for one project. If another is open by now, its record numbers mean other people.
    if (here() !== project) { state.sig = null; refresh(); return; }
    // A press that lands just after the list was redrawn was aimed at what stood there before: the second half of a
    // double-click, or a click already on its way when a teammate's change moved the rows. It is not acted on, and
    // the person is told why, so they look again before pressing.
    if (Date.now() - state.drawn < 1000) {
      say($("list-msg"), "The list changed just as you pressed, so nothing was done. Check the row, then press again.");
      if (kind === "reply") { state.sig = null; refresh(); }          // the choice goes back to what is recorded
      return;
    }
    const key = project + ":" + p.person_id;
    if (state.acting.has(key)) return;                    // one press, one request, however the list is redrawn meanwhile
    const title = describe(p).title;
    if (kind === "suppress" && !confirm(`Mark “${title}” as do not contact?\n\nNobody on the team will be able to claim them again, and their label is erased. This can't be undone here.`)) return;
    if (kind === "release" && !confirm(p.owner === state.me ? `Release your claim on “${title}”?\n\nAnybody will be able to claim them, and to claim them again yourself you need their address or profile.`
      : `Release ${p.owner}'s claim on “${title}”?\n\nThey haven't recorded a message. Anybody will be able to claim this person.`)) return;
    state.acting.add(key);
    for (const b of btn ? btn.closest("td").querySelectorAll("button, select") : []) b.disabled = true;
    say($("list-msg"), "");
    try {
      const out = await api("/api/" + kind, { person_id: p.person_id, ...more }, { project });
      const o = out.outcome;
      if (here() !== project) return;                     // answered after a switch: it is about another list
      if (o === "do_not_contact") show("stop", "Do not contact", `“${title}” asked not to be contacted in the meantime. Don't write to them.`);
      else if (o === "too_late") show("stop", "Too late to undo", "A message can be taken back for 15 minutes after it is recorded. This one stays as it is.");
      else if (o === "already_contacted") show("stop", "Already contacted", `A message to “${title}” is already recorded.`);
      else if (["not_yours", "already_sent", "not_found", "not_contacted"].includes(o)) show("stop", "That didn't go through", "This record changed after the list was drawn, and it is no longer yours to change. The list has been refreshed.");
      else { $("result").hidden = true; state.answer = null; say($("list-msg"), (DONE[kind] || (() => "Done."))(title, { ...p, said: more.reply })); }
    } catch (e) { if (here() === project) show("stop", "That didn't go through", e.message); }
    finally { state.acting.delete(key); }
    state.sig = null; refresh();
  }
  function row(p) {
    const project = here();
    const d = describe(p), mine = Boolean(state.me && p.owner === state.me && ["claimed", "sent", "expired"].includes(p.state));
    const runs = state.project && state.project.role === "owner";        // whoever runs the project can free a stuck claim
    const busy = state.acting.has(project + ":" + p.person_id);
    const acts = el("td", { class: "acts", role: "cell" });
    const btn = (cls, text, kind) => {
      const b = el("button", { class: cls, type: "button", text, "aria-label": `${text}: ${d.title}`, "data-kind": kind, onclick: (ev) => act(kind, p, ev.currentTarget, project) });
      b.disabled = busy;
      return b;
    };
    if (mine && p.state === "claimed") acts.append(btn("primary", "Mark sent", "sent"), btn("ghost", "Release", "release"));
    if (mine && p.state === "expired") acts.append(btn("primary", "Claim again", "renew"), btn("ghost", "Mark sent", "sent"));
    if (canUndo(p)) acts.append(btn("ghost", "Undo sent", "unsend"));
    if (!mine && runs && p.state === "claimed") acts.append(btn("ghost", "Release", "release"));
    if (state.me && p.state === "sent") {               // anybody in the project may say what came of it
      const pick = el("select", { "aria-label": "What came of it: " + d.title, "data-kind": "reply", onchange: () => act("reply", p, pick, project, { reply: pick.value }) },
        ...Object.keys(REPLY).map((k) => el("option", { value: k, text: REPLY[k] })));
      pick.value = p.reply || "none"; pick.disabled = busy;
      acts.append(pick);
    }
    if (state.me && p.state !== "do_not_contact") acts.append(btn("quiet", "Said stop", "suppress"));
    const held = ["claimed", "sent", "expired"].includes(p.state) && p.owner;
    return el("tr", { class: mine && p.state !== "expired" ? "me" : "", role: "row", "data-id": String(p.person_id) },
      el("td", { class: "person" + (d.erased ? " erased" : ""), role: "cell" }, el("div", {}, door(p), el("span", {}, el("b", { text: d.title }), d.sub ? el("small", { text: d.sub }) : null))),
      el("td", { class: "status", role: "cell" }, el("span", { class: "pill " + p.state + (p.state === "sent" && p.reply ? " " + p.reply : ""), text: p.state === "sent" && REPLY[p.reply] || STATE[p.state] || p.state })),
      el("td", { class: "held", role: "cell" }, held ? el("b", { text: p.owner === state.me ? "You" : p.owner, title: p.owner }) : null,
        held ? el("small", { text: "on " + (CHANNEL[p.channel] || p.channel) }) : null),
      el("td", { class: "when", text: when(p), title: when(p, true), role: "cell" }), acts);
  }
  // Every row is made anew, so whoever was on a row's button with the keyboard is put back on that person's row,
  // or on the line that says what happened if the row is gone. Otherwise the next Tab would start at the top.
  function draw(list) {
    const at = document.activeElement, was = at && at.closest ? at.closest("#rows tr") : null;
    const keep = was ? [was.dataset.id, at.dataset.kind] : null;
    $("rows").replaceChildren(...list.map(row));
    state.drawn = Date.now();
    if (!keep) return;
    const again = [...$("rows").children].find((tr) => tr.dataset.id === keep[0]);
    const b = again && ([...again.querySelectorAll("button, select")].find((x) => x.dataset.kind === keep[1] && !x.disabled) || again.querySelector("button:not(:disabled)"));
    (b || $("list-msg")).focus({ preventScroll: true });
  }
  const listKey = () => [state.auth, state.me, here(), state.filter, state.q, state.page].join("\n");
  async function refresh(poll) {
    if (!ready()) {                                     // nobody is identified: nothing of the last person's stays up
      $("result").hidden = true; state.answer = null;
      clearRows(state.auth === "email" ? "" : (state.auth === "token" ? "Enter your token" : "Say who you are") + " (top right) to see the registry.");
      return;
    }
    if (poll && state.loading) return;                  // the last answer isn't in yet: asking again would only pile up
    const turn = ++state.turn, key = listKey();
    state.loading++;
    try {
      const ask = {};                                   // in the body: what is searched for can be somebody's address
      if (state.filter === "mine") ask.owner = state.me; else if (REPLY[state.filter]) ask.reply = state.filter; else if (state.filter !== "all") ask.state = state.filter;
      if (state.q) ask.q = state.q;
      ask.limit = PAGE; ask.offset = state.page * PAGE;
      const [people, st] = await Promise.all([api("/api/people", ask), api("/api/stats")]);
      if (turn !== state.turn || key !== listKey()) return;      // an older question's answer, or another project's
      state.gone = null;
      const last = Math.max(0, Math.ceil(people.total / PAGE) - 1), from = state.page * PAGE;
      if (state.page > last) { state.page = last; return refresh(); }        // the list got shorter meanwhile
      const sig = JSON.stringify([people.people, state.me, state.project && state.project.role, people.people.map(canUndo), [...state.acting]]);
      if (sig !== state.sig) { state.sig = sig; draw(people.people); }      // leave buttons alone when nothing changed
      recheck(people.people, people.total);
      $("empty").hidden = people.people.length > 0;
      $("empty").textContent = state.q ? "Nobody matches that search. A label is found by any part of it; an address, profile or handle only when typed in full." : state.filter === "all" ? "Nobody here yet." : "Nobody here.";
      $("pager").hidden = people.total <= PAGE;
      const range = `${from + 1} to ${from + people.people.length} of ${people.total}`;
      if ($("range").textContent !== range) $("range").textContent = range;          // said aloud only when it changes
      $("prev").disabled = state.page === 0; $("later").disabled = state.page === last;
      $("n-all").textContent = st.people; $("n-mine").textContent = st.mine === undefined ? "–" : st.mine;      // a server older than this page doesn't say
      $("n-claimed").textContent = st.states.claimed; $("n-sent").textContent = st.states.sent; $("n-dnc").textContent = st.states.do_not_contact;
      $("n-none").textContent = st.replies.none; $("n-replied").textContent = st.replies.replied; $("n-signed").textContent = st.replies.signed_up;
      const names = Object.keys(st.owners).sort();
      $("owners").replaceChildren(...(names.length ? names.map((n) => el("span", {}, el("strong", { text: n }), el("i", { text: `: ${st.owners[n].claimed} claimed, ${st.owners[n].sent} contacted` }))) : [el("i", { text: "No claims yet" })]));
      // Seen up to which one, not how many: one that was taken back with its import must not hide the next.
      state.doubles = st.double_last || 0;
      $("double").hidden = !(state.doubles > Number(localStorage.getItem(DOUBLES + (here() || "list")) || 0));
      $("double-text").textContent = st.double_holds ? `${st.double_holds === 1 ? "Once" : st.double_holds + " times"}, two people had each been told yes before the registry learned they meant one person. ` : "";
      conn(state.auth === "email" ? "Signed in" : state.auth === "token" ? "Signed in as " + state.me : "On this machine only, as " + state.me, "ok");
    } catch (e) {
      if (turn !== state.turn) return;
      if (state.auth === "email" && e.status === 401) enter();                  // signed out
      else if (state.auth === "email" && e.status === 404) {                    // removed from the project, or its list is gone
        const again = state.gone !== here();
        state.gone = here();
        if (again) enter(); else { clearRows(e.message); conn("This project's list can't be read", "bad"); }
      } else if (e.status === 401) { state.me = null; identify(); }
      else if (e.status) { clearRows(e.message); conn("Signed in", "ok"); }     // the server said no to this question: say what it said
      else conn("Can't reach the registry", "bad");
    } finally { state.loading--; }
  }
  $("tabs").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-f]"); if (!b) return;
    state.filter = b.dataset.f; state.page = 0;
    for (const t of $("tabs").children) t.setAttribute("aria-pressed", String(t === b));
    state.sig = null; say($("list-msg"), ""); refresh();
  });
  let typing; $("q").addEventListener("input", (ev) => { clearTimeout(typing); typing = setTimeout(() => { state.q = ev.target.value.trim(); state.page = 0; refresh(); }, 200); });
  for (const [id, by] of [["prev", -1], ["later", 1]]) $(id).addEventListener("click", async () => {
    state.page = Math.max(0, state.page + by); state.sig = null; say($("list-msg"), "");
    await refresh();
    $("tabs").scrollIntoView({ block: "nearest" });
  });

  // ---- the list as a file, and what has been happening in it
  $("btn-export").addEventListener("click", async () => {
    $("btn-export").disabled = true;
    try {
      const out = await api("/api/export", null, { file: true, wait: 120000 });
      const a = el("a", { href: URL.createObjectURL(out.file), download: out.name });
      document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    } catch (e) { show("stop", "Couldn't download the list", e.message); }
    enable();
  });
  function told(e) {
    const d = e.detail || {}, n = e.person_id ? "#" + e.person_id : "a person", on = d.channel ? " on " + (CHANNEL[d.channel] || d.channel) : "";
    const what = {
      "claim:granted": (d.renewed ? "renewed the claim on " : "claimed ") + n + on + (d.after ? `, after ${d.after}'s claim ran out` : ""),
      "claim:already_yours": "claimed " + n + " again",
      "claim:already_contacted": "asked for " + n + " again, after contacting them",
      "claim:taken": "asked for " + n + ": taken",
      "claim:do_not_contact": "asked for " + n + ": do not contact",
      "claim:possible_match": "asked for somebody who looks like " + n + ": nothing reserved",
      sent: "recorded a message to " + n + on,
      unsent: "took back the message recorded for " + n,
      reply: "recorded for " + n + ": " + (REPLY[d.reply] || d.reply || "").toLowerCase(),
      release: "released " + n + (d.held_by ? ", which " + d.held_by + " had claimed" : ""),
      suppress: "marked " + n + " do not contact",
      import: "imported " + (d.rows || 0) + " row(s) of past outreach",
      import_undone: "took an import back: " + (d.undone || 0) + (d.undone === 1 ? " person is" : " people are") + " as they were before it" + (d.left ? ", " + d.left + " stayed as they are" : ""),
      link: "said " + n + " and a look-alike are one person",
      merge: "showed that " + n + " and #" + d.absorbed + " are one person",
      double_hold: `${n}: ${d.kept} and ${d.lost} had both been told yes. ${d.lost} had ${d.lost_state === "sent" ? "contacted" : "claimed"} them${d.lost_channel ? " on " + (CHANNEL[d.lost_channel] || d.lost_channel) : ""}. ${d.kept} holds them now`,
    }[e.action] || e.action + " " + n;
    const at = new Date(e.at).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    const who = e.actor === state.me ? "You" : e.actor || "Somebody";
    return el("li", { class: e.action === "double_hold" ? "flag" : "" }, el("b", { text: at + "  " }), ...numbered(e.action === "double_hold" ? what.charAt(0).toUpperCase() + what.slice(1) : who + " " + what));
  }
  async function activity(only) {
    try {
      const out = await api("/api/events?limit=200" + (only ? "&action=" + only : ""));
      $("h-activity").textContent = only ? "Double holds" : "Recent activity";
      $("activity-sub").textContent = only ? "Each time two people had been told yes for one person, newest first. The numbers are the ones shown in the list."
        : "The latest 200 things done in this list, newest first. People are named by the number shown in the list.";
      $("events").replaceChildren(...(out.events.length ? out.events.map(told) : [el("li", { text: "Nothing has happened in this list yet." })]));
      if (!$("d-activity").open) $("d-activity").showModal();
    } catch (e) { show("stop", "Couldn't load the activity", e.message); }
  }
  $("btn-activity").addEventListener("click", () => activity());
  $("btn-double").addEventListener("click", () => activity("double_hold"));
  $("btn-double-ok").addEventListener("click", () => {       // seen: the banner comes back only if it happens again
    localStorage.setItem(DOUBLES + (here() || "list"), String(state.doubles)); $("double").hidden = true;
  });

  // ---- check and claim
  // `quiet`: for news that comes by itself. It is announced, but whoever is typing keeps the focus and their place.
  function show(kind, title, text, extra, quiet) {
    const box = $("result");
    state.answer = null;
    box.className = "result " + kind; box.hidden = false;
    box.setAttribute("role", kind === "stop" ? "alert" : "status");     // refusals and errors interrupt a screen reader
    box.replaceChildren(el("h3", { text: title }), el("p", { text }), ...(extra || []));
    if (quiet) return;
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
  // "Granted" is true only while they stay yours. When the list says otherwise, the answer still on screen is replaced
  // by what has changed: somebody may be about to write on the strength of it.
  function recheck(list, total) {
    const a = state.answer, p = a && list.find((x) => x.person_id === a.id);
    if (!a || (p && p.owner === state.me && p.state === "claimed")) return;
    // Not in the list at all: only the whole list can tell, and a claim just made is at the top of it.
    if (!p && (state.filter !== "all" || state.q || state.page || !(a.fresh || list.length === total))) return;
    if (p && p.owner === state.me && p.state === "sent") { $("result").hidden = true; state.answer = null; return; }     // recorded by you, in another tab or by your agent
    if (!p) return show("ask", "This has changed. Look before you write.", `${a.who}: this record was joined with another one, or taken back, since you claimed it. The list shows who holds them now.`, null, true);
    show("stop", "This has changed. Don't contact them.", `${a.who}: ` + (p.state === "do_not_contact" ? "somebody has recorded that they asked not to be contacted."
      : p.state === "expired" ? "your claim ran out. Claim them again first." : p.owner ? `${p.owner} ${p.state === "sent" ? "has contacted them" : "holds them now"}.`
        : "your claim was released. Claim them again first."), null, true);
  }
  function matchLine(m) {
    const d = describe(m), who = m.owner === state.me ? "you" : m.owner;
    const what = m.state === "do_not_contact" ? "do not contact" : m.state === "expired" ? `claimed by ${who}, and the claim ran out ${when(m, true).replace("ran out ", "on ")}`
      : `${m.state === "sent" ? "contacted" : "claimed"} by ${who} on ${CHANNEL[m.channel] || m.channel}`;
    return `#${m.person_id} ${d.title}: ${what}`;
  }
  function form() {
    const f = new FormData($("knock")), ids = {};
    for (const k of ["email", "linkedin", "x", "name", "org"]) ids[k] = (f.get(k) || "").trim();
    return { identifiers: ids, channel: f.get("channel"), label: (f.get("label") || "").trim() || null };
  }
  // Who a question was about, in the asker's own words: every answer starts with it, so an answer still on screen
  // while the next person is typed in can't be taken for theirs.
  const about = (f) => f.identifiers.email || f.identifiers.linkedin || f.identifiers.x || [f.identifiers.name, f.identifiers.org].filter(Boolean).join(", ");
  const FIELD = { email: "the email address", linkedin: "the LinkedIn profile", x: "the X handle", "name+org": "the name (to match on, it takes a first and last name and an organisation)" };
  const ignored = (out) => (out.ignored && out.ignored.length ? ` Not usable, and left out: ${out.ignored.map((k) => FIELD[k] || k).join(", ")}.` : "");
  // An empty form is not sent. It used to wipe the answer still on screen ("Granted") with an error about nothing.
  function filled(f) {
    if (["email", "linkedin", "x", "name"].some((k) => f.identifiers[k])) { say($("knock-msg"), ""); return true; }
    say($("knock-msg"), "Enter an email address, a LinkedIn profile or an X handle first.");
    return false;
  }
  $("knock").addEventListener("input", () => say($("knock-msg"), ""));
  // While a question is on its way, the last answer is off the screen and the buttons are off: an old "Granted" must
  // never be read as the answer to a new name. An answer that lands after a project switch or a sign-out belongs to
  // another list, and is not shown under this one.
  async function asking(fn, failed) {
    if (state.busy) return;
    const project = here(), me = state.me, current = () => here() === project && state.me === me;
    state.busy = true; $("result").hidden = true; state.answer = null; enable();
    try { await fn(project, current); } catch (e) {
      if (!current()) return;
      if (e.status === 400) show("ask", "Check what you typed", e.message);
      else show("stop", failed, e.message + (failed === "Couldn't claim" ? " Don't contact anyone until this works." : ""));
    } finally { state.busy = false; enable(); }
  }
  // `asked` is what a "possible match" question was asked with. Its buttons send exactly that: the form may hold
  // the next person by the time one of them is pressed.
  async function claim(extra, asked) {
    const f = asked || form();
    if (!asked && !filled(f)) return;
    await asking(async (project, current) => {
      const out = await api("/api/claim", { ...f, ...(extra || {}) }, { project });
      if (!current()) return;
      const p = out.person, who = about(f), on = (ch) => (ch === "other" ? "" : " on " + (CHANNEL[ch] || ch));
      if (["granted", "already_yours", "already_contacted"].includes(out.outcome)) {
        // Cleared, but only what is still as it was sent: somebody quick has typed the next person in already.
        const box = $("knock").elements;
        for (const k of ["email", "linkedin", "x", "name", "org"]) if (box[k].value.trim() === f.identifiers[k]) box[k].value = "";
        if ((box.label.value.trim() || null) === f.label) box.label.value = "";
      }
      const notes = (out.double_hold || []).map((d) => el("p", { class: "flag", text: `Before the registry learned these details belong to one person, ${d.lost === state.me ? d.kept : d.lost} had also been told yes. Talk to them before either of you writes.` }));
      if (out.lapsed) notes.push(el("p", { class: "flag", text: `${out.lapsed.owner} claimed them before you, and the claim ran out with no message recorded. If one may have gone anyway, ask before you write.` }));
      if (out.outcome === "granted") show("go", "Granted. They're yours.", `${who}: go ahead${on(p.channel)}, then press Mark sent in the list. Unused, the claim frees itself ${when(p, true).replace("until ", "on ")}.` + ignored(out), notes);
      else if (out.outcome === "already_yours") show("ask", "Already yours", `${who}: you claimed them${on(p.channel)}, and the claim now runs ${when(p, true)}. If you or your agent may already have written to them, check before writing again. Once a message is out, press Mark sent in the list.` + ignored(out), notes);
      else if (out.outcome === "already_contacted") show("stop", "You've already contacted them", `${who}: you messaged them${on(p.channel)} (${when(p, true)}). Don't send a first message again.`, notes);
      else if (out.outcome === "taken") show("stop", "Taken. Don't contact them.", `${who}: ${p.owner} ${p.state === "sent" ? "contacted" : "claimed"} them${on(p.channel)}${p.state === "sent" ? " (" + when(p, true) + ")" : ""}.`, notes);
      else if (out.outcome === "do_not_contact") show("stop", "Do not contact", `${who} asked not to be contacted.`, notes);
      else if (out.outcome === "possible_match") {
        const list = el("ul", {}, ...out.matches.map((m) => el("li", {}, el("span", {}, ...numbered(matchLine(m))),
          el("div", { class: "row" }, el("button", { class: "ghost", type: "button", text: "Same person", "aria-label": "Same person as record " + m.person_id, onclick: () => claim({ same_as: m.person_id }, f) })))));
        show("ask", "Possible match. Nothing reserved yet.", `Someone who looks like ${who} is already in the registry, but nothing proves it's them. Look, then decide:`, [list,
          el("div", { class: "row" }, el("button", { class: "ghost", type: "button", text: "None of these: a different person", onclick: () => claim({ override_weak: true }, f) }))]);
      }
      if (["granted", "already_yours"].includes(out.outcome)) state.answer = { id: p.person_id, who, fresh: out.outcome === "granted" };     // see recheck()
    }, "Couldn't claim");
    state.sig = null; refresh();
  }
  $("knock").addEventListener("submit", (ev) => { ev.preventDefault(); claim(); });
  $("knock").addEventListener("reset", () => { $("result").hidden = true; state.answer = null; say($("knock-msg"), ""); });
  $("btn-check").addEventListener("click", () => {
    const f = form();
    if (!filled(f)) return;
    asking(async (project, current) => {
      const out = await api("/api/check", { identifiers: f.identifiers }, { project });
      if (!current()) return;
      const who = about(f);
      const lines = out.matches.filter((m) => m.state !== "free").map((m) => el("li", {}, el("span", {}, ...numbered(matchLine(m)))));
      const list = lines.length ? [el("ul", {}, ...lines)] : [];
      const note = " Checking reserves nothing: press Claim before you contact them." + ignored(out);
      // A claim that ran out leaves the person free, but not unknown: somebody meant to write to them.
      const lapsed = out.matches.find((m) => m.state === "expired");
      if (out.verdict === "free" && lapsed) show("ask", "Free, after a claim that ran out", `${who}: ${lapsed.owner === state.me ? "you" : lapsed.owner} claimed them and let the claim run out, with no message recorded.${lapsed.owner === state.me ? "" : " If one may have gone anyway, ask before you write."}` + note, list);
      else if (out.verdict === "free") show("note", "Free", `${who}: nobody has claimed or contacted them.` + note);
      else if (out.verdict === "yours") show("ask", "Yours", `${who}: you already hold them, and no message is recorded.`, list);
      else if (out.verdict === "already_contacted") show("stop", "Already contacted", `${who}: you've already messaged them.`, list);
      else if (out.verdict === "taken") show("stop", "Taken", `${who}: a teammate holds or has contacted them.`, list);
      else if (out.verdict === "do_not_contact") show("stop", "Do not contact", `${who} asked not to be contacted.`);
      else show("ask", "Possible match", `Someone who looks like ${who} is in the registry, but nothing proves it's them.` + note, list);
    }, "Couldn't check");
  });

  identify();
  const tick = () => {
    if (document.hidden) return;
    state.ticks++;
    if (state.down) return identify();              // the first load failed, or the network went: keep trying
    if (state.auth === "email") {
      // Who is signed in here, and to what, can change behind this page: another tab signs in or out, an owner adds
      // you to a project or hands you theirs. Every third look asks again who we are.
      const again = state.ticks % 3 === 0;
      if (!state.me) { if (again && !$("f-code").hidden) enter(); return; }       // waiting for a code that another tab may have used
      if (!state.project || again) return enter();
    }
    if (ready()) refresh(true);
  };
  setInterval(tick, 4000);
  document.addEventListener("visibilitychange", tick);          // back on this tab: don't show a stale list for four seconds
})();
