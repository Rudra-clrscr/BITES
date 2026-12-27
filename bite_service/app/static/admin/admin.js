// BONC Bites admin: the /admin page. Talks only to this service's /v1/bite/admin/* endpoints,
// with the admin's BONC sign-in token (kept in this browser tab only: sessionStorage).
// Everything from the database is put on the page as text (textContent), never as HTML.
(() => {
  "use strict";
  const ROOT = document.body.dataset.root || "";
  const API = ROOT + "/v1/bite";
  const KEY = "bonc-bites-admin-token";
  const REASONS = { spam: "Spam", abusive: "Abusive or hateful", misleading: "Misleading or false", adult: "Adult content",
                    violent: "Violence", copyright: "Copyright", other: "Other" };
  const $ = (id) => document.getElementById(id);
  const nf = new Intl.NumberFormat("en-IN");
  const cf = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
  const num = (n) => (Math.abs(n) < 10000 ? nf.format(n) : cf.format(n));

  let token = sessionStorage.getItem(KEY) || "";
  const state = {
    tab: "overview", days: 30, stats: null,
    bites: { page: 1, search: "", status: "live", language: "", location: "", days: "0", sort: "newest", author: null, authorName: "" },
    members: { page: 1, search: "", days: "0", sort: "bites" },
  };

  // ------------------------------------------------------------------ DOM helpers
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : String(v));
    }
    for (const kid of kids.flat(Infinity)) {
      if (kid == null || kid === false) continue;
      el.append(kid instanceof Node ? kid : String(kid));
    }
    return el;
  }
  // replaceChildren() would print null and "[object ...]": drop the empty, flatten the lists
  const kids = (...list) => list.flat(Infinity).filter((k) => k != null && k !== false && k !== "");
  function s(tag, attrs) {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v != null) el.setAttribute(k, String(v));
    return el;
  }
  const fmtDate = (iso, withTime) => {
    if (!iso) return "";
    const d = new Date(iso);
    return d.toLocaleString("en-IN", withTime ? { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }
                                              : { day: "numeric", month: "short", year: "numeric" });
  };
  const STATUS = { live: ["✓", "Live"], removed: ["⚑", "Removed by admin"], deleted: ["–", "Deleted by author"] };
  function pill(status) {
    const [icon, word] = STATUS[status] || ["", status];
    const cls = status === "live" ? "live" : status === "removed" ? "removed" : "";
    return h("span", { class: "pill " + cls }, h("span", { "aria-hidden": "true", text: icon }), word);
  }
  function showError(where, err) {
    const el = $(where);
    el.textContent = err ? err.message || String(err) : "";
    el.hidden = !err;
  }

  // ------------------------------------------------------------------ the API
  async function call(method, path, body) {
    const headers = { Accept: "application/json" };
    if (token) headers["X-Bonc-Token"] = token;
    if (body !== undefined) headers["Content-Type"] = "application/json";
    let r;
    try {
      r = await fetch(API + path, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
    } catch (e) {
      throw new Error("The Bite service could not be reached. Check the connection and try again.");
    }
    let json = null;
    try { json = await r.json(); } catch (e) { /* not JSON */ }
    const code = json && json.Data && json.Data.code;
    if (path !== "/admin/login" && (r.status === 401 || code === "not_admin")) {
      signOut(code === "not_admin" ? "This BONC account is not an Admin or SuperAdmin."
                                   : "Your BONC sign-in has expired. Sign in again.");
      const e = new Error("signed out"); e.signedOut = true; throw e;
    }
    if (!r.ok || !json || json.Success === false) {
      const e = new Error((json && json.Message) || `The service answered ${r.status}.`);
      e.code = code; e.status = r.status; throw e;
    }
    return json.Data;
  }
  const query = (params) => {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) if (v !== "" && v != null) q.set(k, v);
    return q.toString() ? "?" + q : "";
  };

  // ------------------------------------------------------------------ signing in
  function showSignIn(message) {
    $("app").hidden = true; $("who").hidden = true; $("signIn").hidden = false;
    showError("signInError", message ? new Error(message) : null);
    $("email").focus();
  }
  function signOut(message) {
    token = ""; sessionStorage.removeItem(KEY);
    closeDrawer();
    showSignIn(message);
  }
  function showApp(me) {
    $("signIn").hidden = true; $("app").hidden = false; $("who").hidden = false;
    $("whoName").textContent = me.Name || "Admin";
    selectTab(state.tab);
  }
  async function start() {
    if (!token) return showSignIn();
    try {
      showApp(await call("GET", "/admin/me"));
    } catch (e) {
      if (!e.signedOut) showSignIn(e.message);
    }
  }
  $("signInForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const btn = $("signInBtn");
    btn.disabled = true; btn.textContent = "Signing in…";
    showError("signInError", null);
    try {
      const d = await call("POST", "/admin/login", { EmailId: $("email").value.trim(), Password: $("password").value });
      token = d.AuthToken; sessionStorage.setItem(KEY, token);
      $("password").value = "";
      showApp(d);
    } catch (e) {
      showError("signInError", e);
    } finally {
      btn.disabled = false; btn.textContent = "Sign in";
    }
  });
  $("tokenBtn").addEventListener("click", () => {
    const t = $("tokenInput").value.trim().replace(/^Bearer\s+/i, "");
    if (!t) return;
    token = t; sessionStorage.setItem(KEY, token); $("tokenInput").value = "";
    start();
  });
  $("signOut").addEventListener("click", () => signOut());

  // ------------------------------------------------------------------ tabs
  function selectTab(name) {
    state.tab = name;
    document.querySelectorAll(".tab").forEach((t) => t.setAttribute("aria-selected", String(t.dataset.tab === name)));
    document.querySelectorAll(".panel").forEach((p) => { p.hidden = p.id !== "tab-" + name; });
    showError("appError", null);
    ({ overview: loadOverview, bites: loadBites, members: loadMembers })[name]();
  }
  document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => selectTab(t.dataset.tab)));
  async function busy(panelId, work) {
    const panel = $(panelId);
    panel.classList.add("loading");
    try { await work(); } catch (e) { if (!e.signedOut) showError("appError", e); } finally { panel.classList.remove("loading"); }
  }

  // ------------------------------------------------------------------ overview
  $("period").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-days]");
    if (!b) return;
    state.days = Number(b.dataset.days);
    $("period").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    loadOverview();
  });
  function loadOverview() {
    return busy("tab-overview", async () => {
      const d = await call("GET", "/admin/stats" + query({ Days: state.days }));
      state.stats = d;
      renderOverview(d);
    });
  }
  function kpi(label, value, sub, opts = {}) {
    const tile = h(opts.onclick ? "button" : "div", { class: "kpi" + (opts.alert ? " alert" : ""), type: opts.onclick ? "button" : null,
                   onclick: opts.onclick, style: opts.onclick ? "text-align:left;cursor:pointer;font:inherit" : null },
      h("div", { class: "label" }, opts.icon ? h("span", { "aria-hidden": "true", text: opts.icon + " " }) : null, label),
      h("div", { class: "value", text: num(value) }),
      sub ? h("div", { class: "sub", text: sub }) : null);
    return tile;
  }
  function renderOverview(d) {
    const t = d.Totals;
    const period = d.Range.Days ? `the last ${d.Range.Days} days` : "all time";
    $("periodNote").textContent = `Bites posted in ${period}. Views, likes and shares are each live Bite's totals.`;
    $("kpis").replaceChildren(
      kpi("Bites posted", t.Posted, `${num(t.Live)} live · ${num(t.Removed)} removed · ${num(t.DeletedByAuthor)} deleted by authors`),
      kpi("Members posting", t.Authors, `${num(d.AllTime.Authors)} all time · ${num(d.AllTime.Live)} live Bites`),
      kpi("Views", t.Views),
      kpi("Likes", t.Likes, `${num(t.Saves)} saves`),
      kpi("Comments", t.Comments),
      kpi("Shares", t.Shares, `+ ${num(t.Reposts)} reposts`),
      kpi("Removed by admins", t.Removed, "Bites posted in the period", { icon: "⚑", onclick: () => filterBites({ status: "removed", days: String(d.Range.Days) }) }),
      kpi("Repeat offenders", t.RepeatOffenders, "2+ Bites removed (all time)", { alert: t.RepeatOffenders > 0, icon: "⚑", onclick: () => selectTab("members") }),
    );
    const unit = d.PerPeriod.Unit;
    $("perTitle").textContent = unit === "day" ? "Bites posted per day" : "Bites posted per month";
    drawColumns($("perChart"), d.PerPeriod.Points, unit);
    $("perTable").replaceChildren(h("table", {},
      h("thead", {}, h("tr", {}, h("th", { text: unit === "day" ? "Day" : "Month" }), h("th", { class: "num", text: "Bites" }))),
      h("tbody", {}, d.PerPeriod.Points.map((p) => h("tr", {}, h("td", { text: periodLabel(p.Period, unit, true) }),
                                                          h("td", { class: "num", text: num(p.Bites) }))))));

    rankList($("langList"), d.Languages, { name: (r) => r.Name, value: (r) => r.Bites, fig: (r) => `${r.Percent}%`,
      onClick: (r) => filterBites({ language: r.Code || "other" }) });
    const places = d.Locations.map((r) => ({ ...r }));
    if (d.LocationsOther) places.push({ Location: "Other places", Bites: d.LocationsOther, other: true });
    if (d.LocationsNotGiven) places.push({ Location: "Not given", Bites: d.LocationsNotGiven, none: true });
    rankList($("placeList"), places, { name: (r) => r.Location, value: (r) => r.Bites,
      sub: (r) => (r.FromProfile ? `${num(r.FromProfile)} from the author's profile` : null),
      onClick: (r) => (r.other ? null : filterBites({ location: r.none ? "none" : r.Location })) });
    rankList($("authorList"), d.TopContributors, { name: (r) => r.Name || "Unknown member", value: (r) => r.Bites,
      sub: (r) => `${num(r.Likes)} likes · ${num(r.Views)} views · ${num(r.Shares)} shares`, fig: () => "Bites",
      onClick: (r) => filterBites({ author: r.AuthorId, authorName: r.Name, status: "all" }) });
    const w = d.TrendingWeights;
    $("trendNote").textContent = `Activity in ${period}: like ×${w.Likes}, comment ×${w.Comments}, repost or share ×${w.Shares}, ` +
                                 `save ×${w.Saves}, member who viewed ×${w.Viewers}.`;
    const byBite = { onClick: (r) => openBite(r.BiteId), name: (r) => r.Title };
    rankList($("trendList"), d.Trending, { ...byBite, value: (r) => r.Score, fig: () => "score",
      sub: (r) => `${r.AuthorName || "Unknown"} · ${num(r.Activity.Likes)} likes, ${num(r.Activity.Comments)} comments, ${num(r.Activity.Viewers)} viewers` });
    rankList($("sharedList"), d.MostShared, { ...byBite, value: (r) => r.Shares + r.Reposts,
      sub: (r) => `${r.AuthorName || "Unknown"} · ${num(r.Shares)} shares, ${num(r.Reposts)} reposts` });
    rankList($("likedList"), d.MostLiked, { ...byBite, value: (r) => r.Likes, sub: (r) => r.AuthorName || "Unknown", fig: () => "likes" });
    rankList($("viewedList"), d.MostViewed, { ...byBite, value: (r) => r.Views, sub: (r) => r.AuthorName || "Unknown", fig: () => "views" });
  }
  function rankList(el, rows, o) {
    if (!rows.length) { el.replaceChildren(h("p", { class: "none", text: "Nothing in this period yet." })); return; }
    const max = Math.max(1, ...rows.map(o.value));
    el.replaceChildren(h("ol", { class: "rank" }, rows.map((r) => {
      const v = o.value(r);
      const label = o.name(r) || "Untitled";
      const clickable = o.onClick && !(r.other);
      return h("li", {},
        h("div", { class: "name", title: label },
          clickable ? h("button", { class: "linkish", type: "button", onclick: () => o.onClick(r), text: label }) : label,
          o.sub ? h("span", { class: "sub", text: o.sub(r) }) : null),
        h("div", { class: "bar", "aria-hidden": "true" }, h("span", { style: `width:${((100 * v) / max).toFixed(1)}%` })),
        h("div", { class: "fig" }, num(v), o.fig ? h("small", { text: o.fig(r) }) : null));
    })));
  }

  // ------------------------------------------------------------------ the column chart
  function periodLabel(p, unit, long) {
    if (unit === "month") {
      const [y, m] = p.split("-").map(Number);
      return new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString("en-IN", { month: "short", year: "numeric", timeZone: "UTC" });
    }
    const d = new Date(p + "T00:00:00Z");
    return d.toLocaleDateString("en-IN", long ? { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }
                                              : { day: "numeric", month: "short", timeZone: "UTC" });
  }
  function niceTicks(max) {
    if (max <= 0) return [0, 1];
    const raw = max / 4;
    const mag = 10 ** Math.floor(Math.log10(raw));
    const step = Math.max(1, [1, 2, 5, 10].map((m) => m * mag).find((x) => x >= raw));
    const out = [];
    for (let v = 0; ; v += step) { out.push(v); if (v >= max) break; }
    return out;
  }
  let lastChart = null;
  function drawColumns(box, points, unit) {
    lastChart = [box, points, unit];
    box.replaceChildren();
    if (!points.length) { box.append(h("p", { class: "none", text: "No Bites in this period." })); return; }
    const W = Math.max(320, box.clientWidth || 800), H = 220, L = 40, R = 8, T = 10, B = 26;
    const pw = W - L - R, ph = H - T - B, y0 = T + ph;
    const ticks = niceTicks(Math.max(...points.map((p) => p.Bites)));
    const top = ticks[ticks.length - 1];
    const total = points.reduce((a, p) => a + p.Bites, 0);
    const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img",
      "aria-label": `Column chart of Bites posted per ${unit}: ${total} in all over ${points.length} ${unit}s. The table view lists every ${unit}.` });
    for (const t of ticks) {
      const y = y0 - (t / top) * ph;
      if (t) svg.append(s("line", { class: "gridline", x1: L, x2: W - R, y1: y, y2: y }));
      const lab = s("text", { class: "tick", x: L - 6, y: y + 4, "text-anchor": "end" });
      lab.textContent = num(t);
      svg.append(lab);
    }
    svg.append(s("line", { class: "baseline", x1: L, x2: W - R, y1: y0, y2: y0 }));
    const slot = pw / points.length;
    const bw = Math.max(1, Math.min(24, slot - 2));
    const focusable = points.length <= 31;
    points.forEach((p, i) => {
      const x = L + i * slot + (slot - bw) / 2;
      const hgt = (p.Bites / top) * ph;
      let col = null;
      if (hgt > 0) {
        const r = Math.min(4, bw / 2, hgt);
        const yt = y0 - hgt;
        col = s("path", { class: "col", d: `M${x},${y0} V${yt + r} Q${x},${yt} ${x + r},${yt} H${x + bw - r} Q${x + bw},${yt} ${x + bw},${yt + r} V${y0} Z` });
        svg.append(col);
      }
      const hit = s("rect", { class: "hit", x: L + i * slot, y: T, width: slot, height: ph + B, tabindex: focusable ? 0 : null,
                              "aria-label": `${periodLabel(p.Period, unit, true)}: ${p.Bites} Bites` });
      const show = (ev) => {
        if (col) col.classList.add("on");
        const rect = hit.getBoundingClientRect();
        tip(ev && ev.clientX != null ? ev.clientX : rect.left + rect.width / 2, ev && ev.clientY != null ? ev.clientY : rect.top + 20,
            `${num(p.Bites)} Bite${p.Bites === 1 ? "" : "s"}`, periodLabel(p.Period, unit, true));
      };
      const hide = () => { if (col) col.classList.remove("on"); tip(); };
      hit.addEventListener("pointermove", show); hit.addEventListener("pointerleave", hide);
      hit.addEventListener("focus", () => show(null)); hit.addEventListener("blur", hide);
      svg.append(hit);
    });
    const every = Math.max(1, Math.ceil(points.length / 6));
    points.forEach((p, i) => {
      if (i % every && i !== points.length - 1) return;
      if (i !== points.length - 1 && points.length - 1 - i < every / 2) return;   // keep the last label clear
      const lab = s("text", { class: "tick", x: L + i * slot + slot / 2, y: H - 8, "text-anchor": i === 0 ? "start" : i === points.length - 1 ? "end" : "middle" });
      if (i === 0) lab.setAttribute("x", L);
      if (i === points.length - 1) lab.setAttribute("x", W - R);
      lab.textContent = periodLabel(p.Period, unit, false);
      svg.append(lab);
    });
    box.append(svg);
  }
  function tip(x, y, value, label) {
    const el = $("tip");
    if (x == null) { el.hidden = true; return; }
    el.replaceChildren(h("strong", { text: value }), label);
    el.hidden = false;
    const w = el.offsetWidth, hh = el.offsetHeight;
    el.style.left = Math.min(window.innerWidth - w - 8, Math.max(8, x - w / 2)) + "px";
    el.style.top = Math.max(8, y - hh - 12) + "px";
  }
  let resizeTimer = 0;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { if (lastChart && !$("tab-overview").hidden) drawColumns(...lastChart); }, 150);
  });
  $("perTableBtn").addEventListener("click", () => {
    const show = $("perTable").hidden;
    $("perTable").hidden = !show; $("perChart").hidden = show;
    $("perTableBtn").setAttribute("aria-pressed", String(show));
    $("perTableBtn").textContent = show ? "Show chart" : "Show table";
    if (!show && lastChart) drawColumns(...lastChart);
  });

  // ------------------------------------------------------------------ tables, paging
  function table(columns, rows, onRow) {
    if (!rows.length) return h("p", { class: "none", text: "Nothing to show." });
    return h("table", {},
      h("thead", {}, h("tr", {}, columns.map((c) => h("th", { class: c.num ? "num" : null, text: c.label })))),
      h("tbody", {}, rows.map((r) => h("tr", {}, columns.map((c) => {
        const v = c.cell(r);
        return h("td", { class: (c.num ? "num " : "") + (c.cls || "") }, v instanceof Node || Array.isArray(v) ? v : c.num ? num(v) : v ?? "");
      })))));
  }
  function pager(el, d, go) {
    const pages = Math.max(1, Math.ceil(d.Total / d.PageSize));
    el.replaceChildren(`${num(d.Total)} in all · page ${d.Page} of ${pages}`,
      h("button", { class: "btn ghost sm", type: "button", disabled: d.Page <= 1, onclick: () => go(d.Page - 1), text: "Previous" }),
      h("button", { class: "btn ghost sm", type: "button", disabled: d.Page >= pages, onclick: () => go(d.Page + 1), text: "Next" }));
  }
  const biteCell = (r) => h("div", { class: "title-cell" },
    h("button", { class: "linkish", type: "button", onclick: () => openBite(r.BiteId), text: r.Title || "Untitled" }),
    h("span", { class: "sub", text: `${r.AuthorName || "Unknown member"} · ${r.BiteId.slice(0, 8)}` }));
  const memberCell = (r) => h("div", {},
    h("button", { class: "linkish", type: "button", text: r.Name || "Unknown member",
                  onclick: () => filterBites({ author: r.AuthorId, authorName: r.Name, status: "all" }) }),
    r.Removed >= 2 ? h("span", { class: "sub" }, h("span", { class: "pill flag" }, "⚑ Repeat offender")) : null);

  // ------------------------------------------------------------------ bites
  let languagesLoaded = false;
  async function loadLanguages() {
    if (languagesLoaded) return;
    languagesLoaded = true;
    try {
      const r = await fetch(API + "/languages");
      const list = (await r.json()).Data || [];
      const sel = $("fLanguage");
      for (const l of list) sel.append(h("option", { value: l.Code, text: l.Name }));
      sel.append(h("option", { value: "other", text: "Other" }));
      sel.value = state.bites.language;
    } catch (e) { languagesLoaded = false; }
  }
  function filterBites(change) {
    Object.assign(state.bites, { search: "", status: "live", language: "", location: "", days: "0", sort: "newest",
                                 author: null, authorName: "" }, change, { page: 1 });
    closeDrawer();
    selectTab("bites");
  }
  function syncBiteForm() {
    const b = state.bites;
    $("fSearch").value = b.search; $("fStatus").value = b.status; $("fLanguage").value = b.language;
    $("fLocation").value = b.location === "none" ? "Not given" : b.location; $("fDays").value = b.days; $("fSort").value = b.sort;
    const chip = $("fAuthorChip");
    chip.hidden = !b.author;
    chip.replaceChildren(...(b.author ? [`Member: ${b.authorName || b.author.slice(0, 8)}`,
      h("button", { type: "button", "aria-label": "Show every member", text: "×",
                    onclick: () => { state.bites.author = null; state.bites.page = 1; loadBites(); } })] : []));
  }
  $("biteFilters").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const loc = $("fLocation").value.trim();
    Object.assign(state.bites, { search: $("fSearch").value.trim(), status: $("fStatus").value, language: $("fLanguage").value,
                                 location: /^not given$/i.test(loc) ? "none" : loc, days: $("fDays").value,
                                 sort: $("fSort").value, page: 1 });
    loadBites();
  });
  $("fClear").addEventListener("click", () => filterBites({}));
  function loadBites() {
    loadLanguages();
    syncBiteForm();
    return busy("tab-bites", async () => {
      const b = state.bites;
      const d = await call("GET", "/admin/bites" + query({ Search: b.search, Status: b.status, Language: b.language,
        Location: b.location, Days: b.days, Sort: b.sort, AuthorId: b.author, Page: b.page }));
      $("biteTable").replaceChildren(table([
        { label: "Bite", cell: biteCell },
        { label: "Language", cell: (r) => r.LanguageName },
        { label: "Location", cell: (r) => r.Location || (r.AuthorLocation ? h("span", { class: "sub", title: "From the author's profile", text: r.AuthorLocation }) : "") },
        { label: "Posted", cell: (r) => fmtDate(r.CreatedAt) },
        { label: "Views", num: true, cell: (r) => r.Views },
        { label: "Likes", num: true, cell: (r) => r.Likes },
        { label: "Comments", num: true, cell: (r) => r.Comments },
        { label: "Shares", num: true, cell: (r) => r.Shares + r.Reposts },
        { label: "Status", cell: (r) => pill(r.Status) },
      ], d.Items));
      pager($("bitePager"), d, (p) => { state.bites.page = p; loadBites(); });
    });
  }

  // ------------------------------------------------------------------ members
  $("memberFilters").addEventListener("submit", (ev) => {
    ev.preventDefault();
    Object.assign(state.members, { search: $("mSearch").value.trim(), days: $("mDays").value, sort: $("mSort").value, page: 1 });
    loadMembers();
  });
  function loadMembers() {
    return busy("tab-members", async () => {
      const m = state.members;
      const [off, d] = await Promise.all([
        call("GET", "/admin/offenders"),
        call("GET", "/admin/authors" + query({ Search: m.search, Days: m.days, Sort: m.sort, Page: m.page })),
      ]);
      $("offenderTable").replaceChildren(off.Items.length ? table([
        { label: "Member", cell: memberCell },
        { label: "Removed", num: true, cell: (r) => r.Removed },
        { label: "Live Bites", num: true, cell: (r) => r.Bites },
        { label: "Latest Bite", cell: (r) => fmtDate(r.LastBiteAt) },
      ], off.Items) : h("p", { class: "none", text: "No repeat offenders." }));
      $("memberTable").replaceChildren(table([
        { label: "Member", cell: memberCell },
        { label: "Bites", num: true, cell: (r) => r.Bites },
        { label: "Views", num: true, cell: (r) => r.Views },
        { label: "Likes", num: true, cell: (r) => r.Likes },
        { label: "Comments", num: true, cell: (r) => r.Comments },
        { label: "Shares", num: true, cell: (r) => r.Shares + r.Reposts },
        { label: "Removed", num: true, cell: (r) => r.Removed },
        { label: "Languages", cell: (r) => Object.entries(r.Languages).map(([k, n]) => `${k} ${n}`).join(", ") },
        { label: "Latest Bite", cell: (r) => fmtDate(r.LastBiteAt) },
      ], d.Items));
      pager($("memberPager"), d, (p) => { state.members.page = p; loadMembers(); });
    });
  }

  // ------------------------------------------------------------------ one Bite
  let returnFocus = null;
  function closeDrawer() {
    if ($("drawer").hidden) return;
    $("drawer").hidden = true; $("scrim").hidden = true;
    if (returnFocus && document.contains(returnFocus)) returnFocus.focus();
  }
  $("dClose").addEventListener("click", closeDrawer);
  $("scrim").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") closeDrawer(); });

  async function openBite(id, note) {
    if ($("drawer").hidden) returnFocus = document.activeElement;
    $("drawer").hidden = false; $("scrim").hidden = false;
    $("dTitle").textContent = "Loading…";
    $("dBody").replaceChildren();
    $("dClose").focus();
    let d;
    try {
      d = await call("GET", "/admin/bites/" + encodeURIComponent(id));
    } catch (e) {
      if (!e.signedOut) { $("dTitle").textContent = "Bite"; $("dBody").replaceChildren(h("p", { class: "error", text: e.message })); }
      return;
    }
    $("dTitle").textContent = d.Title || "Untitled";
    const stat = (label, v) => h("div", { class: "stat" }, h("b", { text: num(v) }), h("span", { text: label }));
    const a = d.Author;
    $("dBody").replaceChildren(...kids(
      note ? h("p", { class: "ok-note", role: "status", text: note }) : null,
      h("div", { class: "meta" }, pill(d.Status),
        h("span", {}, "by ", h("button", { class: "linkish", type: "button", text: a.Name || "Unknown member",
          onclick: () => filterBites({ author: a.AuthorId, authorName: a.Name, status: "all" }) })),
        h("span", { text: fmtDate(d.CreatedAt, true) }), h("span", { text: d.LanguageName }),
        d.Location ? h("span", { text: d.Location })
          : a.Location ? h("span", { title: "From the author's profile", text: `${a.Location} (profile)` }) : null,
        d.SourceType ? h("span", { text: `From: ${d.SourceType}` }) : null),
      h("div", { class: "meta" },
        d.Url && d.Status === "live" ? h("a", { href: d.Url, target: "_blank", rel: "noopener noreferrer", text: "Open on BONC" }) : null,
        d.SourcePostId ? h("a", { href: `${API}/source/${encodeURIComponent(d.SourcePostId)}`, target: "_blank",
                                   rel: "noopener noreferrer", text: "Read the source" }) : null,
        h("span", { text: `Bite id ${d.BiteId}` })),
      h("div", { class: "bite-card" },
        d.ImageUrl && /^https?:\/\//i.test(d.ImageUrl) ? h("img", { src: d.ImageUrl, alt: "", loading: "lazy", referrerpolicy: "no-referrer" }) : null,
        d.Tagline ? h("div", { class: "tagline", text: d.Tagline }) : null,
        h("div", { class: "summary", text: d.Summary || "" }),
        d.KeyPoints && d.KeyPoints.length ? h("ul", {}, d.KeyPoints.map((k) => h("li", { text: k }))) : null),
      h("div", { class: "stats-row" }, stat("Views", d.Views), stat("Likes", d.Likes), stat("Saves", d.Saves),
        stat("Comments", d.Comments), stat("Reposts", d.Reposts), stat("Shares", d.Shares)),
      Object.keys(d.SharesByChannel).length
        ? h("p", { class: "muted small" }, "Shared on: ", Object.entries(d.SharesByChannel).map(([c, n]) => h("span", { class: "chip", text: `${c.replace("_", " ")} ${n}` })))
        : null,
      h("h3", { text: "Author's record" }),
      h("p", { class: "muted small" }, `${num(a.Bites)} live Bites · ${num(a.Removed)} removed by an admin `,
        a.RepeatOffender ? h("span", { class: "pill flag" }, "⚑ Repeat offender") : null),
      actions(d),
      d.Removal ? h("div", { class: "report" },
        h("div", {}, h("span", { class: "chip", text: REASONS[d.Removal.Reason] || d.Removal.Reason }), " ",
          `Removed by ${d.Removal.RemovedByName || "an admin"} on ${fmtDate(d.Removal.RemovedAt, true)}`),
        d.Removal.Note ? h("div", { text: `“${d.Removal.Note}”` }) : null) : null,
      h("h3", { text: "Recent comments" }),
      d.RecentComments == null ? h("p", { class: "none", text: "Comments could not be read." })
        : d.RecentComments.length ? d.RecentComments.map((c) => h("div", { class: "report" },
            h("div", { text: c.Comment || "" }),
            h("div", { class: "sub", text: `${c.UserName || "Unknown member"} · ${fmtDate(c.CreatedAt, true)}${c.IsDeleted ? " · deleted" : ""}` })))
        : h("p", { class: "none", text: "No comments." }),
    ));
  }
  function actions(d) {
    if (d.Status !== "live") return null;
    const reason = h("select", { "aria-label": "Reason" },
      Object.entries(REASONS).map(([k, v]) => h("option", { value: k, text: v })));
    const note = h("textarea", { rows: 2, maxlength: 500, placeholder: "Note for the record (optional)", "aria-label": "Note" });
    const err = h("p", { class: "error", role: "alert", hidden: true });
    const run = async (btn, path, body, done) => {
      btn.disabled = true; err.hidden = true;
      try {
        await call("POST", `/admin/bites/${encodeURIComponent(d.BiteId)}/${path}`, body);
        state.stats = null;
        refreshAfterChange();
        openBite(d.BiteId, done);
      } catch (e) {
        if (!e.signedOut) { err.textContent = e.message; err.hidden = false; }
        btn.disabled = false;
      }
    };
    const remove = h("button", { class: "btn danger sm", type: "button", text: "Remove Bite" });
    remove.addEventListener("click", () => {
      if (!confirm(`Remove “${d.Title}”? It is hidden from BONC for everyone, and counts against its author.`)) return;
      run(remove, "remove", { Reason: reason.value, Note: note.value.trim() || null }, "Bite removed.");
    });
    return h("div", { class: "actions" },
      h("strong", { text: "Moderate" }),
      h("div", { class: "row" }, h("label", { class: "inline" }, "Reason", reason)),
      note,
      h("div", { class: "row" }, remove),
      err);
  }
  function refreshAfterChange() {
    if (state.tab === "overview") loadOverview();
    else {
      ({ bites: loadBites, members: loadMembers })[state.tab]();
    }
  }

  start();
})();
