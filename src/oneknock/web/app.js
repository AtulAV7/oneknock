// The dashboard is one more client of the registry API. It decides nothing: every claim is settled by the server.
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const state = { auth: "open", me: null, filter: "all", q: "", busy: false };
  const CHANNEL = { email: "Email", linkedin: "LinkedIn", x: "X", other: "Other" };
  const STATE = { claimed: "Claimed", sent: "Contacted", do_not_contact: "Do not contact", free: "Free", expired: "Claim expired" };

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
      state.auth = h.auth;
    } catch { conn("Can't reach the registry", "bad"); return; }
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
      conn(state.auth === "token" ? "Enter your operator token" : "Say who you are to start", "bad");
    }
    $("knock").querySelector(".primary").disabled = !state.me;
    $("btn-check").disabled = !state.me;
    refresh();
  }
  $("who").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const v = $("who-input").value.trim();
    if (state.auth === "token") sessionStorage.setItem("oneknock.token", v); else localStorage.setItem("oneknock.name", v);
    identify();
  });

  // ---- the list
  function describe(p) {
    const hints = p.known_by.map((k) => k.hint || k.kind.replace("name_org", "name")).join("  ·  ");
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
  async function act(kind, p) {
    if (kind === "suppress" && !confirm("Mark this person do not contact? Nobody on the team will be able to claim them again, and their label is erased. This can't be undone here.")) return;
    try {
      const out = await api("/api/" + kind, { person_id: p.person_id });
      if (out.outcome === "not_yours" || out.outcome === "already_sent") show("stop", "That didn't go through", "This record is no longer yours to change. The list has been refreshed.");
    } catch (e) { show("stop", "That didn't go through", e.message); }
    refresh();
  }
  function row(p) {
    const d = describe(p), mine = state.me && p.owner === state.me && (p.state === "claimed" || p.state === "sent");
    const acts = el("td", { class: "acts" });
    if (mine && p.state === "claimed") {
      acts.append(el("button", { class: "primary", type: "button", text: "Mark sent", onclick: () => act("sent", p) }),
                  el("button", { class: "ghost", type: "button", text: "Release", onclick: () => act("release", p) }));
    }
    if (state.me && p.state !== "do_not_contact") {
      acts.append(el("button", { class: "quiet", type: "button", text: "Said stop", onclick: () => act("suppress", p) }));
    }
    const held = p.state === "claimed" || p.state === "sent";
    return el("tr", { class: mine ? "me" : "" },
      el("td", { class: "person" + (d.erased ? " erased" : "") }, el("b", { text: d.title }), d.sub ? el("small", { text: d.sub }) : null),
      el("td", {}, el("span", { class: "pill " + p.state, text: STATE[p.state] || p.state })),
      el("td", { class: "held" }, held ? el("b", { text: p.owner === state.me ? "You" : p.owner }) : null,
        held ? el("small", { text: "on " + (CHANNEL[p.channel] || p.channel) }) : null),
      el("td", { class: "when", text: when(p), title: when(p, true) }), acts);
  }
  async function refresh() {
    if (!state.me) { state.sig = null; $("rows").replaceChildren(); $("empty").hidden = false; $("empty").textContent = "Say who you are (top right) to see the registry."; return; }
    try {
      const qs = new URLSearchParams();
      if (state.filter === "mine") qs.set("owner", state.me); else if (state.filter !== "all") qs.set("state", state.filter);
      if (state.q) qs.set("q", state.q);
      const [people, st] = await Promise.all([api("/api/people?" + qs), api("/api/stats")]);
      const sig = JSON.stringify([people.people, state.me]);
      if (sig !== state.sig) { state.sig = sig; $("rows").replaceChildren(...people.people.map(row)); }   // leave buttons alone when nothing changed
      $("empty").hidden = people.people.length > 0;
      $("empty").textContent = state.q ? "Nobody matches that search." : "Nobody here yet.";
      $("n-claimed").textContent = st.states.claimed; $("n-sent").textContent = st.states.sent; $("n-dnc").textContent = st.states.do_not_contact;
      const names = Object.keys(st.owners).sort();
      $("owners").replaceChildren(...(names.length ? names.map((n) => el("span", {}, el("strong", { text: n }), el("i", { text: `  ${st.owners[n].claimed} claimed · ${st.owners[n].sent} contacted` }))) : [el("i", { text: "No claims yet" })]));
      const dbl = $("double");
      dbl.hidden = !st.double_holds;
      dbl.textContent = st.double_holds ? `${st.double_holds} person(s) had been cleared for two operators before the registry learned they were the same person. Check the event log.` : "";
      conn(state.auth === "token" ? "Signed in as " + state.me : "This machine only · " + state.me, "ok");
    } catch (e) {
      if (e.status === 401) { state.me = null; identify(); } else conn("Can't reach the registry", "bad");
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
    const r = box.getBoundingClientRect(), top = document.querySelector(".top").getBoundingClientRect().bottom;
    if (r.top < top + 8 || r.bottom > innerHeight - 8) {
      const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
      box.scrollIntoView({ block: r.height > innerHeight - top - 16 ? "start" : "nearest", behavior: calm ? "auto" : "smooth" });
    }
  }
  function matchLine(m) {
    const d = describe(m);
    const what = m.state === "do_not_contact" ? "do not contact" : `${m.state === "sent" ? "contacted" : "claimed"} by ${m.owner} on ${CHANNEL[m.channel] || m.channel}`;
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
  setInterval(() => { if (!document.hidden && state.me) refresh(); }, 4000);
})();
