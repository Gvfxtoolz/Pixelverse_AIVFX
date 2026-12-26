"use strict";
/* PixelVerse Studio UI. No framework, no build step. Data is only ever put into the page with textContent. */
const Q = new URLSearchParams(location.search);
const T = Q.get("t") || sessionStorage.getItem("pvt") || "";
try { sessionStorage.setItem("pvt", T); } catch (e) {}
const $ = (s, r = document) => r.querySelector(s);
function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") e.className = v; else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "value") e.value = v; else if (k === "checked") e.checked = !!v; else e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat(9)) if (c != null && c !== false) e.append(c.nodeType ? c : document.createTextNode(String(c)));
  return e;
}
async function api(path, body) {
  // no-store: otherwise the browser holds a repeat request until the first is answered, and the page stays locked for both
  const r = await fetch(path, { cache: "no-store", method: body === undefined ? "GET" : "POST", headers: { "X-PV-Token": T, "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  let j = {}; try { j = await r.json(); } catch (e) {}
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
const mediaUrl = (shot, rel, sha) => `/media/${encodeURIComponent(shot)}/${rel.split("/").map(encodeURIComponent).join("/")}?t=${encodeURIComponent(T)}&v=${(sha || "").slice(0, 12)}`;
function toast(msg, bad) { const t = h("div", { class: "toast" + (bad ? " err" : "") }, msg); $("#toasts").append(t); setTimeout(() => t.remove(), bad ? 9000 : 4500); }
async function guard(fn) { try { return await fn(); } catch (e) { toast(e.message, true); } }
const badge = (s, label) => h("span", { class: "badge " + s }, label || String(s).replace(/_/g, " "));
const ago = iso => { if (!iso) return ""; const s = (Date.now() - Date.parse(iso)) / 1000; return s < 60 ? "just now" : s < 3600 ? Math.round(s / 60) + " min ago" : s < 86400 ? Math.round(s / 3600) + " h ago" : Math.round(s / 86400) + " d ago"; };
const hasPicker = () => window.pywebview && window.pywebview.api && window.pywebview.api.pick_file;
async function pick(kind) { try { return hasPicker() ? await window.pywebview.api.pick_file(kind) : null; } catch (e) { return null; } }

function modal(title, body, buttons) {
  const m = $("#modal"); m.innerHTML = ""; m.hidden = false;
  const close = () => { m.hidden = true; m.innerHTML = ""; };
  m.append(h("div", { class: "dlg" }, h("h3", {}, title), body, h("div", { class: "row", style: "margin-top:14px;justify-content:flex-end" },
    ...(buttons || [{ label: "Close" }]).map(b => h("button", { class: b.cls || "", onclick: async () => { if (b.fn) { const r = await guard(() => b.fn()); if (r === false) return; } close(); } }, b.label)))));
  return close;
}
function pathField(id, placeholder, kind, value) {
  const i = h("input", { type: "text", id, placeholder, class: "full", value: value || "" });
  return h("div", { class: "row", style: "flex-wrap:nowrap" }, i, hasPicker() ? h("button", { onclick: async () => { const p = await pick(kind); if (p) i.value = p; } }, "Browse") : null);
}

/* ------------------------------------------------------------------ state shared by views */
let CUR = null, TIMER = null, SIG = "";
const keep = {};                                    // persistent nodes (videos, forms) so redraws never interrupt playback or typing
function persistent(key, make) { return keep[key] || (keep[key] = make()); }
function route() {
  const [, name = "home", arg] = location.hash.split("/");
  return { name, arg: arg && decodeURIComponent(arg) };
}
function go(hash) { location.hash = hash; }
let PAGE = "", SEQ = 0, LOADING = 0;
/* From the moment a page or version changes until its data is drawn, nothing on the old page can be used:
   its buttons would act on something other than what the title says. */
async function render(force) {
  if (!force && LOADING) return;                    // the 3-second refresh never overtakes a page change
  const r = route(), v = $("#view"), page = r.name + "|" + r.arg, seq = LOADING = ++SEQ;
  if (force || page !== PAGE) v.inert = true;
  document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("on", a.dataset.r === r.name || (a.dataset.r === "dashboard" && ["shot", "variants"].includes(r.name)) || (a.dataset.r === "sequences" && ["sequence", "review"].includes(r.name))));
  $("#section").textContent = r.arg || ({home:"Workspace", dashboard:"Shots", library:"Asset library"})[r.name] || r.name;
  if (page !== PAGE) { v.replaceChildren(h("p", { class: "dim", role: "status" }, "Loading…")); PAGE = page; }
  const fn = VIEWS[r.name] || VIEWS.home;
  const data = await fn.load(r.arg).catch(e => ({ __err: e.message }));
  if (seq !== SEQ) return;                          // a newer request owns the page
  LOADING = 0;
  if (r.name !== route().name || r.arg !== route().arg) return;
  v.inert = false;
  const sig = r.name + "|" + r.arg + "|" + JSON.stringify(data, (k, v) => (k === "events" || k === "now") ? undefined : v);
  if (!force && sig === SIG) return;
  SIG = sig;
  const top = v.scrollTop; v.innerHTML = "";
  if (data.__err) v.append(h("div", { class: "card" }, h("h3", {}, "Something went wrong"), h("p", { class: "err" }, data.__err)));
  else fn.draw(v, data, r.arg);
  v.scrollTop = top;
}
async function refreshChrome() {
  try {
    const o = await api("/api/overview");
    $("#ws").textContent = o.workspace; const q = o.jobs.queued + o.jobs.running; $("#qcount").textContent = q || "";
    CUR = o;
    $("#active").textContent = q ? q + " active jobs" : "Queue idle";
    $("#recent").replaceChildren(...o.shots.slice(-5).reverse().map(s =>
      h("a", {href:"#/shot/" + encodeURIComponent(s.shot)}, s.shot, h("small", {class:"dim"}, s.latest))));
  } catch (e) { $("#ws").textContent = "disconnected"; }
}
window.addEventListener("hashchange", () => { for (const [k, R] of Object.entries(keep)) if (k.startsWith("review|")) { R.leavePixels(); R.pause(); } SIG = ""; render(true); });
$("#newwin").onclick = () => { const url = location.origin + "/" + location.search + location.hash; if (window.pywebview && window.pywebview.api && window.pywebview.api.open_window) window.pywebview.api.open_window(location.hash || "#/home"); else window.open(url, "_blank", "width=1280,height=860"); };
async function tick() { await refreshChrome(); await render(false); }

const VIEWS = {};

function productionEditor(shot) {
  const fields = [["sequence", "Sequence", 32], ["artist", "Artist", 80],
    ["task", "Task", 100], ["due", "Due date (optional)", 10], ["note", "Work note (optional)", 1000]];
  const previous = shot.assignment;
  const controls = {};
  const body = h("div", {}, fields.map(([key, label, max]) => {
    const input = h(key === "note" ? "textarea" : "input", { class: "full", maxlength: max,
      type: key === "due" ? "date" : "text", value: key === "note" ? "" : previous?.[key] || "" });
    controls[key] = input;
    return h("label", {}, label, input);
  }));
  let pending = false;
  modal(shot.shot + " · " + shot.latest, body, [
    { label: "Cancel" }, { label: "Add log entry", cls: "pri", fn: async () => {
      if (pending) return false;
      pending = true;
      try {
        const data = Object.fromEntries(Object.entries(controls).map(([key, el]) => [key, el.value.trim()]));
        await api("/api/production", { ...data, action:"log", shot:shot.shot, version:shot.latest });
        await render(true);
      } catch (e) { toast(e.message, true); return false; }
      finally { pending = false; }
    } }
  ]);
}

async function manageRecords() {
  const request = (action, id) => api("/api/records", {action, id});
  const {backups} = await request("list");
  const picker = choice("Backup (UTC)", backups);
  const status = h("div", {role:"status", style:"overflow-wrap:anywhere"});
  const buttons = [];
  function actionButton(label, key) {
    const button = uiButton(label, async () => {
      for (const b of buttons) b.disabled = true;
      status.textContent = "Preparing local files…";
      try {
        const result = await request(key, picker.value);
        if (key === "backup") {
          picker.prepend(h("option",{value:result.id},result.id));
          picker.value = result.id;
        }
        const path = h("input",{class:"full",readonly:true,value:result.path,"aria-label":"Output path"});
        path.onfocus = () => path.select();
        status.replaceChildren(h("p",{},key === "recover" ? "Recovered a separate copy. The active database is unchanged." : "Saved locally."),path);
        if (result.counts) status.append(h("p",{class:"dim"},
          result.counts.briefs+" briefs · "+result.counts.activity+" artist updates · "+result.counts.shot_plans+" plans"));
      } catch(e) { status.textContent=e.message; }
      finally {
        for (const b of buttons) b.disabled = false;
        recover.disabled = !picker.value;
      }
    });
    buttons.push(button);
    return button;
  }
  const recover = actionButton("Recover a copy","recover");
  recover.disabled = !backups.length;
  modal("Production records",h("div",{},
    h("h3",{},"Excel report"),
    h("p",{class:"dim"},"Export shot status, the complete artist log, briefs and plan history. The workbook may contain confidential notes."),
    actionButton("Export Excel","excel"),
    h("h3",{style:"margin-top:20px"},"Production database"),
    h("p",{class:"dim"},"Backups contain project details, briefs, assignments and plans. Back up media, approval files and workspace settings separately."),
    actionButton("Create backup","backup"), h("label",{},"Saved backup · UTC"),
    h("div",{class:"row"},picker,recover),status));
}

VIEWS.production = {
  load: () => api("/api/production"),
  draw(v, { project, shots, history }) {
    const table = (headers, rows) => h("div", { class: "card", style: "overflow:auto" }, h("table", {},
      h("thead", {}, h("tr", {}, headers.map(t => h("th", {}, t)))),
      h("tbody", {}, rows.map(row => h("tr", {}, row.map(cell => h("td", { style: "overflow-wrap:anywhere" }, cell || "—")))))));
    const button = (label, onclick) => h("button", { onclick, class: "sm" }, label);
    v.append(h("div", { class: "row sp" }, h("h1", {}, project ? project.code + " · " + project.name : "Production"),
      h("div",{class:"row"},uiButton("Reports & backups", manageRecords),
        uiButton(project ? "Project setup" : "Set up project", projectWizard,"pri"))));
    if (!project) {
      v.append(h("p", { class: "sub" }, "Name this workspace to start assigning its existing shots and recording artist updates."));
      return;
    }
    v.append(h("div", { class: "grid g3" }, [["Shots", shots.length], ["Unassigned", shots.filter(s => !s.assignment).length],
      ["Released for final", shots.filter(s => s.released).length]].map(([name, count]) =>
      h("div", { class: "card" }, h("span", { class: "dim" }, name), h("h2", {}, String(count))))),
      h("div", { class: "row sp" }, h("h2", {}, "Shot assignments"), button("+ New shot", newShotDialog)));
    if (!shots.length) v.append(h("p", { class: "dim" }, "Create your first shot to assign an artist."));
    else v.append(table(["Shot", "Sequence", "Artist", "Task", "Due", "Scene", "Look", "Update"], shots.map(s => {
      const a = s.assignment || {};
      return [button(s.shot + " · " + s.latest, () => go("#/shot/" + s.shot)), a.sequence, a.artist, a.task, a.due,
        badge(s.scene), badge(s.look), button(s.assignment ? "Log work" : "Assign", () => productionEditor(s))];
    })));
    v.append(h("h2", {}, "Artist log"));
    if (history.length) v.append(h("p", { class: "dim" }, "Latest 100 updates"), table(
      ["Recorded", "Shot", "Artist", "Task", "Note"], history.map(x =>
        [new Date(x.recorded).toLocaleString(), x.sequence + " / " + x.shot + " · " + x.version, x.artist, x.task, x.note])));
    else v.append(h("p", { class: "dim" }, "Assignments and work notes will appear here."));
  }
};

/* ------------------------------------------------------------------ reels, sequences and rough edit intake */
const NAME_KEY = "pv_by";
function nameField() {
  let value = ""; try { value = localStorage.getItem(NAME_KEY) || ""; } catch (e) {}
  const el = h("input", { type: "text", class: "full", maxlength: 80, placeholder: "your name", value, "aria-label": "Your name" });
  return { el, get: () => { const v = el.value.trim(); if (!v) throw new Error("enter your name first"); try { localStorage.setItem(NAME_KEY, v); } catch (e) {} return v; } };
}
function treatmentField(kinds, value, inherited) {
  const own = inherited ? h("input", { type: "checkbox", checked: value === null }) : null;
  const boxes = Object.entries(kinds).map(([k, label]) => [k, label, h("input", { type: "checkbox", checked: ((value === null ? inherited : value) || []).includes(k) })]);
  const sync = () => boxes.forEach(([, , b]) => { b.disabled = !!own && own.checked; });
  if (own) own.onchange = sync;
  sync();
  return { el: h("div", { class: "seg" }, own ? h("label", {}, own, "As set for the sequence") : null, boxes.map(([, label, b]) => h("label", {}, b, label))),
    get: () => own && own.checked ? null : boxes.filter(([, , b]) => b.checked).map(([k]) => k) };
}
const kindNames = (kinds, list) => list.map(k => kinds[k]).join(", ") || "No treatment chosen";
/* Every change names the version of the sequence that was on screen, and returns the new one. After a refusal that
   version is not updated: a dialog that shows old text stays refused until it is opened again. */
async function changeSequence(q, action, body = {}) {
  try { await api("/api/sequences", { action, id: q.id, rev: q.rev, ...body }); }
  catch (e) { if (e.message.includes("changed elsewhere")) render(true); throw e; }
  const next = await api("/api/sequence?id=" + encodeURIComponent(q.id));
  await render(true);
  return next;
}
const changeFilm = async (action, body) => { await api("/api/sequences", { action, ...body }); await render(true); };
/* A small form: fields are [key, label, element or {el, get}]. The dialog stays open when something is refused. */
function askFor(title, intro, fields, label, fn) {
  modal(title, h("div", {}, intro ? h("p", { class: "dim" }, intro) : null, fields.map(([, name, c]) => [h("label", {}, name), c.el || c])),
    [{ label: "Cancel" }, { label, cls: "pri", fn: async () => {
      try { await fn(Object.fromEntries(fields.map(([key, , c]) => [key, c.get ? c.get() : c.value.trim()]))); } catch (e) { toast(e.message, true); return false; }
    } }]);
}
const line = (value = "", limit = 100, placeholder = "") => h("input", { type: "text", class: "full", maxlength: limit, value, placeholder });
const area = (value, limit) => h("textarea", { rows: 2, maxlength: limit, value });
const pathOf = (id, placeholder, kind) => { const el = pathField(id, placeholder, kind); return { el, get: () => find1(el).value.trim() }; };
const find1 = el => el.tag === "input" || el.tagName === "INPUT" ? el : [...el.children].map(find1).find(Boolean);
const frameUrl = (q, e, n) => `/sequence-frame/${encodeURIComponent(q.id)}/${e.id}/${n}?t=${encodeURIComponent(T)}`;
const middle = r => Math.floor((r.start + r.end - 1) / 2);

VIEWS.sequences = {
  async load() {
    const [film, jobs] = await Promise.all([api("/api/sequences"), api("/api/jobs")]);
    return { ...film, busy: jobs.filter(j => ["queued", "running"].includes(j.status)).map(j => j.title) };
  },
  draw(v, { reels, treatments, busy = [] }) {
    v.append(h("div", { class: "row sp" }, h("div", {}, h("h1", {}, "Reels and sequences"), h("p", { class: "sub" }, "Take in a rough edit for each sequence, confirm its shots, then link them to Studio shots.")),
      uiButton("+ New reel", () => { const name = line("", 60, "Reel 1"); askFor("New reel", null, [["name", "Reel name", name]], "Add reel", b => changeFilm("reel_add", b)); }, "pri")));
    if (!reels.length) { v.append(h("div", { class: "empty" }, h("h3", {}, "No reels yet"), h("p", {}, "Shots that are not in a sequence keep working as before."))); return; }
    reels.forEach((r, i) => {
      const add = () => {
        const kinds = treatmentField(treatments, []);
        askFor("New sequence in " + r.name, null, [["id", "Code (letters, digits, - and _; cannot be changed later)", line("", 24, "SQ010")], ["name", "Name", line("", 100, "Science lab")],
          ["treatments", "Treatment", kinds], ["by", "Your name", nameField()]], "Add sequence", b => changeFilm("sequence_add", { reel: r.id, ...b }));
      };
      v.append(h("div", { class: "card", style: "margin-bottom:14px;overflow:auto" }, h("div", { class: "row sp" }, h("h3", {}, r.name), h("div", { class: "row" },
        h("button", { class: "sm", disabled: !i, "aria-label": "Move " + r.name + " up", onclick: () => guard(() => changeFilm("reel_move", { reel: r.id, step: -1 })) }, "↑"),
        h("button", { class: "sm", disabled: i === reels.length - 1, "aria-label": "Move " + r.name + " down", onclick: () => guard(() => changeFilm("reel_move", { reel: r.id, step: 1 })) }, "↓"),
        uiButton("Rename", () => askFor("Rename reel", null, [["name", "Reel name", line(r.name, 60)]], "Save", b => changeFilm("reel_rename", { reel: r.id, ...b })), "sm"),
        r.sequences.length ? null : uiButton("Remove", () => changeFilm("reel_remove", { reel: r.id }), "sm"), uiButton("+ New sequence", add, "sm"))),
        !r.sequences.length ? h("p", { class: "dim" }, "No sequences in this reel.") : h("table", {}, h("thead", {}, h("tr", {}, ["Sequence", "Treatment", "Shots", "State", "Order"].map(t => h("th", {}, t)))),
          h("tbody", {}, r.sequences.map((s, n) => h("tr", {}, h("td", {}, s.broken ? s.id : h("a", { href: "#/sequence/" + encodeURIComponent(s.id), style: "color:inherit" }, s.id + (s.name ? " · " + s.name : ""))),
            s.broken ? h("td", { colspan: 3, class: "err" }, s.name) : [h("td", {}, kindNames(treatments, s.treatments)), h("td", {}, s.shots),
              h("td", {}, h("div", { class: "row" }, s.intake ? badge("awaiting_review", intakeText(s.intake, busy.some(t => t.endsWith(`  ${s.id} ${s.intake.id}`)))) : null, s.unconfirmed ? badge("awaiting_review", s.unconfirmed + " without a confirmed frame range") : null,
                s.to_review ? badge("reopened", s.to_review + " with changes to review") : null, s.omitted ? badge("missing", s.omitted + " no longer in the edit") : null,
                s.shots && !s.intake && !s.unconfirmed && !s.to_review && !s.omitted ? badge("ready", "shots confirmed") : null, !s.shots && !s.intake ? h("span", { class: "dim" }, "no edit yet") : null))],
            h("td", {}, h("div", { class: "row" }, h("button", { class: "sm", disabled: !n, "aria-label": "Move " + s.id + " up", onclick: () => guard(() => changeFilm("sequence_move", { id: s.id, step: -1 })) }, "↑"),
              h("button", { class: "sm", disabled: n === r.sequences.length - 1, "aria-label": "Move " + s.id + " down", onclick: () => guard(() => changeFilm("sequence_move", { id: s.id, step: 1 })) }, "↓")))))))));
    });
  }
};
const intakeText = (i, busy) => i.status === "reading" ? (busy ? "reading the edit" : "the edit has not been read") : i.status === "failed" ? "the edit could not be read" : i.left ? `${i.left} of ${i.rows} rows to confirm` : "edit ready to apply";

VIEWS.sequence = {
  async load(id) { const [q, jobs, attempts] = await Promise.all([api("/api/sequence?id=" + encodeURIComponent(id)), api("/api/jobs"), api("/api/attempts?sequence=" + encodeURIComponent(id))]);
    return { q, attempts, busy: jobs.filter(j => ["queued", "running"].includes(j.status) && j.title.includes("  " + id + " ")).map(j => j.title) }; },
  draw(v, { q, busy, attempts }) {
    const settings = () => {
      const reel = h("select", { class: "full" }, q.reels.map(r => h("option", { value: r.id, selected: r.id === q.reel }, r.name))); reel.value = q.reel;
      askFor(q.id + " settings", "Changing the treatment reopens every shot that uses the sequence's treatment.", [["name", "Name", line(q.name)], ["reel", "Reel", reel],
        ["treatments", "Treatment", treatmentField(q.kinds, q.treatments)], ["by", "Your name", nameField()]], "Save", b => changeSequence(q, "sequence_settings", b));
    };
    const edit = () => askFor(q.active ? "Take in a newer edit" : "Take in a rough edit",
      "The movie stays where it is. Studio reads it once and makes a silent review copy in this workspace. Nothing is uploaded.",
      [["path", "Rough edit movie", pathOf("sq-edit", "D:/editorial/SQ010_v001.mov", "movie")], ["by", "Your name", nameField()]], "Read edit", b => changeSequence(q, "edit_add", b));
    v.append(h("div", { class: "row sp" }, h("div", {}, h("h1", {}, q.id, q.name ? " · " + q.name : ""), h("p", { class: "sub" }, kindNames(q.kinds, q.treatments))),
      h("div", { class: "row" }, h("button", { onclick: () => go("#/sequences") }, "← All sequences"), q.shots.length ? uiButton("Before / after", () => go("#/review/" + encodeURIComponent(q.id))) : null, uiButton("Settings", settings), q.intake ? null : uiButton(q.active ? "Take in a newer edit" : "Take in a rough edit", edit, "pri"))));
    if (q.intake) v.append(intakeCard(q, q.intake, busy.filter(t => t.endsWith(" " + q.intake.id))));
    v.append(shotsCard(q, busy));
    if (attempts) v.append(h("div", { class: "card", style: "margin-top:14px;overflow:auto" }, h("h3", {}, "Attempts"), !Object.keys(attempts.shots).length ? h("p", { class: "dim" }, "No AI look or final render was asked for while its shot was in this sequence.") : [totalsText(attempts.totals),
      h("table", {}, h("thead", {}, h("tr", {}, ["Shot", "Attempts", "After the first round", "Time on this computer", "Without a result", "Waiting for other services"].map(t => h("th", {}, t)))), h("tbody", {}, Object.entries(attempts.shots).map(([s, t]) => h("tr", {},
        h("td", {}, h("a", { href: "#/variants/" + encodeURIComponent(s), style: "color:inherit" }, s)), h("td", {}, t.attempts), h("td", {}, t.later), h("td", {}, minutes(t.gpu_minutes)), h("td", {}, minutes(t.wasted_minutes)), h("td", {}, minutes(t.other_minutes))))))]));
    if (q.edits.length) v.append(h("details", { class: "brief" }, h("summary", {}, "Edits"), q.edits.map(e => h("p", {}, badge(e.status === "active" ? "approved" : "", e.status === "active" ? "in use" : e.status), ` ${e.id} · ${e.path}`,
      e.frames ? ` · ${e.frames} frames` : "", h("span", { class: "dim" }, ` · ${e.by}, ${new Date(e.time).toLocaleString()}`)))));
    v.append(h("details", { class: "brief" }, h("summary", {}, "History"), q.history.map(x => h("p", {}, h("span", { class: "dim" }, new Date(x.time).toLocaleString() + (x.by ? " · " + x.by : "")), " ", x.msg))));
  }
};

function intakeCard(q, e, busy) {
  const named = (action, body) => changeSequence(q, action, body);
  const discard = () => askFor("Discard " + e.id + "?", "The rows typed for this edit are no longer used. The movie and the current shots are not touched.", [["by", "Your name", nameField()]], "Discard edit", b => named("edit_discard", { edit: e.id, ...b }));
  const card = (...kids) => h("div", { class: "card", style: "margin-bottom:14px;overflow:auto" }, h("div", { class: "row sp" }, h("h3", {}, `Intake ${e.id} · ${e.path.split(/[\\/]/).pop()}`), uiButton("Discard", discard, "sm")), ...kids);
  if (e.status === "reading") return card(h("p", {}, busy.length ? "Reading the movie: making a review copy and looking for cuts." : "The movie has not been read. The job was stopped or is about to start."),
    h("a", { href: "#/queue" }, "Open queue"), " ", busy.length ? null : uiButton("Read again", () => named("edit_retry", { edit: e.id }), "sm"));
  if (e.status === "failed") return card(h("p", { class: "err" }, e.error), uiButton("Try again", () => named("edit_retry", { edit: e.id })));
  const left = e.rows.filter(r => r.status === "draft"), untouched = left.length === e.rows.length;
  const open = r => rowDialog(q, e, r);
  const tools = h("div", { class: "row", style: "margin:10px 0" },
    left.length ? h("button", { class: "pri", onclick: () => open(left[0]) }, untouched ? "Start confirming" : "Continue confirming") : null,
    uiButton("Add shot list (CSV)", () => askFor("Add a shot list", "Save the spreadsheet as CSV with a heading row. It needs a Shot column. Description, Requirement and Frames are used if they are there. Excel files are not read directly.",
      [["path", "Shot list", pathOf("sq-list", "D:/editorial/SQ010_shots.csv", "list")], ["by", "Your name", nameField()]], "Read list", b => named("list_add", { edit: e.id, ...b }))),
    h("button", { disabled: !untouched, onclick: () => askFor("Use an edit list for the cuts", "CMX 3600 EDL only. XML, AAF and OTIO are not supported yet. This replaces the suggested cuts.",
      [["path", "Edit list", pathOf("sq-edl", "D:/editorial/SQ010_v001.edl", "edl")], ["start", "Timecode of the movie's first frame (empty = the first event)" + (e.timecode ? `. The movie says ${e.timecode}` : ""), line("", 11, "01:00:00:00")], ["by", "Your name", nameField()]],
      "Use edit list", b => named("cuts_edl", { edit: e.id, ...b })) }, "Use edit list (EDL)"),
    h("button", { disabled: !untouched, onclick: () => { const t = h("input", { type: "number", class: "full", min: 0.02, max: 0.95, step: 0.01, value: e.cuts.threshold || 0.3 });
      askFor("Suggest cuts from the picture", "A lower value finds more cuts. Dissolves are often missed, so correct them by hand.", [["threshold", "Picture change needed for a cut", { el: t, get: () => Number(t.value) }]], "Suggest again", b => named("cuts_picture", { edit: e.id, ...b })); } }, "Suggest cuts again"));
  const thumb = r => persistent(`sqi:${q.id}:${e.id}:${middle(r)}`, () => h("img", { src: frameUrl(q, e, middle(r)), alt: "Frame " + (middle(r) + 1), loading: "lazy", style: "width:150px;display:block;border-radius:4px" }));
  return card(h("p", { class: "dim" }, `${e.frames} frames at ${rateText(e.fps)} fps, ${e.size.join("×")} · ${e.rows.length} ${e.rows.length === 1 ? "cut" : "cuts"} ${e.cuts.by === "edl" ? "from the edit list" : "suggested from picture changes"}`),
    e.issues.map(x => h("div", { class: "warnbox" }, x)), tools,
    left.length ? h("p", {}, `${left.length} of ${e.rows.length} ${e.rows.length === 1 ? "row still needs" : "rows still need"} a person's decision.`) : applyBox(q, e),
    h("table", {}, h("thead", {}, h("tr", {}, ["Cut", "Picture", "Shot number", "Description and requirement", "Frames", "Check", "Decision"].map(t => h("th", {}, t)))),
      h("tbody", {}, e.rows.map((r, i) => h("tr", {}, h("td", {}, i + 1), h("td", {}, h("button", { class: "ghost", style: "padding:2px", "aria-label": "Open cut " + (i + 1), onclick: () => open(r) }, thumb(r))),
        h("td", { style: "overflow-wrap:anywhere" }, r.number || "—", r.filled && r.status === "draft" ? h("div", { class: "dim" }, "filled in " + r.filled + ", check the picture") : null),
        h("td", { style: "overflow-wrap:anywhere" }, r.description, r.requirement ? h("div", { class: "dim" }, r.requirement) : null, r.treatments ? h("div", { class: "dim" }, kindNames(q.kinds, r.treatments)) : null),
        h("td", {}, `${r.end - r.start}`, h("div", { class: "dim" }, `${r.start + 1}–${r.end}`)), h("td", { class: "warn" }, r.flags.map(f => h("div", {}, f))),
        h("td", {}, badge(r.status === "confirmed" ? "approved" : r.status === "draft" ? "awaiting_review" : "", r.status === "confirmed" ? "confirmed" : r.status === "draft" ? "to confirm" : "not a VFX shot"),
          r.by ? h("div", { class: "dim" }, r.by) : null, h("button", { class: "sm", style: "margin-top:6px", onclick: () => open(r) }, r.status === "draft" ? "Open" : "Change")))))));
}
const rateText = r => { const [a, b] = String(r).split("/").map(Number); return b ? (a / b).toFixed(3) : String(a); };

function applyBox(q, e) {
  const c = e.changes, names = { added: "New", returned: "Back in the edit", removed: "No longer in the edit", moved: "Moved", retimed: "Retimed", redescribed: "New description or treatment" };
  const rows = Object.entries(names).filter(([k]) => c[k].length);
  return h("div", { class: "warnbox", style: "color:var(--fg)" }, h("b", {}, q.active || q.shots.length ? "What this edit changes" : "Every row is decided"),
    rows.map(([k, label]) => h("div", {}, `${label}: ${c[k].join(", ")}`)), h("div", {}, `Unchanged: ${c.unchanged}`),
    q.shots.length ? h("p", { class: "dim" }, "Only the changed shots reopen. Shots no longer in the edit stay listed and cannot go to final render.") : null,
    uiButton(q.active ? "Use this edit" : "Create the shots", () => askFor(q.active ? "Use " + e.id + " as the current edit?" : "Create the shots?", "Shots are planned here. No scene is built and nothing is rendered.",
      [["by", "Your name", nameField()]], q.active ? "Use this edit" : "Create the shots", b => changeSequence(q, "edit_apply", { edit: e.id, changes: c, ...b })), "ok"));
}

/* One cut at a time: the picture with its burned-in text beside the fields a person fills in or confirms. */
function rowDialog(q, e, r) {
  const i = e.rows.findIndex(x => x.id === r.id), rate = String(e.fps).split("/").map(Number), fps = rate[0] / (rate[1] || 1);
  let frame = middle(r);
  const video = h("video", { muted: true, playsinline: true, preload: "auto", src: `/sequence-media/${encodeURIComponent(q.id)}/${e.id}?t=${encodeURIComponent(T)}` });
  const label = h("span", { class: "mono" });
  const show = n => { frame = Math.max(r.start, Math.min(r.end - 1, n)); video.currentTime = (frame + 0.5) / fps; label.textContent = `frame ${frame - r.start + 1} of ${r.end - r.start} · ${frame + 1} in the edit`; };
  video.onloadedmetadata = () => show(frame);
  video.ontimeupdate = () => { if (video.paused) return; const n = Math.floor(video.currentTime * fps + 1e-6); if (n >= r.end) { video.pause(); show(r.end - 1); } else { frame = Math.max(r.start, n); label.textContent = `frame ${frame - r.start + 1} of ${r.end - r.start} · ${frame + 1} in the edit`; } };
  show(frame);
  const number = line(r.number, 60, "exactly as burned in"), description = area(r.description, 1000), requirement = area(r.requirement, 2000);
  const given = h("input", { type: "number", min: 1, step: 1, class: "full", value: r.given || "", placeholder: "leave empty if none was given" });
  const split = h("input", { type: "checkbox", checked: r.split }), kinds = treatmentField(q.kinds, r.treatments, q.treatments), by = nameField();
  const names = h("datalist", { id: "sq-numbers" }, [...new Set([...e.list.map(x => x.number), ...q.shots.map(s => s.number)])].map(n => h("option", { value: n })));
  number.setAttribute("list", "sq-numbers");
  const fresh = (next, id) => { const row = next.intake && next.intake.rows.find(x => x.id === id); if (row) rowDialog(next, next.intake, row); else $("#modal").hidden = true; };
  let saving = false;
  const act = fn => async () => { if (saving) return false; saving = true; try { await fn(); } catch (err) { toast(err.message, true); } finally { saving = false; } return false; };
  const save = decision => act(async () => {
    const next = await changeSequence(q, "row_save", { edit: e.id, row: r.id, decision, by: by.get(), number: number.value.trim(), description: description.value, requirement: requirement.value,
      treatments: kinds.get(), given: given.value === "" ? null : given.value, split: split.checked });
    const after = next.intake.rows, at = after.findIndex(x => x.id === r.id), todo = decision === "draft" ? null : after.slice(at + 1).concat(after.slice(0, at)).find(x => x.status === "draft");
    if (todo) rowDialog(next, next.intake, todo); else { const m = $("#modal"); m.hidden = true; m.replaceChildren(); }
  });
  modal(`Cut ${i + 1} of ${e.rows.length}`, h("div", {}, video,
    h("div", { class: "row", style: "margin-top:8px" }, h("button", { onclick: () => { video.pause(); show(frame - 1); }, "aria-label": "Previous frame" }, "◀"),
      h("button", { onclick: () => { if (!video.paused) return video.pause(); if (frame >= r.end - 1) show(r.start); video.play(); } }, "Play / pause"),
      h("button", { onclick: () => { video.pause(); show(frame + 1); }, "aria-label": "Next frame" }, "▶"), label, h("span", { class: "grow" }),
      h("button", { class: "sm", onclick: act(async () => fresh(await changeSequence(q, "cut_split", { edit: e.id, row: r.id, frame }), r.id)) }, "Cut here"),
      h("button", { class: "sm", disabled: i === e.rows.length - 1, onclick: act(async () => fresh(await changeSequence(q, "cut_join", { edit: e.id, row: r.id }), r.id)) }, "Join with next cut")),
    r.flags.map(f => h("div", { class: "warnbox" }, f)),
    h("label", {}, "Shot number"), number, names, h("label", { class: "row", style: "color:var(--fg)" }, split, "This shot is split across several cuts"),
    h("label", {}, "Description"), description, h("label", {}, "Requirement"), requirement, h("label", {}, "Treatment"), kinds.el,
    h("label", {}, `Frame count given by the studio (this cut has ${r.end - r.start})`), given, h("label", {}, "Your name"), by.el),
    [{ label: "Close" }, { label: "Save as draft", fn: save("draft") }, { label: "Not a VFX shot", fn: save("skip") }, { label: "Confirm", cls: "ok", fn: save("confirm") }]);
}

/* ------------------------------------------------------------------ before and after: viewing only, nothing here decides anything */
const REVIEW = {};                                  // per sequence: the chosen sides
const CELL = [960, 540], STRIP = 16, BITS = 16, RUNIN = 32768;     // each side's size inside a preview, before above after, then a strip with the frame's number.
                                                    // Numbers from RUNIN on are the half second before the first frame.
/* The number from one row of the strip's pixels, one pixel per block. */
const readNumber = px => { let n = 0; for (let b = 0; b < BITS; b++) n = n * 2 + (px[b * 4] > 127 ? 1 : 0); return n; };
/* Which shot and which of its frames belong to a frame of the sequence. */
function locate(shots, at) {
  const s = shots.find(s => at < s.start + s.count) || shots[shots.length - 1];
  return { s, i: Math.max(0, Math.min(s.count - 1, at - s.start)) };
}
/* Why there is no picture, or an empty text. */
const absent = (side, i) => side.state !== "ok" ? side.why : i >= side.have ? `no frame ${i + 1}: it has ${side.have}` : side.holes.includes(i) ? "this frame is missing" : "";
const gaps = s => [["a", "Before"], ["b", "After"]].flatMap(([k, name]) => s[k].state !== "ok" ? [`${name}: ${s[k].why}`] : s[k].notes.map(n => `${name}: ${n}`));
const incomplete = s => s.a.state !== "ok" || s.b.state !== "ok" || [s.a, s.b].some(x => x.have < s.count || x.holes.length || x.notes.some(n => n.startsWith("outdated") || n.includes("only the shot's")));
/* Where a w x h picture goes in a pane: whole picture, or `zoom` screen pixels per picture pixel around the point cx, cy (0 to 1). */
function place(w, h, pw, ph, view) {
  if (!view) { const k = Math.min(pw / w, ph / h); return [(pw - w * k) / 2, (ph - h * k) / 2, w * k, h * k]; }
  return [Math.round(pw / 2 - view.cx * w * view.zoom), Math.round(ph / 2 - view.cy * h * view.zoom), w * view.zoom, h * view.zoom];
}
function reviewPlayer(id) {
  const P = { q: null, at: 0, playing: false, mode: "side", cut: 0.5, pixels: null, zoom: 1, cx: 0.5, cy: 0.5, same: false, job: 0 };
  const canvas = h("canvas", { class: "stage", tabindex: 0, role: "img", "aria-label": "Before and after picture. Left and right arrow keys step one frame, or move the picture while checking pixels; space plays." });
  const fps = () => P.q.fps[0] / P.q.fps[1];
  const here = () => locate(P.q.shots, P.at);
  const url = s => s && s.preview.state === "ready" ? `/sequence-review/${encodeURIComponent(id)}/${s.preview.name}.mp4?t=${encodeURIComponent(T)}` : "";

  /* Two players take turns, so the next shot is loaded before the cut. A video can move on between two drawings, so each
     frame is copied once, `frame` is read from the copy, and both sides are drawn from it. */
  const tiny = h("canvas", { width: BITS, height: 1 });
  const deck = () => {
    const d = { video: h("video", { muted: true, playsinline: true, preload: "auto" }), copy: h("canvas", { width: CELL[0], height: CELL[1] * 2 + STRIP }), url: "", frame: -1, running: false };
    d.video.muted = true;
    const grab = () => {
      if (!d.url || d.video.readyState < 2) return;
      d.copy.getContext("2d").drawImage(d.video, 0, 0);
      const c = tiny.getContext("2d", { willReadFrequently: true });
      c.imageSmoothingEnabled = false; c.drawImage(d.copy, 0, CELL[1] * 2 + STRIP / 2, CELL[0], 1, 0, 0, BITS, 1);
      d.frame = readNumber(c.getImageData(0, 0, BITS, 1).data);
      if (d === decks[0]) arrived(d); else if (d.running && d.frame < RUNIN) cut();
    };
    const listen = () => d.video.requestVideoFrameCallback && d.video.requestVideoFrameCallback(() => { grab(); listen(); });
    listen();
    d.video.addEventListener("seeked", grab);
    d.video.addEventListener("ended", () => { if (d === decks[0] && P.playing) over(); });
    d.video.addEventListener("error", () => { if (d.url) { d.failed = true; draw(); } });
    return d;
  };
  const decks = [];
  decks.push(deck(), deck());
  const load = (d, u) => { if (d.url !== u) { d.url = u; d.frame = -1; d.failed = d.running = false; d.video.pause(); if (u) d.video.src = u; else d.video.removeAttribute("src"); } };
  function arrived(d) {
    if (canvas.isConnected === false) return pause();
    if (P.playing && d.frame < RUNIN) { const { s } = here(); P.at = s.start + Math.min(d.frame, s.count - 1); early((s.count - d.frame) / fps()); }
    draw();
  }
  const timeOf = i => (P.q.lead + i + 0.5) / fps(), seek = (d, i) => { d.video.currentTime = timeOf(i); };
  /* Start the next shot's run-in so that its first frame comes when `left` seconds are over. */
  function early(left) {
    const d = decks[1], { s } = here(), after = P.q.shots[P.q.shots.indexOf(s) + 1], lead = P.q.lead / fps();
    if (d.running || !after || !d.url || d.url !== url(after) || left > lead) return;
    d.running = true;
    if (lead - left > 0.5 / fps()) d.video.currentTime = lead - left;
    d.video.play().catch(() => { d.running = false; });
  }
  /* The next shot has reached its first frame: this is the cut. */
  function cut() {
    if (!P.playing) return;
    const { s } = here(), after = P.q.shots[P.q.shots.indexOf(s) + 1];
    P.job++; decks[0].video.pause(); decks.reverse(); decks[0].running = false;
    P.at = after.start + Math.min(decks[0].frame, after.count - 1);
    ahead(); early((after.count - decks[0].frame) / fps()); draw();
  }
  /* This shot is over. Its last frame stays until the next shot arrives, but never for long. */
  function over() {
    const { s } = here(), d = decks[0], run = P.job, go = () => next(s.start + s.count);
    if (decks[1].running) setTimeout(() => { if (P.playing && run === P.job && d === decks[0]) go(); }, 500); else go();
  }
  /* Load the next shot: at its run-in while playing, at its first frame otherwise. */
  function ahead() {
    const after = P.q.shots[P.q.shots.indexOf(here().s) + 1], d = decks[1];
    if (!after || !url(after)) return;
    load(d, url(after)); d.running = false; d.video.pause();
    d.video.currentTime = P.playing ? 0 : timeOf(0);
  }
  /* Bring a frame on screen; while playing, go on from there. */
  function show(at) {
    P.at = Math.max(0, Math.min(P.q.frames - 1, at));
    const { s, i } = here(), u = url(s);
    if (u) {
      if (decks[0].url !== u && decks[1].url === u) decks.reverse();
      const d = decks[0]; load(d, u); d.running = false;
      if (d.frame !== i) seek(d, i);
      if (P.playing) d.video.play().catch(e => { if (e.name !== "AbortError") { pause(); toast(e.message, true); } });
    } else if (P.playing) wait(s, i);
    ahead(); draw();
  }
  function next(at) { decks[0].video.pause(); if (at >= P.q.frames) { P.at = P.q.frames - 1; pause(); } else show(at); }
  /* A shot without any preview keeps its length, so the rhythm of the edit stays. */
  function wait(s, i) {
    const run = ++P.job, t0 = performance.now();
    const step = () => {
      if (run !== P.job || !P.playing) return;
      if (canvas.isConnected === false) return pause();
      const n = i + Math.floor((performance.now() - t0) / 1000 * fps());
      if (n >= s.count && (!decks[1].running || n > s.count + fps() / 2)) return next(s.start + s.count);
      P.at = s.start + Math.min(n, s.count - 1); early((s.count - n) / fps()); draw(); requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  function halt() { P.playing = false; P.job++; decks.forEach(d => { d.running = false; d.video.pause(); }); }
  function pause() { halt(); if (P.q) { settle(); draw(); } }
  /* After a stop the picture and the number must name the same frame. */
  function settle() { const { s, i } = here(), d = decks[0]; if (d.url && d.url === url(s) && d.frame !== i) seek(d, i); }
  function play() { leavePixels(); P.playing = true; show(P.at >= P.q.frames - 1 ? 0 : P.at); }
  function move(at) { halt(); show(at); if (P.pixels) checkPixels(); }

  /* Original frames, read again from the source files. */
  function leavePixels() { if (P.pixels) { for (const k of ["a", "b"]) if (P.pixels[k] && P.pixels[k].close) P.pixels[k].close(); P.pixels = null; } }
  async function checkPixels() {
    if (P.playing) pause();
    leavePixels();
    const { s, i } = here(), mine = P.pixels = { at: P.at };
    const get = async k => {
      if (absent(s[k], i)) return;
      try {
        const r = await fetch(`/sequence-pixel/${encodeURIComponent(id)}/${s.uid}/${P.q[k]}/${i}?v=${s[k].id}&t=${encodeURIComponent(T)}`, { cache: "no-store" });
        if (!r.ok) throw new Error((await r.json()).error);
        const pic = await createImageBitmap(await r.blob(), { colorSpaceConversion: "none" });
        if (P.pixels !== mine) return pic.close();
        mine[k] = pic;
      } catch (e) { mine[k + "Error"] = e.message || "this frame cannot be read"; }
      if (P.pixels === mine) draw();
    };
    draw();
    await Promise.all([get("a"), get("b")]);
  }

  const dpr = () => window.devicePixelRatio || 1;
  const half = () => Math.floor(canvas.width / 2);   // whole pixels, also when the width is odd
  const panes = () => P.mode === "side" ? [["a", 0, half() - 1], ["b", half() + 1, canvas.width - half() - 1]] : P.mode === "wipe" ? [["a", 0, canvas.width], ["b", 0, canvas.width]] : [[P.mode, 0, canvas.width]];
  /* With the same framing the smaller picture is enlarged to the larger one's size. A wipe always needs that. */
  function scaleOf(k) { const x = P.pixels, o = k === "a" ? x.b : x.a; return x[k] && o && (P.same || P.mode === "wipe") ? Math.max(1, o.width / x[k].width) : 1; }
  function draw() {
    if (!P.q || !P.q.shots.length || !canvas.width) return;
    const c = canvas.getContext("2d"), { s, i } = here(), d = decks[0], H = canvas.height;
    const live = !P.pixels && d.url && d.url === url(s) && d.frame === i;
    c.fillStyle = "#000"; c.fillRect(0, 0, canvas.width, H);
    for (const [k, x, w] of panes()) {
      const wipe = P.mode === "wipe", edge = Math.round(canvas.width * P.cut), left = wipe && k === "b" ? edge : x, wide = wipe ? (k === "a" ? edge : canvas.width - edge) : w;
      let text = absent(s[k], i);
      c.save(); c.beginPath(); c.rect(left, 0, wide, H); c.clip();
      if (text) { /* nothing to draw */ }
      else if (P.pixels) {
        const pic = P.pixels[k];
        if (pic) { const z = P.zoom * scaleOf(k), [px, py, pw, ph] = place(pic.width, pic.height, w, H, { cx: P.cx, cy: P.cy, zoom: z }); c.imageSmoothingEnabled = false; c.drawImage(pic, x + px, py, pw, ph); }
        else text = P.pixels[k + "Error"] || "Loading the original frame…";
      } else if (live) { const [px, py, pw, ph] = place(CELL[0], CELL[1], w, H); c.imageSmoothingEnabled = true; c.drawImage(d.copy, 0, k === "a" ? 0 : CELL[1], CELL[0], CELL[1], x + px, py, pw, ph); }
      else text = d.failed ? "The preview cannot be played" : { missing: "No preview yet: make the previews", failed: "No preview: " + s.preview.error }[s.preview.state] || "Loading…";
      const size = Math.round(13 * dpr());
      c.font = `${size}px "Segoe UI", sans-serif`; c.textBaseline = "top"; c.textAlign = "center";
      if (text) { c.fillStyle = "#f0b34a"; c.fillText(text, left + wide / 2, H / 2, Math.max(1, wide - 20)); }
      const tag = `${k === "a" ? "Before" : "After"}: ${P.q.sources[P.q[k]]}`, tw = c.measureText(tag).width + 12, right = wipe && k === "b";
      c.textAlign = "left"; c.fillStyle = "#000b"; c.fillRect(right ? canvas.width - tw : left, 0, tw, size + 10); c.fillStyle = "#fff"; c.fillText(tag, (right ? canvas.width - tw : left) + 6, 5);
      c.restore();
    }
    if (P.mode === "wipe") { c.fillStyle = "#fff"; c.fillRect(Math.round(canvas.width * P.cut) - 1, 0, 2, H); }
    P.onframe && P.onframe(s, i);
  }

  const point = e => { const r = canvas.getBoundingClientRect(); return [(e.clientX - r.left) / r.width, e.clientX, e.clientY]; };
  function pan(dx, dy) {                            // in screen pixels; both sides move together
    const big = ["a", "b"].map(k => P.pixels && P.pixels[k] && [P.pixels[k].width * scaleOf(k), P.pixels[k].height * scaleOf(k)]).filter(Boolean).sort((x, y) => y[0] - x[0])[0];
    if (!big) return;
    const hold = v => Math.max(0, Math.min(1, v));
    P.cx = hold(P.cx - dx * dpr() / (big[0] * P.zoom)); P.cy = hold(P.cy - dy * dpr() / (big[1] * P.zoom)); draw();
  }
  let drag = null;
  canvas.addEventListener("pointerdown", e => { const [x, cx, cy] = point(e); drag = { x: cx, y: cy, wipe: P.mode === "wipe" && (!P.pixels || Math.abs(x - P.cut) < 0.03) }; canvas.setPointerCapture(e.pointerId); if (drag.wipe) { P.cut = x; draw(); P.oncut && P.oncut(); } });
  canvas.addEventListener("pointermove", e => { if (!drag) return; const [x, cx, cy] = point(e); if (drag.wipe) { P.cut = Math.max(0, Math.min(1, x)); draw(); P.oncut && P.oncut(); } else if (P.pixels) { pan(cx - drag.x, cy - drag.y); } drag.x = cx; drag.y = cy; });
  for (const end of ["pointerup", "pointercancel"]) canvas.addEventListener(end, () => { drag = null; });
  canvas.addEventListener("keydown", e => {
    const [x, y] = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key] || [0, 0];
    if (e.key === " ") P.playing ? pause() : play();
    else if (P.pixels && (x || y)) pan(-x * 40, -y * 40);
    else if (x) move(P.at + x);
    else return;
    e.preventDefault();
  });
  /* One canvas pixel is one screen pixel, also when Windows enlarges everything, so 1:1 really is 1:1. */
  const resize = (w, hh) => { if (w && hh && (canvas.width !== w || canvas.height !== hh)) { canvas.width = w; canvas.height = hh; } draw(); };
  if (window.ResizeObserver) {
    const o = new window.ResizeObserver(([e]) => { const b = e.devicePixelContentBoxSize; b ? resize(b[0].inlineSize, b[0].blockSize) : resize(Math.round(e.contentRect.width * dpr()), Math.round(e.contentRect.height * dpr())); });
    try { o.observe(canvas, { box: "device-pixel-content-box" }); } catch (e) { o.observe(canvas); }
  }
  /* New data: stay on the same frame of the same shot. Original frames of something that changed are dropped. */
  function update(q) {
    const old = P.q && P.q.shots.length ? here() : null, was = P.q;
    P.q = q;
    if (!q.shots.length) return pause();
    const same = old && q.shots.find(s => s.uid === old.s.uid);
    if (P.playing && JSON.stringify([was.shots, was.fps]) !== JSON.stringify([q.shots, q.fps])) halt();
    if (!P.playing) {
      if (P.pixels && !(same && same.a.id === old.s.a.id && same.b.id === old.s.b.id && was.a === q.a && was.b === q.b)) leavePixels();
      show(same ? same.start + Math.min(old.i, same.count - 1) : 0);
    }
  }
  return { P, canvas, decks, update, play, pause, move, draw, checkPixels, leavePixels, here };
}

VIEWS.review = {
  async load(id) {
    const c = REVIEW[id] || {}, side = k => c[k] ? `&${k}=${c[k]}` : "";
    const [q, jobs] = await Promise.all([api("/api/review?id=" + encodeURIComponent(id) + side("a") + side("b")), api("/api/jobs")]);
    return { q, busy: jobs.filter(j => ["queued", "running"].includes(j.status) && j.title === `Before and after previews  ${q.id} ${q.a} ${q.b}`).length };
  },
  draw(v, { q, busy }, id) {
    const R = persistent("review|" + id, () => reviewPlayer(id)), P = R.P;
    const pickSide = (k, label) => { const el = h("select", { "aria-label": label, onchange: () => { R.pause(); REVIEW[id] = { a: q.a, b: q.b, [k]: el.value }; render(true); } }, Object.entries(q.sources).map(([x, name]) => h("option", { value: x, selected: x === q[k] }, name))); el.value = q[k]; return el; };
    v.append(h("div", { class: "row sp" }, h("div", {}, h("h1", {}, q.id, q.name ? " · " + q.name : "", " · before and after"), h("p", { class: "sub" }, "For looking only. Nothing on this page approves or changes a shot.")),
      h("button", { onclick: () => go("#/sequence/" + encodeURIComponent(q.id)) }, "← Back to the sequence")));
    if (!q.shots.length) { v.append(h("div", { class: "empty" }, "This sequence has no shots yet.")); return; }
    const todo = q.shots.filter(s => ["missing", "failed"].includes(s.preview.state)).length, bad = q.shots.filter(incomplete).length;
    const build = h("button", { class: "pri", disabled: !!busy, onclick: () => guard(async () => { build.disabled = true; try { await api("/api/review/build", { id: q.id, a: q.a, b: q.b }); toast("Making the previews. They stay on this computer."); } finally { await render(true); } }) }, busy ? "Making previews…" : `Make ${todo} preview${todo === 1 ? "" : "s"}`);
    v.append(h("div", { class: "row", style: "margin-bottom:10px" }, h("span", { class: "dim" }, "Before"), pickSide("a", "Before"), h("span", { class: "dim" }, "After"), pickSide("b", "After"), todo ? build : null,
      bad ? badge("awaiting_review", `${bad} of ${q.shots.length} shots incomplete or outdated`) : badge("approved", "every shot has both pictures")));

    const label = h("b", { class: "mono" }), info = h("div", { class: "cap", style: "overflow-wrap:anywhere" }), tiles = [];
    const slider = h("input", { type: "range", min: 0, max: q.frames - 1, step: 1, class: "full", "aria-label": "Frame of the sequence", oninput: () => R.move(+slider.value) });
    const cut = h("input", { type: "range", min: 0, max: 100, step: 1, value: P.cut * 100, "aria-label": "Wipe position", oninput: () => { P.cut = cut.value / 100; R.draw(); } });
    const playing = h("button", { class: "pri", style: "min-width:78px", onclick: () => P.playing ? R.pause() : R.play() }, "Play");
    const px = h("button", { onclick: () => { P.pixels ? (R.leavePixels(), R.move(P.at)) : R.checkPixels(); tools(); } }), pixelTools = h("div", { class: "row" }), modes = h("div", { class: "row" });
    function tools() {
      px.textContent = P.pixels ? "Back to the preview" : "Check pixels";
      const zoom = h("select", { "aria-label": "Zoom", onchange: () => { P.zoom = +zoom.value; R.draw(); } }, [[1, "1:1"], [2, "2:1"], [4, "4:1"], [8, "8:1"]].map(([z, t]) => h("option", { value: z, selected: z === P.zoom }, t))); zoom.value = P.zoom;
      const same = h("input", { type: "checkbox", checked: P.same, onchange: () => { P.same = same.checked; R.draw(); } });
      pixelTools.replaceChildren(...(P.pixels ? [zoom, P.mode === "wipe" ? h("span", { class: "dim" }, "the smaller picture is enlarged to match") : h("label", { class: "row", style: "margin:0;color:var(--fg)" }, same, "Enlarge the smaller picture to match")] : []));
      modes.replaceChildren(...[["side", "Side by side"], ["wipe", "Wipe"], ["a", "Before only"], ["b", "After only"]].map(([m, t]) => h("button", { class: "sm" + (P.mode === m ? " pri" : ""), "aria-pressed": String(P.mode === m), onclick: () => { P.mode = m; R.canvas.className = "stage " + m; tools(); R.draw(); } }, t)), P.mode === "wipe" ? cut : "");
    }
    P.oncut = () => { cut.value = P.cut * 100; };
    P.onframe = (s, i) => {
      label.textContent = `${s.number} · frame ${i + 1} of ${s.count} · sequence ${P.at + 1} of ${q.frames}`;
      slider.value = P.at; playing.textContent = P.playing ? "Pause" : "Play";
      const size = k => P.pixels && P.pixels[k] ? `original ${P.pixels[k].width}×${P.pixels[k].height}` : s[k].size ? s[k].size.join("×") : "";
      info.textContent = P.pixels ? `Original frames. Before ${size("a") || "none"}, after ${size("b") || "none"}. Drag or use the arrow keys to move both.` : "Small preview. Use Check pixels to judge quality.";
      tiles.forEach(([u, el]) => { el.className = "tile" + (u === s.uid ? " on" : ""); });
    };
    const cutTo = step => { const { s, i } = R.here(), n = q.shots.indexOf(s); R.move(step < 0 ? (i ? s.start : (q.shots[n - 1] || s).start) : q.shots[n + 1] ? q.shots[n + 1].start : q.frames - 1); };
    R.canvas.className = "stage " + P.mode;
    v.append(h("div", { class: "card" }, modes, R.canvas, slider,
      h("div", { class: "row", style: "margin-top:6px" }, h("button", { onclick: () => cutTo(-1), "aria-label": "Previous cut" }, "⏮"), h("button", { onclick: () => R.move(P.at - 1) }, "◀ frame"), playing, h("button", { onclick: () => R.move(P.at + 1) }, "frame ▶"), h("button", { onclick: () => cutTo(1), "aria-label": "Next cut" }, "⏭"), label, px, pixelTools), info));

    /* one picture per shot, in order */
    const begin = (s, k) => { const p = s[k].plate, n = h("input", { type: "number", class: "full", min: p.first, max: p.last, step: 1, value: p.start || p.first });
      askFor(`First plate frame of ${s.number}`, `The plate has frames ${p.first} to ${p.last}, the shot has ${s.count}. Enter the plate frame that is the shot's first frame.`, [["frame", "Plate frame", { el: n, get: () => Number(n.value) }], ["by", "Your name", nameField()]], "Save",
        b => changeSequence(q, "plate_start", { uid: s.uid, plate: p.id, ...b })); };
    const tile = s => {
      const u = s.preview.state === "ready" ? `/sequence-review/${encodeURIComponent(id)}/${s.preview.name}.jpg?t=${encodeURIComponent(T)}` : "", k = ["a", "b"].find(k => s[k].plate && s[k].plate.last - s[k].plate.first + 1 > s.count);
      const half = side => h("div", { class: "half", style: u && s[side].state === "ok" ? `background-image:url("${u}");background-position:0 ${side === "a" ? 0 : 100}%` : "" }, s[side].state !== "ok" ? "no picture" : u ? "" : "no preview");
      const el = h("div", { class: "tile" }, h("button", { class: "shotpic", "aria-label": "Go to " + s.number, onclick: () => R.move(s.start) }, half("a"), half("b")), h("b", {}, s.number), " ", h("span", { class: "dim" }, `${s.count} frames`),
        [["a", "Before"], ["b", "After"]].map(([k, name]) => s[k].label ? h("div", { class: "dim" }, `${name}: ${s[k].label}`) : null), [...gaps(s), ...s.flags].map(t => h("div", { class: "warnline" }, t)), s.preview.state === "failed" ? h("div", { class: "err" }, "Preview: " + s.preview.error) : null,
        k ? uiButton(s[k].plate.start === null ? "Set first frame…" : `Plate starts at ${s[k].plate.start}…`, () => begin(s, k), "sm") : null);
      tiles.push([s.uid, el]); return el;
    };
    v.append(h("div", { class: "card", style: "margin-top:14px" }, h("h2", {}, "All shots in order"), h("p", { class: "cap" }, "The middle frame of each shot, before above after."), h("div", { class: "strip" }, q.shots.map(tile))));
    tools(); R.update(q);
  }
};

function shotsCard(q, busy = []) {
  const change = (action, s, body) => changeSequence(q, action, { uid: s.uid, ...body });
  const join = () => { const pickShot = h("select", { class: "full" }, ((CUR && CUR.shots) || []).map(s => h("option", { value: s.shot }, s.shot)));
    askFor("Add an existing shot", "Its frame range comes from the shot's settings and counts as confirmed by you.", [["shot", "Shot", pickShot], ["by", "Your name", nameField()]], "Add shot", b => changeSequence(q, "shot_join", b)); };
  const frames = s => { const n = h("input", { type: "number", min: 1, step: 1, class: "full", value: s.frames.count });
    askFor(`Confirm the frame count of ${s.number}`, `Now ${s.frames.count}, ${s.frames.basis}.` + (s.frames.measured && s.frames.given ? ` The edit has ${s.frames.measured}, the studio gave ${s.frames.given}.` : "") + (s.parts.length > 1 ? " The shot is split across cuts, so the plate may be longer." : ""),
      [["count", "Frames", n], ["by", "Your name", nameField()]], "Confirm frame count", b => change("frames_confirm", s, b)); };
  const describe = s => askFor("Change " + s.number, "A change reopens this shot for review. Other shots are not affected.", [["description", "Description", area(s.description, 1000)], ["requirement", "Requirement", area(s.requirement, 2000)],
    ["treatments", "Treatment", treatmentField(q.kinds, s.treatments, q.treatments)], ["by", "Your name", nameField()]], "Save", b => change("shot_edit", s, b));
  const plate = s => { const clean = h("input", { type: "checkbox" });
    askFor("Register the plate for " + s.number, "Choose one frame of an image sequence, or a movie. The files stay where they are and are only read.", [["path", "Original plate", pathOf("sq-plate", "D:/plates/SH010/SH010.1001.exr", "plate")],
      ["clean", "Check the picture first", { el: h("label", { class: "row", style: "color:var(--fg)" }, clean, "This plate has no burned-in text"), get: () => clean.checked }], ["by", "Your name", nameField()]], "Read plate", b => change("plate_add", s, b)); };
  const link = s => askFor("Link " + s.number + " to a Studio shot", "Use the name of an existing shot, or the name the new shot will get.", [["shot", "Studio shot", line(s.shot || "", 24, "SH010")], ["by", "Your name", nameField()]], "Link", b => change("shot_link", s, b));
  const reviewed = s => askFor("Changes to " + s.number + " reviewed?", s.pending.map(p => `${p.what} (${p.from})`).join(", ") + ". Confirm only if the shot still fits, or has been revised.", [["by", "Your name", nameField()]], "Mark as reviewed",
    b => change("shot_reviewed", s, { seen: s.pending.map(p => p.what), ...b }));
  const takeOut = s => askFor("Take " + s.number + " out of the sequence?", "The Studio shot and its approvals stay. The sequence no longer holds it back from final render.", [["reason", "Reason", line("", 200)], ["by", "Your name", nameField()]], "Take out", b => change("shot_take_out", s, b));
  const row = (s, i, out) => h("tr", {}, h("td", {}, out ? "—" : i + 1),
    h("td", { style: "overflow-wrap:anywhere" }, h("b", {}, s.number), h("div", { class: "dim" }, s.exists ? h("a", { href: "#/shot/" + encodeURIComponent(s.shot), style: "color:inherit" }, "open " + s.shot) : s.shot ? s.shot + ", no scene yet" : "not linked")),
    h("td", { style: "overflow-wrap:anywhere" }, s.description || "—", s.requirement ? h("div", { class: "dim" }, s.requirement) : null, h("div", { class: "dim" }, kindNames(q.kinds, s.treatments === null ? q.treatments : s.treatments))),
    h("td", {}, s.frames.count, " ", s.frames.confirmed ? badge("approved", "confirmed") : badge("awaiting_review", "not confirmed"), h("div", { class: "dim" }, s.frames.basis)),
    h("td", { style: "overflow-wrap:anywhere" }, s.plates.length ? plateText(s.plates[s.plates.length - 1], busy.some(t => t.startsWith("Read plate") && t.endsWith(" " + s.number))) : "—"),
    h("td", { class: "warn" }, out ? h("div", {}, "no longer in the edit") : null, s.pending.map(p => h("div", {}, `${p.what} (${p.from})`)), s.warnings.map(w => h("div", {}, w))),
    h("td", {}, h("div", { class: "row" }, out ? null : [s.pending.length ? uiButton("Reviewed…", () => reviewed(s), "sm") : null, uiButton(s.frames.confirmed ? "Frames…" : "Confirm frames…", () => frames(s), "sm"), uiButton("Change…", () => describe(s), "sm"),
      uiButton("Plate…", () => plate(s), "sm"), s.exists ? null : uiButton("Link…", () => link(s), "sm"), !s.exists && s.shot ? uiButton("Create shot…", () => newShotDialog(s.shot), "sm") : null,
      q.active ? null : [h("button", { class: "sm", disabled: !i, "aria-label": "Move " + s.number + " up", onclick: () => guard(() => change("shot_move", s, { step: -1 })) }, "↑"),
        h("button", { class: "sm", disabled: i === q.shots.length - 1, "aria-label": "Move " + s.number + " down", onclick: () => guard(() => change("shot_move", s, { step: 1 })) }, "↓")]], uiButton("Take out…", () => takeOut(s), "sm"))));
  return h("div", { class: "card", style: "overflow:auto" }, h("div", { class: "row sp" }, h("h3", {}, "Shots in order"), uiButton("Add an existing shot", join, "sm")),
    !q.shots.length && !q.omitted.length ? h("p", { class: "dim" }, "Take in a rough edit, or add shots that already exist.") : h("table", {}, h("thead", {}, h("tr", {}, ["", "Shot", "Description and treatment", "Frames", "Plate", "Check", "Actions"].map(t => h("th", {}, t)))),
      h("tbody", {}, q.shots.map((s, i) => row(s, i)), q.omitted.map((s, i) => row(s, i, true)))));
}
const plateText = (p, busy) => p.status === "reading" ? (busy ? "being read…" : "not read. If its job stopped, register the plate again") : p.status === "failed" ? h("span", { class: "err" }, p.error) :
  [p.path.split(/[\\/]/).pop(), h("div", { class: "dim" }, `${p.count} frames${p.first === null ? "" : `, ${p.first}–${p.last}`}, ${p.size.join("×")}`)];

/* What the shot page says about the sequence. */
function sequenceBox(s, state) {
  if (!s) return null;
  return h("div", { class: s.holds.length ? "warnbox" : "card", style: "margin-bottom:14px;color:var(--fg)" }, h("a", { href: "#/sequence/" + encodeURIComponent(s.id), style: "color:inherit" }, h("b", {}, "Sequence " + s.id + (s.name ? " · " + s.name : ""))),
    s.number ? ` · shot ${s.number}` : "", s.frames ? ` · ${s.frames.count} frames` : "", s.description ? h("div", {}, s.description) : null, s.requirement ? h("div", { class: "dim" }, s.requirement) : null,
    s.holds.length ? h("div", {}, "Held back from final render: " + s.holds.join("; ")) : null,
    s.frames && s.frames.count !== state.frame_end - state.frame_start + 1 ? h("div", { class: "err" }, `This shot renders ${state.frame_end - state.frame_start + 1} frames, the sequence has ${s.frames.count}.`) : null);
}

/* ------------------------------------------------------------------ dashboard */
function existingTool(kind) {
  const name = kind === "python" ? "python.exe" : "ffmpeg.exe";
  return uiButton("Link existing " + name, async () => {
    if (!window.pywebview?.api?.link_tool) return toast("Select tools from the desktop application.", true);
    if (!confirm("Select a trusted " + name + ". Studio will run it to check compatibility before saving the path in this workspace.")) return;
    const path = await window.pywebview.api.link_tool(kind);
    if (!path) return;
    toast("Linked " + path);
    await api("/api/connectors?refresh=1");
    await render(true);
  }, "sm");
}

VIEWS.setup = {
  async load() { return { c: await api("/api/connectors?refresh=1") }; },
  draw(v, { c }) {
    const models = c.comfyui.models || [], missing = models.filter(m => !m.present);
    const steps = [
      { t: "Python tools", d: "Use a Python 3.11 environment with numpy, OpenEXR and Pillow. For environments without bpy, link Blender 4.5 first.", ok: c.python_env.ok, btn: "Create environment…", fn: () => planDialog("python_env.create") },
      { t: "Blender 4.5", d: "Uses an installed Blender 4.5 if found, otherwise the bpy module from step 1.", ok: c.blender.ok,
        btn: ((c.blender.candidates || []).find(b => b.ok)) ? "Use the Blender found" : "Use the bpy module",
        fn: () => guard(async () => { const b = (c.blender.candidates || []).find(x => x.ok); await api("/api/connector/run", b ? { action: "blender.link", path: b.path } : { action: "blender.use_bpy" }); toast("saved"); SIG = ""; render(true); }) },
      { t: "FFmpeg", d: "Makes the preview and review movies.", ok: c.ffmpeg.ok, btn: "Install with winget…", fn: () => planDialog("ffmpeg.install") },
      { t: "ComfyUI", d: "Runs the AI look. Install the portable build (about 2 GB, experimental) or point Connectors at one you already have, then start it.", ok: c.comfyui.ok || c.comfyui.server,
        btn: (c.comfyui.installs || []).length ? "Open Connectors to start it" : "Install ComfyUI…", fn: () => ((c.comfyui.installs || []).length ? go("#/connectors") : planDialog("comfyui.install")) },
      { t: "AI models", d: missing.length ? missing.length + " of " + models.length + " model files missing. Sizes are shown before anything downloads (about 42 GB for the full set)." : "All model files found.", ok: !!models.length && !missing.length,
        btn: "Download missing models…", fn: () => planDialog("comfyui.models") }];
    const next = steps.findIndex(x => !x.ok);
    v.append(h("h1", {}, "First-time setup"), h("p", { class: "sub" }, "Already installed? Link your existing tools below. Choose FFmpeg with FFprobe in the same folder. Use Queue to monitor new installations."));
    steps.forEach((x, i) => v.append(h("div", { class: "card", style: "margin-bottom:10px" + (i === next ? ";border-color:var(--accent)" : "") },
      h("div", { class: "row sp" }, h("h3", {}, h("span", { class: "dot " + (x.ok ? "ok" : "warn") }), (i + 1) + ". " + x.t), badge(x.ok ? "ready" : "blocked", x.ok ? "done" : (i === next ? "next" : "to do"))),
      h("p", { class: "dim" }, x.d), h("div", {class:"row"},
        i === 0 ? existingTool("python") : i === 2 ? existingTool("ffmpeg") : null,
        x.ok ? null : h("button", { class: i === next ? "pri" : "", onclick: x.fn }, x.btn)))));
    v.append(h("div", { class: "row", style: "margin-top:14px" }, h("button", { onclick: () => guard(async () => { await api("/api/connectors?refresh=1"); SIG = ""; render(true); toast("checked"); }) }, "Re-check"),
      next < 0 ? h("a", { href: "#/dashboard", class: "badge ready", style: "text-decoration:none" }, "All set: create the test shot") : null),
      h("p", { class: "dim" }, "Optional and not needed for the first test: After Effects, Nuke, CorridorKey, Maya, Houdini, Unreal (see Connectors)."));
  }
};
VIEWS.dashboard = {
  async load() { const [o, c] = await Promise.all([api("/api/overview"), api("/api/connectors")]); return { o, c }; },
  draw(v, { o, c }) {
    const health = [["Python tools", c.python_env.ok], ["Blender", c.blender.ok], ["FFmpeg", c.ffmpeg.ok], ["ComfyUI", c.comfyui.ok]];
    const bad = health.filter(x => !x[1]).length;
    $("#ccount").textContent = bad || "";
    v.append(h("div", { class: "row sp" }, h("div", {}, h("h1", {}, "Shots"), h("p", { class: "sub" }, "Each shot goes through two director approvals before the expensive steps run.")),
      h("button", { class: "pri", onclick: newShotDialog }, "+ New shot")));
    v.append(h("div", { class: "row", style: "margin-bottom:16px" }, ...health.map(([n, ok]) => h("a", { href: "#/connectors", class: "badge " + (ok ? "ready" : "blocked"), style: "text-decoration:none" }, h("span", { class: "dot " + (ok ? "ok" : "warn") }), n))));
    if (bad) v.append(h("div", { class: "warnbox" }, "Some connectors need setup before every step can run. ", h("a", { href: "#/setup", style: "color:inherit" }, "Open first-time setup"), " or ", h("a", { href: "#/connectors", style: "color:inherit" }, "Connectors")));
    if (!o.shots.length) { v.append(h("div", { class: "empty" }, h("h3", {}, "No shots yet"), h("p", {}, "Start with a built-in test scene, register your own .blend, or import an FBX / Alembic / USD export from Maya, Houdini or Unreal."), h("button", { class: "pri", onclick: newShotDialog }, "Create your first shot"))); return; }
    v.append(h("div", { class: "grid g3" }, ...o.shots.map(s => h("div", { class: "card click", onclick: () => go("#/shot/" + s.shot) },
      h("div", { class: "row sp" }, h("h3", {}, s.shot), h("span", { class: "dim" }, s.latest)),
      h("p", { class: "dim", style: "margin:2px 0 10px;min-height:20px" }, s.description || s.route || ""),
      h("div", { class: "row" }, badge(s.scene, "scene: " + s.scene.replace(/_/g, " ")), badge(s.look, "look: " + s.look.replace(/_/g, " "))),
      h("div", { class: "row", style: "margin-top:10px" }, s.released ? badge("approved", "released for final") : null, s.open_notes ? badge("awaiting_review", s.open_notes + " open note(s)") : null, s.looks ? h("span", { class: "dim" }, s.looks + " look variant(s)") : null)))));
  }
};
function newShotDialog(preset) {
  const name = h("input", { type: "text", id: "ns-name", placeholder: "SH010", class: "full", value: typeof preset === "string" ? preset : "" });
  let route = "B";
  const extra = h("div", {});
  const draw = () => {
    extra.innerHTML = "";
    if (route === "A") extra.append(h("label", {}, "Path to the .blend file (a copy is registered; your original is never touched)"), pathField("ns-blend", "D:/projects/shot.blend", "blend"));
    if (route === "import") extra.append(h("label", {}, "Exported scene (.fbx, .abc, .usd, .usda, .usdc, .usdz)"), pathField("ns-src", "D:/exports/shot.abc", "scene"),
      h("label", {}, "Units: metres per scene unit (0.01 if the export is in centimetres, leave empty if unsure)"), h("input", { type: "number", id: "ns-mpu", step: "any", placeholder: "1" }));
    if (route === "B") extra.append(h("p", { class: "dim" }, "Builds the standard test shot: a camera trucks past a pillar and reveals a textured facade with a reflective window. Use it to check your whole setup end to end."));
  };
  const opts = [["B", "Test scene (built for you)"], ["A", "My .blend file"], ["import", "Import from Maya / Houdini / Unreal"]];
  const seg = h("div", { class: "seg" }, ...opts.map(([k, l]) => h("label", {}, h("input", { type: "radio", name: "route", checked: k === "B", onchange: () => { route = k; draw(); } }), l)));
  draw();
  modal("New shot", h("div", {}, h("label", {}, "Shot name"), name, h("label", {}, "Start from"), seg, extra), [{ label: "Cancel" }, { label: "Create", cls: "pri", fn: async () => {
    const d = { shot: name.value.trim(), route }; if (route === "A") d.blend = $("#ns-blend").value.trim(); if (route === "import") { d.src = $("#ns-src").value.trim(); d.meters_per_unit = $("#ns-mpu").value; }
    const r = await api("/api/shot/create", d); toast("Creating " + d.shot + " ... see Queue"); setTimeout(() => go("#/shot/" + d.shot), 1500); return true; } }]);
}

/* ------------------------------------------------------------------ queue */
VIEWS.queue = {
  async load() { return { jobs: await api("/api/jobs"), o: await api("/api/overview") }; },
  draw(v, { jobs, o }, arg) {
    v.append(h("h1", {}, "Queue"), h("p", { class: "sub" }, "Jobs run in lanes so independent work happens at the same time: ", Object.entries(o.lanes).map(([k, n]) => `${k} ×${n}`).join("  ·  ")));
    if (!jobs.length) { v.append(h("div", { class: "empty" }, "Nothing has run yet.")); return; }
    const logbox = persistent("logbox", () => h("div", { class: "log" }, ""));
    const logTitle = persistent("logtitle", () => h("h2", {}, "Log"));
    v.append(h("div", { class: "card", style: "padding:0;overflow:auto" }, h("table", {}, h("thead", {}, h("tr", {}, ...["Job", "Shot", "Lane", "Status", "Started", ""].map(x => h("th", {}, x)))),
      h("tbody", {}, ...jobs.map(j => h("tr", { class: "click", onclick: () => showLog(j, logbox, logTitle) }, h("td", {}, j.title, j.note ? h("div", { class: "dim" }, j.note) : null), h("td", {}, j.shot || ""), h("td", {}, j.lane), h("td", {}, badge(j.status)), h("td", { class: "dim" }, ago(j.started || j.created)),
        h("td", {}, ["queued", "running"].includes(j.status) ? h("button", { class: "sm bad", onclick: e => { e.stopPropagation(); guard(() => api("/api/jobs/cancel", { id: j.id })); } }, "Cancel") : null)))))));
    v.append(h("div", { style: "margin-top:16px" }, logTitle, logbox));
  }
};
let LOGJOB = null;
async function showLog(j, box, title) { LOGJOB = j.id; title.textContent = "Log: " + j.title; const r = await api(`/api/jobs/${j.id}/log`); box.textContent = r.log || "(empty)"; box.scrollTop = box.scrollHeight; }
setInterval(async () => { if (LOGJOB && route().name === "queue" && keep.logbox) { try { const r = await api(`/api/jobs/${LOGJOB}/log`); if (keep.logbox.textContent !== r.log) { keep.logbox.textContent = r.log; keep.logbox.scrollTop = keep.logbox.scrollHeight; } } catch (e) {} } }, 2000);

/* ------------------------------------------------------------------ settings */
VIEWS.settings = {
  async load() { return await api("/api/overview"); },
  draw(v, o) {
    const d = o.defaults;
    const field = (label, sec, key, val, type = "text", hint) => { const i = h("input", { type, value: val, class: "full" }); i.onchange = () => guard(async () => { await api("/api/settings", { section: sec, key, value: type === "number" ? Number(i.value) : i.value }); toast("saved"); }); return h("div", {}, h("label", {}, label), i, hint ? h("div", { class: "cap" }, hint) : null); };
    v.append(h("h1", {}, "Settings"), h("p", { class: "sub" }, "Saved to pixelverse.toml in your workspace. New shots use these defaults."));
    v.append(h("div", { class: "grid g2" },
      h("div", { class: "card" }, h("h2", {}, "Shot defaults"), field("First frame", "defaults", "frame_start", d.frame_start, "number"), field("Last frame", "defaults", "frame_end", d.frame_end, "number"), field("Frame rate", "defaults", "fps", d.fps, "number")),
      h("div", { class: "card" }, h("h2", {}, "Sizes"), field("Preview width", "defaults", "preview_w", d.preview_w, "number"), field("Preview height", "defaults", "preview_h", d.preview_h, "number"), field("Final width", "defaults", "final_w", d.final_w, "number"), field("Final height", "defaults", "final_h", d.final_h, "number")),
      h("div", { class: "card" }, h("h2", {}, "Quality"), field("Preview EXR samples", "defaults", "preview_exr_samples", d.preview_exr_samples, "number"), field("Final samples", "defaults", "final_samples", d.final_samples, "number"),
        field("EXR colour depth", "defaults", "exr_depth", d.exr_depth, "text", '"16" = half float, about half the disk; data passes stay 32-bit'), field("Blockout renderer", "defaults", "blockout_engine", d.blockout_engine, "text", 'WORKBENCH (fast, ignores lights and fog) or CYCLES (lighting review)')),
      h("div", { class: "card" }, h("h2", {}, "Machine"), field("Render device", "blender", "device", "GPU", "text", "GPU or CPU"), h("p", { class: "dim" }, "API keys are stored by: " + o.secrets_backend))));
  }
};

/* ------------------------------------------------------------------ shot (pipeline + director review) */
const SV = { ver: null, prev: null };
const GROUPS = ["timing", "lights", "geometry", "materials", "render", "camera"];
VIEWS.shot = {
  async load(shot) {
    const key = encodeURIComponent(shot);
    const [S, jobs, plans] = await Promise.all([api("/api/shots/" + key), api("/api/jobs"), api("/api/plans?shot=" + key)]);
    return { S, plans, jobs: jobs.filter(j => j.shot === shot).slice(0, 12) };
  },
  draw(v, { S, jobs, plans }, shot) {
    const vs = S.versions; if (!vs.length) { v.append(h("div", { class: "empty" }, "No versions")); return; }
    if (!SV.ver || !vs.find(x => x.version === SV.ver) || SV.shot !== shot) { SV.ver = vs[vs.length - 1].version; SV.shot = shot; }
    const i = vs.findIndex(x => x.version === SV.ver), V = vs[i], g = V.gates, prevs = vs.slice(0, i);
    if (!prevs.find(p => p.version === SV.prev)) SV.prev = prevs.length ? prevs[prevs.length - 1].version : "";
    const run = (action, extra = {}) => guard(async () => { const r = await api("/api/run", { shot, version: V.version, action, ...extra }); toast("Queued: " + action); return r.job; });
    const active = jobs.filter(j => ["queued", "running"].includes(j.status));
    const sceneOK = g.scene.state === "approved", bothOK = sceneOK && g.look.state === "approved", relOK = g.released, held = bothOK && !relOK;

    v.append(h("div", { class: "row sp" }, h("div", {}, h("h1", {}, shot, " ", h("span", { class: "dim" }, SV.ver)), h("p", { class: "sub" }, V.route || "")),
      h("div", { class: "row" }, h("select", { onchange: e => { SV.ver = e.target.value; SIG = ""; render(true); } }, ...vs.map(x => h("option", { value: x.version, selected: x.version === SV.ver }, x.version))),
        prevs.length ? h("select", { title: "compare with", onchange: e => { SV.prev = e.target.value; SIG = ""; render(true); } }, h("option", { value: "" }, "no comparison"), ...prevs.map(p => h("option", { value: p.version, selected: p.version === SV.prev }, "vs " + p.version))) : null,
        h("button", { onclick: () => guard(async () => { await api("/api/revise", { shot, from: V.version }); toast("Creating the next version ..."); }) }, "New revision"), h("button", { onclick: () => go("#/variants/" + shot) }, "AI look variants"), h("button", { onclick: () => go("#/handoff/" + shot) }, "Hand-off"))));
    const matching = plans.filter(p => p.version === V.version);
    if (matching.length) v.append(planCard(matching, i === vs.length - 1));
    else if (i === vs.length - 1) v.append(h("p", {class:"dim"}, "No plan linked to this revision. ", uiButton("Choose a brief", () => go("#/home"))));
    if (g.sequence) v.append(sequenceBox(g.sequence, S));
    if (V.warnings && V.warnings.length) v.append(h("div", { class: "warnbox" }, h("b", {}, "Import warnings"), ...V.warnings.map(w => h("div", {}, w))));
    if (active.length) v.append(h("div", { class: "card", style: "margin-bottom:14px" }, h("div", { class: "row" }, h("b", {}, "Running now"), ...active.map(j => h("span", {}, badge(j.status), " ", j.title)), h("a", { href: "#/queue" }, "open queue"))));

    /* left: pipeline */
    const step = (n, title, sub, ok, buttons, gate) => h("div", { class: "step" + (ok ? " ok" : "") + (gate ? " gate" : "") }, h("div", { class: "num" }, ok ? "✓" : n), h("div", {}, h("b", {}, title), h("small", {}, sub)), h("div", { class: "row" }, buttons));
    const R = V.renders || {};
    const left = h("div", { class: "card" }, h("h2", {}, "Pipeline"), h("div", { class: "steps" },
      step(1, "Inspect scene", V.has.inspect ? "report + fingerprints saved" : "camera, lights, materials, missing files", V.has.inspect, h("button", { class: "sm", onclick: () => run("inspect") }, V.has.inspect ? "Re-run" : "Run")),
      step(2, "Blockout movie", g.scene.preview ? `${g.scene.preview.frames} frames ${g.scene.preview.size.join("×")}` : "numbered preview for the director", !!g.scene.preview && g.scene.state !== "stale_preview", h("button", { class: "sm", onclick: () => run("blockout") }, g.scene.preview ? "Re-render" : "Render")),
      step(3, "EXR test + check", R.sample ? `${R.sample.frames} frames ${R.sample.size.join("×")}${V.has.verify_sample ? ", verified" : ""}` : "all passes, checked on pixel values", !!R.sample && V.has.verify_sample, h("button", { class: "sm", onclick: async () => { const a = await run("exr", { kind: "sample" }); if (a) run("verify", { kind: "sample", after: [a] }); } }, R.sample ? "Re-run" : "Run")),
      step(4, "Gate 1: scene approval", g.scene.state.replace(/_/g, " "), sceneOK, badge(g.scene.state), true),
      step(5, "EXR for the AI", R.preview ? `${R.preview.frames} frames ${R.preview.size.join("×")}` : sceneOK ? "ready to render" : "locked until gate 1", !!R.preview, h("button", { class: "sm", disabled: !sceneOK, onclick: () => run("exr", { kind: "preview" }) }, R.preview ? "Re-run" : "Render")),
      step(6, "AI guides", V.has.guides_preview ? "depth, normal, mask, beauty" : "from the EXR", V.has.guides_preview, h("button", { class: "sm", disabled: !sceneOK || !R.preview, onclick: () => run("guides", { kind: "preview" }) }, V.has.guides_preview ? "Re-run" : "Build")),
      step(7, "AI look variants", (g.look.variants || []).length ? (g.look.variants.length + " variant(s)") : "one or many, in parallel", (g.look.variants || []).length > 0, h("button", { class: "sm", disabled: !V.has.guides_preview, onclick: () => go("#/variants/" + shot) }, "Open")),
      step(8, "Gate 2: look approval", g.look.state.replace(/_/g, " "), g.look.state === "approved", badge(g.look.state), true),
      step(9, "Final 4K", relOK ? "released: both approvals match" : held ? "held back by its sequence" : "locked until both gates are approved", false, h("div", { class: "row" }, h("button", { class: "sm", onclick: () => run("final") }, "Plan"), h("button", { class: "sm ok", disabled: !relOK, onclick: () => finalDialog(shot, V) }, "Start…")))));

    /* centre: players, frame stepper, note form */
    const A = persistent("vidA", () => h("video", { controls: true, muted: true, playsinline: true, preload: "auto" }));
    const B = persistent("vidB", () => h("video", { controls: true, muted: true, playsinline: true, preload: "auto" }));
    const pv = g.scene.preview, pp = prevs.find(p => p.version === SV.prev)?.gates.scene.preview;
    const setSrc = (el, p) => { const u = p ? mediaUrl(shot, p.movie, p.sha256) : ""; if (el.dataset.u !== u) { el.dataset.u = u; if (u) el.src = u; else el.removeAttribute("src"); } };
    setSrc(A, pv); setSrc(B, pp);
    const fnum = persistent("fnum", () => h("b", { class: "mono" }, "-"));
    const fr = () => Math.min(S.frame_end, S.frame_start + Math.floor(A.currentTime * S.fps + 1e-6));
    const seek = f => { const t = (f - S.frame_start + 0.5) / S.fps; A.currentTime = t; if (pp) B.currentTime = t; };
    A.ontimeupdate = () => { fnum.textContent = fr(); if (pp && Math.abs(B.currentTime - A.currentTime) > 0.05) B.currentTime = A.currentTime; };
    A.onplay = () => pp && B.play(); A.onpause = () => B.pause();
    const f0 = persistent("f0", () => h("input", { type: "text", size: 4 })), f1 = persistent("f1", () => h("input", { type: "text", size: 4 }));
    const txt = persistent("ntxt", () => h("textarea", { rows: 3, placeholder: "Keep the camera and timing, reduce the fog so the entrance stays visible" }));
    const by = persistent("nby", () => { const i = h("input", { type: "text", placeholder: "your name" }); try { i.value = localStorage.getItem("pv_by") || ""; } catch (e) {} return i; });
    const chg = persistent("nchg", () => h("div", { class: "row" }, ...GROUPS.map(x => h("label", { style: "margin:0;display:flex;gap:4px;align-items:center;color:var(--fg)" }, h("input", { type: "checkbox", value: x }), x))));
    const centre = h("div", {},
      h("div", { class: "card" }, !pv ? h("div", { class: "empty" }, "No blockout yet. Render it in step 2.") : h("div", { class: "vids" + (pp ? "" : " one") }, h("div", {}, h("div", { class: "cap" }, SV.ver + " (revised)"), A), pp ? h("div", {}, h("div", { class: "cap" }, SV.prev + " (previous)"), B) : null),
        pv ? h("div", { class: "row", style: "margin-top:10px" }, h("button", { onclick: () => { A.pause(); seek(Math.max(S.frame_start, fr() - 1)); } }, "◀ frame"), h("button", { onclick: () => A.paused ? A.play() : A.pause() }, "Play / pause"), h("button", { onclick: () => { A.pause(); seek(Math.min(S.frame_end, fr() + 1)); } }, "frame ▶"),
          h("span", {}, "frame ", fnum, " of ", S.frame_start + "–" + S.frame_end), h("button", { onclick: () => { f0.value = fr(); if (!f1.value) f1.value = fr(); } }, "Note start"), h("button", { onclick: () => f1.value = fr() }, "Note end")) : null,
        pv ? h("div", { class: "cap" }, "The frame number is burned into the picture. Both players are locked together.") : null),
      h("div", { class: "card", style: "margin-top:14px" }, h("h2", {}, "Revision note"), h("div", { class: "row" }, h("span", {}, "frames"), f0, "–", f1), h("label", {}, "What should change"), txt, h("label", {}, "These elements may change (everything else must stay as approved)"), chg, h("label", {}, "Name"), by,
        h("div", { class: "row", style: "margin-top:10px" }, h("button", { onclick: () => guard(async () => { try { localStorage.setItem("pv_by", by.value); } catch (e) {} const a = f0.value || fr(), b = f1.value || a; const r = await api("/api/note", { shot, version: V.version, frames: a + "-" + b, text: txt.value, by: by.value || "director", change: [...chg.querySelectorAll("input:checked")].map(x => x.value) }); txt.value = ""; toast("saved " + r.id); SIG = ""; render(true); }) }, "Save note"))));

    /* right: decision + notes */
    const notes = S.notes.filter(n => n.version === SV.ver || V.addresses.includes(n.id));
    const okScene = ["awaiting_review", "reopened"].includes(g.scene.state), okLook = ["awaiting_review", "reopened"].includes(g.look.state);
    const approve = (gate) => { const name = by.value.trim(); if (!name) return toast("enter your name first", true); modal(`Approve the ${gate} gate?`, h("p", {}, `${shot} ${V.version} will be approved by ${name}. The approval is stored against the exact .blend and preview file shown here; if either changes, review reopens.`), [{ label: "Cancel" }, { label: "Approve", cls: "ok", fn: async () => { await api("/api/approve", { shot, version: V.version, gate, by: name }); toast("approved"); SIG = ""; render(true); } }]); };
    const right = h("div", {}, h("div", { class: "card" }, h("h2", {}, "Decision"), h("div", { class: "row" }, badge(g.scene.state, "scene: " + g.scene.state.replace(/_/g, " ")), badge(g.look.state, "look: " + g.look.state.replace(/_/g, " "))),
      g.scene.detail ? h("p", { class: "dim" }, g.scene.detail) : null, g.open_notes ? h("p", { class: "warnbox" }, g.open_notes + (bothOK ? " open note(s) remain. Both gates are already approved." : " open note(s) must be resolved before approval.")) : null,
      ...["scene", "look"].filter(k => g[k].approval?.ignored_notes).map(k => h("p", { class: "warnbox" }, `The ${k} was approved by ${g[k].approval.by} over open note(s): ${g[k].approval.ignored_notes.join(", ")}`)),
      h("div", { class: "row", style: "margin-top:10px" }, h("button", { class: "ok", disabled: !okScene || g.open_notes > 0, onclick: () => approve("scene") }, "Approve scene"), h("button", { class: "ok", disabled: !okLook || g.open_notes > 0, onclick: () => go("#/variants/" + shot) }, "Choose AI look…")),
      h("div", { class: "cap" }, relOK ? "Released: both approvals match the files on disk." : held ? "Both gates are approved. The sequence still holds this shot back from final render." : "Final rendering stays locked until both gates are approved.")),
      h("div", { class: "card", style: "margin-top:14px" }, h("h2", {}, "Notes"), notes.length ? notes.map(n => h("div", { class: "note" }, h("div", { class: "row" }, h("b", {}, n.id), badge(n.status === "open" ? "awaiting_review" : "approved", n.status), h("small", { class: "dim" }, `${n.version} f${n.frame_start}–${n.frame_end} · ${n.by}`)),
        h("div", {}, n.text), h("small", { class: "dim" }, n.change.length ? "may change: " + n.change.join(", ") : "nothing else may change"), n.status === "open" ? h("div", {}, h("button", { class: "sm", onclick: () => modal("Mark note addressed", h("p", {}, "Addressed in " + vs[vs.length - 1].version + "?"), [{ label: "Cancel" }, { label: "Yes", cls: "pri", fn: async () => { await api("/api/resolve", { shot, id: n.id, in: vs[vs.length - 1].version }); SIG = ""; render(true); } }]) }, "Mark addressed")) : null)) : h("div", { class: "dim" }, "No notes yet.")),
      i > 0 ? h("div", { class: "card", style: "margin-top:14px" }, h("h2", {}, "Check preserved elements"), h("p", { class: "dim" }, "Compares " + SV.prev + " with " + SV.ver + " and flags changes no note asked for."), h("button", { onclick: () => run("compare", { old: SV.prev || prevs[prevs.length - 1].version, new: SV.ver }) }, "Compare versions")) : null);
    v.append(h("div", { class: "layout" }, left, centre, right));
  }
};
function finalDialog(shot, V) {
  const c = h("input", { type: "checkbox" }), reason = reasonField(false), by = nameField();
  modal("Start the final 4K render?", h("div", {}, h("p", {}, "This renders the full-size EXR set and builds the final guides. It can take hours and tens of GB of disk. Run 'Plan' first to see the size estimate."), h("label", { style: "display:flex;gap:8px;align-items:center;color:var(--fg)" }, c, "I have read the plan and want to start"), h("label", {}, "Reason (kept with the attempt)"), reason.el, h("label", {}, "Your name"), by.el),
    [{ label: "Cancel" }, { label: "Start", cls: "pri", fn: async () => { if (!c.checked) { toast("tick the box to confirm", true); return false; } if (!by.el.value.trim()) { toast("enter your name first", true); return false; } await api("/api/run", { shot, version: V.version, action: "final", confirm: true, by: by.get(), ...reason.get() }); toast("Final render queued"); } }]);
}

/* ------------------------------------------------------------------ attempts: what every look and final render cost, and why */
const REASONS = { none: "Not given", first: "First round", note: "Review note", description: "Changed description", check: "Failed check", fault: "Technical fault", other: "Other" };
function reasonField(first) {
  const pick = h("select", { class: "full", "aria-label": "Reason" }, Object.entries(REASONS).map(([k, label]) => h("option", { value: k }, label)));
  pick.value = first ? "first" : "none";
  const why = h("input", { type: "text", class: "full", maxlength: 300, value: "", placeholder: "for example N003, or what failed", "aria-label": "Reason details" });
  return { el: h("div", {}, pick, h("div", { style: "height:6px" }), why), pick, get: () => ({ reason: pick.value, why: why.value.trim() }) };
}
const minutes = m => m == null ? "—" : !m ? "0 min" : m < 1 ? "under 1 min" : m < 90 ? m.toFixed(1) + " min" : (m / 60).toFixed(1) + " h";
const STATE = { done: ["approved", "finished"], failed: ["failed", "failed"], cancelled: ["cancelled", "cancelled"], lost: ["failed", "lost"], refused: ["blocked", "not started"], running: ["running", "running"], queued: ["queued", "queued"], unreadable: ["failed", "record cannot be read"] };
const PLACE = { gpu: "this computer's GPU", render: "this computer", remote: "another computer", cloud: "cloud service" };
function totalsText(t) {
  const s = t.status, n = (k, label) => s[k] ? `${s[k]} ${label}` : null;
  return h("div", {}, h("p", {}, h("b", {}, `${t.attempts} attempt${t.attempts === 1 ? "" : "s"}`), t.gpu_minutes || !t.other_minutes ? ` · ${minutes(t.gpu_minutes)} on this computer` : "", t.wasted_minutes ? `, ${minutes(t.wasted_minutes)} of it without a result` : "",
    t.other_minutes ? ` · ${minutes(t.other_minutes)} waiting for other services` : "", t.other_wasted_minutes ? `, ${minutes(t.other_wasted_minutes)} of it without a result` : ""),
    h("p", { class: "dim" }, [n("done", "finished"), n("failed", "failed"), n("cancelled", "cancelled"), n("lost", "lost"), n("refused", "not started"), n("running", "running"), n("queued", "queued")].filter(Boolean).join(" · ")),
    t.later ? h("p", { class: "dim" }, `${t.later} after the first round: ` + Object.entries(t.reasons).map(([k, c]) => `${c} ${REASONS[k].toLowerCase()}`).join(", ")) : null);
}
function attemptsCard(a) {
  return h("div", { class: "card", style: "margin-top:14px;overflow:auto" }, h("h2", {}, "Attempts"), !a.rows.length && !a.unrecorded ? h("p", { class: "dim" }, "Every look and final render will be listed here, with its reason and time.") : totalsText(a.totals),
    a.unrecorded ? h("p", { class: "dim" }, `${a.unrecorded} earlier look(s) were made before attempts were recorded. Their time is not known.`) : null,
    a.rows.length ? h("table", {}, h("thead", {}, h("tr", {}, ["Asked", "What", "Reason", "State and time"].map(t => h("th", {}, t)))), h("tbody", {}, a.rows.map(r => h("tr", {},
      h("td", {}, r.asked ? new Date(r.asked).toLocaleString() : "", h("div", { class: "dim" }, r.by || "no name")), h("td", {}, r.type === "final" ? "Final render" : "AI look", " ", r.version || "", h("div", { class: "dim" }, r.result || "", r.provider ? ` ${r.provider}` : "")),
      h("td", { style: "min-width:130px;overflow-wrap:break-word" }, REASONS[r.reason] || r.reason, r.why ? h("div", { class: "dim" }, r.why) : null), h("td", { style: "min-width:130px;overflow-wrap:break-word" }, badge(...(STATE[r.status] || ["", r.status])), h("div", { class: "dim" }, r.minutes == null ? "" : minutes(r.minutes) + ", ", PLACE[r.place] || ""), r.error ? h("div", { class: "dim" }, r.error) : null))))) : null);
}

/* ------------------------------------------------------------------ AI look variants */
VIEWS.variants = {
  async load(shot) { const [S, P, jobs, attempts] = await Promise.all([api("/api/shots/" + encodeURIComponent(shot)), api("/api/providers"), api("/api/jobs"), api("/api/attempts?shot=" + encodeURIComponent(shot))]); return { S, P, attempts, jobs: jobs.filter(j => j.shot === shot && j.title.startsWith("Look")).slice(0, 12) }; },
  draw(v, { S, P, jobs, attempts }, shot) {
    const V = S.versions[S.versions.length - 1], g = V.gates, vars = g.look.variants || [];
    v.append(h("div", { class: "row sp" }, h("div", {}, h("h1", {}, shot, " · AI look ", h("span", { class: "dim" }, V.version)), h("p", { class: "sub" }, "Generate several looks at once, compare them side by side, approve one.")), h("button", { onclick: () => go("#/shot/" + shot) }, "← Back to shot")));
    const ready = V.has.guides_preview && g.scene.state === "approved";
    if (!ready) v.append(h("div", { class: "warnbox" }, g.scene.state !== "approved" ? "The scene gate has to be approved before any AI look can be made." : "Build the AI guides first (shot page, step 6)."));
    const cfg = persistent("vcfg:" + shot, () => {
      const prov = h("select", { id: "v-prov" }), prompt = h("textarea", { id: "v-prompt", rows: 3, placeholder: "cinematic photograph, brick facade, soft evening light, film grain" });
      const seeds = h("input", { type: "text", id: "v-seeds", value: "1, 2, 3", class: "full" }), str = h("input", { type: "text", id: "v-str", value: "1.0", class: "full" }), ref = pathField("v-ref", "optional reference still", "image");
      const by = h("input", { type: "text", id: "v-by", class: "full", placeholder: "your name" });
      return { prov, prompt, seeds, str, ref, by, reason: reasonField(!attempts?.rows.length && !attempts?.unrecorded) };
    });
    const selectedProvider = cfg.prov.value;
    cfg.prov.innerHTML = ""; P.forEach(p => cfg.prov.append(h("option", { value: p.id, selected:p.id === selectedProvider }, placeOf(p) + " · " + p.name)));
    const parse = s => s.split(/[,\s]+/).filter(Boolean);
    const generate = () => guard(async () => {
      const p = P.find(x => x.id === cfg.prov.value), seeds = parse(cfg.seeds.value).map(Number), strs = parse(cfg.str.value).map(Number);
      if (!seeds.length || !strs.length || [...seeds, ...strs].some(isNaN)) throw new Error("seeds and strengths must be numbers");
      const variants = []; for (const s of seeds) for (const k of strs) variants.push({ seed: s, strength: k });
      const body = { shot, version: V.version, variants: variants.slice(0, 12), provider: p.id, prompt: cfg.prompt.value, by: cfg.by.value, ...cfg.reason.get() };
      const refv = $("#v-ref"); if (refv && refv.value.trim()) body.ref = refv.value.trim();
      const send = async (consent) => { await api("/api/variants", { ...body, accept_cloud_upload: consent, ...(consent ? { destination: p.destination } : {}) }); toast(`${Math.min(12, variants.length)} look job(s) queued`); if (cfg.reason.pick.value === "first") cfg.reason.pick.value = "none"; };
      if (p.local) return send(false);
      if (!p.destination) throw new Error("this provider has no valid service address; check it in Connectors");
      const man = await api(`/api/cloud-manifest/${shot}/${V.version}/${p.id}` + (body.ref ? "?ref=" + encodeURIComponent(body.ref) : ""));
      modal(p.type === "cloud_http" ? "Send files to a cloud service?" : "Send files to another computer?", h("div", {}, h("p", {}, "These files will leave this computer and go to ", h("b", {}, p.name), " at ", h("b", { class: "mono" }, p.destination), ":"), h("ul", {}, ...Object.values(man).map(f => h("li", {}, f.file + " (" + (f.bytes / 1e6).toFixed(1) + " MB)"))), p.destination.startsWith("http:") ? h("p", { class: "warnbox" }, "This connection is not encrypted.") : null, h("p", { class: "dim" }, "The prompt and look settings are sent too. No other project files are uploaded. Check your studio's NDA and the provider's terms before continuing.")),
        [{ label: "Cancel" }, { label: "Send and generate", cls: "pri", fn: async () => { if (!cfg.by.value.trim()) { toast("enter your name to record the consent", true); return false; } await send(true); } }]);
    });
    const left = h("div", { class: "card" }, h("h2", {}, "Generate variants"), h("label", {}, "AI provider"), cfg.prov, h("label", {}, "Prompt (empty = the default in Settings)"), cfg.prompt, h("label", {}, "Seeds (one look per seed)"), cfg.seeds,
      h("label", {}, "Guide strength (one look per value × seed, up to 12)"), cfg.str, h("label", {}, "Reference still"), cfg.ref, h("label", {}, "Reason (kept with the attempt)"), cfg.reason.el, h("label", {}, "Your name (recorded for attempts, approvals and cloud consent)"), cfg.by,
      h("div", { class: "row", style: "margin-top:12px" }, h("button", { class: "pri", disabled: !ready, onclick: generate }, "Generate"), h("a", { href: "#/connectors" }, "Manage providers")),
      jobs.length ? h("div", { style: "margin-top:14px" }, h("h2", {}, "Recent jobs"), ...jobs.map(j => h("div", { class: "row" }, badge(j.status), h("span", { class: "dim" }, j.title)))) : null);
    const vids = vars.map(x => { const el = persistent("vv:" + x.id + x.movie_sha256.slice(0, 8), () => h("video", { controls: true, muted: true, playsinline: true, preload: "auto" })); const u = mediaUrl(shot, x.movie, x.movie_sha256); if (el.dataset.u !== u) { el.dataset.u = u; el.src = u; } return [x, el]; });
    const sync = () => { const t = vids[0] && vids[0][1].currentTime; vids.forEach(([, e]) => { e.currentTime = t; e.play(); }); };
    const by = () => cfg.by.value.trim();
    const grid = vars.length ? h("div", {}, h("div", { class: "row", style: "margin-bottom:10px" }, h("button", { onclick: sync }, "Play all in sync"), h("button", { onclick: () => vids.forEach(([, e]) => e.pause()) }, "Pause all")),
      h("div", { class: "grid g2" }, ...vids.map(([x, el]) => { const chosen = g.look.state === "approved" && g.look.id === x.id; return h("div", { class: "card" }, h("div", { class: "row sp" }, h("b", {}, x.id), chosen ? badge("approved", "chosen") : (!x.current ? badge("stale_preview", "stale") : null)), el,
        h("div", { class: "cap" }, `${x.provider} · seed ${x.settings.seed} · strength ${x.settings.control_strength ?? "-"} · ${x.size.join("×")}`), h("div", { class: "cap" }, x.settings.prompt || ""),
        h("div", { class: "cap" }, x.settings.reference ? `reference still: ${x.settings.reference.name} (${x.settings.reference.sha256.slice(0, 8)})` : x.settings.reference === null ? "no reference still" : "reference still: not recorded"),
        x.crop ? h("div", {}, h("div", { class: "cap" }, "Pixel crop: CG left, look right, native pixels at 2×"), h("video", { controls: true, muted: true, loop: true, playsinline: true, src: mediaUrl(shot, x.crop, x.movie_sha256), style: "width:100%" })) : null,
        h("button", { class: "sm", disabled: !x.current, onclick: () => guard(async () => { await api("/api/run", { shot, version: V.version, action: "crop", look: x.id }); toast("crop queued; it appears here when done"); }) }, x.crop ? "Redo crop (centre)" : "Pixel crop (centre)"),
        h("button", { class: "ok sm", disabled: g.scene.state !== "approved" || !x.current || chosen || g.open_notes > 0, onclick: () => { if (!by()) return toast("enter your name (left panel) first", true); modal("Approve " + x.id + "?", h("p", {}, "This look becomes the approved look for " + shot + " " + V.version + ". Final rendering is released if the scene gate is approved too."), [{ label: "Cancel" }, { label: "Approve this look", cls: "ok", fn: async () => { await api("/api/approve", { shot, version: V.version, gate: "look", by: by(), look_id: x.id }); toast("look approved"); SIG = ""; render(true); } }]); } }, chosen ? "Approved" : "Approve this look")); }))) : h("div", { class: "empty" }, "No variants yet. Generate some on the left.");
    v.append(h("div", { class: "layout two" }, left, h("div", {}, grid, attempts ? attemptsCard(attempts) : null)));
  }
};

/* ------------------------------------------------------------------ connectors */
function planDialog(action, extra = {}) {
  guard(async () => {
    const r = await api("/api/connector/plan", { action, ...extra }); const p = r.plan;
    const body = h("div", {}, p.note ? h("p", {}, p.note) : null, p.size ? h("p", {}, h("b", {}, "Download: "), p.size) : null,
      p.items ? h("div", {}, h("p", {}, h("b", {}, "Total: "), p.total_gb + " GB into ", h("span", { class: "mono" }, p.dest)), h("table", {}, h("tbody", {}, ...p.items.map(i => h("tr", {}, h("td", {}, i.name), h("td", { class: "dim" }, i.folder), h("td", {}, (i.bytes / 1e9).toFixed(2) + " GB" + (i.exact ? "" : " (approx.)"))))))) : null,
      p.cmd ? h("div", {}, h("label", {}, "This will run"), h("div", { class: "log mono", style: "max-height:100px" }, p.cmd.join(" "))) : null);
    modal("Confirm: " + action, body, [{ label: "Cancel" }, { label: p.ok === false && !p.cmd ? "OK" : "Run", cls: "pri", fn: async () => { if (p.ok === false && !p.cmd) return; const r2 = await api("/api/connector/run", { action, ...extra }); toast("Started: see Queue"); setTimeout(() => go("#/queue"), 600); } }]);
  });
}
VIEWS.connectors = {
  async load() { const [c, P] = await Promise.all([api("/api/connectors"), api("/api/providers")]); return { c, P }; },
  draw(v, { c, P }) {
    const dot = ok => h("span", { class: "dot " + (ok ? "ok" : "warn") });
    const head = (x, t) => h("div", { class: "row sp" }, h("h3", {}, dot(x.ok ?? x.found), t || x.name), badge(x.ok ?? x.found ? "ready" : "blocked", (x.ok ?? x.found) ? "ready" : "needs setup"));
    const recheck = h("button", { onclick: () => guard(async () => { await api("/api/connectors?refresh=1"); SIG = ""; render(true); toast("checked"); }) }, "Re-check all");
    v.append(h("div", { class: "row sp" }, h("div", {}, h("h1", {}, "Connectors"), h("p", { class: "sub" }, "Detect, test and set up the software and AI services this studio uses. Nothing is installed or downloaded without showing you the command and size first.")), recheck));

    v.append(h("h2", {}, "Core software"), h("div", { class: "grid g2" },
      h("div", { class: "card" }, head(c.python_env), h("p", { class: "dim" }, c.python_env.advice), h("div", { class: "row" }, ...Object.entries(c.python_env.details || {}).map(([k, ok]) => badge(ok ? "ready" : "blocked", k))),
        h("p",{class:"mono",style:"overflow-wrap:anywhere"},c.python_env.path),
        h("div", { class: "row", style: "margin-top:10px" }, existingTool("python"), h("button", { class: "pri sm", onclick: () => planDialog("python_env.create") }, "Create environment…"), c.python_env.found && !c.python_env.configured ? h("button", { class: "sm", onclick: () => guard(async () => { await api("/api/connector/run", { action: "python_env.apply" }); toast("linked"); }) }, "Use it") : null)),
      h("div", { class: "card" }, head(c.blender), h("p", { class: "dim" }, c.blender.advice, c.blender.version ? " · " + c.blender.version : ""),
        ...(c.blender.candidates || []).map(b => h("div", { class: "row sp" }, h("span", { class: "mono" }, b.path + "  (" + b.version + ")"), h("button", { class: "sm", disabled: !b.ok, onclick: () => guard(async () => { await api("/api/connector/run", { action: "blender.link", path: b.path }); toast("linked"); SIG = ""; render(true); }) }, b.ok ? "Use this" : "needs 4.5"))),
        h("div", { class: "row", style: "margin-top:10px" }, h("button", { class: "sm", onclick: () => guard(async () => { await api("/api/connector/run", { action: "blender.use_bpy" }); toast("using the bpy module"); SIG = ""; render(true); }) }, "Use the bpy module instead"), h("a", { href: "https://www.blender.org/download/", target: "_blank" }, "Download Blender"))),
      h("div", { class: "card" }, head(c.ffmpeg), h("p", { class: "dim" }, c.ffmpeg.advice, c.ffmpeg.path ? " · " + c.ffmpeg.path : ""), existingTool("ffmpeg"), h("button", { class: "sm", disabled: c.ffmpeg.found, onclick: () => planDialog("ffmpeg.install") }, "Install with winget…")),
      h("div", { class: "card" }, head(c.comfyui), h("p", { class: "dim" }, c.comfyui.advice), c.comfyui.gpu ? h("p", {}, c.comfyui.gpu.name + " · " + c.comfyui.gpu.vram_gb + " GB VRAM · ComfyUI " + (c.comfyui.version || "")) : null,
        h("div", { class: "row" }, h("input", { type: "text", value: c.comfyui.url, id: "cf-url", style: "flex:1" }), h("button", { class: "sm", onclick: () => guard(async () => { await api("/api/settings", { section: "comfy", key: "url", value: $("#cf-url").value }); toast("saved"); SIG = ""; render(true); }) }, "Save URL")),
        h("div", { class: "row", style: "margin-top:10px" }, h("button", { class: "sm", onclick: () => planDialog("comfyui.install") }, "Install ComfyUI…"), h("button", { class: "sm", disabled: !(c.comfyui.installs || []).length || c.comfyui.server, onclick: () => planDialog("comfyui.start") }, "Start"), h("button", { class: "sm pri", onclick: () => planDialog("comfyui.models", { models_root: c.comfyui.models_root }) }, "Download missing models…")),
        h("table", { style: "margin-top:10px" }, h("tbody", {}, ...c.comfyui.models.map(m => h("tr", {}, h("td", {}, dot(m.present), m.name), h("td", { class: "dim" }, m.role), h("td", { class: "dim" }, m.approx_gb + " GB"))))))));

    v.append(h("h2", { style: "margin-top:22px" }, "Maya, Houdini, Unreal, After Effects, Nuke"), h("p", { class: "dim" }, "Maya, Houdini and Unreal scenes come in as FBX, Alembic or USD files (New shot → Import); no live link or installed copy is needed. After Effects and Nuke receive hand-off scripts."),
      h("div", { class: "grid g3" }, ...c.apps.map(a => { const key = { maya: "maya_exe", houdini: "houdini_exe", unreal: "unreal_exe", aftereffects: "ae_exe", nuke: "nuke_exe", corridorkey: "corridorkey_dir" }[a.id]; const inp = h("input", { type: "text", class: "full", placeholder: a.kind === "folder" ? "folder containing corridorkey_cli.py (optional)" : "path to the program (optional)", value: a.path || "" });
        return h("div", { class: "card" }, h("div", { class: "row sp" }, h("h3", {}, dot(a.found), a.name), badge(a.found ? "ready" : "queued", a.found ? "found" : "not found")), h("p", { class: "dim" }, a.role + (a.formats ? " · " + a.formats.join(" ") : "")), a.licence ? h("p", { class: "warnbox" }, a.licence) : null, inp,
          h("div", { class: "row", style: "margin-top:8px" }, h("button", { class: "sm", onclick: () => guard(async () => { await api("/api/connector/run", { action: "app.link", key, path: inp.value.trim() }); toast("saved"); SIG = ""; render(true); }) }, "Save path"),
            a.id === "aftereffects" ? h("div", { style: "width:100%" }, h("label", {}, "Keying/masking plugin: effect match name (the ‘CK2.0’ plugin goes here)"), h("input", { type: "text", class: "full", id: "ae-key", placeholder: "e.g. ADBE Keylight 906 or your plugin's match name", onchange: e => guard(() => api("/api/settings", { section: "apps", key: "ae_key_effect", value: e.target.value }).then(() => toast("saved"))) })) : null)); })));

    v.append(h("h2", { style: "margin-top:22px" }, "AI providers"), h("p", { class: "dim" }, "Where the look step runs. The address decides: anything outside this computer, including ComfyUI on another machine, asks for your consent and lists the files first."),
      h("div", { class: "grid g3" }, ...P.map(p => h("div", { class: "card" }, h("div", { class: "row sp" }, h("h3", {}, p.name), badge(p.local ? "ready" : "blocked", placeOf(p).toLowerCase())), h("p", { class: "mono", style: "overflow-wrap:anywhere" }, p.destination || "address not valid"), h("p", { class: "dim" }, p.builtin ? "Built in. Needs ComfyUI and the models above." : p.type === "comfy_custom" ? "Your own ComfyUI workflow, mapped to the guide videos." : "Generic submit → poll → download service. API key: " + (p.has_key ? "stored" : "missing")),
        p.builtin ? null : h("button", { class: "sm bad", onclick: () => modal("Delete " + p.name + "?", h("p", {}, "The provider and its stored key are removed."), [{ label: "Cancel" }, { label: "Delete", cls: "bad", fn: async () => { await api("/api/provider/delete", { id: p.id }); SIG = ""; render(true); } }]) }, "Delete"))),
        h("div", { class: "card" }, h("h3", {}, "Add a provider"), h("div", { class: "row" }, h("button", { class: "sm", onclick: addComfyProvider }, "ComfyUI workflow…"), h("button", { class: "sm", onclick: addCloudProvider }, "Cloud API…")))));
  }
};
function placeOf(p) { return p.local ? "Local" : p.type === "cloud_http" ? "Cloud" : "Other computer"; }
function slug(s) { return s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 30); }
function addComfyProvider() {
  const file = h("input", { type: "file", accept: ".json" }), name = h("input", { type: "text", class: "full", placeholder: "My VACE variant" }), map = h("div", {});
  let graph = null;
  file.onchange = () => guard(async () => {
    graph = JSON.parse(await file.files[0].text());
    if (!graph || Array.isArray(graph.nodes)) throw new Error("this is a UI workflow; in ComfyUI use 'Save (API format)' (enable Dev mode options) and choose that file");
    const { nodes } = await api("/api/provider/inspect-workflow", { workflow: graph }); map.innerHTML = "";
    const opts = (roles) => nodes.filter(n => roles.includes(n.role)).flatMap(n => Object.keys(n.inputs).map(k => ({ v: n.node + "|" + k, l: `#${n.node} ${n.class} · ${k}` })));
    const sel = (key, label, roles, req) => { const s = h("select", { class: "full", "data-k": key }, h("option", { value: "" }, req ? "(choose)" : "(not used)"), ...opts(roles).map(o => h("option", { value: o.v }, o.l))); map.append(h("label", {}, label), s); };
    sel("guide_video", "Depth guide video goes to…", ["video"], true); sel("mask_video", "Mask video goes to…", ["video"]); sel("reference_image", "Reference image goes to…", ["image"]);
    sel("prompt", "Prompt text goes to…", ["text"]); sel("seed", "Seed goes to…", ["sampler", "seed"]); sel("steps", "Steps go to…", ["sampler"]);
  });
  modal("Add a ComfyUI workflow", h("div", {}, h("p", { class: "dim" }, "Export your workflow from ComfyUI with Save (API format), then choose it here and say which inputs receive what."), h("label", {}, "Name"), name, h("label", {}, "Workflow file (API format .json)"), file, map),
    [{ label: "Cancel" }, { label: "Save", cls: "pri", fn: async () => { if (!graph) throw new Error("choose a workflow file"); const m = {}; map.querySelectorAll("select").forEach(s => { if (s.value) { const [node, input] = s.value.split("|"); m[s.dataset.k] = { node, input }; } }); if (!m.guide_video) throw new Error("choose where the depth guide goes");
      await api("/api/provider/save", { id: slug(name.value) || "custom", definition: { type: "comfy_custom", name: name.value || "Custom ComfyUI workflow", workflow: graph, map: m } }); toast("provider saved"); SIG = ""; render(true); } }]);
}
const CLOUD_TEMPLATE = { type: "cloud_http", name: "My cloud video API", base_url: "https://api.example.com",
  auth: { header: "Authorization", scheme: "Bearer" },
  submit: { method: "POST", path: "/v1/jobs", body: "multipart", files: { video: "guide_depth.mp4", mask: "guide_mask.mp4" }, fields: { prompt: "{prompt}", seed: "{seed}" } },
  job_id_path: "id", poll: { path: "/v1/jobs/{id}", interval: 5, status_path: "status", done: ["succeeded"], failed: ["failed"], timeout: 3600 }, result_path: "output.url" };
function addCloudProvider() {
  const id = h("input", { type: "text", class: "full", placeholder: "my_cloud" }), key = h("input", { type: "password", class: "full", placeholder: "API key (stored for this Windows user only)" }), t = h("textarea", { rows: 16, class: "mono" }, JSON.stringify(CLOUD_TEMPLATE, null, 2));
  modal("Add a cloud API", h("div", {}, h("p", { class: "dim" }, "Describe the service's endpoints once. No vendor-specific code is included: fill in the paths and JSON fields from the provider's API documentation."), h("label", {}, "Short id"), id, h("label", {}, "API key"), key, h("label", {}, "Definition (JSON)"), t),
    [{ label: "Cancel" }, { label: "Save", cls: "pri", fn: async () => { await api("/api/provider/save", { id: id.value.trim(), definition: JSON.parse(t.value), key: key.value || undefined }); toast("provider saved"); SIG = ""; render(true); } }]);
}

/* ------------------------------------------------------------------ hand-off */
VIEWS.handoff = {
  async load(shot) { const o = await api("/api/overview"); const sel = shot || (o.shots[0] && o.shots[0].shot); const S = sel ? await api("/api/shots/" + encodeURIComponent(sel)) : null; return { o, S, sel }; },
  draw(v, { o, S, sel }) {
    v.append(h("h1", {}, "Hand-off"), h("p", { class: "sub" }, "Send the AI look and CG passes to After Effects for keying and masking, and to Nuke for final compositing and shot blending. Files are referenced where they are, not copied."));
    if (!S) { v.append(h("div", { class: "empty" }, "Create a shot first.")); return; }
    const V = S.versions[S.versions.length - 1], looks = V.gates.look.variants || [];
    const shotSel = h("select", { onchange: e => go("#/handoff/" + e.target.value) }, ...o.shots.map(s => h("option", { value: s.shot, selected: s.shot === sel }, s.shot)));
    const lookSel = persistent("hlook:" + sel, () => h("select", {})); lookSel.innerHTML = ""; lookSel.append(h("option", { value: "" }, "(CG only)"), ...looks.map(l => h("option", { value: l.id, selected: V.gates.look.id === l.id }, l.id)));
    const size = persistent("hsize", () => h("input", { type: "text", value: "3840x2160" })), out = persistent("hout:" + sel, () => h("div", {}));
    const show = (r, kind) => { out.innerHTML = ""; out.append(h("div", { class: "card", style: "margin-top:14px" }, h("h3", {}, kind + " package written"), h("p", { class: "mono" }, r.script), ...(r.warnings || []).map(w => h("p", { class: "warn" }, "Warning: " + w)), ...["run", "build", "render", "ck_run"].filter(k => r[k]).map(k => h("div", {}, h("label", {}, k === "run" ? "Run in After Effects" : k === "build" ? "Build the comp (Nuke)" : k === "ck_run" ? "Then run CorridorKey (terminal)" : "Render (Nuke)"), h("div", { class: "log mono", style: "max-height:70px" }, r[k]))), h("p", { class: "dim" }, "Not tested against the real application by the author. Run it on a copy first."))); };
    const keyEff = h("input", { type: "text", class: "full", placeholder: "keying plugin effect match name (optional)" });
    const blend = persistent("hblend", () => h("input", { type: "text", class: "full", placeholder: "other shots to blend after this one, e.g. SH020, SH030" })), ov = persistent("hov", () => h("input", { type: "number", value: 8, style: "width:70px" }));
    v.append(h("div", { class: "row" }, h("span", {}, "Shot"), shotSel, h("span", {}, "Look"), lookSel, h("span", {}, "Size"), size));
    const plate = persistent("hplate:" + sel, () => h("input", { type: "text", class: "full", placeholder: "live-action plate: movie, folder of frames, or one frame (green / blue screen)" }));
    const hint = persistent("hhint:" + sel, () => h("input", { type: "text", class: "full", placeholder: "alpha hint / roto matte (optional): movie or frames" }));
    const plKey = persistent("hplkey", () => h("input", { type: "text", class: "full", placeholder: "keyer effect match name, e.g. the CorridorKey one (see tools/ae_print_matchnames.jsx)" }));
    const fgPath = persistent("hfg:" + sel, () => h("input", { type: "text", class: "full", placeholder: "keyed foreground (RGB + alpha): folder or a frame" }));
    const fgCs = persistent("hfgcs", () => h("input", { type: "text", class: "full", placeholder: "foreground colour space in Nuke (optional), e.g. sRGB" }));
    const fgPm = persistent("hfgpm", () => h("input", { type: "checkbox", checked: true }));
    v.append(h("div", { class: "card", style: "margin-top:14px" }, h("h3", {}, "Live-action plate · key in After Effects, replace the background in Nuke"),
      h("p", { class: "dim" }, "For shots with a green or blue screen: step 1 builds an After Effects comp that applies your keyer (e.g. CorridorKey 2.0) and queues the keyed foreground; step 2 (the Nuke card) merges that foreground over the Blender render. The Blender camera must already match the plate's camera: this app does not track cameras."),
      plate, hint, plKey, h("div", { class: "row", style: "margin-top:10px" }, h("button", { class: "pri", onclick: () => guard(async () => show(await api("/api/handoff", { shot: sel, target: "ae_plate", plate: plate.value, alpha_hint: hint.value || undefined, key_effect: plKey.value || undefined }), "After Effects plate")) }, "Create plate script"), h("button", { onclick: () => guard(async () => show(await api("/api/handoff", { shot: sel, target: "ck_prepare", plate: plate.value, alpha_hint: hint.value || undefined }), "CorridorKey (free CLI) folder")) }, "Prepare CorridorKey folder (free CLI, no After Effects)"))));
    const agName = persistent("hagname", () => h("input", { type: "text", class: "full", placeholder: "name for this matte job (optional)" }));
    const rotoMatte = persistent("hroto:" + sel, () => h("input", { type: "text", class: "full", placeholder: "matte folder from Join (grey frames): plate above + this = rotoed element on top" }));
    const rotoEr = persistent("hroer", () => h("input", { type: "number", value: 0, min: 0, step: 0.5, style: "width:80px" }));
    const rotoBl = persistent("hrobl", () => h("input", { type: "number", value: 0, min: 0, step: 0.5, style: "width:80px" }));
    const transp = persistent("htransp", () => h("input", { type: "checkbox", onchange: e => guard(() => api("/api/settings", { section: "defaults", key: "film_transparent", value: e.target.checked }).then(() => toast("saved: re-render the EXRs for it to apply"))) }));
    v.append(h("div", { class: "card", style: "margin-top:14px" }, h("h3", {}, "No green screen: rotoed elements from ordinary footage (LTX Alpha Gen)"),
      h("p", { class: "dim" }, "Alpha Gen (beta) makes a matte of the footage's main subject by itself; you cannot choose which element. Order in the comp: plate, then your 3D mid-ground, then the matted part of the plate on top. The model itself runs outside this app (large GPU or a hosted service): this app cuts the clips to its limits and rebuilds the matte from the results. Use the plate field above."),
      agName, h("div", { class: "row", style: "margin-top:10px" },
        h("button", { onclick: () => guard(async () => show(await api("/api/handoff", { shot: sel, target: "ag_prepare", plate: plate.value, name: agName.value || undefined }), "Alpha Gen clips")) }, "1 · Prepare clips"),
        h("button", { onclick: () => guard(async () => show(await api("/api/handoff", { shot: sel, target: "ag_join", name: agName.value || undefined }), "Matte rebuilt")) }, "2 · Join results into a matte")),
      h("label", { class: "row", style: "margin-top:10px" }, transp, h("span", {}, "render the 3D with a transparent background (needed for a mid-ground; re-render the EXRs after ticking)")),
      rotoMatte, h("div", { class: "row" }, h("span", {}, "matte erode px"), rotoEr, h("span", {}, "soften px"), rotoBl, h("span", { class: "dim" }, "used by the Nuke card")),
      h("p", { class: "dim" }, "The matte folder can also go into 'Prepare CorridorKey folder' above as the alpha hint.")));
    v.append(h("div", { class: "grid g2", style: "margin-top:14px" },
      h("div", { class: "card" }, h("h3", {}, "After Effects · keying and masking"), h("p", { class: "dim" }, "Builds a comp: AI look on top, the guide mask as a luma matte, the CG beauty underneath. Applies your keying plugin if you enter its match name."), keyEff, h("div", { class: "row", style: "margin-top:10px" }, h("button", { class: "pri", onclick: () => guard(async () => show(await api("/api/handoff", { shot: sel, target: "ae", look_id: lookSel.value || undefined, size: size.value, key_effect: keyEff.value || undefined }), "After Effects")) }, "Create script"))),
      h("div", { class: "card" }, h("h3", {}, "Nuke · compositing and shot blending"), h("p", { class: "dim" }, "Builds the comp graph with a cross-dissolve into following shots and a half-float EXR write. Add the keyed foreground below to merge it over the Blender render."), blend, fgPath, fgCs, h("label", { class: "row" }, fgPm, h("span", {}, "foreground is premultiplied (untick if the keyer wrote Straight)")), h("div", { class: "row", style: "margin-top:10px" }, h("span", {}, "overlap"), ov, h("span", { class: "dim" }, "frames"), h("button", { class: "pri", onclick: () => guard(async () => show(await api("/api/handoff", { shot: sel, target: "nuke", look_id: lookSel.value || undefined, size: size.value, overlap: Number(ov.value), roto: rotoMatte.value ? { plate: plate.value, matte: rotoMatte.value, colorspace: fgCs.value, erode: Number(rotoEr.value), blur: Number(rotoBl.value) } : undefined, fg: fgPath.value ? { path: fgPath.value, colorspace: fgCs.value, premultiplied: fgPm.checked } : undefined, blend_with: blend.value.split(/[,\s]+/).filter(Boolean).map(s => ({ shot: s })) }), "Nuke")) }, "Create script")))), out);
    v.append(out);
  }
};

$("#newshot").onclick = newShotDialog;
$("#toggle").onclick = () => {
  const hidden = $("#shell").classList.toggle("closed");
  $("#toggle").setAttribute("aria-expanded", String(!hidden));
};

function uiButton(text, onclick, cls = "") {
  return h("button", {class: cls, onclick: () => guard(onclick)}, text);
}
function choice(label, values) {
  return h("select", {"aria-label":label, title:label}, values.map(value => h("option", {value}, value)));
}
VIEWS.home = {
  load: () => api("/api/briefs"),
  draw(v, briefs) {
    const draft = persistent("brief", () => h("textarea", {rows:4, maxlength:5000,
      placeholder:"Describe your shot. What should change, and what must stay exactly as filmed?",
      "aria-label":"Shot brief"}));
    const workflow = persistent("route", () => choice("Workflow", ["Live action","3D render","Hybrid"]));
    const budget = persistent("budget", () => choice("Budget preference", ["Offline","Economy","Balanced","Quality"]));
    const save = uiButton("Save brief ↑", async () => {
      const body = draft.value.trim();
      if (!body) return draft.focus();
      save.disabled = true;
      try {
        await api("/api/production", {action:"brief", body, route:workflow.value, budget:budget.value});
        if (draft.value.trim() === body) draft.value = "";
        toast("Saved in this workspace");
        await render(true);
      } finally { save.disabled = false; }
    }, "pri");
    v.append(h("div", {class:"home"},
      h("div", {class:"intro"}, h("h1", {}, "What are we working on?"),
        h("p",{class:"dim"},"Plan a shot, find an asset or pick up a review.")),
      h("div", {class:"composer"}, draft, h("div", {class:"row"}, workflow, budget, h("span",{class:"grow"}), save)),
      h("p",{class:"hint"},"Briefs stay local. Saving a brief doesn’t run a model or spend credits."),
      h("div", {class:"row shortcuts"},
        uiButton("Project setup", projectWizard), uiButton("Create shot", newShotDialog), uiButton("Browse library", () => go("#/library")),
        uiButton("Review shots", () => go("#/dashboard")), uiButton("Check setup", () => go("#/setup"))),
      h("h2", {}, "Saved briefs"),
      briefs.length ? briefs.map(b => h("details", {class:"brief"},
        h("summary", {}, b.body.split("\n")[0].slice(0,80)),
        h("p",{class:"dim"}, b.route + " · " + b.budget + " · " + new Date(b.recorded).toLocaleString()),
        h("p", {style:"white-space:pre-wrap"}, b.body),
        uiButton("Plan a shot", () => chooseShot(b), "pri"), " ",
        uiButton("Use as draft", () => {
          if (draft.value.trim() && !confirm("Replace the current draft?")) return;
          draft.value=b.body; workflow.value=b.route; budget.value=b.budget; draft.focus();
        }))) : h("p",{class:"dim"},"Your latest 30 briefs will appear here.")));
  }
};

const library = {source:"bridge", search:"", offset:0, selected:new Set()};
async function playProxy(item, button) {
  button.disabled = true;
  button.textContent = "Preparing…";
  try {
    const res = await fetch("/api/library/proxy", {method:"POST",
      headers:{"X-PV-Token":T,"Content-Type":"application/json"},body:JSON.stringify({id:item.id})});
    if (!res.ok) throw new Error((await res.json()).error);
    const url = URL.createObjectURL(await res.blob());
    const video = h("video", {controls:true, autoplay:true, muted:true, src:url, class:"full"});
    modal(item.name, h("div", {}, video, h("p",{class:"dim"},"Silent preview · first 10 seconds at most")),
      [{label:"Close",fn:()=>{video.pause(); URL.revokeObjectURL(url);}}]);
  } finally {button.disabled=false; button.textContent="Play preview";}
}
VIEWS.library = {
  load: () => api("/api/library?" + new URLSearchParams({source:library.source,search:library.search,offset:library.offset})),
  draw(v, data) {
    const bridge = data.source === "bridge";
    const load = (source, offset=0, search=library.search) => {
      Object.assign(library,{source,search,offset}); return render(true);
    };
    const search = h("input", {type:"search", value:library.search, placeholder:"Search indexed paths", "aria-label":"Search indexed paths"});
    const find = () => load(data.source,0,search.value);
    search.onkeydown = e => {if(e.key==="Enter") find();};
    const scan = uiButton(data.busy ? "Indexing…" : "Refresh index", async () => {
      await api("/api/library/scan",{source:data.source});
      await load(data.source);
    });
    scan.disabled = data.busy || !data.available;
    const copy = uiButton("Copy folders", async () => {
      const paths = Array.from(library.selected);
      if (!paths.length) return;
      if (paths.some(p=>p.includes(";"))) throw new Error("The plugin splits paths on semicolons. Rename via the asset owner first.");
      const lines = paths.join("\n");
      try { await navigator.clipboard.writeText(lines); toast("Paste into the GunaVFX Blender importer"); }
      catch { modal("Copy folders for Blender", h("textarea", {class:"full",rows:8,readonly:true,value:lines})); }
    },"pri");
    const update = () => { copy.textContent="Copy folders (" + library.selected.size + ")"; copy.disabled=!library.selected.size; };
    update();
    const link = uiButton("Link folder", async () => {
      if (!window.pywebview?.api?.link_library) return toast("Choose folders in the desktop app or configure .pv/libraries.json.");
      if (await window.pywebview.api.link_library(data.source)) {
        if (bridge) library.selected.clear();
        await load(data.source,0,"");
      }
    });
    v.append(h("div",{class:"row"},h("h1",{},"Asset library"),h("span",{class:"grow"}),link,scan),
      h("p",{class:"dim"},data.roots[data.source] || "Add a folder in the workspace’s .pv/libraries.json"),
      h("div",{class:"row"},
        uiButton("Bridge · FBX",()=>load("bridge",0,""),bridge?"pri":""),
        uiButton("Stock footage",()=>load("stock",0,""),bridge?"":"pri"),
        search, uiButton("Search",find),h("span",{class:"grow"}),bridge?copy:null,
        bridge?uiButton("Clear",()=>{library.selected.clear();return render(true);}):null),
      h("p",{class:"dim"},data.total.toLocaleString()+" results · "+(data.available?"Source available":"Source offline")+" · "+data.message),
      h("p",{class:"dim"},bridge?"Select folders, then paste the batch into your Blender importer.":"Previews are created on demand. Original clips stay untouched."));
    if (!data.items.length) v.append(h("div",{class:"empty"},library.search?"No matches. Try another search.":"Refresh the index to discover local assets."));
    v.append(h("div",{class:"assets"},data.items.map(item=>{
      const box=h("input",{type:"checkbox",checked:library.selected.has(item.path),onchange:()=>{
        if (box.checked) library.selected.add(item.path); else library.selected.delete(item.path); update();
      }});
      const play=uiButton("Play preview",()=>playProxy(item,play));
      const picture=bridge && item.preview && data.available ?
        h("img",{loading:"lazy",class:"assetPic",alt:"",src:"/api/thumbnail?id="+item.id+"&t="+encodeURIComponent(T),
          onerror:e=>{e.target.hidden=true;}}) : null;
      return h("div",{class:"card asset",title:item.path}, picture,
        h("small",{class:"dim"},item.category || data.source),
        bridge?h("label",{class:"row"},box,item.name):h("strong",{},item.name),
        bridge?null:play);
    })));
    const prev=uiButton("Previous",()=>load(data.source,data.offset-data.pageSize));
    const next=uiButton("Next",()=>load(data.source,data.offset+data.pageSize));
    prev.disabled=!data.offset; next.disabled=data.offset+data.pageSize>=data.total;
    v.append(h("div",{class:"row"},prev,String(Math.floor(data.offset/data.pageSize)+1),next),
      h("p",{class:"dim"},"Drive reference · "+(data.roots.drive || "Unlinked")+" · No Studio uploads"));
  }
};

async function chooseShot(brief) {
  const board = await api("/api/production");
  if (!board.project || !board.shots.length) {
    modal("Plan a shot", h("p",{}, !board.project ? "Set up this project in Production, then return to your saved brief." : "Create a shot first, then return to this saved brief."),
      [{label:"Cancel"}, {label:"Open production",cls:"pri",fn:()=>go("#/production")}]);
    return;
  }
  const list = choice("Shot", board.shots.map(s => s.shot + " · " + s.latest));
  modal("Choose a shot", h("div",{},h("p",{class:"dim"},"The plan applies only to this revision."), list),
    [{label:"Cancel"}, {label:"Continue",cls:"pri",fn:async()=>{
      const s = board.shots[list.selectedIndex];
      const plans = await api("/api/plans?shot=" + encodeURIComponent(s.shot));
      const prior = plans.find(p => p.version === s.latest);
      editPlan(brief, s.shot, s.latest, prior, s.assignment?.artist);
      return false;
    }}]);
}

function editPlan(brief, shot, version, prior, assigned) {
  const current = prior?.brief_id === brief.id ? prior : null;
  const artist = h("input",{class:"full",maxlength:80,value:assigned || current?.artist || ""});
  const protectedText = h("textarea",{rows:3,maxlength:1200,value:current?.protected || "",
    placeholder:"Keep the original actor, window sign and camera move…"});
  const taskList = h("div",{});
  function addTask(label="",done=false) {
    const input = h("input",{type:"text",class:"grow",value:label,maxlength:180,"aria-label":"Task"});
    const ticked = h("input",{type:"checkbox",checked:done,"aria-label":"Completed"});
    const row = h("div",{class:"row",style:"margin:6px 0"},ticked,input,
      uiButton("Remove",()=>row.remove()));
    taskList.append(row);
  }
  const steps = ["Review source, timing and color settings"];
  if (brief.route !== "3D render") steps.push("Check tracking and foreground mattes");
  if (brief.route !== "Live action") steps.push("Stage assets and check 3D layout");
  steps.push("Compare the hero frame against protected elements","Review motion and composite edges","Check delivery requirements");
  if (current) current.tasks.forEach(t => addTask(t.label,t.done));
  else steps.forEach(t=>addTask(t));
  const body = h("div",{},
    h("p",{},brief.body),
    h("p",{class:"dim"},brief.route+" · "+brief.budget+" preference · Manual checklist only. No masking, approvals or model jobs."),
    prior && !current ? h("p",{class:"warnbox"},"Saving starts a new plan. The previous plan remains in history.") : null,
    h("label",{},"Artist",artist), h("label",{},"Protected elements",protectedText),
    h("h3",{},"Tasks"), taskList, uiButton("+ Task",()=>addTask()));
  modal(shot+" · "+version, body,[{label:"Cancel"},{label:"Save plan",cls:"pri",fn:async()=>{
    const tasks = Array.from(taskList.children,row=>({label:row.children[1].value,done:row.children[0].checked}));
    try {
      await api("/api/production",{action:"plan",brief_id:brief.id,previous:prior?.id ?? null,
        shot,version,artist:artist.value,protected:protectedText.value,tasks});
    } catch(e) {toast(e.message,true);return false;}
    SV.shot=shot; SV.ver=version;
    if (location.hash === "#/shot/"+shot) await render(true);
    else go("#/shot/"+shot);
  }}]);
}

function planCard(history, editable) {
  const p = history[0];
  const summary = r => h("div",{style:"white-space:pre-wrap;overflow-wrap:anywhere"},
    h("p",{},r.body), h("p",{},h("b",{},"Protect · "),r.protected),
    h("ol",{},r.tasks.map(t=>h("li",{},t.done?"✓ ":"○ ",t.label))));
  return h("section",{class:"card",style:"margin-bottom:14px"},
    h("div",{class:"row sp"},h("strong",{},"Shot plan · "+p.tasks.filter(t=>t.done).length+"/"+p.tasks.length+" tasks"),
      h("span",{class:"dim"},p.artist+" · "+p.route+" · "+p.budget+" preference"),
      editable ? uiButton("Update tasks",()=>editPlan({id:p.brief_id,body:p.body,route:p.route,budget:p.budget},p.shot,p.version,p)) : null),
    h("details",{},h("summary",{},"Brief and history ("+history.length+")"),summary(p),
      history.slice(1).map(r=>h("details",{},h("summary",{},r.artist+" · "+new Date(r.recorded).toLocaleString()),summary(r)))));
}


async function projectWizard() {
  const endpoint = "/api/project/setup";
  const cfg = await api(endpoint);
  const info = {...cfg.project,...cfg.options};
  const fields = {};
  const details = h("div",{class:"wizardFields"},
    [["name","Project name",100],["code","Project code",24],["client","Client (optional)",100],["supervisor","Supervisor (optional)",80]]
      .map(([key,label,max])=>{
        fields[key]=h("input",{type:"text",class:"full",maxlength:max,value:info[key] || ""});
        return h("label",{},label,fields[key]);
      }));
  const check = {};
  const preset = choice("Folder template",[...Object.keys(cfg.presets),"Custom"]);
  preset.value = info.template || (cfg.project ? "Existing structure" : "Personal");
  const initial = info.groups || cfg.presets[preset.value];
  const groups = h("div",{class:"wizardFields"}, Object.entries(cfg.groups).map(([id,title])=>{
    check[id]=h("input",{type:"checkbox",checked:initial.includes(id),onchange:()=>{preset.value="Custom";}});
    return h("label",{class:"row"},check[id],title);
  }));
  preset.onchange=()=>{
    const keys=cfg.presets[preset.value];
    if(keys) Object.entries(check).forEach(([id,box])=>{box.checked=keys.includes(id);});
  };
  const locationLine=()=>h("p",{class:"mono",style:"overflow-wrap:anywhere"},cfg.workspace);
  const cancel={label:"Cancel"};
  function identity() {
    modal("1 / 3   Project details",h("div",{},
      h("p",{class:"dim"},cfg.project?"Edit this workspace’s project. Existing shots and logs stay linked.":"Set up one project in the open workspace."),
      locationLine(),details,
      h("p",{class:"dim"},"Shot defaults stay in Settings. This wizard keeps existing paths and approvals.")),
      [cancel,{label:"Choose folders →",cls:"pri",fn:()=>{
        if (!fields.name.value.trim() || !fields.code.value.trim()) {
          toast("Enter a project name and code.",true);return false;
        }
        folders();return false;
      }}]);
  }
  function folders() {
    let pending=false;
    modal("2 / 3   Folder template",h("div",{},locationLine(),preset,groups,
      h("p",{class:"dim"},"Choose Existing structure to save details only. Deselecting a folder never removes it.")),
      [cancel,{label:"Back",fn:()=>{identity();return false;}},{label:"Preview →",cls:"pri",fn:async()=>{
        if (pending) return false;
        pending=true;
        const payload = {revision:cfg.revision,prior:cfg.project,
          groups:Object.keys(check).filter(k=>check[k].checked),
          ...Object.fromEntries(Object.entries(fields).map(([k,input])=>[k,input.value.trim()]))};
        try {review(payload,await api(endpoint,{...payload,action:"preview"}));}
        catch(e){toast(e.message,true);}
        finally{pending=false;}
        return false;
      }}]);
  }
  function review(payload,plan) {
    let pending=false;
    const rows=Object.entries(plan.folders);
    const blocked=rows.some(([,a])=>a==="blocked");
    const count=rows.filter(([,a])=>a==="create").length;
    const actions=[cancel,{label:"Back",fn:()=>{folders();return false;}}];
    if (!blocked) actions.push({label:count?"Save & create "+count+" folders":"Save details",cls:"pri",fn:async()=>{
      if (pending) return false;
      pending=true;
      try {
        const result=await api(endpoint,{...payload,action:"apply",signature:plan.signature});
        toast("Project saved · "+result.created+" folders created");
        if (route().name==="production") await render(true);
        else go("#/production");
      } catch(e){toast(e.message,true); return false;}
      finally{pending=false;}
    }});
    modal("3 / 3   Review changes",h("div",{},
      h("strong",{},plan.code+" · "+plan.name+" · "+plan.options.template),locationLine(),
      blocked?h("p",{class:"warnbox"},"A file, link or unavailable path blocks setup. Go back and deselect its group."):null,
      rows.length?h("div",{class:"folderRows"},rows.map(([path,action])=>h("div",{class:"row sp"},
        h("span",{class:"mono"},path),badge(({create:"ready",keep:"approved",blocked:"blocked"})[action],action)))):
        h("p",{},"No project folders will be created."),
      h("p",{class:"dim"},"Existing files and folders will stay in place.")),actions);
  }
  identity();
}

tick(); TIMER = setInterval(tick, 3000);
