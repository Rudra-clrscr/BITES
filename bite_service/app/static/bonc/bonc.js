// BONC Bite in the BONC Network web look - Enhanced Front-End & Admin Portal.
//
// Real: summarizer (POST /v1/bite/draft + SSE stream; saving: POST /v1/bite/draft/save), server length check (POST /v1/bite/measure),
// runtime settings API (GET/POST /v1/bite/settings), and admin logs API (GET /v1/bite/admin/logs).
// Simulated: members, local state persistence, likes/saves/views.
"use strict";

const $ = (id) => document.getElementById(id);
const { biteLength, readTimeSec } = window.BiteLength;
const STORE = "bonc-bite-demo-v1";
const LIMITS = { max: 750, headline: 80 };
const SOURCE_LABEL = { article: "article", post: "post" };

// ------------------------------------------------------------------ helpers
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const uid = () => Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);
const initials = (name) => ((name || "?").trim().split(/\s+/).slice(0, 2).map((p) => [...p][0]).join("") || "?").toUpperCase();
function ago(ts) {
  const s = Math.max(0, (Date.now() - ts) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}
function stripHtml(body) {
  const raw = String(body || "");
  if (!/<\/?[a-z][a-z0-9-]*(?:\s[^>]*)?\/?>/i.test(raw)) return raw;
  const d = new DOMParser().parseFromString(raw, "text/html");
  d.querySelectorAll("script,style").forEach((n) => n.remove());
  d.querySelectorAll("p,div,li,h1,h2,h3,h4,h5,h6,br,blockquote,section,article,tr").forEach((n) => n.append("\n"));
  return (d.body.textContent || "").replace(/\n{3,}/g, "\n\n").trim();
}
function plainText(body, format) {
  if (format === "text") return body;
  return stripHtml(body);
}
function toast(msg) {
  const t = $("toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), 3200);
}
const token = () => { try { return sessionStorage.getItem("biteToken") || ""; } catch { return ""; } };
function headers(json) {
  const h = {}; if (json) h["Content-Type"] = "application/json";
  if (token()) h.Authorization = "Bearer " + token();
  return h;
}

// ------------------------------------------------------------------ state
const HOUR = 3600e3;

function defaultSettings() {
  return {
    maxChars: 750,
    targetChars: 650,
    headlineMaxChars: 80,
    wordsPerMinute: 200,
    minimumReadTime: 5,
    maxEmoji: 1,
    minSentenceRatio: 0.5,
    queueMaxWaiting: 20,
    temperature: 0.3,
    enableAi: true,
    autoOffer: true,
    allowQuickBite: true,
    enableTts: true,
  };
}

function defaultLogs(now = Date.now()) {
  return [
    {
      id: "log-seed-1",
      biteId: "b-seed-1",
      postId: "seed-1",
      postTitle: "How we cut export paperwork from 9 days to 2",
      sourceType: "article",
      authorName: "Neha Kapoor",
      authorRole: "CEO, AgroLink Exports",
      coverImage: "https://images.unsplash.com/photo-1586528116311-ad8dd3c8310d?w=800&auto=format&fit=crop&q=80",
      headline: "📦 Export paperwork down from 9 days to 2",
      summary: "We used to spend 9 working days on paperwork for every basmati container leaving Karnal. One shared checklist, electronic shipping bills through our CHA partner, and applying for phytosanitary inspection on the day the order is confirmed brought that down to 2 days. Demurrage charges fell by 70% and we shipped 140 containers last year, up from 85. Exporting agri products from Haryana or Punjab? Comment and I will share the checklist.",
      createdAt: now - 14 * HOUR,
      charCount: 411,
      headlineCharCount: 42,
      maxChars: 750,
      headlineMaxChars: 80,
      status: "published",
      generationType: "AI Generated",
      model: "BONC B&G AI",
      promptVersion: "1.0",
      timing: { TtftMs: 420, TotalMs: 1850 },
      attempts: 1,
      warnings: [],
      likes: 182,
      saves: 40,
      views: 2300,
    },
    {
      id: "log-seed-2",
      biteId: "b-seed-2",
      postId: "seed-2",
      postTitle: "Cold chain for seafood exports: what changed in 2026",
      sourceType: "article",
      authorName: "Vikram Iyer",
      authorRole: "Director, Coastline Cold Chain",
      coverImage: "https://images.unsplash.com/photo-1581091226825-a6a2a5aee158?w=800&auto=format&fit=crop&q=80",
      headline: "Seafood cold chain: start with temperature loggers",
      summary: "Seafood exporters in Kochi and Visakhapatnam lost about 6% of shipments to temperature breaks last year. In 2026, EU buyers ask for continuous temperature logs, reefer availability at Kochi improved, and solar-backed pre-cooling became affordable. We put loggers in all 32 of our reefer trucks and share live links with buyers, and claims dropped to almost zero in six months.",
      createdAt: now - 25 * HOUR,
      charCount: 382,
      headlineCharCount: 51,
      maxChars: 750,
      headlineMaxChars: 80,
      status: "published",
      generationType: "AI Generated",
      model: "BONC B&G AI",
      promptVersion: "1.0",
      timing: { TtftMs: 380, TotalMs: 1620 },
      attempts: 1,
      warnings: [],
      likes: 77,
      saves: 19,
      views: 1100,
    },
    {
      id: "log-seed-3",
      biteId: "b-seed-3",
      postId: "seed-3",
      postTitle: "Quick BONC: Handloom to Denmark",
      sourceType: "post",
      authorName: "Farah Khan",
      authorRole: "Founder, LoomCraft Textiles",
      headline: "Bhagalpur handloom reaches Denmark",
      summary: "We just shipped our first order of handloom cotton table linen to a retailer in Denmark: 1,200 pieces made by 35 weavers in Bhagalpur. Small start, big milestone for the cluster. Thank you to everyone on BONC who introduced us to buyers!",
      createdAt: now - 39 * HOUR,
      charCount: 228,
      headlineCharCount: 34,
      maxChars: 750,
      headlineMaxChars: 80,
      status: "published",
      generationType: "Original Text",
      model: "none",
      promptVersion: "—",
      timing: { TtftMs: 0, TotalMs: 12 },
      attempts: 1,
      warnings: [],
      likes: 54,
      saves: 6,
      views: 640,
    },
  ];
}

const PRESET_BANNERS = {
  cloud: "https://images.unsplash.com/photo-1451187580459-43490279c0fa?w=800&auto=format&fit=crop&q=80",
  packaging: "https://images.unsplash.com/photo-1586528116311-ad8dd3c8310d?w=800&auto=format&fit=crop&q=80",
  coldchain: "https://images.unsplash.com/photo-1581091226825-a6a2a5aee158?w=800&auto=format&fit=crop&q=80",
  plant: "https://images.unsplash.com/photo-1581092160607-ee22621dd758?w=800&auto=format&fit=crop&q=80",
  textiles: "https://images.unsplash.com/photo-1607344645866-009c320c5ab8?w=800&auto=format&fit=crop&q=80",
};

function defaultCoverFor(p = {}) {
  const pid = p.id || "";
  if (pid === "seed-1" || pid === "b-seed-1" || pid === "log-seed-1") {
    return PRESET_BANNERS.packaging;
  }
  if (pid === "seed-2" || pid === "b-seed-2" || pid === "log-seed-2") {
    return PRESET_BANNERS.coldchain;
  }
  const title = (p.title || p.headline || p.body || "").toLowerCase();
  if (title.includes("cloud") || title.includes("edge") || title.includes("model") || title.includes("ai") || title.includes("tech")) {
    return PRESET_BANNERS.cloud;
  }
  if (title.includes("greenpack") || title.includes("plant") || title.includes("pune") || title.includes("manufactur")) {
    return PRESET_BANNERS.plant;
  }
  if (title.includes("textile") || title.includes("loom") || title.includes("handloom") || title.includes("denmark")) {
    return PRESET_BANNERS.textiles;
  }
  if (title.includes("pack") || title.includes("export") || title.includes("box") || title.includes("basmati")) {
    return PRESET_BANNERS.packaging;
  }
  if (title.includes("cold") || title.includes("chain") || title.includes("fish") || title.includes("seafood") || title.includes("reefer")) {
    return PRESET_BANNERS.coldchain;
  }
  return PRESET_BANNERS.cloud;
}

function seed() {
  const now = Date.now();
  const posts = [
    { id: "seed-1", kind: "article", mine: false, authorName: "Neha Kapoor", authorRole: "CEO, AgroLink Exports", type: "Case Study",
      title: "How we cut export paperwork from 9 days to 2",
      subtitle: "How GreenPack slashed export turnaround from 9 days to 2 with digital customs paperwork",
      category: "Packaging & Material Handling",
      tags: "#Packaging, #Exports, #Demurrage, #GreenPack, #MSME",
      coverImage: "https://images.unsplash.com/photo-1586528116311-ad8dd3c8310d?w=800&auto=format&fit=crop&q=80",
      targetAudience: "Exporters & Global Buyers",
      visibility: "Public (Entire BONC Network)",
      ctaText: "Get Export Checklist",
      ctaLink: "https://www.boncnetwork.com/greenpack",
      bodyFormat: "text", createdAt: now - 15 * HOUR, likes: 214,
      body: "Two years ago every container of basmati we shipped from Karnal needed 9 working days of paperwork before it could leave the port. Phytosanitary certificates, certificates of origin, bank documents and shipping bills were prepared by three different teams who emailed PDFs to each other.\n\nWe moved the whole process onto one shared checklist, got our CHA partner to file shipping bills electronically, and started applying for phytosanitary inspection the day the order is confirmed instead of the day goods are packed.\n\nThe result: paperwork now takes 2 days, demurrage charges fell by 70% and we shipped 140 containers last year, up from 85. If you export agri products from Haryana or Punjab and want our checklist, comment below and I will share it." },
    { id: "seed-2", kind: "article", mine: false, authorName: "Vikram Iyer", authorRole: "Director, Coastline Cold Chain", type: "Industry Insight",
      title: "Cold chain for seafood exports: what changed in 2026",
      subtitle: "Real-time temperature loggers and solar pre-cooling in Kochi and Vizag ports",
      category: "Cold Chain & Logistics",
      tags: "#ColdChain, #Logistics, #Seafood, #Reefer, #IoT",
      coverImage: "https://images.unsplash.com/photo-1581091226825-a6a2a5aee158?w=800&auto=format&fit=crop&q=80",
      targetAudience: "Procurement Officers & CHAs",
      visibility: "Public (Entire BONC Network)",
      ctaText: "Connect with Coastline",
      ctaLink: "https://www.boncnetwork.com/coastline",
      bodyFormat: "text", createdAt: now - 26 * HOUR, likes: 98,
      body: "Seafood exporters in Kochi and Visakhapatnam lost an estimated 6% of shipments to temperature breaks last year. This year three things changed: buyers in the EU now ask for continuous temperature logs, reefer container availability improved after two new lines started calling at Kochi, and solar-backed pre-cooling chambers became affordable for mid-size packers.\n\nWe installed loggers in all 32 of our reefer trucks and now share live temperature links with buyers. Claims dropped to almost zero in six months. Our advice: start with loggers, because buyers notice them first." },
    { id: "seed-3", kind: "post", mine: false, authorName: "Farah Khan", authorRole: "Founder, LoomCraft Textiles", type: "",
      title: "", subtitle: "", category: "Textiles, Handloom & Apparel", tags: "#Handloom, #Export, #Denmark", coverImage: "", ctaText: "", ctaLink: "", targetAudience: "All B2B Network Members", visibility: "Public (Entire BONC Network)",
      bodyFormat: "text", createdAt: now - 40 * HOUR, likes: 61,
      body: "We just shipped our first order of handloom cotton table linen to a retailer in Denmark: 1,200 pieces made by 35 weavers in Bhagalpur. Small start, big milestone for the cluster. Thank you to everyone on BONC who introduced us to buyers!" },
  ];
  const bites = [
    { id: "b-seed-1", postId: "seed-1", status: "published", authorName: "Neha Kapoor", authorRole: "CEO, AgroLink Exports", sourceType: "article",
      coverImage: "https://images.unsplash.com/photo-1586528116311-ad8dd3c8310d?w=800&auto=format&fit=crop&q=80",
      headline: "📦 Export paperwork down from 9 days to 2",
      summary: "We used to spend 9 working days on paperwork for every basmati container leaving Karnal. One shared checklist, electronic shipping bills through our CHA partner, and applying for phytosanitary inspection on the day the order is confirmed brought that down to 2 days. Demurrage charges fell by 70% and we shipped 140 containers last year, up from 85. Exporting agri products from Haryana or Punjab? Comment and I will share the checklist.",
      createdAt: now - 14 * HOUR, likes: 182, saves: 40, views: 2300 },
    { id: "b-seed-2", postId: "seed-2", status: "published", authorName: "Vikram Iyer", authorRole: "Director, Coastline Cold Chain", sourceType: "article",
      coverImage: "https://images.unsplash.com/photo-1581091226825-a6a2a5aee158?w=800&auto=format&fit=crop&q=80",
      headline: "Seafood cold chain: start with temperature loggers",
      summary: "Seafood exporters in Kochi and Visakhapatnam lost about 6% of shipments to temperature breaks last year. In 2026, EU buyers ask for continuous temperature logs, reefer availability at Kochi improved, and solar-backed pre-cooling became affordable. We put loggers in all 32 of our reefer trucks and share live links with buyers, and claims dropped to almost zero in six months.",
      createdAt: now - 25 * HOUR, likes: 77, saves: 19, views: 1100 },
    { id: "b-seed-3", postId: "seed-3", status: "published", authorName: "Farah Khan", authorRole: "Founder, LoomCraft Textiles", sourceType: "post",
      headline: "Bhagalpur handloom reaches Denmark",
      summary: "We just shipped our first order of handloom cotton table linen to a retailer in Denmark: 1,200 pieces made by 35 weavers in Bhagalpur. Small start, big milestone for the cluster. Thank you to everyone on BONC who introduced us to buyers!",
      createdAt: now - 39 * HOUR, likes: 54, saves: 6, views: 640 },
  ];
  return {
    posts,
    bites,
    logs: defaultLogs(now),
    settings: defaultSettings(),
    seen: {},
    liked: {},
    saved: {},
    viewed: {},
    postLiked: {},
    me: { id: "u-rudra", name: "Rudra Pratap Singh", role: "Packaging Innovator & Business Director", avatar: "RP" },
  };
}

function load() {
  try {
    const data = JSON.parse(localStorage.getItem(STORE));
    if (!data) return null;
    if (!Array.isArray(data.logs)) data.logs = defaultLogs();
    if (!data.settings) data.settings = defaultSettings();
    if (data.me && (data.me.name === "Asha Rao" || !data.me.name)) {
      data.me.name = "Rudra Pratap Singh";
      data.me.role = "Packaging Innovator & Business Director";
      data.me.id = "u-rudra";
    }
    if (data.me && !data.me.id) {
      data.me.id = "u-rudra";
    }
    if (Array.isArray(data.posts)) {
      data.posts.forEach(p => {
        const b = data.bites && data.bites.find(x => x.postId === p.id);
        if (!p.coverImage) {
          p.coverImage = (b && b.coverImage) ? b.coverImage : defaultCoverFor(p);
        }
      });
    }
    if (Array.isArray(data.bites)) {
      data.bites.forEach(b => {
        const post = data.posts && data.posts.find(x => x.id === b.postId);
        if (!b.coverImage) {
          b.coverImage = (post && post.coverImage) ? post.coverImage : defaultCoverFor({ id: b.postId, headline: b.headline });
        }
        if (post && !post.coverImage) {
          post.coverImage = b.coverImage;
        }
      });
    }
    if (Array.isArray(data.logs)) {
      data.logs.forEach(l => {
        if (!l.coverImage) {
          const post = data.posts && data.posts.find(x => x.id === l.postId);
          l.coverImage = (post && post.coverImage) ? post.coverImage : defaultCoverFor({ id: l.postId, headline: l.headline });
        }
      });
    }
    return data;
  } catch {
    return null;
  }
}

let S = load() || seed();
if (S.settings) {
  LIMITS.max = S.settings.maxChars || 750;
  LIMITS.headline = S.settings.headlineMaxChars || 80;
}
save();

function save() {
  try {
    localStorage.setItem(STORE, JSON.stringify(S));
  } catch (err) {
    console.warn("Storage quota exceeded, pruning extra logs to fit:", err);
    try {
      if (Array.isArray(S.logs) && S.logs.length > 8) S.logs = S.logs.slice(0, 8);
      localStorage.setItem(STORE, JSON.stringify(S));
    } catch {}
  }
}

const postById = (id) => S.posts.find((p) => p.id === id);
const isMineBite = (b) => !!(b && (b.mine || (b.postId && postById(b.postId)?.mine)));
function biteFor(postId) {
  if (!postId) return null;
  // 1. Direct match by postId
  let b = S.bites.find((x) => x.postId === postId && x.status === "published");
  if (b) return b;
  // 2. Fallback match by post reference or author + similarity
  const p = postById(postId);
  if (p) {
    b = S.bites.find((x) => x.status === "published" && (
      x.postId === p.id ||
      (p.title && x.headline && (x.headline.toLowerCase().includes(p.title.toLowerCase().slice(0, 15)) || p.title.toLowerCase().includes(x.headline.toLowerCase().slice(0, 15))))
    ));
    if (b) return b;
  }
  return null;
}
const liveBites = () => S.bites.filter((b) => b.status === "published").sort((a, b) => b.createdAt - a.createdAt);

// ------------------------------------------------------------------ Real Engagement & "Login as"
async function loginAsUser(userIdOrEmail, customName, customRole) {
  try {
    const payload = {};
    if (userIdOrEmail) payload.EmailId = userIdOrEmail;
    if (customName) {
      payload.name = customName;
      payload.role = customRole || "Member";
    }
    const res = await fetch("/api/userService/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const json = await res.json();
    if (json.Success && json.Data && json.Data.User) {
      S.me = json.Data.User;
      save();
      renderMe();
      await syncEngagementStats();
      renderAll();
      renderAdmin();
      toast(`Logged in as ${S.me.name}`);
      hide("userSwitchModal");
    }
  } catch (err) {
    console.error("Login failed:", err);
  }
}

async function loadUserProfiles() {
  try {
    const res = await fetch("/api/userService/users");
    const json = await res.json();
    if (json.Success && Array.isArray(json.Data)) {
      renderUserProfilesModal(json.Data);
    }
  } catch {}
}

function renderUserProfilesModal(users) {
  const container = $("userProfilesList");
  if (!container) return;
  container.innerHTML = users.map(u => {
    const isActive = S.me.id === u.id;
    return `<div class="user-profile-item ${isActive ? "active" : ""}">
      <div class="user-profile-info">
        <span class="avatar sq">${esc(u.avatar || initials(u.name))}</span>
        <div>
          <b>${esc(u.name)}</b>
          <small>${esc(u.role || u.company || "Member")}</small>
        </div>
      </div>
      <div>
        ${isActive ? `<span class="active-user-pill">Active</span>` : `<button class="btn btn-outline xs" data-select-user="${esc(u.id)}">Login as</button>`}
      </div>
    </div>`;
  }).join("");
}

if ($("userProfilesList")) {
  $("userProfilesList").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-select-user]");
    if (btn) {
      loginAsUser(btn.dataset.selectUser);
    }
  });
}

// Sidebar Login as select listener
if ($("loginUserSelect")) {
  $("loginUserSelect").addEventListener("change", (e) => {
    const val = e.target.value;
    if (val === "custom") {
      $("customUserForm").style.display = "block";
    } else {
      $("customUserForm").style.display = "none";
      loginAsUser(val);
    }
  });
}

if ($("btnCustomLogin")) {
  $("btnCustomLogin").onclick = () => {
    const name = ($("asName").value || "").trim();
    const role = ($("asRole").value || "").trim();
    if (!name) { toast("Enter a name first."); return; }
    loginAsUser(null, name, role);
  };
}

if ($("me")) {
  $("me").onclick = () => {
    loadUserProfiles();
    show("userSwitchModal");
  };
}

if ($("aChangeAuthor")) {
  $("aChangeAuthor").onclick = () => {
    loadUserProfiles();
    show("userSwitchModal");
  };
}

// Sync engagement stats from backend
async function syncEngagementStats() {
  try {
    const userId = S.me.id || "u-rudra";
    const res = await fetch(`/v1/bite/stats?userId=${encodeURIComponent(userId)}`);
    const json = await res.json();
    if (json.Success && json.Data) {
      const stats = json.Data;
      for (const [targetId, data] of Object.entries(stats)) {
        const bite = S.bites.find(b => b.id === targetId);
        if (bite) {
          bite.likes = data.LikesCount;
          bite.views = data.ViewsCount;
        }
        const post = S.posts.find(p => p.id === targetId);
        if (post) {
          post.likes = data.LikesCount;
        }
        S.liked[targetId] = !!data.Liked;
        S.postLiked[targetId] = !!data.Liked;
      }
      save();
    }
  } catch {}
}

// Backend like toggling matching Swagger /api/Article/like/{articleId}
async function toggleBiteLikeBackend(biteId) {
  const userId = S.me.id || "u-rudra";
  const b = S.bites.find(x => x.id === biteId);
  const nowLiked = !S.liked[biteId];
  S.liked[biteId] = nowLiked;
  if (b) b.likes = Math.max(0, (b.likes || 0) + (nowLiked ? 1 : -1));
  save();
  renderFeed();
  renderStoryKeepTimer();

  try {
    const res = await fetch(`/api/Article/like/${encodeURIComponent(biteId)}?userId=${encodeURIComponent(userId)}`, {
      method: "POST"
    });
    const json = await res.json();
    if (json.Success && json.Data) {
      S.liked[biteId] = json.Data.Liked;
      if (b) b.likes = json.Data.LikesCount;
      save();
      renderFeed();
      renderStoryKeepTimer();
    }
  } catch (err) {
    console.error("Like failed:", err);
  }
}

// Backend post like toggling matching Swagger /api/Post/togglePostLike
async function togglePostLikeBackend(postId) {
  const userId = S.me.id || "u-rudra";
  const p = postById(postId);
  const nowLiked = !S.postLiked[postId];
  S.postLiked[postId] = nowLiked;
  if (p) p.likes = Math.max(0, (p.likes || 0) + (nowLiked ? 1 : -1));
  save();
  renderFeed();

  try {
    const res = await fetch(`/api/Post/togglePostLike?postId=${encodeURIComponent(postId)}&userId=${encodeURIComponent(userId)}`, {
      method: "POST"
    });
    const json = await res.json();
    if (json.Success && json.Data) {
      S.postLiked[postId] = json.Data.Liked;
      if (p) p.likes = json.Data.LikesCount;
      save();
      renderFeed();
    }
  } catch (err) {
    console.error("Post like failed:", err);
  }
}

// Brand new view tracking endpoint
async function recordBiteViewBackend(biteId) {
  const userId = S.me.id || "u-rudra";
  try {
    const res = await fetch(`/api/Bite/view/${encodeURIComponent(biteId)}?userId=${encodeURIComponent(userId)}`, {
      method: "POST"
    });
    const json = await res.json();
    if (json.Success && json.Data) {
      const b = S.bites.find(x => x.id === biteId);
      if (b) {
        b.views = json.Data.ViewsCount;
        save();
      }
    }
  } catch (err) {
    console.error("Record view failed:", err);
  }
}

// ------------------------------------------------------------------ me
function renderMe() {
  $("meName").textContent = S.me.name;
  $("meRole").textContent = S.me.role;
  $("meAvatar").textContent = S.me.avatar || initials(S.me.name);
  $("composerAvatar").textContent = S.me.avatar || initials(S.me.name);
  if ($("asName")) $("asName").value = S.me.name;
  if ($("asRole")) $("asRole").value = S.me.role;
  if ($("loginUserSelect")) {
    const found = Array.from($("loginUserSelect").options).some(o => o.value === S.me.id);
    $("loginUserSelect").value = found ? S.me.id : "custom";
    if ($("customUserForm")) {
      $("customUserForm").style.display = found ? "none" : "block";
    }
  }
  if ($("aAuthorName")) $("aAuthorName").textContent = S.me.name;
}
if ($("asName")) $("asName").addEventListener("input", () => { S.me.name = $("asName").value.trim() || "Member"; save(); renderMe(); });
if ($("asRole")) $("asRole").addEventListener("input", () => { S.me.role = $("asRole").value.trim(); save(); renderMe(); });
$("token").value = token();
$("token").addEventListener("input", () => { try { sessionStorage.setItem("biteToken", $("token").value.trim()); } catch {} });

// ------------------------------------------------------------------ Save to BONC Staging
// "Post Bite" can also save the Bite straight into the BONC database, through this service's
// POST /v1/bite/draft/save: Data.BitePost from POST /v1/bite/draft + the author's edits and the
// card's look, saved as the member whose BONC sign-in token is typed under Demo controls (the
// service checks it with the BONC backend). The token stays in this tab (sessionStorage).
const stgToken = () => { try { return sessionStorage.getItem("stgToken") || ""; } catch { return ""; } };
const stgOn = () => { try { return localStorage.getItem("stgOn") === "1"; } catch { return false; } };
function stgHeaders(json) { return { ...headers(json), "X-Bonc-Token": stgToken() }; }
// The demo's card colours and fonts -> the database's Background / Font values (null = app default).
const STG_BACKGROUND = { blue: "ocean", red: "sunset", green: "forest", purple: "royal", teal: "teal", dark: "night" };
const STG_FONTS = new Set(["serif", "mono", "hand", "casual", "condensed"]);
$("stgToken").value = stgToken();
$("stgToken").addEventListener("input", () => { try { sessionStorage.setItem("stgToken", $("stgToken").value.trim()); } catch {} });
$("stgOn").checked = stgOn();
$("stgOn").addEventListener("change", () => { try { localStorage.setItem("stgOn", $("stgOn").checked ? "1" : "0"); } catch {} });
fetch("/demo/staging").then((r) => r.json()).then((d) => {
  const st = (d && d.Data) || {};
  $("stgStatus").textContent = st.Configured ? `→ ${st.Database}` : `(set ${(st.Missing || []).join(" and ")} in .env)`;
  stgDb = st.Configured ? st.Database : null;
  $("stgOn").disabled = !st.Configured;
}).catch(() => { $("stgStatus").textContent = "(unavailable)"; $("stgOn").disabled = true; });

function stgShowLast(bite, ms) {
  const id = bite && bite.BiteId;
  $("stgLast").innerHTML = id ? `Last saved: <code>${esc(id)}</code> in ${(ms / 1000).toFixed(1)} s, ` +
    `${(bite.Hashtags || []).length} hashtags${bite.SourceAuthorId ? ", with its source's writer" : ""}.` : "";
}

// One line for beside the Publish buttons: whether this Post will also go to the database.
let stgDb = null;   // the database name, once /demo/staging says saving is set up
function stgNote() {
  if (!stgDb) return "Saving to the database is not set up (BITE_DB_* in .env).";
  return stgOn() ? `Publishing also saves it to ${stgDb}.`
    : "Not saved to the database: tick \u201cAlso save each posted Bite\u201d under Demo controls.";
}

// Save to the database when the Demo controls box is ticked. Returns { skipped } (box off),
// { saved } or { error } - the caller shows the error and does not publish.
async function stgSaveIfOn(body) {
  if (!stgOn()) return { skipped: true };
  const t0 = performance.now();
  let r, sd;
  try {
    r = await fetch("/v1/bite/draft/save", { method: "POST", headers: stgHeaders(true), body: JSON.stringify(body) });
    sd = await r.json().catch(() => null);
  } catch { r = null; }
  if (!r || !r.ok || !sd || !sd.Success) {
    const why = (sd && (sd.Message || (sd.Data && sd.Data.message))) || "Could not reach the Bite service.";
    return { error: `Not saved to the database (${r ? r.status : "no answer"}): ${why}` };
  }
  stgShowLast(sd.Data, performance.now() - t0);
  return { saved: sd.Data || {} };
}

// Delete a Bite's database copy, if it was saved there (bite.dbBiteId), before it goes from the
// demo. Returns { skipped } (never saved), { deleted } or { error }. "Bite not found" means it is
// already gone from the database, which is what was wanted.
async function stgDeleteIfSaved(bite) {
  if (!bite || !bite.dbBiteId) return { skipped: true };
  let r, d;
  try {
    r = await fetch(`/v1/bite/draft/save/${encodeURIComponent(bite.dbBiteId)}`, { method: "DELETE", headers: stgHeaders(false) });
    d = await r.json().catch(() => null);
  } catch { r = null; }
  if (r && (r.ok || r.status === 404)) { bite.dbBiteId = null; return { deleted: true }; }
  return { error: `Not deleted from the database (${r ? r.status : "no answer"}): ${(d && d.Message) || "Could not reach the Bite service."}` };
}

// The body for POST /v1/bite/draft/save: the AI's BitePost, then what the author has on screen now.
function stgBiteBody({ headline, summary, hashtags, tagline, keyPoints, location }) {
  const base = cbState.bitePost || {};
  const photo = cbState.photo || "";
  const body = {
    Title: headline,
    Summary: summary,
    KeyPoints: keyPoints,
    Hashtags: hashtags.map((t) => t.replace(/^#/, "")),
    Background: STG_BACKGROUND[cbState.color] || null,
    Font: STG_FONTS.has(cbState.font) ? cbState.font : null,
    Location: location || null,
    SourcePostId: base.SourcePostId || null,
    SourceType: base.SourcePostId ? base.SourceType : null,
  };
  if (tagline) body.Tagline = tagline;
  // Where the card shows the image and key points: the author's pick (BitePost.Layout to start from).
  const layout = layoutForSave(cbState.layout || base.Layout);
  if (layout) body.Layout = layout;
  // Only an uploaded path or a web link: the backend refuses a photo picked from the laptop (data:).
  if (/^https?:\/\//i.test(photo) || photo.startsWith("/uploads/")) body.ImageUrl = photo;
  return body;
}
$("resetDemo").onclick = () => {
  try { localStorage.removeItem(STORE); } catch {}
  S = seed();
  save();
  LIMITS.max = S.settings.maxChars;
  LIMITS.headline = S.settings.headlineMaxChars;
  renderAll();
  renderAdmin();
  toast("Demo reset to default state.");
};

// ------------------------------------------------------------------ service status
let lastServiceInfo = null;
async function refreshService() {
  try {
    const d = (await (await fetch("/ready")).json()).Data || {};
    lastServiceInfo = d;
    if (d.limits && (!S.settings || !S.settings._customized)) {
      LIMITS.max = d.limits.max_chars;
      LIMITS.headline = d.limits.headline_max_chars;
    }
    const ok = d.model_server === "ok";
    const q = d.queue || {};
    $("svc").innerHTML = `<span class="dot ${ok ? "" : "bad"}"></span>Summarizer <b>${ok ? "ready" : esc(d.model_server || "down")}</b><br>
      Model <b>${esc(d.model || "?")}</b> · prompt ${esc(d.prompt_version || "?")}<br>
      Queue: ${q.Running ? 1 : 0} writing, ${q.Waiting ?? 0} waiting`;
    if ($("adminSvcBadge")) {
      $("adminSvcBadge").innerHTML = `<span class="dot ${ok ? "" : "bad"}"></span> ${ok ? "Service Live" : "Model Offline"}`;
      $("adminSvcBadge").style.color = ok ? "#067647" : "#b42318";
    }
    if ($("metricModelName")) {
      $("metricModelName").textContent = d.model || "BONC B&G AI";
    }
  } catch {
    $("svc").innerHTML = `<span class="dot bad"></span>Bite service unreachable`;
    if ($("adminSvcBadge")) {
      $("adminSvcBadge").innerHTML = `<span class="dot bad"></span> Disconnected`;
      $("adminSvcBadge").style.color = "#b42318";
    }
  }
}

// ------------------------------------------------------------------ the Bite card
function markNumbers(text, flagged) {
  if (!flagged || !flagged.length) return esc(text);
  const norm = (s) => s.replace(/[०-९]/g, (d) => String(d.charCodeAt(0) - 0x0966)).replace(/,/g, "");
  return esc(text).replace(/[0-9०-९]+(?:[.,][0-9०-९]+)*/g,
    (m) => flagged.includes(norm(m)) ? `<mark title="Not found in your article. Please check it.">${m}</mark>` : m);
}
// A Bite's text is paragraphs and bullet points: one piece per line, and a line starting with
// "•" is a bullet (the service's formats write it that way, and an author can type it).
// `caret` puts the typing caret at the end of the last line while the summary streams in.
function summaryHTML(text, flagged, caret = false) {
  const blocks = []; let items = [];
  const flush = () => { if (items.length) { blocks.push({ list: items }); items = []; } };
  for (const raw of String(text || "").split("\n")) {
    const line = raw.trim();
    if (line.startsWith("•")) items.push(markNumbers(line.replace(/^•\s*/, ""), flagged));
    else if (line) { flush(); blocks.push({ p: markNumbers(line, flagged) }); }
  }
  flush();
  const tail = caret ? `<span class="caret"></span>` : "";
  return blocks.map((b, i) => {
    const end = i === blocks.length - 1 ? tail : "";
    return b.list ? `<ul>${b.list.map((li, j) => `<li>${li}${j === b.list.length - 1 ? end : ""}</li>`).join("")}</ul>`
                  : `<p>${b.p}${end}</p>`;
  }).join("") || tail;
}
// Hashtags: a Bite's own field, not part of the 750 (app/hashtags.py has the same rule).
const HASHTAGS = { max: 5, maxChars: 30 };
const HASHTAG_RE = /^#(?=[\p{L}\p{M}\p{N}_]*\p{L})[\p{L}\p{M}\p{N}_]+$/u;
// What the author typed ("#Pune, packaging") -> { tags: ["#Pune", "#packaging"], problem }.
function parseHashtags(text) {
  const tags = String(text || "").split(/[\s,]+/).filter(Boolean).map((t) => t.startsWith("#") ? t : "#" + t);
  const bad = tags.filter((t) => !HASHTAG_RE.test(t) || biteLength(t.slice(1)) > HASHTAGS.maxChars);
  const seen = new Set(); const dupes = tags.filter((t) => { const k = t.toLowerCase(); const d = seen.has(k); seen.add(k); return d; });
  const problem = bad.length ? `not valid: ${bad.join(" ")} (letters, digits or _ only, up to ${HASHTAGS.maxChars})`
    : dupes.length ? `repeated: ${dupes.join(" ")}`
    : tags.length > HASHTAGS.max ? `${tags.length} / ${HASHTAGS.max}: too many` : "";
  return { tags, problem };
}
// A key term as a hashtag: "stainless steel impellers" -> "#StainlessSteelImpellers".
function termToHashtag(term) {
  const words = String(term).split(/[^\p{L}\p{M}\p{N}_]+/u).filter(Boolean);
  return "#" + (words.length === 1 ? words[0] : words.map((w) => w[0].toUpperCase() + w.slice(1)).join(""));
}
// The key terms the model found, under the hashtags box. Tapping one adds it as a hashtag.
function renderKeyTermsInto(boxId, terms, currentHashtags) {
  const box = $(boxId);
  if (!box) return;
  box.hidden = !terms.length;
  if (!terms.length) { box.innerHTML = ""; return; }
  const have = new Set((currentHashtags || []).map((t) => t.toLowerCase()));
  box.innerHTML = `<span class="lbl">Key terms found:</span>` + terms.map((t) => {
    const tag = termToHashtag(t); const used = have.has(tag.toLowerCase());
    return `<button type="button" class="${used ? "used" : ""}" data-term-tag="${esc(tag)}" title="${used ? "Already a hashtag" : "Add " + esc(tag)}">${used ? "✓ " : "+ "}${esc(t)}</button>`;
  }).join("");
}
function renderKeyTerms() {
  const terms = (flow && flow.result && flow.result.KeyTerms) || [];
  renderKeyTermsInto("bTerms", terms, (flow && flow.draft && flow.draft.hashtags) || []);
}
function hashtagsHTML(tags) {
  return tags && tags.length ? `<div class="btags">${tags.map((t) => `<span>${esc(t)}</span>`).join("")}</div>` : "";
}
// The formats the summarizer offers (app/formats.py, app/card_formats.py). `shape` draws the
// picker icon: t = a line of text, p = a bullet point; "cmp" two columns, "stp" numbered steps.
// Comparison and Steps are picked before the AI writes: it writes the Bite, then the block.
const BITE_FORMATS = [
  { id: "brief", label: "Brief", hint: "One paragraph", shape: "ttt" },
  { id: "highlights", label: "Highlights", hint: "3–7 bullet points", shape: "pppp" },
  { id: "brief_highlights", label: "Brief + Highlights", hint: "Intro, then points", shape: "ttppp" },
  { id: "highlights_takeaway", label: "Highlights + Takeaway", hint: "Points, then a takeaway", shape: "ppptt" },
  { id: "comparison", label: "Comparison", hint: "Before and after", shape: "cmp" },
  { id: "steps", label: "Steps", hint: "Numbered steps", shape: "stp" },
];
const CARD_FORMATS = ["comparison", "steps"];
const isCardFormat = (id) => CARD_FORMATS.includes(id);
// The two ticks of Comparison / Steps: the card is the brief, then the block, then the takeaway.
function formatTicksHTML(st, attr) {
  if (!st || !isCardFormat(st.format)) return "";
  const tick = (k, label, hint, on) => `<label class="format-tick"><input type="checkbox" data-${attr}-tick="${k}" ${on ? "checked" : ""}>
    <span><b>${label}</b><small>${hint}</small></span></label>`;
  return tick("brief", "Add brief", "an intro before the block", st.addBrief)
    + tick("takeaway", "Add takeaway", "a takeaway to close the card", st.addTakeaway);
}
function formatTicksPayload(st) {
  return isCardFormat(st.format) ? { AddBrief: !!st.addBrief, AddTakeaway: !!st.addTakeaway } : {};
}
// A card format's answer comes with its card (Style + block): take all of it. Any other answer:
// only the positions, and a block an earlier card format wrote goes.
function layoutFromAnswer(st, sug) {
  const styled = !!(sug && sug.Style && sug.Style !== "standard");
  if (styled) { st.layout = { ...STANDARD_LAYOUT, ...sug }; st.layoutPicked = false; st.layoutFromFormat = true; return true; }
  if (st.layoutFromFormat) {
    st.layout = { ...(st.layout || STANDARD_LAYOUT), Style: "standard", Comparison: null, Steps: null, Callout: null };
    st.layoutFromFormat = false;
  }
  const s = sug || STANDARD_LAYOUT;
  if (!st.layoutPicked) st.layout = { ...(st.layout || {}), Image: s.Image, KeyPoints: s.KeyPoints };
  return false;
}
const DEFAULT_BITE_FORMAT = "brief_highlights";
const formatLabel = (id) => (BITE_FORMATS.find((f) => f.id === id) || BITE_FORMATS[0]).label;
function formatIcon(shape) {
  if (shape === "cmp") return `<svg viewBox="0 0 34 44" aria-hidden="true">${[4, 18].map((x) =>
    `<rect x="${x}" y="8" width="12" height="28" rx="2" fill="none" stroke="#fff" stroke-width="1.4"/>${[15, 21, 27].map((y) =>
      `<rect x="${x + 2.5}" y="${y}" width="7" height="1.5" rx=".75" fill="#fff"/>`).join("")}`).join("")}</svg>`;
  if (shape === "stp") return `<svg viewBox="0 0 34 44" aria-hidden="true">${[11, 22, 33].map((y) =>
    `<circle cx="8" cy="${y}" r="3.2" fill="none" stroke="#fff" stroke-width="1.4"/><rect x="14" y="${y - 0.75}" width="14" height="1.5" rx=".75" fill="#fff"/>`).join("")}</svg>`;
  const n = shape.length, top = 9, gap = Math.min(7, 28 / Math.max(1, n - 1));
  return `<svg viewBox="0 0 34 44" aria-hidden="true">${[...shape].map((k, i) => {
    const y = top + i * gap;
    // Text lines: full width, the last line of a run shorter. Points: a dot and a short line.
    const lastText = k === "t" && shape[i + 1] !== "t";
    return k === "p"
      ? `<circle cx="7.5" cy="${y}" r="2.1" fill="#fff"/><rect x="12.5" y="${y - 0.75}" width="${i % 2 ? 12 : 16}" height="1.5" rx=".75" fill="#fff"/>`
      : `<rect x="5" y="${y - 0.75}" width="${lastText ? 16 : 24}" height="1.5" rx=".75" fill="#fff"/>`;
  }).join("")}</svg>`;
}
const ICON = {
  back: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>`,
  bolt: `<svg viewBox="0 0 24 24" fill="#f5b301"><path d="M13 2L4 14h7l-1 8 9-12h-7z"/></svg>`,
  heart: `<svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 21s-7.5-4.6-9.5-9.3C1.1 8.3 3.3 5 6.7 5c2 0 3.4 1.1 4.3 2.4h2C13.9 6.1 15.3 5 17.3 5c3.4 0 5.6 3.3 4.2 6.7C19.5 16.4 12 21 12 21z"/></svg>`,
  save: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 3h12v18l-6-4-6 4z"/></svg>`,
  share: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 12v7h16v-7M12 3v13M7 8l5-5 5 5"/></svg>`,
  eye: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z"/><circle cx="12" cy="12" r="3"/></svg>`,
};
const compact = (n) => n >= 1000 ? (n / 1000).toFixed(n >= 10000 ? 0 : 1).replace(/\.0$/, "") + "k" : String(n || 0);

// Bite layouts (app/bite_layout.py): where the card shows the image and the key points (the
// Summary's "• " lines). The four cards of the design, and the two switches they are made of.
const BITE_LAYOUTS = [
  { id: "standard", label: "Standard", hint: "Image on top", Image: "top", KeyPoints: "end" },
  { id: "title_first", label: "Title first", hint: "Image in the middle", Image: "middle", KeyPoints: "end" },
  { id: "key_points_first", label: "Key points first", hint: "Takeaways at the start", Image: "middle", KeyPoints: "start" },
  { id: "text_only", label: "Text only", hint: "No image", Image: "hidden", KeyPoints: "inline" },
];
const LAYOUT_IMAGE = [["top", "Top"], ["middle", "Middle"], ["hidden", "Hidden"]];
// The API also takes "middle" (the box right under the image, the app's "In the middle"): not offered
// here, but a Bite saved with it is still drawn so.
const LAYOUT_KEY_POINTS = [["start", "At the top"], ["end", "At the end"], ["inline", "In the text"]];
const STANDARD_LAYOUT = { Image: "top", KeyPoints: "end" };

function splitSummary(summary) {
  const lines = String(summary || "").split("\n").map((l) => l.trim()).filter(Boolean);
  return { text: lines.filter((l) => !l.startsWith("•")).join("\n"),
           points: lines.filter((l) => l.startsWith("•")).map((l) => l.replace(/^•\s*/, "")).filter(Boolean) };
}

// The card's own pieces (app/bite_card.py, app/bite_layout.py): a tag chip above the title, a
// callout box at the end, and with Style comparison / steps a block in the key points' place.
const CALLOUT_LABELS = ["Key metric", "Highlight", "Takeaway", "Key shift", "Protocol"];
function cardTagHTML(lay) { return lay && lay.Tag ? `<span class="ctag">⚡ ${esc(lay.Tag)}</span>` : ""; }
// Where the card's pieces go (app/bite_layout.py). The comparison / steps block has its own place
// (BlockPosition; not picked: the key points'). A Takeaway callout counts as a key point: it goes
// where KeyPoints says, under the Key takeaways box, and with "In the text" it is the text's last
// line, no box. Any other callout closes the card.
function blockPlace(lay) {
  const p = lay && lay.BlockPosition;
  if (["start", "middle", "end"].includes(p)) return p;
  return lay && (lay.KeyPoints === "end" || lay.KeyPoints === "middle") ? lay.KeyPoints : "start";
}
function isTakeaway(lay) {
  const c = lay && lay.Callout;
  return !!(c && String(c.Text || "").trim() && String(c.Label || "").trim().toLowerCase() === "takeaway");
}
function cardSlots(lay, blockHtml, kpBoxHtml) {
  const slots = { start: "", middle: "", end: "" };
  if (blockHtml) slots[blockPlace(lay)] += blockHtml;
  const kp = lay ? lay.KeyPoints : "inline";
  const tk = isTakeaway(lay);
  const unit = (kpBoxHtml || "") + (tk ? cardCalloutHTML(lay) : "");
  if (kp !== "inline" && unit) slots[kp in slots ? kp : "start"] += unit;
  return { slots, takeawayLine: tk && kp === "inline" ? String(lay.Callout.Text).trim() : "",
           closing: tk ? "" : cardCalloutHTML(lay) };
}
function cardCalloutHTML(lay) {
  const c = lay && lay.Callout;
  return c && String(c.Text || "").trim()
    ? `<div class="ccallout"><b>${esc(c.Label || "Highlight")}</b><span>${esc(c.Text)}</span></div>` : "";
}
function cardBlockHTML(lay, fmt = esc) {
  if (!lay) return "";
  if (lay.Style === "comparison" && lay.Comparison) {
    const side = (sd, cls) => `<div class="ccmp-side ${cls}"><b>${esc((sd && sd.Label) || "")}</b><ul>${
      ((sd && sd.Items) || []).filter((i) => String(i).trim()).map((i) => `<li>${fmt(i)}</li>`).join("")}</ul></div>`;
    return `<div class="ccmp">${side(lay.Comparison.Left, "l")}${side(lay.Comparison.Right, "r")}</div>`;
  }
  if (lay.Style === "steps" && Array.isArray(lay.Steps) && lay.Steps.length) {
    return `<ol class="csteps">${lay.Steps.filter((x) => String(x.Title || "").trim()).map((x, i) =>
      `<li><span class="n">${String(i + 1).padStart(2, "0")}</span><div><b>${fmt(x.Title)}</b>${
        x.Text ? `<small>${fmt(x.Text)}</small>` : ""}</div></li>`).join("")}</ol>`;
  }
  return "";
}
// What POST /v1/bite/draft/save accepts: empty pieces dropped, a block it can't show -> standard.
function layoutForSave(lay) {
  if (!lay) return null;
  const line = (v) => String(v || "").replace(/\s+/g, " ").trim();
  const out = { Image: lay.Image, KeyPoints: lay.KeyPoints, Style: lay.Style || "standard",
                Tag: line(lay.Tag).slice(0, 30) || null, Callout: null, Comparison: null, Steps: null,
                BlockPosition: lay.Style && lay.Style !== "standard" ? blockPlace(lay) : null };
  if (lay.Callout && line(lay.Callout.Text)) {
    out.Callout = { Label: line(lay.Callout.Label).slice(0, 24) || "Highlight", Text: line(lay.Callout.Text).slice(0, 120) };
  }
  const items = (a) => (a || []).map((x) => line(x).slice(0, 60)).filter(Boolean).slice(0, 4);
  if (out.Style === "comparison") {
    const c = lay.Comparison || {};
    const L = { Label: line(c.Left && c.Left.Label).slice(0, 24) || "Before", Items: items(c.Left && c.Left.Items) };
    const R = { Label: line(c.Right && c.Right.Label).slice(0, 24) || "After", Items: items(c.Right && c.Right.Items) };
    if (L.Items.length && R.Items.length) out.Comparison = { Left: L, Right: R }; else out.Style = "standard";
  } else if (out.Style === "steps") {
    const st = (lay.Steps || []).map((x) => ({ Title: line(x.Title).slice(0, 50), Text: line(x.Text).slice(0, 100) }))
      .filter((x) => x.Title).slice(0, 5);
    if (st.length >= 2) out.Steps = st; else out.Style = "standard";
  }
  return out;
}

// The card editor under the layout picker: the card's style, its tag and callout, and the
// comparison or steps - each written by the model on request (POST /v1/bite/card), all editable.
// `st` is the editor's state (flow or cbState): st.layout, st.cardBusy, st.cardNote.
function cardEditorHTML(st) {
  const lay = st.layout || STANDARD_LAYOUT;
  const style = lay.Style || "standard";
  const busy = st.cardBusy;
  const c = lay.Callout || {};
  const cmp = lay.Comparison || { Left: { Label: "", Items: [] }, Right: { Label: "", Items: [] } };
  const steps = (lay.Steps || []).map((x) => x.Text ? `${x.Title}: ${x.Text}` : x.Title).join("\n");
  const aiBtn = (kind, text) => `<button type="button" class="btn btn-outline xs" data-card-ai="${kind}" ${busy ? "disabled" : ""}>${
    busy === kind ? "⏳ Writing…" : text}</button>`;
  const seg = [["standard", "Standard"], ["comparison", "Comparison"], ["steps", "Steps"]].map(([v, t]) =>
    `<button type="button" role="radio" aria-checked="${v === style}" class="${v === style ? "on" : ""}" data-card-style="${v}">${t}</button>`).join("");
  const at = blockPlace(lay);
  const pos = [["start", "At the top"], ["end", "At the end"]].map(([v, t]) =>
    `<button type="button" role="radio" aria-checked="${v === at}" class="${v === at ? "on" : ""}" data-card-pos="${v}">${t}</button>`).join("");
  return `<div class="layout-row"><span>Card</span><div class="seg" role="radiogroup" aria-label="Card style">${seg}</div></div>
    ${style !== "standard" ? `<div class="layout-row"><span>Card position</span><div class="seg" role="radiogroup" aria-label="Card position">${pos}</div></div>` : ""}
    ${style === "comparison" ? `<div class="card-ed-cmp">
      ${["Left", "Right"].map((k) => `<div class="card-ed-side ${k === "Left" ? "l" : "r"}">
        <input class="input sm" data-card-field="${k}Label" maxlength="24" placeholder="${k === "Left" ? "Before / Legacy ops" : "After / AI-driven"}" value="${esc(cmp[k] && cmp[k].Label || "")}">
        <textarea class="input sm" rows="4" data-card-field="${k}Items" placeholder="One point per line (up to 4)">${esc(((cmp[k] && cmp[k].Items) || []).join("\n"))}</textarea>
      </div>`).join("")}</div>
      <div class="card-ed-ai">${aiBtn("comparison", "✨ Write the comparison with AI")}</div>` : ""}
    ${style === "steps" ? `<textarea class="input sm card-ed-steps" rows="4" data-card-field="Steps" placeholder="One step per line - Title: what to do (2 to 5)">${esc(steps)}</textarea>
      <div class="card-ed-ai">${aiBtn("steps", "✨ Write the steps with AI")}</div>` : ""}
    <div class="card-ed-row"><span>Tag</span><input class="input sm" data-card-field="Tag" maxlength="30" placeholder="e.g. Market pulse" value="${esc(lay.Tag || "")}"></div>
    <div class="card-ed-row"><span>Callout</span><select class="select sm" data-card-field="CalloutLabel">${
      CALLOUT_LABELS.map((l) => `<option ${l === (c.Label || "Key metric") ? "selected" : ""}>${l}</option>`).join("")}</select>
      <input class="input sm" data-card-field="CalloutText" maxlength="120" placeholder="One line, e.g. 70-80% AI resolution" value="${esc(c.Text || "")}"></div>
    <div class="card-ed-ai">${aiBtn("extras", "✨ Suggest tag & callout")}<span class="card-ed-note ${st.cardNoteKind || ""}">${esc(st.cardNote || "")}</span></div>`;
}
// An edit in the card editor -> st.layout. Only the preview is drawn again (the editor keeps focus).
function cardEditorInput(e, st) {
  const f = e.target.dataset.cardField;
  if (!f) return false;
  const v = e.target.value;
  const lay = st.layout = { ...(st.layout || STANDARD_LAYOUT) };
  if (f === "Tag") lay.Tag = v;
  else if (f === "CalloutLabel" || f === "CalloutText") {
    lay.Callout = { ...(lay.Callout || { Label: "Key metric", Text: "" }), [f === "CalloutLabel" ? "Label" : "Text"]: v };
  } else if (/^(Left|Right)(Label|Items)$/.test(f)) {
    const side = f.startsWith("Left") ? "Left" : "Right";
    const cmp = lay.Comparison = JSON.parse(JSON.stringify(lay.Comparison || { Left: { Label: "", Items: [] }, Right: { Label: "", Items: [] } }));
    if (f.endsWith("Label")) cmp[side].Label = v; else cmp[side].Items = v.split("\n");
  } else if (f === "Steps") {
    lay.Steps = v.split("\n").filter((l) => l.trim()).map((l) => {
      const i = l.indexOf(":");
      return i > 0 ? { Title: l.slice(0, i).trim(), Text: l.slice(i + 1).trim() } : { Title: l.trim(), Text: "" };
    });
  }
  return true;
}
// POST /v1/bite/card for this editor's Bite, merged into st.layout. `bite()` gives its Title and
// Summary now; `redraw()` draws the editor and the preview again.
async function cardAI(st, kind, bite, redraw, alive = () => true) {
  const b = bite();
  if (!String(b.summary || "").trim()) { st.cardNote = "Write the Bite first."; st.cardNoteKind = "warn"; redraw(); return; }
  st.cardBusy = kind; st.cardNote = ""; redraw();
  try {
    const r = await fetch("/v1/bite/card", { method: "POST", headers: headers(true),
      body: JSON.stringify({ Headline: b.headline || "", Summary: b.summary, Kind: kind, Wait: true }) });
    const body = await r.json();
    if (!alive()) return;
    if (!body.Success) throw new Error(body.Message || `the service answered ${r.status}`);
    const res = body.Data.Result || {};
    const lay = st.layout = { ...(st.layout || STANDARD_LAYOUT) };
    if (kind === "extras") { if (res.Tag) lay.Tag = res.Tag; if (res.Callout) lay.Callout = res.Callout; }
    else if (kind === "comparison") { lay.Comparison = res.Comparison; lay.Style = "comparison"; if (res.Callout) lay.Callout = res.Callout; }
    else { lay.Steps = res.Steps; lay.Style = "steps"; if (res.Callout) lay.Callout = res.Callout; }
    const added = (res.Warnings || []).find((w) => w.Code === "number_not_in_source");
    const alike = (res.Warnings || []).some((w) => w.Code === "sides_alike");
    st.cardNote = alike ? "This Bite has no clear before and after: edit the two sides, or pick another card."
      : added ? `Check ${added.Values.join(", ")}: not in your Bite.`
      : `Written by AI in ${Math.round(((res.Timing || {}).TotalMs || 0) / 100) / 10}s. Edit anything.`;
    st.cardNoteKind = added || alike ? "warn" : "ok";
  } catch (err) {
    if (!alive()) return;
    st.cardNote = `AI couldn't write it (${err.message}). Type it yourself.`; st.cardNoteKind = "warn";
  }
  st.cardBusy = null; redraw();
}
// Wires a card editor element to its state.
function wireCardEditor(el, getSt, bite, redraw, drawPreview) {
  el.addEventListener("input", (e) => { const st = getSt(); if (st && cardEditorInput(e, st)) drawPreview(); });
  el.addEventListener("change", (e) => { const st = getSt(); if (st && e.target.tagName === "SELECT" && cardEditorInput(e, st)) drawPreview(); });
  el.addEventListener("click", (e) => {
    const st = getSt(); if (!st) return;
    const sty = e.target.closest("[data-card-style]");
    const ai = e.target.closest("[data-card-ai]");
    const pos = e.target.closest("[data-card-pos]");
    if (pos) {
      st.layout = { ...(st.layout || STANDARD_LAYOUT), BlockPosition: pos.dataset.cardPos };
      redraw();
    } else if (sty) {
      const v = sty.dataset.cardStyle;
      st.layout = { ...(st.layout || STANDARD_LAYOUT), Style: v };
      redraw();
      // The block is written by the model the first time it is picked.
      if ((v === "comparison" && !st.layout.Comparison) || (v === "steps" && !(st.layout.Steps || []).length)) {
        cardAI(st, v, bite, redraw, () => getSt() === st);
      }
    } else if (ai && !st.cardBusy) {
      cardAI(st, ai.dataset.cardAi, bite, redraw, () => getSt() === st);
    }
  });
}

function cardHTML(d) {
  const label = SOURCE_LABEL[d.sourceType] || "article";
  const head = d.headline ? markNumbers(d.headline, d.flagged) : `<span class="ph">Your headline appears here</span>`;
  // Without a layout (older demo Bites) the card is as it always was: cover on top, bullets in the text.
  const lay = d.layout || null;
  const imgPos = lay ? lay.Image : "top";
  const kpPos = lay ? lay.KeyPoints : "inline";
  // The box holds the Bite's own Key points (up to 3, typed by the author) when it has any, else
  // the summary's "• " lines, which then leave the text. "inline": no box, all of them are bullets.
  const own = Array.isArray(d.keyPoints) ? d.keyPoints.filter((k) => String(k).trim()) : [];
  // A last line of only #tags stays at the very end, under an end box (shown as text only when
  // the Bite has no hashtag chips).
  const tl = lay && !d.streaming ? cbSplitTagLine(d.summary || "") : null;
  const sum = tl ? tl.body : d.summary;
  // Style comparison / steps: the block takes the key points' place and says them.
  const block = cardBlockHTML(lay, (t) => markNumbers(t, d.flagged));
  const parts = !block && (kpPos === "start" || kpPos === "middle" || kpPos === "end")
    ? (own.length ? { text: sum, points: own } : splitSummary(sum)) : null;
  const boxed = parts && parts.points.length ? parts : null;
  const kpBox = boxed ? `<div class="cbp-keypoints ckp ckp-${kpPos}"><div class="cbp-keypoints-lbl">Key takeaways</div><ul>${
    boxed.points.map((k) => `<li>${markNumbers(k, d.flagged)}</li>`).join("")}</ul></div>` : "";
  const place = cardSlots(lay, block ? `<div class="ckp-block ckp-${blockPlace(lay)}">${block}</div>` : "", kpBox);
  const slots = place.slots;
  let bodyText = block ? splitSummary(sum).text : boxed ? boxed.text
    : lay && own.length ? own.map((k) => "• " + k).join("\n") + "\n" + (sum || "") : sum;
  if (place.takeawayLine && !d.streaming) bodyText = [bodyText, place.takeawayLine].filter((x) => String(x || "").trim()).join("\n");
  const tagTail = tl && tl.tags.length && !(d.hashtags || []).length ? `<div class="cbody empty">${esc(tl.tags.join(" "))}</div>` : "";
  const body = bodyText ? summaryHTML(bodyText, d.flagged, d.streaming && !slots.end)
    : boxed || block ? "" : `<span class="ph">${d.streaming ? "…" : "The summary appears here, word by word."}</span>`;
  const bars = d.total ? `<div class="bars ${d.isPaused ? "paused" : ""}">${Array.from({ length: d.total }, (_, i) =>
    `<i class="${i < d.index ? "done" : i === d.index ? "now" : ""}" ${i === d.index ? `style="--dur:${d.readTime}s"` : ""}></i>`).join("")}</div>` : "";
  
  const ttsBtn = (d.isStory && S.settings && S.settings.enableTts)
    ? `<button class="v-ctrl-btn ${speechActive ? "speaking" : ""}" data-act="tts" title="Listen to audio narration">${speechActive ? "⏹ Stop" : "🔊 Listen"}</button>`
    : "";
  const playBtn = d.isStory
    ? `<button class="v-ctrl-btn" data-act="playpause" title="${storyPaused ? "Resume" : "Pause"}">${storyPaused ? "▶ Play" : "⏸ Pause"}</button>`
    : "";
  const topActions = d.isStory ? `<div class="v-top-ctrls">${ttsBtn}${playBtn}</div>` : "";

  const coverImg = d.coverImage || (d.cardColor ? "" : ((d.postId && postById(d.postId)?.coverImage) || defaultCoverFor({ id: d.postId, headline: d.headline, title: d.title })));
  const colorAttr = d.cardColor ? ` data-color="${esc(d.cardColor)}"` : "";
  const fontAttr = d.font ? ` data-font="${esc(d.font)}"` : "";
  const coverHtml = coverImg
    ? `<div class="ccover has-image"${colorAttr}${fontAttr}>
      <img class="ccover-img" src="${esc(coverImg)}" alt="${esc(d.headline || 'Bite cover')}" />
      <div class="ccover-overlay"></div>
      <span class="bl">⚡</span>
      <div class="big">${d.headline ? esc(d.headline) : "BONC Bite"}</div>
      <div class="mk"><span class="b">B</span><span class="o">O</span><span class="n">N</span><span class="c">C</span></div>
    </div>`
    : `<div class="ccover"${colorAttr}${fontAttr}>
      <span class="bl">⚡</span>
      <div class="big">${d.headline ? esc(d.headline) : "BONC Bite"}</div>
      <div class="mk"><span class="b">B</span><span class="o">O</span><span class="n">N</span><span class="c">C</span></div>
    </div>`;
  const midImage = imgPos === "middle" && coverImg
    ? `<div class="cimg-mid"><img src="${esc(coverImg)}" alt="${esc(d.headline || "Bite image")}" /></div>` : "";
  const topImage = imgPos !== "top" ? "" : lay && coverImg
    ? `<div class="cimg-mid cimg-top"><img src="${esc(coverImg)}" alt="${esc(d.headline || "Bite image")}" /></div>` : coverHtml;
  // "At the top" is the very top of the card: the box (or block) above the image and the title.
  const startFirst = !!slots.start;

  return `${bars}
    <div class="ctop">
      <button data-act="close" aria-label="Back">${ICON.back}</button>
      <span class="t">${ICON.bolt}BONC Bite</span>
      ${topActions}
      <span class="cpill">${d.total ? `${d.index + 1} / ${d.total}` : "Preview"}</span>
    </div>
    ${startFirst ? "" : topImage}
    <div class="cscroll">
    ${startFirst ? slots.start + topImage : ""}
    ${lay && lay.Tag ? cardTagHTML(lay) : `<span class="cchip">Summary of ${esc(d.authorName || "this member")}'s ${label}</span>`}
    <div class="chead ${d.streaming && !d.summary ? "caret" : ""}">${head}</div>
    ${d.tagline ? `<div class="cchip" style="background:rgba(245,179,1,0.12);color:#fde68a;border-color:rgba(245,179,1,0.3)">${esc(d.tagline)}</div>` : ""}
    <div class="cauthor">
      <div class="av">${esc(initials(d.authorName))}</div>
      <div><div class="n">${esc(d.authorName)}</div><div class="r">${esc(d.authorRole ? d.authorRole + " · " : "")}${esc(ago(d.createdAt || Date.now()))}${d.location ? ` · 📍 ${esc(d.location)}` : ""}${d.languageName ? ` · 🌐 ${esc(d.languageName)}` : ""}</div></div>
    </div>
    ${!lay && Array.isArray(d.keyPoints) && d.keyPoints.length ? `<div class="cbp-keypoints" style="margin-bottom:10px"><div class="cbp-keypoints-lbl">Key points</div><ul>${d.keyPoints.map((k) => `<li>${esc(k)}</li>`).join("")}</ul></div>` : ""}
    ${midImage}
    ${slots.middle}
    <div class="cbody bsum${(boxed || block) && !bodyText ? " empty" : ""}">${body}</div>
    ${slots.end}
    ${place.closing}
    ${tagTail}
    ${hashtagsHTML(d.hashtags)}
    ${d.isStory && d.summary ? (d.translatedFrom
      ? `<div class="ctranslate"><span>🌐 Translated from ${esc(d.translatedFrom)} by BONC B&amp;G AI</span><button data-act="showoriginal">Show original</button></div>`
      : `<div class="ctranslate"><select class="ctr-select" aria-label="Translate to">${langOptionsHTML(d.language === "en" ? "hi" : "en", { exclude: d.language })}</select>
          <button data-act="translate" ${d.translating ? "disabled" : ""}>${d.translating ? "Translating…" : "🌐 Translate"}</button></div>`) : ""}
    <div class="cmeta">
      <span>${d.summary ? readTimeSec(d.summary) + " sec read" : "— sec read"}</span>
      <span>${d.showCount && d.summary ? `${biteLength(d.summary)} / ${LIMITS.max}` : ""}</span>
    </div>
    </div>
    <button class="creadfull" data-act="readfull">${d.postId && postById(d.postId) ? "Read full post" : "Created from pasted article"}</button>
    ${d.isStory && (d.mine || (d.postId && postById(d.postId)?.mine)) ? `<div class="cowner">
      <button data-act="editbite">✎ Edit your Bite</button>
      <button data-act="deletebite" class="danger">🗑 Delete</button>
    </div>` : ""}
    <div class="cactions">
      <button data-act="like" class="${d.liked ? "liked" : ""}">${ICON.heart}<span>${compact(d.likes || 0)}</span></button>
      <button data-act="save" class="${d.saved ? "saved" : ""}">${ICON.save}<span>${d.saved ? "Saved" : "Save"}</span></button>
      <button data-act="share">${ICON.share}<span>Share</span></button>
      <span class="views">${ICON.eye}${compact(d.views || 0)}</span>
    </div>`;
}

// ------------------------------------------------------------------ Bites strip
function renderBites() {
  const list = liveBites();
  const row = $("bitesRow");
  if ($("bitesCountBadge")) {
    $("bitesCountBadge").textContent = `${list.length} available`;
  }
  
  let html = `
    <div class="bite-create-tile" id="tileCreateBite" title="Create a new BONC Bite">
      <div class="bite-create-ico">⚡</div>
      <b>+ New Bite</b>
      <small>Turn post into read</small>
    </div>
  `;

  if (!list.length) {
    html += `<div class="bites-empty">No Bites published yet. Publish an article and turn it into one!</div>`;
    row.innerHTML = html;
    attachCreateBiteEvent();
    return;
  }

  html += list.map((b, i) => {
    const p = postById(b.postId);
    const mine = isMineBite(b);
    const rSec = readTimeSec(b.summary);
    const cover = b.coverImage || (b.cardColor ? "" : ((p && p.coverImage) || defaultCoverFor({ id: b.postId, headline: b.headline })));
    return `<button class="bite-tile ${S.seen[b.id] ? "seen" : ""} ${mine ? "mine" : ""}" data-i="${i}" ${b.cardColor ? `data-color="${esc(b.cardColor)}"` : ""} title="${esc(b.headline)}">
      ${cover ? `<img class="bite-tile-img" src="${esc(cover)}" alt="" loading="lazy">` : ""}
      <div class="bite-tile-overlay"></div>
      <span class="ring"><span>${esc(initials(b.authorName))}</span></span>
      <span class="tag">${mine ? "You" : `${rSec}s`}</span>
      <span class="t">${esc(b.headline)}</span>
      <span class="a">${esc(b.authorName)}</span>
    </button>`;
  }).join("");

  row.innerHTML = html;
  attachCreateBiteEvent();
  row.querySelectorAll(".bite-tile").forEach((t) => (t.onclick = () => openViewer(+t.dataset.i)));
}

function attachCreateBiteEvent() {
  const btn = $("tileCreateBite");
  if (btn) {
    btn.onclick = () => openCreateBiteTab();
  }
}

// Strip Scroll Controls
$("bitesPrevBtn").onclick = () => $("bitesRow").scrollBy({ left: -240, behavior: "smooth" });
$("bitesNextBtn").onclick = () => $("bitesRow").scrollBy({ left: 240, behavior: "smooth" });

// ------------------------------------------------------------------ feed
let filter = "all";
function setFeedTab(nextFilter) {
  filter = nextFilter;
  $("feedTabs").querySelectorAll(".ftab").forEach((x) => x.classList.toggle("active", x.dataset.filter === filter));
  const isCreate = filter === "create-bite";
  if ($("createBitePanel")) $("createBitePanel").hidden = !isCreate;
  $("feed").hidden = isCreate;
  if (isCreate && typeof cbRenderPostList === "function") cbRenderPostList();
  if (!isCreate) renderFeed();
}
$("feedTabs").querySelectorAll(".ftab").forEach((b) => (b.onclick = () => setFeedTab(b.dataset.filter)));

function renderFeed() {
  if (filter === "create-bite") return;
  // If bites filter is chosen, render full Bite cards in magazine feed
  if (filter === "bites") {
    const list = liveBites();
    if (!list.length) {
      $("feed").innerHTML = `<div class="card post muted">No Bites published yet. Publish an article and convert it into a 30-second BONC Bite!</div>`;
      return;
    }
    $("feed").innerHTML = list.map((b, i) => {
      const p = postById(b.postId);
      const liked = !!S.liked[b.id];
      const saved = !!S.saved[b.id];
      const cover = b.coverImage || (p && p.coverImage) || defaultCoverFor({ id: b.postId, headline: b.headline });
      return `<article class="card post feed-bite-hero" data-id="${esc(b.postId)}">
        <div class="tag-row">
          <span class="bite-pill">⚡ BONC BITE</span>
          <span class="muted small">${readTimeSec(b.summary)}s read · ${compact(b.views || 0)} views</span>
        </div>
        ${cover ? `<div class="post-cover-banner" style="margin-top:12px;margin-bottom:12px;cursor:pointer;" data-act="viewbite-direct" data-bite-idx="${i}"><img src="${esc(cover)}" alt="${esc(b.headline)}" loading="lazy"></div>` : ""}
        <div class="post-head">
          <span class="avatar sq">${esc(initials(b.authorName))}</span>
          <div class="who">
            <b>${esc(b.authorName)}</b>
            <small>${esc(b.authorRole ? b.authorRole + " · " : "")}${esc(ago(b.createdAt))}${b.location ? " · 📍 " + esc(b.location) : ""}${b.languageName ? " · 🌐 " + esc(b.languageName) : ""}</small>
          </div>
          <button class="btn btn-primary sm" data-act="viewbite-direct" data-bite-idx="${i}">Open Story ⚡</button>
        </div>
        ${isMineBite(b) ? `<div class="bite-owner-actions">
          <button class="btn btn-outline xs" data-act="editbite" data-bite-id="${esc(b.id)}">✎ Edit Bite</button>
          <button class="btn btn-outline xs danger" data-act="deletebite" data-bite-id="${esc(b.id)}">🗑 Delete Bite</button>
        </div>` : ""}
        <h3 class="post-title">${esc(b.headline)}</h3>
        <div class="post-text full bsum">${summaryHTML(b.summary)}</div>
        ${hashtagsHTML(b.hashtags)}
        <div class="hero-foot">
          <span class="post-kind">${p ? (p.kind === "article" ? "Source: BONC Article" : "Source: Quick BONC") : "Source: Direct Paste AI Bite"}</span>
          <div class="cactions">
            <button data-act="like-bite" data-bite-id="${b.id}" class="${liked ? "liked" : ""}">${ICON.heart} <span>${compact(b.likes || 0)}</span></button>
            <button data-act="save-bite" data-bite-id="${b.id}" class="${saved ? "saved" : ""}">${ICON.save} <span>${saved ? "Saved" : "Save"}</span></button>
            <button data-act="share-bite" data-bite-id="${b.id}">${ICON.share} <span>Share</span></button>
          </div>
        </div>
      </article>`;
    }).join("");
    return;
  }

  const posts = S.posts.filter((p) => filter === "all" || p.kind === filter).sort((a, b) => b.createdAt - a.createdAt);
  $("feed").innerHTML = posts.map((p) => {
    const bite = biteFor(p.id);
    const text = plainText(p.body, p.bodyFormat);
    const postCover = p.coverImage || (bite && bite.coverImage) || defaultCoverFor(p);
    const biteCover = (bite && (bite.coverImage || postCover)) || postCover;
    const biteIdx = bite ? liveBites().findIndex((b) => b.id === bite.id || b.postId === p.id) : -1;

    // A Bite exists for this post: one button says so and opens it in the story viewer.
    const biteRow = bite
      ? `<button class="post-bite-btn" data-act="viewbite" data-bite-idx="${biteIdx}" title="${esc(bite.headline)}">
          <span class="post-bite-btn-ico">⚡</span>
          <span>View BONC Bite</span>
          <span class="post-bite-btn-time">${readTimeSec(bite.summary)}s read</span>
        </button>`
      : p.mine ? `<div class="post-bite-rich post-bite-offer">
           <div class="post-bite-icon">⚡</div>
           <div class="post-bite-content">
             <div class="post-bite-title">Transform into a 30-Second BONC Bite</div>
             <div class="post-bite-meta">Generate an AI summary to get 4x more reader engagement on mobile.</div>
           </div>
           <button class="btn btn-primary xs" data-act="makebite">⚡ Make Bite</button>
         </div>` : "";
    const menu = p.mine ? `<div class="post-menu"><button class="icon-btn" data-act="menu" aria-label="More">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor"><circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg></button>
        <div class="menu" hidden>
          <button data-act="makebite">⚡ ${bite ? "Regenerate BONC Bite" : "Publish as BONC Bite"}</button>
          ${bite ? `<button data-act="editbite">✎ Edit BONC Bite</button>
          <button data-act="deletebite" class="danger">🗑 Delete BONC Bite</button>` : ""}
          ${p.kind === "article" ? `<button data-act="edit">Edit article</button>` : ""}
          <button data-act="changemedia">🖼️ Change media banner</button>
          <button data-act="delete" class="danger">Delete ${p.kind === "article" ? "article" : "post"}</button>
        </div></div>` : `<button class="connect">+ Connect</button>`;
    const liked = S.postLiked[p.id];
    const tagsHtml = p.tags
      ? `<div class="post-tags">${p.tags.split(/[, ]+/).filter(Boolean).map((t) => `<span class="post-tag-pill">${esc(t.startsWith('#') ? t : '#' + t)}</span>`).join('')}</div>`
      : "";
    // Cover banner on post (articles only)
    const coverHtml = (postCover && p.kind === "article")
      ? `<div class="post-cover-banner">
          <img src="${esc(postCover)}" alt="${esc(p.title || 'Article cover')}" loading="lazy">
        </div>`
      : "";
    const typeBadge = p.type ? `<span class="post-cat-badge">${esc(p.type)}</span>` : "";

    return `<article class="card post" id="post-${esc(p.id)}" data-id="${esc(p.id)}">
      <div class="post-head"><span class="avatar sq">${esc(initials(p.authorName))}</span>
        <div class="who"><b>${esc(p.authorName)}</b><small>${esc(p.type || p.authorRole)} · ${esc(ago(p.createdAt))}</small></div>${menu}</div>
      ${coverHtml}
      ${p.title ? `<div class="post-title">${esc(p.title)}</div>` : ""}
      ${biteRow}
      ${(p.kind === "article" && bite) ? `
        <div class="post-article-peek" style="margin-top:12px;">
          <p class="post-text post-summary-peek" id="ptext-${esc(p.id)}">${esc(text)}</p>
          <button class="post-toggle-text-btn" data-act="toggle-body" data-post-id="${esc(p.id)}">Read full article ▾</button>
        </div>
      ` : `
        <p class="post-text" style="${(p.title || bite) ? "" : "margin-top:14px"}">${esc(text)}</p>
      `}
      <div style="display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin-top:10px">
        <span class="post-kind">${p.kind === "article" ? "BONC Article" : "Quick BONC"}</span>
        ${typeBadge}
      </div>
      ${tagsHtml}
      <div class="post-actions">
        <button data-act="plike" class="${liked ? "on" : ""}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M7 10v11H3V10zM7 10l4-7a2 2 0 0 1 3 2l-1 5h6a2 2 0 0 1 2 2.3l-1.4 7A2 2 0 0 1 17.6 21H7"/></svg><span>Like${liked ? "d" : ""}</span></button>
        <button><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M21 12a8 8 0 0 1-11.5 7.2L4 20l1-4.6A8 8 0 1 1 21 12z"/></svg><span>Comment</span></button>
        <button><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M6 3h12v18l-6-4-6 4z"/></svg><span>Save</span></button>
        <button><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="M8.6 13.5l6.8 4M15.4 6.5l-6.8 4"/></svg><span>Share</span></button>
      </div></article>`;
  }).join("") || `<div class="card post muted">Nothing here yet.</div>`;
}

$("feed").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-act]"); if (!btn) return;
  const card = e.target.closest(".post");
  const act = btn.dataset.act;

  if (act === "viewbite-direct") {
    openViewer(+btn.dataset.biteIdx);
    return;
  }
  if (act === "viewbite") {
    const idx = btn.dataset.biteIdx != null && btn.dataset.biteIdx !== "" ? +btn.dataset.biteIdx : -1;
    if (idx >= 0) {
      openViewer(idx);
    } else {
      const p = card && postById(card.dataset.id);
      if (p) {
        const bIdx = liveBites().findIndex((b) => b.postId === p.id || (p.title && b.headline && b.headline.includes(p.title.slice(0, 15))));
        if (bIdx >= 0) openViewer(bIdx);
      }
    }
    return;
  }
  if (act === "toggle-body") {
    const pid = btn.dataset.postId;
    const bodyEl = $("ptext-" + pid);
    if (bodyEl) {
      const expanded = bodyEl.classList.toggle("full");
      btn.textContent = expanded ? "Show less ▴" : "Read full article ▾";
    }
    return;
  }
  if (act === "like-bite") {
    const id = btn.dataset.biteId;
    toggleBiteLikeBackend(id);
    return;
  }
  if (act === "save-bite") {
    const id = btn.dataset.biteId;
    const b = S.bites.find((x) => x.id === id);
    if (b) { S.saved[id] = !S.saved[id]; b.saves = (b.saves || 0) + (S.saved[id] ? 1 : -1); save(); renderFeed(); toast(S.saved[id] ? "Bite saved!" : "Bite unsaved."); }
    return;
  }
  if (act === "share-bite") {
    const id = btn.dataset.biteId;
    const link = `https://www.boncnetwork.com/bites/${id}`;
    (navigator.clipboard ? navigator.clipboard.writeText(link) : Promise.reject()).then(
      () => toast("Bite link copied!"), () => toast(link));
    return;
  }
  if (act === "editbite" && btn.dataset.biteId) {
    const b = S.bites.find((x) => x.id === btn.dataset.biteId);
    if (b) openEditForBite(b);
    return;
  }
  if (act === "deletebite" && btn.dataset.biteId) {
    const b = S.bites.find((x) => x.id === btn.dataset.biteId);
    if (b) confirmDeleteBite(b);
    return;
  }

  const p = card && postById(card.dataset.id); if (!p) return;
  if (act === "menu") { const m = card.querySelector(".menu"); const open = m.hidden; closeMenus(); m.hidden = !open; e.stopPropagation(); return; }
  closeMenus();

  if (act === "makebite") openBiteFlow(p);
  else if (act === "editbite") openBiteFlow(p, { editOnly: true });
  else if (act === "deletebite") { const b = biteFor(p.id); if (b) confirmDeleteBite(b); }
  else if (act === "edit" || act === "changemedia") openArticleModal(p);
  else if (act === "delete") confirmBox({
    title: `Delete this ${p.kind === "article" ? "article" : "post"}?`,
    text: biteFor(p.id) ? "Its BONC Bite will be hidden too, because a Bite never outlives its source." : "This can't be undone.",
    yes: "Delete", no: "Keep it",
    onYes: () => {
      const hadBite = !!biteFor(p.id);
      S.posts = S.posts.filter((x) => x.id !== p.id);
      S.bites.forEach((b) => {
        if (b.postId === p.id) {
          b.status = "hidden";
          const log = S.logs.find((l) => l.biteId === b.id);
          if (log) { log.status = "deleted"; log.deletedAt = Date.now(); log.deletedBy = "Source post deleted"; }
        }
      });
      save(); renderAll(); renderAdmin(); toast(hadBite ? "Deleted. Its BONC Bite was hidden." : "Deleted.");
    } });
  else if (act === "plike") { togglePostLikeBackend(p.id); }
});
function closeMenus() { document.querySelectorAll(".menu").forEach((m) => (m.hidden = true)); }
document.addEventListener("click", (e) => { if (!e.target.closest(".post-menu")) closeMenus(); });

// ------------------------------------------------------------------ modals
function show(id) { $(id).hidden = false; }
function hide(id) { $(id).hidden = true; }
document.querySelectorAll("[data-close]").forEach((b) => (b.onclick = () => b.closest(".backdrop").hidden = true));

function confirmBox({ title, text, yes, no, onYes, onNo }) {
  $("confirmTitle").textContent = title; $("confirmText").textContent = text;
  $("confirmYes").textContent = yes; $("confirmNo").textContent = no;
  $("confirmYes").onclick = () => { hide("confirmModal"); onYes && onYes(); };
  $("confirmNo").onclick = () => { hide("confirmModal"); onNo && onNo(); };
  show("confirmModal");
}

// The author removes their own Bite. The article stays published; they can make a new Bite
// from it later (the post shows "Make Bite" again).
function confirmDeleteBite(bite) {
  confirmBox({
    title: "Delete your BONC Bite?",
    text: "It disappears from the Bites strip and the feed. Your article stays published, and you can make a new Bite from it any time.",
    yes: "Delete Bite", no: "Keep it",
    onYes: async () => {
      const db = await stgDeleteIfSaved(bite);
      if (db.error) { toast(db.error); return; }
      bite.status = "hidden";
      const log = S.logs && S.logs.find((l) => l.biteId === bite.id);
      if (log) { log.status = "deleted"; log.deletedAt = Date.now(); log.deletedBy = "Author"; }
      save();
      if (!$("viewer").hidden) closeViewer();
      renderAll(); renderAdmin();
      toast(db.deleted ? "Bite deleted, also from the database. Your article is still live." : "Bite deleted. Your article is still live.");
    },
  });
}

// ------------------------------------------------------------------ write article
let editingId = null;

function toHtml(text) {
  return text.split(/\n{2,}/).map((p) => `<p>${esc(p).replace(/\n/g, "<br>")}</p>`).join("");
}

let currentArticleMedia = null;

function showMediaPreview(media) {
  currentArticleMedia = media;
  const empty = $("dropzoneEmpty");
  const prev = $("dropzonePreview");
  const img = $("mediaPreviewImg");
  const name = $("mediaPreviewName");
  if (!media) {
    if (empty) empty.hidden = false;
    if (prev) prev.hidden = true;
    if (img) { img.src = ""; img.hidden = true; }
    if (name) name.textContent = "";
    return;
  }
  if (empty) empty.hidden = true;
  if (prev) prev.hidden = false;
  if (media.type === "image" && media.url) {
    img.src = media.url;
    img.hidden = false;
  } else {
    img.hidden = true;
  }
  if (name) name.textContent = media.name || "Attached media";
}

function compressImage(dataUrl, callback) {
  const img = new Image();
  img.onload = () => {
    const maxDim = 1200;
    let w = img.width, h = img.height;
    if (w > maxDim || h > maxDim) {
      if (w > h) { h = Math.round((h * maxDim) / w); w = maxDim; }
      else { w = Math.round((w * maxDim) / h); h = maxDim; }
    }
    const canvas = document.createElement("canvas");
    canvas.width = w; canvas.height = h;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(img, 0, 0, w, h);
    try {
      const compressed = canvas.toDataURL("image/jpeg", 0.82);
      callback(compressed);
    } catch {
      callback(dataUrl);
    }
  };
  img.onerror = () => callback(dataUrl);
  img.src = dataUrl;
}

function handleMediaFile(file) {
  if (!file) return;
  const name = file.name || "Attachment";
  const type = (file.type || "").toLowerCase();

  const isImg = type.startsWith("image/") || /\.(jpe?g|png|gif|webp|svg|bmp|avif)$/i.test(name);
  const isVideo = type.startsWith("video/") || /\.(mp4|webm|mov|ogg)$/i.test(name);
  const isPdf = type.includes("pdf") || /\.pdf$/i.test(name);

  if (isImg) {
    const reader = new FileReader();
    reader.onload = (ev) => {
      compressImage(ev.target.result, (compressed) => {
        showMediaPreview({ url: compressed, name: name, type: "image" });
      });
    };
    reader.readAsDataURL(file);
  } else if (isPdf) {
    const pdfCard = `data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" width="800" height="420" viewBox="0 0 800 420"><rect width="100%" height="100%" fill="%23991b1b"/><circle cx="400" cy="180" r="54" fill="%23b91c1c"/><text x="400" y="200" fill="white" font-size="48" text-anchor="middle" font-family="sans-serif">📄</text><text x="400" y="275" fill="white" font-size="28" font-weight="bold" text-anchor="middle" font-family="sans-serif">PDF Document</text><text x="400" y="315" fill="%23fecaca" font-size="19" text-anchor="middle" font-family="sans-serif">${encodeURIComponent(name.slice(0, 40))}</text></svg>`;
    showMediaPreview({ url: pdfCard, name: name, type: "pdf" });
  } else if (isVideo) {
    const vidCard = `data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" width="800" height="420" viewBox="0 0 800 420"><rect width="100%" height="100%" fill="%230f172a"/><circle cx="400" cy="185" r="50" fill="%231f5dac"/><polygon points="388,162 422,185 388,208" fill="white"/><text x="400" y="275" fill="white" font-size="26" font-weight="bold" text-anchor="middle" font-family="sans-serif">Video Attachment</text><text x="400" y="315" fill="%2394a3b8" font-size="19" text-anchor="middle" font-family="sans-serif">${encodeURIComponent(name.slice(0, 40))}</text></svg>`;
    showMediaPreview({ url: vidCard, name: name, type: "video" });
  } else {
    const genericCard = `data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" width="800" height="420" viewBox="0 0 800 420"><rect width="100%" height="100%" fill="%231f2937"/><circle cx="400" cy="185" r="50" fill="%23374151"/><text x="400" y="200" fill="white" font-size="44" text-anchor="middle" font-family="sans-serif">📁</text><text x="400" y="275" fill="white" font-size="26" font-weight="bold" text-anchor="middle" font-family="sans-serif">Attached File</text><text x="400" y="315" fill="%239ca3af" font-size="19" text-anchor="middle" font-family="sans-serif">${encodeURIComponent(name.slice(0, 40))}</text></svg>`;
    showMediaPreview({ url: genericCard, name: name, type: "file" });
  }
}

const dropzone = $("aMediaDropzone");
const mediaInput = $("aMediaFile");
if (dropzone && mediaInput) {
  dropzone.onclick = (e) => {
    if (e.target.closest("#mediaClearBtn") || e.target.closest(".media-url-row") || e.target.closest(".media-presets-row")) return;
    mediaInput.click();
  };
  mediaInput.onchange = (e) => {
    const file = e.target.files && e.target.files[0];
    if (file) handleMediaFile(file);
  };
  dropzone.ondragover = (e) => { e.preventDefault(); dropzone.classList.add("dragover"); };
  dropzone.ondragleave = () => dropzone.classList.remove("dragover");
  dropzone.ondrop = (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (file) {
      handleMediaFile(file);
    } else {
      const url = e.dataTransfer && e.dataTransfer.getData("text");
      if (url && (url.startsWith("http") || url.startsWith("data:image"))) {
        showMediaPreview({ url, name: "Dropped image link", type: "image" });
      }
    }
  };
}

if ($("aMediaApplyUrl")) {
  $("aMediaApplyUrl").onclick = () => {
    const url = ($("aMediaUrlInput").value || "").trim();
    if (!url) { toast("Paste an image URL first."); return; }
    showMediaPreview({ url, name: "Web image", type: "image" });
    $("aMediaUrlInput").value = "";
    toast("Image URL applied.");
  };
}

document.querySelectorAll(".preset-pill").forEach(btn => {
  btn.onclick = () => {
    const preset = btn.dataset.preset;
    const url = PRESET_BANNERS[preset];
    if (url) {
      showMediaPreview({ url, name: `${btn.textContent.trim()} Banner`, type: "image" });
      toast(`${btn.textContent.trim()} banner selected.`);
    }
  };
});

if ($("articleModal")) {
  $("articleModal").addEventListener("paste", (e) => {
    if (e.target.id === "aTitle" || e.target.id === "aTags") return;
    const items = (e.clipboardData || e.originalEvent?.clipboardData)?.items;
    if (!items) return;
    for (const item of items) {
      if (item.kind === "file") {
        const file = item.getAsFile();
        if (file) {
          handleMediaFile(file);
          toast("Pasted image attached as article media.");
          return;
        }
      }
    }
  });
}

const mediaClear = $("mediaClearBtn");
if (mediaClear) {
  mediaClear.onclick = (e) => {
    e.stopPropagation();
    if (mediaInput) mediaInput.value = "";
    showMediaPreview(null);
  };
}

const btnLink = $("aBtnLink");
if (btnLink) {
  btnLink.onmousedown = (e) => {
    e.preventDefault();
    const url = prompt("Enter hyperlink URL:", "https://");
    if (url) document.execCommand("createLink", false, url);
  };
}

const changeAuthorBtn = $("aChangeAuthor");
if (changeAuthorBtn) {
  changeAuthorBtn.onclick = () => {
    const name = prompt("Enter author name:", S.me.name);
    if (name && name.trim()) {
      S.me.name = name.trim();
      if ($("aAuthorName")) $("aAuthorName").textContent = S.me.name;
      if ($("meName")) $("meName").textContent = S.me.name;
      if ($("meAvatar")) $("meAvatar").textContent = initials(S.me.name);
      save();
    }
  };
}

const draftBtn = $("aDraft");
if (draftBtn) {
  draftBtn.onclick = () => {
    toast("Article saved as draft.");
    hide("articleModal");
  };
}

function openArticleModal(post) {
  editingId = post ? post.id : null;
  $("articleTitle").innerHTML = post
    ? `Edit <span class="logo-inline sm"><span class="b">B</span><span class="o">O</span><span class="n">N</span><span class="c">C</span></span> Article`
    : `Let's write a <span class="logo-inline sm"><span class="b">B</span><span class="o">O</span><span class="n">N</span><span class="c">C</span></span> Article`;
  $("aPublish").innerHTML = post
    ? "Save changes"
    : `<span class="bonc-it-word"><span class="b">B</span><span class="o">O</span><span class="n">N</span><span class="c">C</span></span> <i>it</i>`;

  $("aTitle").value = post ? (post.title || "") : "";
  $("aType").value = post ? (post.type || "Case Study") : "Case Study";
  $("aVis").value = post ? (post.visibility || "Public") : "Public";
  $("aTags").value = post ? (post.tags || "") : "";
  $("aBody").innerHTML = post ? (post.bodyFormat === "html" ? post.body : toHtml(post.body)) : "";
  if ($("aAuthorName")) $("aAuthorName").textContent = S.me.name;

  if (post && post.coverImage) {
    showMediaPreview({ url: post.coverImage, name: "Attached media", type: "image" });
  } else {
    showMediaPreview(null);
  }

  updateCounter();
  show("articleModal");
  $("aTitle").focus();
}
$("openArticle").onclick = () => openArticleModal(null);
document.querySelectorAll(".toolbar [data-cmd]").forEach((b) => (b.onmousedown = (e) => { e.preventDefault(); document.execCommand(b.dataset.cmd); }));
document.querySelectorAll(".toolbar [data-block]").forEach((b) => (b.onmousedown = (e) => { e.preventDefault(); document.execCommand("formatBlock", false, b.dataset.block); }));
function updateCounter() { const n = ($("aBody").innerText || "").trim().length; $("aCounter").textContent = `${n} / 20000`; $("aCounter").classList.toggle("over", n > 20000); }
$("aBody").addEventListener("input", updateCounter);

$("aPublish").onclick = async () => {
  const title = $("aTitle").value.trim();
  const type = $("aType").value;
  const visibility = $("aVis").value;
  const tags = $("aTags").value.trim();
  const body = $("aBody").innerHTML.trim();
  const text = $("aBody").innerText.trim();
  let coverImage = currentArticleMedia && currentArticleMedia.url ? currentArticleMedia.url : "";
  if (!coverImage) {
    coverImage = defaultCoverFor({ id: editingId || "", title, body: text });
  }

  if (!title || !text) { toast("Add a title and a body first."); return; }
  const btn = $("aPublish"); const oldHtml = btn.innerHTML;
  btn.disabled = true; btn.textContent = "Checking with moderation…";
  await new Promise((r) => setTimeout(r, 500));
  btn.disabled = false; btn.innerHTML = oldHtml;
  hide("articleModal");

  if (editingId) {
    const p = postById(editingId);
    Object.assign(p, {
      title, type, visibility, tags, coverImage,
      body, bodyFormat: "html"
    });
    const existingBite = biteFor(p.id);
    if (existingBite) existingBite.coverImage = coverImage;
    save(); renderAll();
    if (existingBite) confirmBox({
      title: "Your article changed. Update its BONC Bite?",
      text: "The Bite still shows the old summary. We never change it without asking you.",
      yes: "⚡ Regenerate Bite", no: "Keep current Bite",
      onYes: () => openBiteFlow(p, { format: existingBite.format }), onNo: () => toast("The Bite was left as it was."),
    });
    else toast("Article updated.");
    return;
  }

  const p = {
    id: "a-" + uid(), kind: "article", mine: true, authorName: S.me.name, authorRole: S.me.role,
    title, type, visibility, tags, coverImage,
    body, bodyFormat: "html", createdAt: Date.now(), likes: 0
  };
  S.posts.push(p); save(); renderAll();
  if (!S.settings || S.settings.autoOffer) {
    offerBite(p, "Your article is live", "It passed moderation and is published on BONC Network.");
  } else {
    toast("Article published.");
  }
};

// Quick BONC
function autoGrow() { const t = $("quickText"); t.style.height = "auto"; t.style.height = Math.min(220, t.scrollHeight) + "px"; }
$("quickText").addEventListener("input", autoGrow);
$("focusQuick").onclick = () => $("quickText").focus();
$("quickPost").onclick = async () => {
  const text = $("quickText").value.trim(); if (!text) { $("quickText").focus(); return; }
  $("quickPost").disabled = true; await new Promise((r) => setTimeout(r, 400)); $("quickPost").disabled = false;
  const p = { id: "q-" + uid(), kind: "post", mine: true, authorName: S.me.name, authorRole: S.me.role, type: "",
              title: "", body: text, bodyFormat: "text", createdAt: Date.now(), likes: 0 };
  S.posts.push(p); save(); $("quickText").value = ""; autoGrow(); renderAll();
  if (S.settings && S.settings.allowQuickBite && S.settings.autoOffer) {
    offerBite(p, "Your post is live", "It passed moderation and is on your network's feed.");
  } else {
    toast("Post published.");
  }
};

function offerBite(post, title, text) {
  $("pubTitle").textContent = title; $("pubText").textContent = text;
  $("pubBite").onclick = () => { hide("publishedModal"); openBiteFlow(post); };
  show("publishedModal");
}

// ------------------------------------------------------------------ Bite flow
const STEPS = [["queued", "In line"], ["started", "Reading"], ["headline", "Headline"], ["summary", "Summary"], ["review", "Your review"]];
let flow = null;

function setSteps(key) {
  const steps = flow && flow.advanced ? [...STEPS.slice(0, 2), ["facts", "Facts"], ...STEPS.slice(2)] : STEPS;
  const idx = steps.findIndex(([k]) => k === key);
  $("progress").innerHTML = steps.map(([k, l], i) => `<span class="step ${i < idx ? "done" : i === idx ? "on" : ""}">${l}</span>`).join("");
}
function setBanner(html, kind) { $("biteStatus").className = "banner " + (kind || ""); $("biteStatus").innerHTML = html; }
function fmtWait(sec) { return sec == null ? "" : sec < 60 ? `about ${Math.max(5, Math.round(sec / 5) * 5)} seconds` : `about ${Math.round(sec / 60)} min`; }

function renderPreview() {
  const p = flow.post;
  $("previewPhone").innerHTML = cardHTML({
    headline: flow.draft.headline, summary: flow.draft.summary, hashtags: flow.draft.hashtags || [],
    authorName: p.authorName, authorRole: p.authorRole,
    sourceType: p.kind, createdAt: Date.now(), streaming: flow.streaming, showCount: true,
    coverImage: p.coverImage || "",
    postId: p.id,
    flagged: (flow.warnings.find((w) => w.Code === "number_not_in_source") || {}).Values || [],
    likes: 0, views: 0, isStory: false, layout: flow.layout,
  });
}

// The layout picker: the design's four cards, and the two switches they are made of. "AI pick"
// marks the draft's suggestion (BitePost.Layout); the author's own choice is kept across formats.
function sameLayout(a, b) { return !!(a && b && a.Image === b.Image && a.KeyPoints === b.KeyPoints); }
function layoutPickHTML(cur, sug) {
  cur = cur || STANDARD_LAYOUT;
  const ai = `<small class="ai-pick">AI pick</small>`;
  const seg = (kind, opts, value, suggested) => `<div class="seg" role="radiogroup" aria-label="${kind === "image" ? "Image" : "Key points"}">${
    opts.map(([v, txt]) => `<button type="button" role="radio" aria-checked="${v === value}" class="${v === value ? "on" : ""}${suggested === v ? " sug" : ""}"
      data-layout-${kind}="${v}" title="${suggested === v ? "AI pick" : ""}">${esc(txt)}</button>`).join("")}</div>`;
  return `<div class="layout-presets">${BITE_LAYOUTS.map((l) => {
      const on = sameLayout(cur, l);
      return `<button type="button" class="layout-opt ${on ? "on" : ""}" data-layout-preset="${l.id}" aria-pressed="${on}">${layoutIcon(l)}<span>${esc(l.label)}<small>${sameLayout(sug, l) ? ai : esc(l.hint)}</small></span></button>`;
    }).join("")}</div>
    <div class="layout-row"><span>Image</span>${seg("image", LAYOUT_IMAGE, cur.Image, sug && sug.Image)}</div>
    <div class="layout-row"><span>Key points</span>${seg("kp", LAYOUT_KEY_POINTS, cur.KeyPoints, sug && sug.KeyPoints)}</div>`;
}
function layoutNote(cur, sug, summary, ownPoints = 0) {
  const boxed = cur && cur.KeyPoints !== "inline";
  if (boxed && !ownPoints && !splitSummary(summary).points.length) return "no key points or • lines, so no Key takeaways box";
  return sameLayout(cur, sug) ? "AI pick" : sug ? "your pick" : "";
}
// A click on a picker -> the new layout, or null when the click was not on one of its buttons.
function layoutFromClick(e, cur) {
  const preset = e.target.closest("[data-layout-preset]");
  const img = e.target.closest("[data-layout-image]");
  const kp = e.target.closest("[data-layout-kp]");
  if (!preset && !img && !kp) return null;
  const next = { ...(cur || STANDARD_LAYOUT) };
  if (preset) { const l = BITE_LAYOUTS.find((x) => x.id === preset.dataset.layoutPreset); next.Image = l.Image; next.KeyPoints = l.KeyPoints; }
  if (img) next.Image = img.dataset.layoutImage;
  if (kp) next.KeyPoints = kp.dataset.layoutKp;
  return next;
}
function renderLayoutPick() {
  if (!flow || !$("layoutPick")) return;
  $("layoutPick").innerHTML = layoutPickHTML(flow.layout, flow.suggestedLayout);
  $("bLayoutNote").textContent = layoutNote(flow.layout, flow.suggestedLayout, flow.draft.summary);
  if ($("cardEditor")) $("cardEditor").innerHTML = cardEditorHTML(flow);
}
// A small drawing of each card: image, title, key points box, text, in the card's order.
function layoutIcon(l) {
  const rows = [];
  const add = (kind) => rows.push(kind);
  if (l.Image === "top") add("img");
  add("title");
  if (l.KeyPoints === "start") add("kp");
  if (l.Image === "middle") add("img");
  if (l.KeyPoints === "middle") add("kp");
  add("text");
  if (l.KeyPoints === "end") add("kp");
  let y = 4; const parts = [];
  for (const r of rows) {
    if (r === "img") { parts.push(`<rect x="4" y="${y}" width="26" height="11" rx="2" fill="#9cc3ff"/>`); y += 14; }
    else if (r === "title") { parts.push(`<rect x="4" y="${y}" width="20" height="3.5" rx="1" fill="#fff"/>`); y += 6.5; }
    else if (r === "kp") { parts.push(`<rect x="4" y="${y}" width="26" height="8" rx="1.5" fill="none" stroke="#00d2ff" stroke-width="1.2"/>`); y += 11; }
    else { for (let i = 0; i < (l.KeyPoints === "inline" ? 4 : 2); i++) { parts.push(`<rect x="4" y="${y}" width="${i % 2 ? 18 : 24}" height="2.2" rx="1" fill="#cbd5e1"/>`); y += 4.2; } y += 1; }
  }
  return `<svg viewBox="0 0 34 52" aria-hidden="true"><rect width="34" height="52" rx="4" fill="#0d1321"/>${parts.join("")}</svg>`;
}
$("layoutPick").addEventListener("click", (e) => {
  if (!flow) return;
  const next = layoutFromClick(e, flow.layout);
  if (!next) return;
  flow.layout = next; flow.layoutPicked = true;
  renderLayoutPick(); renderPreview();
});
// The draft's suggestion, unless the author has picked their own.
function takeSuggestedLayout() {
  flow.suggestedLayout = (flow.bitePost && flow.bitePost.Layout) || null;
  // Comparison / Steps: the whole card the format wrote. Else only the positions: the card's
  // pieces the author has stay.
  const styled = layoutFromAnswer(flow, flow.suggestedLayout);
  renderLayoutPick();
  if (styled) return;   // the order was picked with the format: brief, block, takeaway
  // A tag and a callout to start from, written by the model from the finished draft.
  // Asked a moment later: this runs while the draft's stream is still closing, and a request sent in
  // that instant was seen to hang on the local dev server.
  if (!flow.layout.Tag && !(flow.layout.Callout && flow.layout.Callout.Text) && !flow.cardBusy) {
    const my = flow;
    my.cardBusy = "extras";
    setTimeout(() => {
      if (flow !== my) return;
      my.cardBusy = null;
      cardAI(my, "extras", () => my.draft, () => { if (flow === my) { renderLayoutPick(); renderPreview(); } }, () => flow === my);
    }, 600);
  }
}
if ($("cardEditor")) wireCardEditor($("cardEditor"), () => flow, () => (flow ? flow.draft : {}),
  () => { renderLayoutPick(); renderPreview(); }, () => renderPreview());

// Drafts are kept per format and per Advanced on/off: "highlights" and "highlights+adv".
function slot(fmt = flow.format, adv = flow.advanced) {
  return fmt + (isCardFormat(fmt) ? (flow.addBrief ? "+brief" : "") + (flow.addTakeaway ? "+takeaway" : "") : "") + (adv ? "+adv" : "");
}
function biteLabel() { return formatLabel(flow.format) + (flow.advanced ? " · Advanced" : ""); }

function renderFormatPick() {
  $("bAdvanced").checked = !!(flow && flow.advanced);
  const otherReady = flow && flow.byFormat[slot(flow.format, !flow.advanced)];
  $("bAdvHint").className = otherReady ? "ready" : "";
  $("bAdvHint").textContent = otherReady ? `✓ ${flow.advanced ? "Standard" : "Advanced"} draft ready too`
    : "More facts and exact figures from your article, for when the plain Bite is too general.";
  $("formatPick").innerHTML = BITE_FORMATS.map((f) => {
    const on = flow && flow.format === f.id;
    const ready = flow && !on && flow.byFormat[slot(f.id)];
    return `<button type="button" class="format-opt ${on ? "on" : ""}" role="radio" aria-checked="${on}" data-format="${f.id}"
      title="${esc(f.hint)}">${formatIcon(f.shape)}<span>${esc(f.label)}<small class="${ready ? "ready" : ""}">${ready ? "✓ Draft ready" : esc(f.hint)}</small></span></button>`;
  }).join("");
  if ($("formatTicks")) $("formatTicks").innerHTML = formatTicksHTML(flow, "b");
}
if ($("formatTicks")) $("formatTicks").addEventListener("change", (e) => {
  const box = e.target.closest("[data-b-tick]");
  if (!box || !flow) return;
  const ticks = box.dataset.bTick === "brief" ? { addBrief: box.checked } : { addTakeaway: box.checked };
  switchFormat(flow.format, flow.advanced, ticks);
});
$("formatPick").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-format]");
  if (btn) switchFormat(btn.dataset.format);
});

// Keep the current format's draft (with the author's edits) so switching back is instant.
function stashFormat() {
  if (!flow || flow.streaming || !flow.draft.summary.trim()) return;
  if (flow.jobId && !flow.done) return;
  flow.byFormat[slot()] = { draft: { ...flow.draft }, result: flow.result, generated: flow.generated, warnings: flow.warnings,
                            bitePost: flow.bitePost };
}

$("bAdvanced").addEventListener("change", (e) => { if (flow) switchFormat(flow.format, e.target.checked); });

async function switchFormat(fmt, adv = flow && flow.advanced, ticks = null) {
  if (!flow || (fmt === flow.format && adv === flow.advanced && !ticks)) return;
  stashFormat();
  if (ticks) Object.assign(flow, ticks);
  if (flow.jobId && !flow.done) {
    // Only one job runs at a time on the server: free it for the format the author wants now.
    fetch(`/v1/bite/draft/${flow.jobId}`, { method: "DELETE", headers: headers(false) }).catch(() => {});
  }
  if (flow.abort) flow.abort.abort();
  flow.format = fmt; flow.advanced = adv;
  const saved = flow.byFormat[slot()];
  if (!saved) return generate();
  flow.gen++; flow.jobId = null; flow.done = true; flow.streaming = false;
  Object.assign(flow, { draft: { ...saved.draft }, result: saved.result, generated: saved.generated, warnings: saved.warnings,
                        bitePost: saved.bitePost || flow.bitePost });
  takeSuggestedLayout();
  renderFormatPick(); setSteps("review");
  setBanner(`Showing your <b>${esc(biteLabel())}</b> draft. Edit it or publish.`, "ok");
  openEditor();
}

function openEditForBite(b) {
  const post = postById(b.postId);
  if (post) return openBiteFlow(post, { editOnly: true });
  const src = b.sourceArticle || {};
  const virtualPost = {
    id: b.postId || b.id,
    kind: b.sourceType || "article",
    mine: true,
    authorName: b.authorName,
    authorRole: b.authorRole,
    coverImage: b.coverImage,
    title: src.title || b.headline,
    body: src.body || b.summary,
    bodyFormat: src.bodyFormat || "auto",
  };
  return openBiteFlow(virtualPost, { editOnly: true, existingBite: b });
}

async function openBiteFlow(post, opts = {}) {
  if (flow && flow.abort) flow.abort.abort();
  const existing = opts.existingBite || biteFor(post.id);
  flow = { post, existingBiteId: existing ? existing.id : null, format: (opts.editOnly && existing && existing.format) || opts.format || DEFAULT_BITE_FORMAT,
           advanced: !!((opts.editOnly && existing && existing.advanced) || opts.advanced), facts: [],
           byFormat: {}, gen: 0, jobId: null, lastEventId: 0, done: false, abort: null, result: null, streaming: false,
           warnings: [], draft: { headline: "", summary: "", hashtags: [] }, generated: null,
           layout: (existing && existing.layout) || { ...STANDARD_LAYOUT }, layoutPicked: !!(opts.editOnly && existing && existing.layout),
           suggestedLayout: null, addBrief: !!opts.addBrief, addTakeaway: !!opts.addTakeaway };
  $("biteEditor").hidden = true; $("bRegenerate").hidden = true; $("bPublish").disabled = true;
  $("bWarnings").innerHTML = ""; $("bDetails").innerHTML = ""; $("bFacts").hidden = true;
  $("footNote").textContent = "Nothing is published until you press Publish Bite. " + stgNote();
  show("biteModal");
  renderFormatPick();
  if (opts.editOnly && existing) {
    flow.draft = { headline: existing.headline, summary: existing.summary, hashtags: existing.hashtags || [] }; flow.generated = existing.generated || null;
    renderLayoutPick();
    setSteps("review"); setBanner("Editing your published Bite. Changes go live when you press <b>Publish Bite</b>. Pick another format to have it rewritten.", "");
    return openEditor();
  }
  if (opts.own) {
    // The web's "Write it myself": the author's words as they are. A format rewrites them with AI.
    flow.draft = { headline: post.title || "", summary: plainText(post.body, post.bodyFormat), hashtags: [] };
    flow.generated = null; flow.done = true;
    renderLayoutPick();
    setSteps("review"); setBanner("Your own Bite, as you wrote it. Edit it and press <b>Publish Bite</b>, or pick a format to have AI shape it.", "");
    return openEditor();
  }
  generate();
}

// Start a summarizer job for flow.format. `flow.gen` marks which request is current, so a
// late answer for a format the author already left is ignored.
async function generate(include = []) {
  const my = flow; const gen = ++my.gen; const fmt = my.format; const post = my.post;
  delete my.byFormat[slot()];
  Object.assign(my, { jobId: null, lastEventId: 0, done: false, abort: null, result: null, streaming: false, facts: [],
                      warnings: [], draft: { headline: "", summary: "", hashtags: [] }, generated: null });
  $("biteEditor").hidden = true; $("bRegenerate").hidden = true; $("bPublish").disabled = true;
  $("bWarnings").innerHTML = ""; $("bDetails").innerHTML = ""; $("bFacts").hidden = true;
  renderFormatPick(); renderPreview(); setSteps("queued");
  setBanner(include.length
    ? `Rewriting your <b>${esc(biteLabel())}</b> Bite with the <b>${include.length}</b> fact${include.length > 1 ? "s" : ""} you picked…`
    : `Sending your article to the summarizer for a <b>${esc(biteLabel())}</b> Bite…`, "");
  const payload = { Title: post.title || "", Body: post.body, BodyFormat: post.bodyFormat === "html" ? "html" : "text",
                    SourceType: post.kind === "post" ? "post" : "article", ContentId: post.id, Format: fmt,
                    Advanced: my.advanced, ...formatTicksPayload(my) };
  if (include.length) payload.IncludeFacts = include;
  let r, body;
  try {
    r = await fetch("/v1/bite/draft", { method: "POST", headers: headers(true), body: JSON.stringify(payload) });
    body = await r.json();
  } catch { if (flow === my && my.gen === gen) failed("unavailable", "The summarizer can't be reached right now."); return; }
  if (flow !== my || my.gen !== gen) {
    // The author switched format (or closed) while this request was in flight.
    if (body.Success && body.Data.Status !== "succeeded") {
      fetch(`/v1/bite/draft/${body.Data.JobId}`, { method: "DELETE", headers: headers(false) }).catch(() => {});
    }
    return;
  }
  if (!body.Success) {
    if (r.status === 401) return failed("unauthorized", "The Bite service needs a token. Add it under Demo controls.");
    if (r.status === 503) return failed("queue_full", "Lots of authors are making Bites right now. Try again in a minute, or write it yourself.");
    return failed(body.Data && body.Data.code, esc(body.Message));
  }
  flow.jobId = body.Data.JobId;
  if (body.Data.Status === "succeeded") { flow.bitePost = body.Data.BitePost || null; return finished(body.Data.Result); }
  streamJob();
}

async function streamJob(attempt = 0) {
  const my = flow; const gen = my.gen; const ctl = new AbortController(); my.abort = ctl;
  const h = headers(false); if (my.lastEventId) h["Last-Event-ID"] = String(my.lastEventId);
  try {
    const r = await fetch(`/v1/bite/draft/${my.jobId}/stream`, { headers: h, signal: ctl.signal });
    const current = () => flow === my && my.gen === gen;
    if (!r.ok) { const b = await r.json(); if (current()) failed(b.Data && b.Data.code, esc(b.Message)); return; }
    const reader = r.body.getReader(); const dec = new TextDecoder(); let buf = "";
    for (;;) {
      const { value, done } = await reader.read(); if (done) break;
      buf += dec.decode(value, { stream: true });
      let i; while ((i = buf.indexOf("\n\n")) >= 0) { if (current()) onEvent(buf.slice(0, i)); buf = buf.slice(i + 2); }
    }
  } catch { if (ctl.signal.aborted) return; }
  if (flow === my && my.gen === gen && !my.done && attempt < 5) setTimeout(() => streamJob(attempt + 1), 1000);
}

let attemptNote = "";
function onEvent(block) {
  let id = null, kind = null, data = null;
  for (const line of block.split("\n")) {
    if (line.startsWith("id: ")) id = +line.slice(4);
    else if (line.startsWith("event: ")) kind = line.slice(7);
    else if (line.startsWith("data: ")) data = JSON.parse(line.slice(6));
  }
  if (!kind) return;
  if (id) flow.lastEventId = id;
  switch (kind) {
    case "queue": setSteps("queued"); setBanner(`You're <b>#${data.Position}</b> in line · ${fmtWait(data.EstimatedWaitSec)}. You can keep this open or come back later.`, ""); break;
    case "started": attemptNote = ""; flow.streaming = true; setSteps("started");
      setBanner(flow.advanced ? "Reading your article and collecting its facts and figures…" : "Reading your article…", ""); renderPreview(); break;
    case "fact":
      flow.facts.push(data.Text); setSteps("facts");
      setBanner(`Collecting facts from your article: <b>${flow.facts.length}</b> found${attemptNote}<span class="fact-feed">${esc(data.Text)}</span>`, attemptNote ? "warn" : ""); break;
    case "headline": setSteps("headline"); setBanner("Writing the headline…" + attemptNote, attemptNote ? "warn" : ""); flow.draft.headline += data.Delta; renderPreview(); break;
    case "summary": setSteps("summary"); setBanner("Writing the summary…" + attemptNote, attemptNote ? "warn" : ""); flow.draft.summary += data.Delta; renderPreview(); break;
    case "card": setBanner(`Bite written. Now writing its <b>${data.Kind === "steps" ? "steps" : "comparison"}</b> from it…`, ""); break;
    case "reset":
      flow.draft = { headline: "", summary: "", hashtags: [] }; flow.facts = []; renderPreview();
      attemptNote = data.Reason === "too_long" ? " (the first try was too long, so it's being shortened)"
        : data.Reason === "too_short" ? " (the first try was short, so it's adding more detail from your article)"
        : data.Reason === "missing_facts" ? " (the first try left out figures from your article, so it's putting them in)"
        : data.Reason === "wrong_language" ? " (the first try was in a different language from your article, so it's rewriting it in yours)"
        : data.Reason === "translating" ? " (the AI kept answering in another language, so it's translating the Bite into your article's language)"
        : data.Reason === "repeated_points" ? " (the first try repeated itself, so it's starting again)" : " (trying again)";
      setBanner("Rewriting…" + attemptNote, "warn"); break;
    case "done": flow.done = true; flow.bitePost = data.BitePost || null; finished(data.Result); break;
    case "failed": flow.done = true; failed(data.code, esc(data.message)); break;
    case "cancelled": flow.done = true; break;
  }
}

function finished(result) {
  flow.done = true; flow.streaming = false; flow.result = result;
  flow.draft = { headline: result.Headline, summary: result.Summary, hashtags: result.Hashtags || [] };
  flow.generated = { headline: result.Headline, summary: result.Summary, hashtags: result.Hashtags || [],
                     model: result.Model, promptVersion: result.PromptVersion,
                     format: result.Format || flow.format, advanced: !!result.Advanced };
  flow.warnings = result.Warnings || [];
  takeSuggestedLayout();
  setSteps("review");
  // A service that predates formats ignores `Format` and always writes a paragraph (no
  // Result.Format). Label the draft as what it really is, never as the format asked for.
  const asked = flow.format, got = result.Format || DEFAULT_BITE_FORMAT;
  if (got !== asked) {
    flow.format = got; flow.generated.format = got;
    openEditor(); stashFormat(); renderFormatPick();
    setBanner(`You asked for <b>${esc(formatLabel(asked))}</b>, but the summarizer wrote a <b>${esc(formatLabel(got))}</b>.
      ${result.Format ? "" : "The Bite service is running older code that doesn't know formats. Restart it (<code>python wsgi.py</code>), then pick the format again."}`, "error");
    return;
  }
  // Same for Advanced: a service without it ignores `Advanced` (no Result.Advanced).
  if (flow.advanced && !result.Advanced) {
    flow.advanced = false; flow.generated.advanced = false;
    openEditor(); stashFormat(); renderFormatPick();
    setBanner(`You asked for an <b>Advanced Bite</b>, but the summarizer wrote a standard one. The Bite service is running older code: restart it (<code>python wsgi.py</code>), then switch Advanced on again.`, "error");
    return;
  }
  const used = (result.Facts || []).filter((f) => f.Used).length;
  const askedFacts = (result.Facts || []).filter((f) => f.Asked);
  if (askedFacts.length && result.Source !== "original") {
    const missing = askedFacts.filter((f) => !f.Used).length;
    setBanner(missing
      ? `Rewritten: <b>${askedFacts.length - missing}</b> of the <b>${askedFacts.length}</b> facts you picked are in. The rest are ticked below: use <b>Insert into text</b> to add them yourself.`
      : `Rewritten with ${askedFacts.length > 1 ? `all <b>${askedFacts.length}</b> facts` : "the fact"} you picked: <b>${result.CharCount}</b> / ${result.MaxChars || LIMITS.max} characters. Check it, then publish.`,
      missing ? "warn" : "ok");
    openEditor(); stashFormat(); renderFormatPick();
    return;
  }
  setBanner(result.Source === "original"
    ? `Your ${flow.post.kind === "post" ? "post" : "article"} is already short enough, so we've used your own words${flow.advanced ? ", with every fact in it" : ""}. Review it and publish, or pick a bulleted format above.`
    : `Here's your <b>${esc(biteLabel())}</b> draft${result.Advanced && result.Facts && result.Facts.length ? ` with <b>${used}</b> of the <b>${result.Facts.length}</b> facts we found` : ""}: <b>${result.CharCount}</b> / ${result.MaxChars || LIMITS.max} characters. Check it, edit anything you like, then publish. Want it another way? Pick a different format above.`, "ok");
  openEditor();
  stashFormat(); renderFormatPick();
}

function failed(code, message) {
  if (flow) { flow.streaming = false; flow.done = true; }
  setSteps("");
  setBanner(`We couldn't write this Bite (<code>${esc(code || "error")}</code>). ${message}
    <div style="margin-top:10px"><button class="btn btn-primary xs" id="manualBite">Write it myself</button></div>
    <div class="small" style="margin-top:6px">Your ${flow && flow.post.kind === "post" ? "post" : "article"} is already published. This only affects the Bite.</div>`, "error");
  $("manualBite").onclick = () => {
    flow.draft = { headline: flow.post.title || "", summary: "", hashtags: [] }; flow.warnings = [];
    setBanner(`Write your Bite: up to ${LIMITS.max} characters. Spaces don't count.`, ""); openEditor(); $("bSummary").focus();
  };
  $("bRegenerate").hidden = false;
  renderPreview();
}

const WARNING_WORDS = {
  number_not_in_source: (v) => `<b>Check these numbers:</b> ${v.map(esc).join(", ")}. We couldn't find them in your article.`,
  script_mismatch: () => `<b>Different language:</b> this summary is not in the same script as your article.`,
  language_mismatch: () => `<b>Different language:</b> your post is in Hinglish but this summary is in English.`,
  number_left_out: (v) => `<b>Check these numbers:</b> ${v.map(esc).join(", ")} ${v.length > 1 ? "are" : "is"} in the original but not in the translation.`,
  untranslated_words: (v) => `<b>Check these words:</b> ${v.map(esc).join(", ")}. They don't look translated.`,
  name_left_out: (v) => `<b>Check these names:</b> ${v.map(esc).join(", ")} ${v.length > 1 ? "are" : "is"} in the original but not in the translation.`,
  summary_cut: () => `<b>We shortened the ending</b> to fit ${LIMITS.max} characters. Make sure it still reads well.`,
  headline_cut: () => `<b>Your title was shortened</b> to fit ${LIMITS.headline} characters. Check it still reads well.`,
  model_stopped_early: () => `<b>The ending was cut off</b>, so we removed the unfinished sentence.`,
  input_truncated: () => `Your article is long, so the summary is based on its start, headings and last paragraph.`,
  card_not_written: () => `<b>The comparison or steps couldn't be written</b>, so this is a standard Bite. Pick the format again, or add the block yourself under Layout.`,
  sides_alike: () => `<b>The two sides look alike:</b> this Bite may have no real before and after. Edit them, or pick another format.`,
  facts_left_out: (v) => `<b>Facts left out:</b> ${v.length} of the facts we found aren't in the Bite. Tick them below to insert them or have the Bite rewritten with them.`,
};
function warningsHTML(warnings) {
  return (warnings || []).map((w) =>
    `<li class="${w.Code === "input_truncated" ? "info" : ""}">${(WARNING_WORDS[w.Code] || (() => esc(w.Code)))(w.Values || [])}</li>`).join("");
}
function detailsHTML(r, fallbackFormat) {
  if (!r) return "";
  const t = r.Timing || {};
  const s = (ms) => ms == null ? "—" : (ms / 1000).toFixed(1) + " s";
  return [["Source", r.Source === "original" ? "your own text" : "AI summary"],
    ["Title", r.HeadlineSource === "author" ? "yours, kept as written" : r.HeadlineSource === "text" ? "from your text" : "written by AI"],
    ["Format", formatLabel(r.Format || fallbackFormat)], ["Advanced", r.Advanced ? "on: built on the article's facts" : "off"],
    ["Key terms", (r.KeyTerms || []).join(", ") || "—"], ["Model", r.Model || "—"],
    ["Prompt", r.PromptVersion || "—"], ["Attempts", r.Attempts], ["First words after", s(t.TtftMs)], ["Written in", s(t.TotalMs)]]
    .map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("");
}

function openEditor() {
  $("biteEditor").hidden = false; $("bRegenerate").hidden = false;
  $("bHeadline").value = flow.draft.headline; $("bSummary").value = flow.draft.summary;
  $("bHashtags").value = (flow.draft.hashtags || []).join(" ");
  $("bWarnings").innerHTML = warningsHTML(flow.warnings);
  $("bDetails").innerHTML = detailsHTML(flow.result, flow.format);
  // Every fact left out starts picked: the author most likely wants them in.
  const r = flow.result;
  flow.factPicks = new Set(((r && r.Facts) || []).map((f, i) => (f.Used ? -1 : i)).filter((i) => i >= 0));
  updateEditor();
}

// Whether the draft carries a fact: all of its figures, or (no figures) at least half of its
// words on their first 5 letters. The same check as the service (app/facts.py), so the marks
// follow the author's edits.
const FACT_NUM = /[0-9\u0966-\u096F]+(?:[.,][0-9\u0966-\u096F]+)*/g;
const factNums = (t) => new Set((t.match(FACT_NUM) || []).map((n) =>
  n.replace(/[\u0966-\u096F]/g, (d) => String(d.charCodeAt(0) - 0x0966)).replace(/,/g, "")));
function factInDraft(text, draft) {
  const nums = factNums(text);
  if (nums.size) { const have = factNums(draft); return [...nums].every((n) => have.has(n)); }
  const words = (text.match(/[\p{L}\p{M}]{4,}/gu) || []).map((w) => w.toLowerCase().slice(0, 5));
  const low = draft.toLowerCase();
  return words.length > 0 && 2 * words.filter((w) => low.includes(w)).length >= words.length;
}

function renderFacts() {
  flow.factPicks = flow.factPicks || new Set();
  const facts = (flow.result && flow.result.Facts) || [];
  $("bFacts").hidden = !facts.length;
  if (!facts.length) return;
  const draft = `${flow.draft.headline} ${flow.draft.summary}`;
  const rows = facts.map((f, i) => ({ ...f, i, inDraft: factInDraft(f.Text, draft) }));
  const out = rows.filter((f) => !f.inDraft);
  const picked = out.filter((f) => flow.factPicks.has(f.i));
  const asked = rows.filter((f) => f.Asked).map((f) => f.i);
  $("bFacts").innerHTML = `<div class="lbl">Facts from your article <span>${rows.length - out.length} / ${rows.length} in the Bite</span></div>
    <ul>${rows.map((f) => f.inDraft
      ? `<li title="In the Bite">${esc(f.Text)}${asked.includes(f.i) ? ' <em class="asked">you asked</em>' : ""}</li>`
      : `<li class="out"><label title="Not in the Bite. Tick it to add it."><input type="checkbox" data-fact="${f.i}" ${flow.factPicks.has(f.i) ? "checked" : ""}>
          <span>${esc(f.Text)}</span></label></li>`).join("")}</ul>
    ${out.length ? `<div class="fact-actions">
      <span class="small">${picked.length ? `Add ${picked.length} left-out fact${picked.length > 1 ? "s" : ""}:` : "Tick the facts you want in the Bite."}</span>
      <button type="button" class="btn btn-outline xs" id="factsInsert" ${picked.length ? "" : "disabled"}
        title="Put them at the end of your text now, then reword them">Insert into text</button>
      <button type="button" class="btn btn-primary xs" id="factsRewrite" ${picked.length ? "" : "disabled"}
        title="The AI writes the Bite again with these facts worked in">Rewrite with ${picked.length > 1 ? "them" : "it"}</button></div>` : ""}`;
}

$("bFacts").addEventListener("change", (e) => {
  const box = e.target.closest("[data-fact]");
  if (!box) return;
  const i = +box.dataset.fact;
  if (box.checked) flow.factPicks.add(i); else flow.factPicks.delete(i);
  renderFacts();
});

function pickedFacts() {
  const facts = (flow.result && flow.result.Facts) || [];
  const draft = `${flow.draft.headline} ${flow.draft.summary}`;
  return facts.filter((f, i) => flow.factPicks.has(i) && !factInDraft(f.Text, draft)).map((f) => f.Text);
}

$("bFacts").addEventListener("click", (e) => {
  if (e.target.closest("#factsInsert")) {
    // At the end of the text: as bullet points in a bulleted Bite, else as a sentence. Left
    // selected, so the author can reword it straight away.
    const ta = $("bSummary"); const text = ta.value.replace(/\s+$/, "");
    const bulleted = text.split("\n").some((l) => l.trim().startsWith("•"));
    const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1) + (/[.!?]$/.test(t) ? "" : ".");
    const add = pickedFacts().map((t) => (bulleted ? `\n• ${cap(t)}` : ` ${cap(t)}`)).join("");
    if (!add) return;
    ta.value = text + add; ta.focus(); ta.setSelectionRange(text.length + 1, ta.value.length);
    updateEditor();
    setBanner(`Inserted at the end of your text, selected: reword it so it reads well, then publish.`, "ok");
  } else if (e.target.closest("#factsRewrite")) {
    const include = pickedFacts();
    if (!include.length) return;
    const g = flow.generated || {};
    const edited = g.summary != null && (flow.draft.summary !== g.summary || flow.draft.headline !== g.headline);
    if (edited && !confirm("Rewriting replaces your edits to this draft. Rewrite anyway?")) return;
    generate(include);
  }
});

function updateEditor() {
  const tags = parseHashtags($("bHashtags").value);
  flow.draft = { headline: $("bHeadline").value, summary: $("bSummary").value, hashtags: tags.tags };
  const hn = biteLength(flow.draft.headline.trim()), sn = biteLength(flow.draft.summary.trim());
  $("bHCount").textContent = `${hn} / ${LIMITS.headline}`;
  $("bHCount").classList.toggle("over", hn > LIMITS.headline);
  $("bSCount").textContent = `${sn} / ${LIMITS.max} · spaces not counted`;
  $("bSCount").classList.toggle("over", sn > LIMITS.max);
  $("bTCount").textContent = tags.problem || `${tags.tags.length} / ${HASHTAGS.max}`;
  $("bTCount").classList.toggle("over", !!tags.problem);
  renderKeyTerms();
  renderFacts();
  renderLayoutPick();
  $("bPublish").disabled = !(hn > 0 && sn > 0 && hn <= LIMITS.headline && sn <= LIMITS.max && !tags.problem);

  const meter = $("summaryMeterFill");
  if (meter) {
    const pct = Math.min(100, Math.round((sn / LIMITS.max) * 100));
    meter.style.width = pct + "%";
    meter.className = "char-meter-fill" + (sn > LIMITS.max ? " danger" : sn > LIMITS.max * 0.85 ? " warn" : "");
  }

  renderPreview();
}
$("bHeadline").addEventListener("input", updateEditor);
$("bSummary").addEventListener("input", updateEditor);
$("bHashtags").addEventListener("input", updateEditor);
$("bTerms").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-term-tag]");
  if (!btn || btn.classList.contains("used")) return;
  const tags = parseHashtags($("bHashtags").value).tags;
  if (tags.length >= HASHTAGS.max) { toast(`Up to ${HASHTAGS.max} hashtags. Remove one first.`); return; }
  $("bHashtags").value = [...tags, btn.dataset.termTag].join(" ");
  updateEditor();
});
// Tidy the box when the author leaves it: "#a, b" -> "#a #b".
$("bHashtags").addEventListener("blur", () => {
  const t = parseHashtags($("bHashtags").value);
  if (!t.problem) $("bHashtags").value = t.tags.join(" ");
});

async function closeFlow() {
  if (flow && flow.jobId && !flow.done) {
    try { await fetch(`/v1/bite/draft/${flow.jobId}`, { method: "DELETE", headers: headers(false) }); } catch {}
  }
  if (flow && flow.abort) flow.abort.abort();
  flow = null; hide("biteModal");
}
$("biteClose").onclick = closeFlow;
$("bCancel").onclick = closeFlow;
// Regenerate rewrites the format on screen; the other formats' drafts are kept.
$("bRegenerate").onclick = () => flow && generate();

$("bPublish").onclick = async () => {
  const btn = $("bPublish"); btn.disabled = true; btn.textContent = "Checking…";
  const headline = flow.draft.headline.trim(), summary = flow.draft.summary.trim();
  const hashtags = flow.draft.hashtags || [];
  let d;
  try {
    const r = await fetch("/v1/bite/measure", { method: "POST", headers: headers(true), body: JSON.stringify({ Headline: headline, Summary: summary, Hashtags: hashtags }) });
    d = (await r.json()).Data;
  } catch { d = null; }
  btn.textContent = "Publish Bite";
  if (!d || d.code) { btn.disabled = false; setBanner("Couldn't reach the server to save your Bite. Try again.", "error"); return; }
  if (!d.Ok) {
    btn.disabled = false;
    const th = d.Hashtags && !d.Hashtags.Ok ? `, hashtags ${d.Hashtags.Count}/${d.Hashtags.Max}${d.Hashtags.Invalid.length ? " (not valid: " + d.Hashtags.Invalid.map(esc).join(" ") + ")" : ""}` : "";
    setBanner(`The server refused this save: headline ${d.Headline.Length}/${d.Headline.Max}, summary ${d.Summary.Length}/${d.Summary.Max}${th}. Fix it to publish.`, "error");
    return;
  }
  const p = flow.post;
  let dbBiteId = null;
  if (stgOn()) {
    btn.disabled = true; btn.textContent = "Saving to the database…";
    const cover = p.coverImage || "";
    const stg = await stgSaveIfOn({
      Title: headline, Summary: summary, KeyPoints: [],
      Hashtags: hashtags.map((t) => t.replace(/^#/, "")),
      SourcePostId: (flow.bitePost && flow.bitePost.SourcePostId) || null,
      SourceType: (flow.bitePost && flow.bitePost.SourcePostId && flow.bitePost.SourceType) || null,
      ImageUrl: /^https?:\/\//i.test(cover) || cover.startsWith("/uploads/") ? cover : null,
      Layout: layoutForSave(flow.layout),
    });
    btn.textContent = "Publish Bite";
    if (stg.error) { btn.disabled = false; setBanner(esc(stg.error), "error"); return; }
    toast(`Saved to the database (${stg.saved.BiteId})`);
    dbBiteId = stg.saved.BiteId;
  }
  const old = (flow.existingBiteId && S.bites.find((x) => x.id === flow.existingBiteId)) || biteFor(p.id);
  if (old) {
    // The new Bite replaces it: its database copy goes too (BONC has no edit, only delete + post).
    const gone = await stgDeleteIfSaved(old);
    if (gone.error) toast(`New Bite saved, but the old one is still in the database. ${gone.error}`);
    old.status = "hidden";
  }
  const gen = flow.generated;
  const biteCover = p.coverImage || defaultCoverFor(p);
  const isFeedPost = !!postById(p.id);
  const newBite = {
    id: "b-" + uid(), postId: isFeedPost ? p.id : null, mine: true,
    sourceArticle: old && old.sourceArticle ? old.sourceArticle : (!isFeedPost ? { title: p.title, body: p.body, bodyFormat: p.bodyFormat } : undefined),
    status: "published", authorName: p.authorName, authorRole: p.authorRole, sourceType: p.kind,
    headline, summary, hashtags, createdAt: Date.now(), likes: old ? old.likes : 0, saves: old ? old.saves : 0, views: old ? old.views : 0,
    coverImage: biteCover, format: flow.format, advanced: !!flow.advanced, layout: layoutForSave(flow.layout),
    editedByAuthor: !gen || gen.headline !== headline || gen.summary !== summary
      || (gen.hashtags || []).join(" ") !== hashtags.join(" "), generated: gen,
    model: gen && gen.model, promptVersion: gen && gen.promptVersion, charCount: d.Summary.Length, dbBiteId,
    language: (flow.result && flow.result.Language) || (old && old.language) || null,
    languageName: (flow.result && flow.result.LanguageName) || (old && old.languageName) || null,
  };
  S.bites.push(newBite);

  // Record in Bite Creation Logs for the Admin tab
  const logEntry = {
    id: "log-" + uid(),
    biteId: newBite.id,
    postId: newBite.postId,
    postTitle: p.title || p.body.slice(0, 60),
    sourceType: p.kind || "article",
    authorName: p.authorName,
    authorRole: p.authorRole,
    createdAt: Date.now(),
    coverImage: biteCover,
    headline,
    summary,
    hashtags,
    format: flow.format, advanced: !!flow.advanced, layout: layoutForSave(flow.layout),
    charCount: d.Summary.Length,
    headlineCharCount: d.Headline.Length,
    maxChars: LIMITS.max,
    headlineMaxChars: LIMITS.headline,
    status: "published",
    generationType: gen ? "AI Generated" : "Original / Manual",
    model: (gen && gen.model) || (lastServiceInfo && lastServiceInfo.model) || "BONC B&G AI",
    promptVersion: (gen && gen.promptVersion) || (lastServiceInfo && lastServiceInfo.prompt_version) || "1.0",
    timing: flow.result && flow.result.Timing,
    attempts: flow.result ? flow.result.Attempts : 1,
    warnings: flow.warnings || [],
    likes: newBite.likes,
    saves: newBite.saves,
    views: newBite.views,
  };
  if (!Array.isArray(S.logs)) S.logs = [];
  S.logs.unshift(logEntry);

  save(); flow = null; hide("biteModal"); renderAll(); renderAdmin();
  toast(old ? "Your BONC Bite was updated." : "Your BONC Bite is live ⚡");
  const tile = $("bitesRow").querySelector(".bite-tile.mine"); if (tile) tile.scrollIntoView({ behavior: "smooth", inline: "start", block: "nearest" });
};

// ------------------------------------------------------------------ story viewer (with Audio TTS & Pause)
let vIndex = 0, vTimer = null;
let speechSynth = window.speechSynthesis;
let speechActive = false;
let storyPaused = false;

function openViewer(i) {
  if (i < 0) return;
  vIndex = i; show("viewer"); document.body.style.overflow = "hidden";
  storyPaused = false;
  if (speechSynth && speechSynth.speaking) { speechSynth.cancel(); speechActive = false; }
  renderStory();
}
function closeViewer() {
  hide("viewer"); clearTimeout(vTimer); document.body.style.overflow = "";
  if (speechSynth && speechSynth.speaking) { speechSynth.cancel(); speechActive = false; }
  storyPaused = false;
  renderBites();
}

// A reader's translation of a Bite in the story viewer, per Bite id: what the card shows instead
// of the Bite's own text until "Show original". Kept for this page only, never saved.
const storyTranslations = {};

async function translateStoryBite(b) {
  const target = $("storyPhone").querySelector(".ctr-select")?.value;
  if (!target) return;
  if (speechSynth && speechSynth.speaking) { speechSynth.cancel(); speechActive = false; }
  storyPaused = true; clearTimeout(vTimer); vTimer = null;   // hold the story while it translates
  storyTranslations[b.id] = { translating: true };
  renderStoryKeepTimer();
  try {
    const t = await translateBite({ headline: b.headline, summary: b.summary, hashtags: b.hashtags || [], target, source: b.language, layout: b.layout });
    storyTranslations[b.id] = { headline: t.Headline, summary: t.Summary, hashtags: t.Hashtags && t.Hashtags.length ? t.Hashtags : b.hashtags,
                                layout: t.Layout ? { ...b.layout, ...t.Layout } : b.layout,
                                language: t.Language, languageName: t.LanguageName,
                                translatedFrom: b.languageName || t.SourceLanguageName || "the original" };
  } catch (e) {
    delete storyTranslations[b.id];
    toast("Could not translate: " + e.message);
  }
  if (liveBites()[vIndex] && liveBites()[vIndex].id === b.id) renderStoryKeepTimer();
}

function renderStory() {
  const list = liveBites(); const b = list[vIndex]; if (!b) return closeViewer();
  S.seen[b.id] = true;
  recordBiteViewBackend(b.id);
  save();
  const secs = readTimeSec(b.summary);
  const post = postById(b.postId);
  const coverImage = b.coverImage || (post && post.coverImage) || "";
  $("storyPhone").innerHTML = `<div class="tapzone l" data-act="prev"></div><div class="tapzone r" data-act="next"></div>` + cardHTML({
    ...b, ...storyTranslations[b.id], coverImage, postId: b.postId, index: vIndex, total: list.length, readTime: secs, liked: !!S.liked[b.id], saved: !!S.saved[b.id], isStory: true, isPaused: storyPaused,
  });
  $("vPrev").disabled = vIndex === 0; $("vNext").disabled = vIndex === list.length - 1;
  watchStoryScroll(0);
  clearTimeout(vTimer);
  if (!storyPaused) {
    vTimer = setTimeout(() => (vIndex < list.length - 1 ? (vIndex++, renderStory()) : null), secs * 1000);
  }
}

// The story card fits the window and its middle scrolls (bonc.css, "story viewer"). Keep the
// reader's place when the card re-renders for a like or a pause, and show a fade at the bottom
// while there is more to read below.
function watchStoryScroll(top) {
  const el = $("storyPhone").querySelector(".cscroll");
  if (!el) return;
  el.scrollTop = top;
  const fade = () => el.classList.toggle("more", el.scrollTop + el.clientHeight < el.scrollHeight - 4);
  el.addEventListener("scroll", fade, { passive: true });
  requestAnimationFrame(fade);
}

function renderStoryKeepTimer() {
  const t = vTimer; vTimer = null; const list = liveBites(); const b = list[vIndex];
  if (!b) return;
  const keepTop = $("storyPhone").querySelector(".cscroll")?.scrollTop || 0;
  const post = postById(b.postId);
  const coverImage = b.coverImage || (post && post.coverImage) || "";
  const bars = $("storyPhone").querySelector(".bars")?.outerHTML;
  $("storyPhone").innerHTML = `<div class="tapzone l" data-act="prev"></div><div class="tapzone r" data-act="next"></div>` + cardHTML({
    ...b, ...storyTranslations[b.id], coverImage, postId: b.postId, index: vIndex, total: list.length, readTime: readTimeSec(b.summary), liked: !!S.liked[b.id], saved: !!S.saved[b.id], isStory: true, isPaused: storyPaused });
  if (bars) {
    const newBars = $("storyPhone").querySelector(".bars");
    if (newBars) newBars.outerHTML = bars;
  }
  watchStoryScroll(keepTop);
  vTimer = t;
}

function toggleAudioNarration() {
  if (!speechSynth) {
    toast("Speech synthesis not supported in this browser.");
    return;
  }
  if (speechSynth.speaking) {
    speechSynth.cancel();
    speechActive = false;
    storyPaused = false;
    renderStory();
    toast("Audio stopped.");
    return;
  }
  const b = liveBites()[vIndex];
  if (!b) return;
  speechActive = true;
  storyPaused = true;
  clearTimeout(vTimer);
  renderStoryKeepTimer();

  // Bullet lines are read as sentences, not as "bullet".
  const spoken = String(b.summary || "").split("\n").map((l) => l.replace(/^\s*•\s*/, "").trim())
    .filter(Boolean).map((l) => /[.!?।]$/.test(l) ? l : l + ".").join(" ");
  const utter = new SpeechSynthesisUtterance(`${b.headline}. ${spoken}`);
  utter.rate = 0.95;
  utter.onend = () => {
    speechActive = false;
    storyPaused = false;
    renderStory();
  };
  utter.onerror = () => {
    speechActive = false;
    storyPaused = false;
    renderStory();
  };
  speechSynth.speak(utter);
  toast("Playing audio narration 🔊");
}

function toggleStoryPause() {
  storyPaused = !storyPaused;
  if (storyPaused) {
    clearTimeout(vTimer);
    vTimer = null;
    toast("Paused");
  } else {
    const list = liveBites(); const b = list[vIndex];
    const secs = readTimeSec(b ? b.summary : "");
    clearTimeout(vTimer);
    vTimer = setTimeout(() => (vIndex < list.length - 1 ? (vIndex++, renderStory()) : null), secs * 1000);
    toast("Resumed");
  }
  renderStoryKeepTimer();
}

function step(d) {
  const n = liveBites().length; const j = vIndex + d;
  if (j >= 0 && j < n) {
    if (speechSynth && speechSynth.speaking) { speechSynth.cancel(); speechActive = false; }
    vIndex = j; renderStory();
  }
}
$("vPrev").onclick = () => step(-1);
$("vNext").onclick = () => step(1);

$("viewer").addEventListener("click", (e) => {
  if (e.target === $("viewer") || e.target.classList.contains("viewer-center")) return closeViewer();
  const a = e.target.closest("[data-act]"); if (!a) return;
  const b = liveBites()[vIndex]; if (!b) return;
  switch (a.dataset.act) {
    case "close": closeViewer(); break;
    case "prev": step(-1); break;
    case "next": step(1); break;
    case "tts": toggleAudioNarration(); break;
    case "translate": translateStoryBite(b); break;
    case "showoriginal": delete storyTranslations[b.id]; renderStoryKeepTimer(); break;
    case "playpause": toggleStoryPause(); break;
    case "editbite": {
      if (isMineBite(b)) { closeViewer(); openEditForBite(b); }
      break;
    }
    case "deletebite": {
      if (!isMineBite(b)) break;
      // Hold the story still while the author decides.
      if (speechSynth && speechSynth.speaking) { speechSynth.cancel(); speechActive = false; }
      storyPaused = true; clearTimeout(vTimer); vTimer = null; renderStoryKeepTimer();
      confirmDeleteBite(b);
      break;
    }
    case "like": toggleBiteLikeBackend(b.id); break;
    case "save": S.saved[b.id] = !S.saved[b.id]; b.saves = (b.saves || 0) + (S.saved[b.id] ? 1 : -1); save(); renderStoryKeepTimer(); toast(S.saved[b.id] ? "Saved" : "Unsaved"); break;
    case "share": {
      const link = `https://www.boncnetwork.com/bites/${b.id}`;
      (navigator.clipboard ? navigator.clipboard.writeText(link) : Promise.reject()).then(
        () => toast("Link copied (demo link)."), () => toast(link));
      break;
    }
    case "readfull": {
      closeViewer();
      const post = postById(b.postId);
      if (post) {
        setFeedTab("all");
        const card = $("post-" + b.postId);
        if (card) { card.querySelector(".post-text").classList.add("full"); card.scrollIntoView({ behavior: "smooth", block: "start" }); card.classList.add("flash"); }
      } else {
        toast("This Bite was created directly from pasted article content.");
      }
      break;
    }
  }
});

document.addEventListener("keydown", (e) => {
  if ($("viewer").hidden) return;
  if (e.key === "Escape") closeViewer();
  else if (e.key === "ArrowRight") step(1);
  else if (e.key === "ArrowLeft") step(-1);
  else if (e.code === "Space") { e.preventDefault(); toggleStoryPause(); }
});
let touchX = null;
$("viewer").addEventListener("touchstart", (e) => (touchX = e.touches[0].clientX), { passive: true });
$("viewer").addEventListener("touchend", (e) => {
  if (touchX == null) return; const dx = e.changedTouches[0].clientX - touchX; touchX = null;
  if (Math.abs(dx) > 50) step(dx < 0 ? 1 : -1);
});

// ==================================================================
// ADMIN PORTAL IMPLEMENTATION (Feature 1: Logs | Feature 2: Settings)
// ==================================================================

let currentView = "home";       // "home" | "admin"
let currentAdminTab = "logs";   // "logs" | "settings"
let inspectingBiteId = null;

function showView(view) {
  currentView = view;
  const isHome = view === "home";
  $("homeView").hidden = !isHome;
  $("adminView").hidden = isHome;
  $("railHome").classList.toggle("active", isHome);
  $("railAdmin").classList.toggle("active", !isHome);
  window.scrollTo({ top: 0, behavior: "smooth" });
  if (!isHome) {
    renderAdmin();
  }
}

function showAdminTab(tab) {
  currentAdminTab = tab;
  const isLogs = tab === "logs";
  $("panelAdminLogs").hidden = !isLogs;
  $("panelAdminSettings").hidden = isLogs;
  $("btnAdminLogs").classList.toggle("active", isLogs);
  $("btnAdminSettings").classList.toggle("active", !isLogs);
  if (isLogs) renderAdminLogs();
  else populateSettingsForm();
}

// Navigation triggers
function openCreateBiteTab() {
  showView("home");
  setFeedTab("create-bite");
  setTimeout(() => { if ($("cbBody") && !$("cbBody").value) $("cbTitle")?.focus(); }, 60);
}
if ($("topCreateBiteBtn")) $("topCreateBiteBtn").onclick = openCreateBiteTab;
if ($("railCreateBite")) $("railCreateBite").onclick = openCreateBiteTab;
$("topAdminBtn").onclick = () => showView("admin");
$("sideAdminBtn").onclick = () => showView("admin");
$("railAdmin").onclick = () => showView("admin");
$("railHome").onclick = () => showView("home");
$("adminBackBtn").onclick = () => showView("home");
$("brandLogo").onclick = (e) => { e.preventDefault(); showView("home"); };

$("btnAdminLogs").onclick = () => showAdminTab("logs");
$("btnAdminSettings").onclick = () => showAdminTab("settings");

// ------------------------------------------------------------------ Admin Feature 1: Logs & Management
function renderAdmin() {
  const activeBitesCount = liveBites().length;
  const logsCount = (S.logs || []).length;
  $("metricActiveBites").textContent = activeBitesCount;
  $("metricTotalLogs").textContent = logsCount;
  if ($("logsCountBadge")) $("logsCountBadge").textContent = logsCount;
  $("metricMaxChars").textContent = `${LIMITS.max} chars`;
  if (lastServiceInfo) {
    $("metricModelName").textContent = lastServiceInfo.model || "BONC B&G AI";
  }
  if (currentAdminTab === "logs") renderAdminLogs();
  else {
    populateSettingsForm();
    updateVisualCharBar();
  }
}

function renderAdminLogs() {
  const container = $("logsList");
  const q = ($("logSearchInput").value || "").trim().toLowerCase();
  const statusFilter = $("logStatusFilter").value;
  const sourceFilter = $("logSourceFilter").value;

  let list = Array.isArray(S.logs) ? [...S.logs] : [];
  list.sort((a, b) => b.createdAt - a.createdAt);

  if (q) {
    list = list.filter((l) =>
      (l.headline || "").toLowerCase().includes(q) ||
      (l.summary || "").toLowerCase().includes(q) ||
      (l.authorName || "").toLowerCase().includes(q) ||
      (l.postTitle || "").toLowerCase().includes(q)
    );
  }
  if (statusFilter !== "all") {
    list = list.filter((l) => l.status === statusFilter);
  }
  if (sourceFilter !== "all") {
    list = list.filter((l) => (l.sourceType || "article") === sourceFilter);
  }

  if (!list.length) {
    container.innerHTML = `<div class="card post muted">No logs match the current filters.</div>`;
    return;
  }

  container.innerHTML = list.map((l) => {
    const isDeleted = l.status === "deleted";
    const isAi = l.generationType === "AI Generated";
    const dateStr = new Date(l.createdAt).toLocaleDateString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
    const warningsPill = (l.warnings && l.warnings.length)
      ? `<span class="pill-badge" style="background:#fff6e5;color:#9a5b00;border:1px solid #f0c36d">${l.warnings.length} warning${l.warnings.length > 1 ? "s" : ""}</span>`
      : "";
    const sourceInfo = l.postTitle ? `<div style="font-size:12.5px;color:var(--muted);margin-bottom:6px">From: <i>"${esc(l.postTitle)}"</i></div>` : "";
    const post = postById(l.postId);
    const cover = l.coverImage || (post && post.coverImage) || "";
    const coverThumb = cover
      ? `<div class="log-cover-thumb"><img src="${esc(cover)}" alt="Article cover media" loading="lazy"></div>`
      : "";

    return `<div class="log-card ${isDeleted ? "deleted-log" : ""}">
      <div class="log-head">
        <div class="log-who">
          <span class="avatar sq">${esc(initials(l.authorName))}</span>
          <div>
            <b>${esc(l.authorName)}</b>
            <small>${esc(l.authorRole ? l.authorRole + " · " : "")}${esc(dateStr)} (${ago(l.createdAt)})</small>
          </div>
        </div>
        <div class="log-badges">
          <span class="pill-badge ${isDeleted ? "deleted" : "published"}">${isDeleted ? "● Deleted (Admin)" : "● Live on BONC"}</span>
          <span class="pill-badge ${isAi ? "ai" : "orig"}">${esc(l.generationType || "AI Generated")}</span>
          <span class="pill-badge orig">${esc(l.sourceType === "post" ? "Quick Post" : "Article")}</span>
          ${warningsPill}
        </div>
      </div>

      ${sourceInfo}
      ${coverThumb}
      <div class="log-headline">⚡ ${esc(l.headline)}</div>
      <div class="log-summary-box bsum">${summaryHTML(l.summary)}${hashtagsHTML(l.hashtags)}</div>

      <div class="log-foot">
        <div class="log-telemetry">
          <span>📏 <b>${l.charCount || biteLength(l.summary)}</b> / ${l.maxChars || LIMITS.max} chars</span>
          <span>⚡ <b>${readTimeSec(l.summary)}s read</b></span>
          <span>🤖 ${esc(l.model || "—")} (v${esc(l.promptVersion || "1.0")})</span>
          ${l.timing?.TotalMs ? `<span>⏱️ ${(l.timing.TotalMs / 1000).toFixed(1)}s</span>` : ""}
          <span>👁️ ${compact(l.views || 0)} views</span>
        </div>
        <div class="log-actions">
          <button class="btn btn-outline xs" data-admin-act="view" data-log-id="${esc(l.id)}">👁️ Inspect Bite</button>
          ${!isDeleted ? `<button class="btn btn-danger xs" data-admin-act="delete" data-bite-id="${esc(l.biteId)}">🗑️ Delete</button>` : `<span class="muted small">Deleted</span>`}
        </div>
      </div>
    </div>`;
  }).join("");
}

// Log Search & Filter listeners
$("logSearchInput").addEventListener("input", renderAdminLogs);
$("logStatusFilter").addEventListener("change", renderAdminLogs);
$("logSourceFilter").addEventListener("change", renderAdminLogs);
$("refreshLogsBtn").onclick = () => { renderAdminLogs(); toast("Logs refreshed."); };

$("exportLogsBtn").onclick = () => {
  const dataStr = "data:text/json;charset=utf-8," + encodeURIComponent(JSON.stringify(S.logs, null, 2));
  const a = document.createElement("a");
  a.setAttribute("href", dataStr);
  a.setAttribute("download", `bonc_bite_logs_${Date.now()}.json`);
  document.body.appendChild(a);
  a.click();
  a.remove();
  toast("Audit logs exported as JSON.");
};

// Admin Logs Actions Delegation
$("logsList").addEventListener("click", (e) => {
  const btn = e.target.closest("[data-admin-act]");
  if (!btn) return;
  const act = btn.dataset.adminAct;
  if (act === "view") {
    const logId = btn.dataset.logId;
    const log = S.logs.find((l) => l.id === logId);
    if (log) openAdminBiteModal(log);
  } else if (act === "delete") {
    const biteId = btn.dataset.biteId;
    confirmAdminDelete(biteId);
  }
});

function confirmAdminDelete(biteId) {
  confirmBox({
    title: "Delete this Bite from BONC Network?",
    text: "This will remove the Bite from the Home feed, the Bites story strip, and readers' views. This action is permanently audited in the Admin Logs.",
    yes: "Delete Bite",
    no: "Cancel",
    onYes: () => executeDeleteBite(biteId),
  });
}

async function executeDeleteBite(biteId) {
  const bite = S.bites.find((b) => b.id === biteId);
  const db = await stgDeleteIfSaved(bite);
  if (db.error) { toast(db.error); return; }
  if (bite) bite.status = "hidden";

  // Mark in logs
  const log = S.logs.find((l) => l.biteId === biteId);
  if (log) {
    log.status = "deleted";
    log.deletedAt = Date.now();
    log.deletedBy = "Admin";
  }

  // Sync with backend API
  try {
    await fetch(`/v1/bite/admin/bites/${biteId}`, { method: "DELETE", headers: headers(false) });
  } catch {}

  save();
  renderAll();
  renderAdmin();
  hide("adminBiteModal");
  toast("Bite successfully deleted by Admin.");
}

function openAdminBiteModal(log) {
  inspectingBiteId = log.biteId;
  const bite = S.bites.find((b) => b.id === log.biteId) || log;
  const isDeleted = log.status === "deleted";
  const post = postById(log.postId);
  const coverImage = bite.coverImage || log.coverImage || (post && post.coverImage) || "";

  $("adminBitePhone").innerHTML = cardHTML({
    headline: bite.headline,
    summary: bite.summary,
    layout: bite.layout || log.layout || null,
    authorName: log.authorName,
    authorRole: log.authorRole,
    sourceType: log.sourceType,
    createdAt: log.createdAt,
    coverImage,
    postId: log.postId,
    likes: log.likes || 0,
    saves: log.saves || 0,
    views: log.views || 0,
    showCount: true,
    isStory: false,
  });

  const t = log.timing || {};
  $("adminBiteMeta").innerHTML = `
    <dl class="kv">
      <dt>Log Record ID</dt><dd><code>${esc(log.id)}</code></dd>
      <dt>Bite ID</dt><dd><code>${esc(log.biteId)}</code></dd>
      <dt>Source Title</dt><dd><b>${esc(log.postTitle || "—")}</b></dd>
      <dt>Author</dt><dd>${esc(log.authorName)} (${esc(log.authorRole || "Member")})</dd>
      <dt>Status</dt><dd><span class="pill-badge ${isDeleted ? "deleted" : "published"}">${isDeleted ? "Deleted (Admin)" : "Published"}</span></dd>
      <dt>Origin / Method</dt><dd>${esc(log.generationType || "AI")}</dd>
      <dt>AI Model</dt><dd>${esc(log.model || "—")}</dd>
      <dt>Prompt Version</dt><dd>${esc(log.promptVersion || "—")}</dd>
      <dt>Attempts</dt><dd>${esc(log.attempts || 1)}</dd>
      <dt>Duration (Total)</dt><dd>${t.TotalMs ? (t.TotalMs / 1000).toFixed(2) + " s" : "—"}</dd>
      <dt>Time to First Token</dt><dd>${t.TtftMs ? (t.TtftMs / 1000).toFixed(2) + " s" : "—"}</dd>
      <dt>Summary Length</dt><dd><b>${log.charCount || biteLength(log.summary)}</b> / ${log.maxChars || LIMITS.max} visible chars</dd>
      <dt>Headline Length</dt><dd>${log.headlineCharCount || biteLength(log.headline)} / ${log.headlineMaxChars || LIMITS.headline} chars</dd>
      <dt>Estimated Read Time</dt><dd>${readTimeSec(log.summary)} seconds</dd>
      <dt>Engagement</dt><dd>❤️ ${compact(log.likes || 0)} likes · 💾 ${compact(log.saves || 0)} saves · 👁️ ${compact(log.views || 0)} views</dd>
    </dl>
  `;

  $("adminBiteDeleteBtn").hidden = isDeleted;
  show("adminBiteModal");
}
$("adminBiteClose").onclick = () => hide("adminBiteModal");
$("adminBiteCloseBtn").onclick = () => hide("adminBiteModal");
$("adminBiteDeleteBtn").onclick = () => {
  if (inspectingBiteId) confirmAdminDelete(inspectingBiteId);
};

// ------------------------------------------------------------------ Admin Feature 2: Settings & Limits
function updateVisualCharBar() {
  const max = parseInt($("cfgMaxChars").value, 10) || 750;
  const target = parseInt($("cfgTargetChars").value, 10) || 650;
  const buffer = Math.max(0, max - target);
  const targetPct = Math.min(100, (target / max) * 100);
  const bufferPct = Math.min(100 - targetPct, (buffer / max) * 100);

  if ($("visualTargetBar")) {
    $("visualTargetBar").style.width = `${targetPct}%`;
    $("visualTargetBar").textContent = `Target: ${target} chars`;
  }
  if ($("visualBufferBar")) {
    $("visualBufferBar").style.width = `${bufferPct}%`;
    $("visualBufferBar").textContent = buffer > 40 ? `Buffer: ${buffer}` : `${buffer}`;
  }
  if ($("charBufferText")) {
    $("charBufferText").textContent = `Target: ${target} chars · Safety Buffer: ${buffer} chars · Max Limit: ${max} chars`;
  }
}

function populateSettingsForm() {
  const cfg = S.settings || defaultSettings();
  $("rangeMaxChars").value = $("cfgMaxChars").value = cfg.maxChars;
  $("rangeTargetChars").value = $("cfgTargetChars").value = cfg.targetChars;
  $("rangeHeadlineChars").value = $("cfgHeadlineChars").value = cfg.headlineMaxChars;
  $("cfgWpm").value = cfg.wordsPerMinute;
  $("cfgMinReadTime").value = cfg.minimumReadTime;
  $("cfgMaxEmoji").value = cfg.maxEmoji;
  $("cfgSentenceRatio").value = cfg.minSentenceRatio;
  $("cfgQueueMax").value = cfg.queueMaxWaiting;
  $("cfgTemp").value = cfg.temperature;
  $("toggleAi").checked = !!cfg.enableAi;
  $("toggleAutoOffer").checked = !!cfg.autoOffer;
  $("toggleQuickBites").checked = !!cfg.allowQuickBite;
  $("toggleTts").checked = !!cfg.enableTts;
  updateVisualCharBar();
}

// Two-way bindings for sliders and number inputs
function bindSlider(sliderId, numId) {
  $(sliderId).addEventListener("input", () => {
    $(numId).value = $(sliderId).value;
    updateVisualCharBar();
  });
  $(numId).addEventListener("input", () => {
    $(sliderId).value = $(numId).value;
    updateVisualCharBar();
  });
}
bindSlider("rangeMaxChars", "cfgMaxChars");
bindSlider("rangeTargetChars", "cfgTargetChars");
bindSlider("rangeHeadlineChars", "cfgHeadlineChars");

$("btnSaveSettings").onclick = async () => {
  const maxChars = parseInt($("cfgMaxChars").value, 10);
  const targetChars = parseInt($("cfgTargetChars").value, 10);
  const headlineMaxChars = parseInt($("cfgHeadlineChars").value, 10);
  const wordsPerMinute = parseInt($("cfgWpm").value, 10) || 200;
  const minimumReadTime = parseInt($("cfgMinReadTime").value, 10) || 5;
  const orDefault = (v, d) => (Number.isNaN(v) ? d : v);   // keeps a deliberate 0
  const maxEmoji = orDefault(parseInt($("cfgMaxEmoji").value, 10), 1);
  const minSentenceRatio = parseFloat($("cfgSentenceRatio").value) || 0.5;
  const queueMaxWaiting = parseInt($("cfgQueueMax").value, 10) || 20;
  const temperature = orDefault(parseFloat($("cfgTemp").value), 0.3);

  if (isNaN(maxChars) || maxChars < 100 || maxChars > 3000) {
    toast("Summary Max Characters must be between 100 and 3,000."); return;
  }
  if (isNaN(targetChars) || targetChars < 50 || targetChars > maxChars) {
    toast(`Target Characters must be between 50 and ${maxChars} (the max limit).`); return;
  }
  if (isNaN(headlineMaxChars) || headlineMaxChars < 20 || headlineMaxChars > 250) {
    toast("Headline Max Characters must be between 20 and 250."); return;
  }

  // Sync dynamically with backend API
  try {
    const payload = {
      limits: {
        max_chars: maxChars,
        target_chars: targetChars,
        headline_max_chars: headlineMaxChars,
        max_emoji: maxEmoji,
        min_sentence_ratio: minSentenceRatio,
      },
      read_time: {
        words_per_minute: wordsPerMinute,
        minimum_sec: minimumReadTime,
      },
      queue: {
        max_waiting: queueMaxWaiting,
      },
      llm: {
        temperature,
      },
    };
    const res = await fetch("/v1/bite/settings", { method: "POST", headers: headers(true), body: JSON.stringify(payload) });
    if (!res.ok) {
      // The server refused (bad value, or a token is needed): keep the old settings.
      let msg = `HTTP ${res.status}`;
      try { msg = (await res.json()).Message || msg; } catch {}
      toast(`Server refused the settings: ${msg}`); return;
    }
  } catch { /* server unreachable: apply locally only */ }

  S.settings = {
    _customized: true,
    maxChars,
    targetChars,
    headlineMaxChars,
    wordsPerMinute,
    minimumReadTime,
    maxEmoji,
    minSentenceRatio,
    queueMaxWaiting,
    temperature,
    enableAi: $("toggleAi").checked,
    autoOffer: $("toggleAutoOffer").checked,
    allowQuickBite: $("toggleQuickBites").checked,
    enableTts: $("toggleTts").checked,
  };

  LIMITS.max = maxChars;
  LIMITS.headline = headlineMaxChars;
  save();


  renderAdmin();
  toast("Bite Settings saved & limits applied live! ⚡");
};

$("btnResetSettings").onclick = async () => {
  S.settings = defaultSettings();
  LIMITS.max = S.settings.maxChars;
  LIMITS.headline = S.settings.headlineMaxChars;
  save();

  try {
    await fetch("/v1/bite/settings", {
      method: "POST", headers: headers(true),
      body: JSON.stringify({
        limits: { max_chars: 750, target_chars: 700, min_chars: 550, lengthen_below: 500, headline_max_chars: 80, max_emoji: 1, min_sentence_ratio: 0.5 },
        read_time: { words_per_minute: 200, minimum_sec: 5 },
        queue: { max_waiting: 20 },
        llm: { temperature: 0.3 }
      })
    });
  } catch {}

  populateSettingsForm();
  renderAdmin();
  toast("Settings restored to defaults.");
};

// Live Sandbox
$("btnRunSandbox").onclick = async () => {
  const h = $("sbHeadline").value.trim();
  const s = $("sbSummary").value.trim();
  const out = $("sbOutput");
  out.textContent = "Checking /v1/bite/measure…";

  try {
    const r = await fetch("/v1/bite/measure", {
      method: "POST", headers: headers(true), body: JSON.stringify({ Headline: h, Summary: s })
    });
    const d = (await r.json()).Data;
    if (!d) { out.textContent = "Error: couldn't reach measurement API."; return; }
    out.innerHTML = `<b>Status:</b> ${d.Ok ? '<span style="color:#027a48">PASSED</span>' : '<span style="color:#b42318">REFUSED</span>'}<br>
<b>Headline:</b> ${d.Headline.Length} / ${d.Headline.Max} chars (${d.Headline.Ok ? "OK" : "OVER"})<br>
<b>Summary:</b> ${d.Summary.Length} / ${d.Summary.Max} chars (${d.Summary.Ok ? "OK" : "OVER"})<br>
<b>Read Time:</b> ${d.ReadTimeSec} seconds<br>
<b>Rule:</b> ${esc(d.CountRule)}`;
  } catch (err) {
    out.textContent = `Error: ${err.message}`;
  }
};

// ==================================================================
// CREATE BONC BITE 2-STEP FLOW (BONC Design + POST /v1/bite/draft with "Wait": true)
// ==================================================================
const cbState = {
  step: 1,                  // 1 | 2
  mode: "own",              // "own" | "external-ai" | "post-ai"
  format: DEFAULT_BITE_FORMAT,
  busy: false,
  color: "blue",
  font: "default",
  photo: "",                // optional cover photo url/data-url
  keyPoints: [],
  layout: { Image: "top", KeyPoints: "end" },   // where the card shows the image and key points
  suggestedLayout: null,    // BitePost.Layout of the AI draft
  layoutPicked: false,      // the author picked one: a new draft doesn't change it
  sourcePost: null,
  selectedPostId: null,
  sourceArticle: null,
  sourceOrigChars: 0,
  photoFromPost: false,
  lastPayload: null,
  result: null,
  postFilter: "all",
  addBrief: false,          // Comparison / Steps: an intro first ...
  addTakeaway: false,       // ... and a takeaway last
  language: { code: null, name: null },   // the Bite's language: detected by the AI, or picked
  untranslated: null,                     // the text before "Translate", for Undo
};

function cbHighlightTags(text) {
  return esc(text || "").replace(/(^|\s)([#@][\p{L}\p{M}\p{N}_]+)/gu, '$1<span class="hl-tag">$2</span>');
}

function cbExtractHashtags(text, extraTags = []) {
  const found = (String(text || "").match(/#(?=[\p{L}\p{M}\p{N}_]*\p{L})[\p{L}\p{M}\p{N}_]+/gu) || []);
  const seen = new Set();
  const out = [];
  for (const raw of [...found, ...(extraTags || [])]) {
    const t = raw.startsWith("#") ? raw : "#" + raw;
    if (!HASHTAG_RE.test(t) || biteLength(t.slice(1)) > HASHTAGS.maxChars) continue;
    const k = t.toLowerCase();
    if (seen.has(k)) continue;
    seen.add(k);
    out.push(t);
    if (out.length >= HASHTAGS.max) break;
  }
  return out;
}

// ------------------------------------------------------------------ languages + translation
// The languages a Bite can be translated into (GET /v1/bite/languages), loaded once. A Bite's
// own language comes with the AI result (Result.Language / LanguageName) and may be outside it.
let LANGS = [];
const langsReady = fetch("/v1/bite/languages", { headers: headers(false) })
  .then((r) => r.json()).then((d) => { if (d && d.Success) LANGS = d.Data || []; }).catch(() => {});
const langByCode = (code) => LANGS.find((l) => l.Code === code) || null;
const langLabel = (l) => (l.Native && l.Native !== l.Name ? `${l.Native} · ${l.Name}` : l.Name);

// <option>s for a language picker. `extra`: a language outside LANGS to offer too ({code, name}).
function langOptionsHTML(selected, { blank = "", exclude = null, extra = null } = {}) {
  const opts = blank ? [`<option value="">${esc(blank)}</option>`] : [];
  if (extra && extra.name && !langByCode(extra.code)) {
    opts.push(`<option value="${esc(extra.code || extra.name)}" selected>${esc(extra.name)}</option>`);
  }
  for (const l of LANGS) {
    if (l.Code === exclude) continue;
    opts.push(`<option value="${esc(l.Code)}"${l.Code === selected ? " selected" : ""}>${esc(langLabel(l))}</option>`);
  }
  return opts.join("");
}

// A finished Bite translated by the service (POST /v1/bite/translate), waiting for the result.
// With a layout that has words (tag, callout, comparison, steps), those are translated too, in
// the same call, and come back in Result.Layout.
async function translateBite({ headline, summary, hashtags, target, source, layout }) {
  const lay = layout ? layoutForSave(layout) : null;
  const words = lay && (lay.Tag || lay.Callout || lay.Comparison || lay.Steps);
  const r = await fetch("/v1/bite/translate", {
    method: "POST", headers: headers(true),
    body: JSON.stringify({ Headline: headline, Summary: summary, Hashtags: hashtags || [], TargetLanguage: target,
                           SourceLanguage: langByCode(source) ? source : undefined,
                           Layout: words ? lay : undefined, Wait: true }),
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.Success) throw new Error((d.Data && d.Data.message) || d.Message || `HTTP ${r.status}`);
  return d.Data.Result;
}

// The create form keeps the hashtags as a last line of the Summary text: split them off for
// translation (they go as their own field) and put the translated ones back the same way.
function cbSplitTagLine(text) {
  const lines = String(text || "").trim().split("\n");
  const last = (lines[lines.length - 1] || "").trim();
  if (lines.length > 1 && last && last.split(/\s+/).every((w) => w.startsWith("#"))) {
    return { body: lines.slice(0, -1).join("\n").trim(), tags: cbExtractHashtags(last) };
  }
  return { body: String(text || "").trim(), tags: [] };
}

// The Language field of the create form: what the AI detected, or what the author picked.
function cbSetLanguage(code, name) {
  cbState.language = { code: code || null, name: name || (langByCode(code) || {}).Name || null };
  const sel = $("cbLanguage");
  sel.innerHTML = langOptionsHTML(code, { blank: "Not set", extra: { code, name: cbState.language.name } });
  if (!code && cbState.language.name) sel.value = cbState.language.name;
  $("cbLangHint").textContent = code || name ? "detected from your text · change it if it's wrong" : "pick the language you wrote in";
  const target = $("cbTranslateTo");
  const keep = target.value;
  target.innerHTML = langOptionsHTML(null, { exclude: code });
  if (keep && keep !== code && langByCode(keep)) target.value = keep;
  else target.value = code === "en" ? "hi" : "en";
}

// Step 1: the language the author wants the Bite in. Empty: the article's own (the AI always
// writes the Bite in its article's language); another one: translated once the Bite is ready.
function cbFillBiteLanguagePick() {
  const sel = $("cbBiteLanguage");
  if (!sel) return;
  const keep = sel.value;
  sel.innerHTML = langOptionsHTML(keep, { blank: "Same as the article" });
  sel.value = keep && langByCode(keep) ? keep : "";
}
langsReady.then(cbFillBiteLanguagePick);

function cbUpdateTitleHint() {
  const hint = $("cbTitleHint");
  if (hint) hint.textContent = $("cbTitle").value.trim()
    ? "Your title is the Bite's title, kept as you wrote it."
    : "Leave it empty and AI writes the Bite's title.";
}

function cbResetLanguage() {
  cbState.untranslated = null;
  $("cbUndoTranslateBtn").hidden = true;
  cbSetStatus("cbTranslateStatus", "", "");
  langsReady.then(() => cbSetLanguage(null, null));
}

async function cbTranslateCurrent() {
  const target = $("cbTranslateTo").value;
  const lang = langByCode(target);
  const headline = $("cbTitle2").value.trim();
  const { body, tags } = cbSplitTagLine($("cbSummary2").value);
  if (!lang || !body) { toast(body ? "Pick a language to translate to." : "Write or generate the Bite first."); return; }
  if (biteLength(body) > LIMITS.max) { toast(`Shorten the summary to ${LIMITS.max} characters first.`); return; }
  const btn = $("cbTranslateBtn");
  btn.disabled = true; btn.textContent = "Translating…";
  cbSetStatus("cbTranslateStatus", `🌐 Translating your Bite into <b>${esc(langLabel(lang))}</b>… this takes about a minute on the server.`, "");
  try {
    const t = await translateBite({ headline, summary: body, hashtags: tags, target, source: cbState.language && cbState.language.code, layout: cbState.layout });
    cbState.untranslated = cbState.untranslated || { headline: $("cbTitle2").value, summary: $("cbSummary2").value, language: { ...cbState.language },
                                                     layout: JSON.parse(JSON.stringify(cbState.layout || null)) };
    if (t.Layout) { cbState.layout = { ...cbState.layout, ...t.Layout }; cbRenderLayoutPick(); }
    $("cbTitle2").value = t.Headline || headline;
    $("cbSummary2").value = t.Hashtags && t.Hashtags.length ? `${t.Summary}\n\n${t.Hashtags.join(" ")}` : t.Summary;
    cbSetLanguage(t.Language, t.LanguageName);
    $("cbUndoTranslateBtn").hidden = false;
    cbUpdateStep2UI(); cbUpdateCoverPreview();
    const warn = (t.Warnings || []).length ? `<ul class="checks">${warningsHTML(t.Warnings)}</ul>` : "";
    cbSetStatus("cbTranslateStatus", `✅ Translated from ${esc(t.SourceLanguageName || "the original")} into <b>${esc(t.LanguageName)}</b>. Check it before you post: names and figures should match.${warn}`, warn ? "warn" : "ok");
  } catch (e) {
    cbSetStatus("cbTranslateStatus", `Could not translate: ${esc(e.message)}`, "error");
  } finally {
    btn.disabled = false; btn.textContent = "🌐 Translate";
  }
}

function cbUndoTranslation() {
  const u = cbState.untranslated;
  if (!u) return;
  $("cbTitle2").value = u.headline; $("cbSummary2").value = u.summary;
  cbSetLanguage(u.language.code, u.language.name);
  if (u.layout) { cbState.layout = u.layout; cbRenderLayoutPick(); }
  cbState.untranslated = null;
  $("cbUndoTranslateBtn").hidden = true;
  cbSetStatus("cbTranslateStatus", "", "");
  cbUpdateStep2UI(); cbUpdateCoverPreview();
}

function cbRenderFormatPick() {
  const el = $("cbFormatPick");
  if (!el) return;
  el.innerHTML = BITE_FORMATS.map((f) => {
    const on = cbState.format === f.id;
    return `<button type="button" class="format-opt ${on ? "on" : ""}" role="radio" aria-checked="${on}" data-cb-format="${f.id}"
      title="${esc(f.hint)}">${formatIcon(f.shape)}<span>${esc(f.label)}<small>${esc(f.hint)}</small></span></button>`;
  }).join("");
  if ($("cbFormatTicks")) $("cbFormatTicks").innerHTML = formatTicksHTML(cbState, "cb");
}

function cbSetStatus(elId, html, kind) {
  const el = $(elId);
  if (!el) return;
  el.hidden = !html;
  el.className = "banner " + (kind || "");
  el.innerHTML = html || "";
}

function cbGoStep(step) {
  cbState.step = step;
  const isStep2 = step === 2;
  $("cbStep1").hidden = isStep2;
  $("cbStep2").hidden = !isStep2;
  $("cbOpenPreviewBtn").hidden = !isStep2;
  $("cbStepLabel").textContent = isStep2
    ? (cbState.mode === "own" ? "Step 2 of 2 · Write & post" : "Step 2 of 2 · Review & post")
    : "Step 1 of 2 · Write or pick a post";
  if (!isStep2) {
    cbRenderPostList();
  } else {
    cbUpdateStep2UI();
  }
}

function cbSetModeBanner() {
  const ico = $("cbModeIco"), thumb = $("cbModeThumb"), title = $("cbModeTitle"), desc = $("cbModeDesc");
  const hasPhoto = !!cbState.photo;
  if (thumb) {
    thumb.hidden = !hasPhoto;
    if (hasPhoto) thumb.src = cbState.photo;
    else thumb.removeAttribute("src");
  }
  if (ico) ico.hidden = hasPhoto;

  if (cbState.mode === "external-ai") {
    ico.textContent = "✅";
    title.textContent = "Fetched from pasted article";
    desc.textContent = "Title and AI summary are filled in. Edit anything before posting.";
  } else if (cbState.mode === "post-ai") {
    ico.textContent = "✅";
    title.textContent = cbState.sourcePost
      ? `Fetched from ${cbState.sourcePost.authorName}`
      : "Fetched from BONC post";
    desc.textContent = "Title, image and content are filled in. Edit anything before posting.";
  } else {
    ico.textContent = "✍️";
    title.textContent = "Your own Bite";
    desc.textContent = "Write it in your words. Add a photo, or post it as a text card.";
  }
}

function cbSyncSwatchUI() {
  const hasPhoto = !!cbState.photo;
  if ($("cbBlurSwatch")) $("cbBlurSwatch").hidden = !hasPhoto;
  if ($("cbBgLabel")) $("cbBgLabel").textContent = hasPhoto ? "Background" : "Card colour";
  if ($("cbBgNote")) {
    $("cbBgNote").textContent = hasPhoto
      ? "Blur = your photo, softly blurred, behind the Bite. Or pick a colour."
      : 'No photo needed — your Bite posts as a text card in this colour. Tap "Add photo" for one from your gallery or a link.';
  }
  if (!hasPhoto && cbState.color === "blur") cbState.color = "blue";
  document.querySelectorAll("#cbSwatches .cb-swatch").forEach((s) => {
    const on = s.dataset.color === cbState.color;
    s.classList.toggle("active", on);
    if (s.id !== "cbBlurSwatch") s.textContent = on ? "✓" : "";
  });
}

function cbUpdateCoverPreview() {
  const card = $("cbCoverCard");
  if (!card) return;
  cbSyncSwatchUI();
  card.dataset.color = cbState.color === "blur" ? "dark" : cbState.color;
  card.dataset.font = cbState.font;
  const titleText = ($("cbTitle2").value || "").trim();
  const taglineText = ($("cbTaglineInput").value || "").trim();
  $("cbCoverTitlePreview").textContent = titleText || "Your title shows here";
  $("cbCoverTaglinePreview").hidden = !taglineText;
  $("cbCoverTaglinePreview").textContent = taglineText;

  const hasPhoto = !!cbState.photo;
  $("cbCoverPhotoImg").hidden = !hasPhoto;
  $("cbCoverPhotoScrim").hidden = !hasPhoto;
  if ($("cbCoverTextOverlay")) $("cbCoverTextOverlay").hidden = hasPhoto;
  if ($("cbEditPhotoBtn")) $("cbEditPhotoBtn").hidden = !hasPhoto;
  $("cbRemovePhotoBtn").hidden = !hasPhoto;
  $("cbAddPhotoBtn").textContent = hasPhoto ? "🖼️ Change" : "🖼️ Add photo";
  $("cbCoverTypePill").textContent = hasPhoto ? (cbState.photoFromPost ? "From the post" : "Photo") : "Text card";
  if (hasPhoto) $("cbCoverPhotoImg").src = cbState.photo;
  else $("cbCoverPhotoImg").removeAttribute("src");
}

function cbBite() { return { headline: ($("cbTitle2").value || "").trim(), summary: ($("cbSummary2").value || "").trim() }; }
function cbRedrawCard() { cbRenderLayoutPick(); if (!$("cbPreviewModal").hidden) cbOpenPreviewModal(); }
function cbRenderLayoutPick() {
  if (!$("cbLayoutPick")) return;
  $("cbLayoutPick").innerHTML = layoutPickHTML(cbState.layout, cbState.suggestedLayout);
  if ($("cbCardEditor")) $("cbCardEditor").innerHTML = cardEditorHTML(cbState);
  if (cbState.autoExtras && cbBite().summary) {
    cbState.autoExtras = false;
    if (!cbState.layout.Tag && !(cbState.layout.Callout && cbState.layout.Callout.Text)) cardAI(cbState, "extras", cbBite, cbRedrawCard);
  }
  $("cbLayoutNote").textContent = layoutNote(cbState.layout, cbState.suggestedLayout, $("cbSummary2").value,
                                             cbState.keyPoints.filter((k) => k.trim()).length);
}

function cbRenderKeyPoints() {
  const list = $("cbKeyPointsList");
  if (!list) return;
  list.innerHTML = cbState.keyPoints.map((kp, i) => `
    <div class="cb-kp-row">
      <input class="input sm" data-kp-idx="${i}" maxlength="140" value="${esc(kp)}" placeholder="Key point ${i + 1}">
      <button type="button" class="btn btn-outline xs" data-kp-del="${i}" aria-label="Remove key point">✕</button>
    </div>
  `).join("");
  $("cbAddKeyPointBtn").disabled = cbState.keyPoints.length >= 3;
}

// The suggested tags under the summary: the Bite's own hashtags, then the suggestions of every
// language (Result.SuggestedHashtags: the key terms in the Bite's language, English and Hindi),
// a row per language. Tapping one adds it to the summary's tag line.
function cbRenderTerms() {
  const r = cbState.result || {};
  const own = r.Language || null;
  const suggested = (r.SuggestedHashtags && r.SuggestedHashtags.length) ? r.SuggestedHashtags
    : (r.KeyTerms || []).map((t) => ({ Hashtag: termToHashtag(t), Language: own }));
  const seen = new Set();
  const groups = [];          // [{ code, tags }], the Bite's hashtags first
  const add = (code, tag) => {
    const k = tag.toLowerCase();
    if (seen.has(k)) return;
    seen.add(k);
    let g = groups.find((x) => x.code === code);
    if (!g) { g = { code, tags: [] }; groups.push(g); }
    g.tags.push(tag);
  };
  (r.Hashtags || []).forEach((t) => add("__bite", t));
  suggested.forEach((s) => add(s.Language || own, s.Hashtag));
  const box = $("cbTerms");
  if (!box) return;
  box.hidden = !seen.size;
  if (!seen.size) { box.innerHTML = ""; return; }
  const low = (($("cbSummary2") && $("cbSummary2").value) || "").toLowerCase();
  const chip = (tag) => {
    const used = low.includes(tag.toLowerCase());
    return `<button type="button" class="${used ? "used" : ""}" data-cb-term-tag="${esc(tag)}">${used ? "✓ " : "+ "}${esc(tag)}</button>`;
  };
  const label = (code) => {
    if (code === "__bite") return "";
    const l = langByCode(code);
    return `<span class="term-lang">🌐 ${esc(l ? langLabel(l) : (code === own && r.LanguageName) || code || "Other")}</span>`;
  };
  box.innerHTML = `<span class="lbl">Suggested tags:</span>` +
    groups.map((g) => `<div class="term-group">${label(g.code)}${g.tags.map(chip).join("")}</div>`).join("");
}

function cbUpdateStep2UI() {
  cbSetModeBanner();
  cbUpdateCoverPreview();

  const hVal = ($("cbTitle2").value || "").trim();
  const sVal = ($("cbSummary2").value || "").trim();
  const hn = biteLength(hVal);
  const sn = biteLength(sVal);

  $("cbHCount").textContent = `${hn} / ${LIMITS.headline}`;
  $("cbHCount").classList.toggle("over", hn > LIMITS.headline);
  $("cbSCount").textContent = `${sn} / ${LIMITS.max}`;
  $("cbSCount").classList.toggle("over", sn > LIMITS.max);
  if ($("cbSummaryLimitHint")) {
    $("cbSummaryLimitHint").textContent = `max ${LIMITS.max} · #hashtags and @mentions`;
  }

  const meter = $("cbSummaryMeterFill");
  if (meter) {
    const pct = Math.min(100, Math.round((sn / LIMITS.max) * 100));
    meter.style.width = pct + "%";
    meter.className = "char-meter-fill" + (sn > LIMITS.max ? " danger" : sn > LIMITS.max * 0.85 ? " warn" : "");
  }

  cbRenderTerms();
  cbRenderLayoutPick();
  $("cbPostBiteBtn").disabled = !(hn > 0 && sn > 0 && hn <= LIMITS.headline && sn <= LIMITS.max);
}

function cbResetStep2Fields() {
  cbState.color = "blue";
  cbState.font = "default";
  cbState.photo = "";
  cbState.photoFromPost = false;
  cbState.sourceOrigChars = 0;
  cbState.keyPoints = [];
  cbState.layout = { ...STANDARD_LAYOUT };
  cbState.suggestedLayout = null;
  cbState.layoutPicked = false;
  cbState.cardBusy = null; cbState.cardNote = ""; cbState.autoExtras = false;
  cbState.sourcePost = null;
  cbState.sourceArticle = null;
  cbState.lastPayload = null;
  cbState.result = null;
  cbState.bitePost = null;
  if ($("cbRegenBtn")) $("cbRegenBtn").hidden = true;
  $("cbTitle2").value = "";
  $("cbSummary2").value = "";
  $("cbTaglineInput").value = "";
  $("cbTaglineRow").hidden = true;
  $("cbAddTaglineBtn").hidden = false;
  $("cbLocation").value = "";
  cbResetLanguage();
  $("cbPhotoUrlRow").hidden = true;
  $("cbPhotoUrlInput").value = "";
  $("cbWarnings").innerHTML = "";
  $("cbFacts").hidden = true;
  $("cbDetailsWrap").hidden = true;
  if ($("cbTrimNotice")) { $("cbTrimNotice").hidden = true; $("cbTrimNotice").textContent = ""; }
  cbSetStatus("cbStatus", "", "");

  document.querySelectorAll("#cbFontPick .cb-font-pill").forEach((b) => {
    b.classList.toggle("active", b.dataset.font === "default");
  });
  cbRenderKeyPoints();
  cbUpdateStep2UI();
}

function cbInsertIntoSummary(prefix) {
  const ta = $("cbSummary2");
  if (!ta) return;
  const start = ta.selectionStart ?? ta.value.length;
  const end = ta.selectionEnd ?? ta.value.length;
  const needsSpace = start > 0 && !/\s$/.test(ta.value.slice(0, start));
  const ins = (needsSpace ? " " : "") + prefix;
  ta.value = ta.value.slice(0, start) + ins + ta.value.slice(end);
  ta.focus();
  const pos = start + ins.length;
  ta.setSelectionRange(pos, pos);
  cbUpdateStep2UI();
}

async function cbRunAiCreate(payload, { mode, sourcePost = null, coverImage = "", statusTarget = "cbStep1Status", isRegen = false } = {}) {
  if (cbState.busy) return;
  cbState.busy = true;
  $("cbSubmit").disabled = true;
  $("cbSubmit").textContent = "⏳ AI is processing…";
  if ($("cbCreateFromPostBtn")) {
    $("cbCreateFromPostBtn").disabled = true;
    $("cbCreateFromPostBtn").textContent = "⏳ Creating Bite…";
  }
  if ($("cbRegenBtn")) {
    $("cbRegenBtn").disabled = true;
    $("cbRegenBtn").textContent = "⏳ Regenerating…";
  }
  if ($("cbPreviewRegenBtn")) {
    $("cbPreviewRegenBtn").disabled = true;
    $("cbPreviewRegenBtn").textContent = "⏳ Regenerating…";
  }
  cbSetStatus(statusTarget, isRegen ? "Regenerating Bite with AI…" : `Sending article to AI (<code>POST /v1/bite/draft</code>)…`, "");

  let r, resJson;
  try {
    r = await fetch("/v1/bite/draft", { method: "POST", headers: headers(true), body: JSON.stringify({ ...payload, Wait: true }) });
    resJson = await r.json();
  } catch {
    cbState.busy = false;
    $("cbSubmit").disabled = false;
    $("cbSubmit").textContent = "⚡ Process with AI & Create Bite";
    if ($("cbCreateFromPostBtn")) {
      $("cbCreateFromPostBtn").disabled = false;
      $("cbCreateFromPostBtn").textContent = "⚡ Create Bite";
    }
    if ($("cbRegenBtn")) {
      $("cbRegenBtn").disabled = false;
      $("cbRegenBtn").textContent = "↻ Regenerate";
    }
    if ($("cbPreviewRegenBtn")) {
      $("cbPreviewRegenBtn").disabled = false;
      $("cbPreviewRegenBtn").textContent = "↻ Regenerate";
    }
    cbSetStatus(statusTarget, "Could not reach the Bite service right now.", "error");
    return;
  }

  cbState.busy = false;
  $("cbSubmit").disabled = false;
  $("cbSubmit").textContent = "⚡ Process with AI & Create Bite";
  if ($("cbCreateFromPostBtn")) {
    $("cbCreateFromPostBtn").disabled = false;
    $("cbCreateFromPostBtn").textContent = "⚡ Create Bite";
  }
  if ($("cbRegenBtn")) {
    $("cbRegenBtn").disabled = false;
    $("cbRegenBtn").textContent = "↻ Regenerate";
  }
  if ($("cbPreviewRegenBtn")) {
    $("cbPreviewRegenBtn").disabled = false;
    $("cbPreviewRegenBtn").textContent = "↻ Regenerate";
  }

  if (!r.ok || !resJson || !resJson.Success) {
    const code = (resJson && resJson.Data && resJson.Data.code) || "error";
    const msg = (r.status === 401)
      ? "The Bite service needs a token. Add it under Demo controls."
      : (resJson && resJson.Message) || "Could not create Bite.";
    cbSetStatus(statusTarget, `Failed (<code>${esc(code)}</code>): ${esc(msg)}`, "error");
    return;
  }

  cbSetStatus(statusTarget, "", "");
  const result = resJson.Data.Result || resJson.Data;
  const savedStyle = isRegen ? {
    color: cbState.color,
    font: cbState.font,
    photo: cbState.photo,
    photoFromPost: cbState.photoFromPost,
    tagline: $("cbTaglineInput").value,
    location: $("cbLocation").value,
  } : null;

  cbResetStep2Fields();
  cbState.mode = mode;
  cbState.sourcePost = sourcePost;
  cbState.sourceArticle = { title: payload.Title || "", body: payload.Body || "", bodyFormat: payload.BodyFormat || "auto" };
  cbState.lastPayload = payload;
  cbState.result = result;
  cbState.bitePost = resJson.Data.BitePost || null;
  cbState.suggestedLayout = (cbState.bitePost && cbState.bitePost.Layout) || null;
  // Comparison / Steps come with their card (the order picked with the format); else the positions.
  cbState.autoExtras = !layoutFromAnswer(cbState, cbState.suggestedLayout);   // tag + callout once on screen
  if (savedStyle) {
    cbState.color = savedStyle.color;
    cbState.font = savedStyle.font;
    cbState.photo = savedStyle.photo;
    cbState.photoFromPost = savedStyle.photoFromPost;
    $("cbTaglineInput").value = savedStyle.tagline || "";
    $("cbTaglineRow").hidden = !savedStyle.tagline;
    $("cbAddTaglineBtn").hidden = !!savedStyle.tagline;
    $("cbLocation").value = savedStyle.location || "";
    document.querySelectorAll("#cbFontPick .cb-font-pill").forEach((b) => b.classList.toggle("active", b.dataset.font === cbState.font));
  } else {
    cbState.photo = coverImage || "";
    cbState.photoFromPost = !!(sourcePost && coverImage);
    if (cbState.photo) cbState.color = "blur";
  }
  if ($("cbRegenBtn")) $("cbRegenBtn").hidden = false;
  const origText = plainText(payload.Body || "", payload.BodyFormat || "auto");
  cbState.sourceOrigChars = biteLength(origText);

  $("cbTitle2").value = result.Headline || "";
  const hashtags = result.Hashtags || [];
  let summaryText = (result.Summary || "").trim();
  if (hashtags.length) {
    const tagLine = hashtags.join(" ");
    if (!summaryText.includes("#") && biteLength(summaryText + "\n\n" + tagLine) <= LIMITS.max) {
      summaryText = summaryText + "\n\n" + tagLine;
    }
  }
  $("cbSummary2").value = summaryText;
  const wantLanguage = ($("cbBiteLanguage") && $("cbBiteLanguage").value) || "";
  langsReady.then(() => {
    cbSetLanguage(result.Language, result.LanguageName);
    if (wantLanguage && wantLanguage !== result.Language && langByCode(wantLanguage)) {
      $("cbTranslateTo").value = wantLanguage;
      cbTranslateCurrent();
    }
  });

  if ($("cbTrimNotice")) {
    const showTrim = cbState.sourceOrigChars > LIMITS.max;
    $("cbTrimNotice").hidden = !showTrim;
    if (showTrim) {
      $("cbTrimNotice").innerHTML = `<span>✂</span><span>The original ${sourcePost ? "post" : "article"} had ${cbState.sourceOrigChars.toLocaleString()} characters, so AI summarised it to fit the ${LIMITS.max} limit. Edit it freely.</span>`;
    }
  }

  // Pre-fill up to 3 key points from bulleted lines or verified Advanced facts if present
  const facts = (result.Facts || []).filter((f) => f.Used).map((f) => f.Text).slice(0, 3);
  if (facts.length) cbState.keyPoints = facts;
  cbRenderKeyPoints();

  $("cbWarnings").innerHTML = warningsHTML(result.Warnings);
  const resFacts = result.Facts || [];
  $("cbFacts").hidden = !resFacts.length;
  if (resFacts.length) {
    const used = resFacts.filter((f) => f.Used).length;
    $("cbFacts").innerHTML = `<div class="lbl">Facts from article <span>${used} / ${resFacts.length} in the Bite</span></div>` +
      `<ul>${resFacts.map((f) => `<li class="${f.Used ? "" : "out"}">${esc(f.Text)}</li>`).join("")}</ul>`;
  }
  $("cbDetailsWrap").hidden = false;
  $("cbDetails").innerHTML = detailsHTML(result, payload.Format || cbState.format);

  cbGoStep(2);
  const titleNote = result.HeadlineSource === "author" ? " Your title is kept as you wrote it." : "";
  cbSetStatus("cbStatus", `✨ <b>${isRegen ? "Regenerated Bite ready!" : "AI draft ready!"}</b>${titleNote} Customise your cover, colour, font or text below, preview it, and tap <b>Post Bite</b>. ${esc(stgNote())}`, "ok");
  if ($("cbPreviewModal") && !$("cbPreviewModal").hidden) cbOpenPreviewModal();
}

function cbRegenerateCurrent() {
  if (cbState.busy || !cbState.lastPayload) return;
  cbRunAiCreate(cbState.lastPayload, {
    mode: cbState.mode,
    sourcePost: cbState.sourcePost,
    coverImage: cbState.photo,
    statusTarget: "cbStatus",
    isRegen: true,
  });
}

function cbRenderPostList() {
  const listEl = $("cbPostList");
  if (!listEl) return;
  const q = ($("cbPostSearch")?.value || "").trim().toLowerCase();
  const kindFilter = cbState.postFilter || "all";

  const posts = S.posts
    .filter((p) => kindFilter === "all" || p.kind === kindFilter)
    .filter((p) => {
      if (!q) return true;
      return (p.title || "").toLowerCase().includes(q)
        || (p.body || "").toLowerCase().includes(q)
        || (p.authorName || "").toLowerCase().includes(q)
        || (p.type || "").toLowerCase().includes(q);
    })
    .sort((a, b) => b.createdAt - a.createdAt);

  if (!posts.length) {
    listEl.innerHTML = `<div class="card post muted">No matching BONC posts or articles found.</div>`;
    return;
  }

  listEl.innerHTML = posts.map((p) => {
    const txt = plainText(p.body, p.bodyFormat);
    const len = biteLength(txt);
    const fits = len <= LIMITS.max;
    const thumb = p.coverImage || defaultCoverFor(p);
    const title = p.title || txt.slice(0, 85) + (txt.length > 85 ? "…" : "");
    const cat = p.type || (p.kind === "article" ? "Article" : "Update");
    const isSelected = cbState.selectedPostId === p.id;
    return `<button type="button" class="cb-post-item ${isSelected ? "selected" : ""}" data-cb-pick-post="${esc(p.id)}" aria-pressed="${isSelected}">
      ${thumb ? `<img class="cb-post-thumb" src="${esc(thumb)}" alt="" loading="lazy">` : `<div class="cb-post-thumb cb-post-thumb-ph">📄</div>`}
      <div class="cb-post-meta">
        <div class="cb-post-badges">
          <span class="cb-kind-pill ${p.kind === "article" ? "article" : "post"}">${p.kind === "article" ? "Article" : "Quick BONC"}</span>
          <span class="cb-cat-label">${esc(cat)}</span>
        </div>
        <div class="cb-post-item-title">${esc(title)}</div>
        <div class="cb-post-item-author">${esc(p.authorName)} · ${esc(ago(p.createdAt))}</div>
        <div class="cb-post-len ${fits ? "fit" : "trim"}">${fits ? `✓ ${len.toLocaleString()} chars · fits in one Bite` : `✂ ${len.toLocaleString()} chars · AI summarises to ${LIMITS.max}`}</div>
      </div>
      <span class="cb-post-select-mark">${isSelected ? "✓" : ""}</span>
    </button>`;
  }).join("");

  cbUpdateSelectedPostBar();
}

function cbUpdateSelectedPostBar() {
  const bar = $("cbSelectedPostBar");
  if (!bar) return;
  const post = cbState.selectedPostId ? postById(cbState.selectedPostId) : null;
  bar.hidden = !post;
  if (post) {
    const txt = plainText(post.body, post.bodyFormat);
    $("cbSelectedPostTitle").textContent = post.title || txt.slice(0, 80);
    const thumb = post.coverImage || defaultCoverFor(post);
    if ($("cbSelectedPostThumb")) {
      $("cbSelectedPostThumb").hidden = !thumb;
      if (thumb) $("cbSelectedPostThumb").src = thumb;
    }
  }
}

function cbOpenPreviewModal() {
  const title = ($("cbTitle2").value || "").trim() || "Your Bite title";
  const summary = ($("cbSummary2").value || "").trim() || "Your summary will appear here.";
  const tagline = ($("cbTaglineInput").value || "").trim();
  const location = ($("cbLocation").value || "").trim();
  const keyPoints = cbState.keyPoints.map((s) => s.trim()).filter(Boolean);
  const modeLabel = cbState.mode === "own" ? "⚡ Original Bite" : "⚡ AI Bite";
  const rSec = ($("cbSummary2").value || "").trim() ? readTimeSec(summary) : 5;
  const useBlurBg = !!(cbState.photo && cbState.color === "blur");
  // The author's layout: own Key points (or else the summary's • lines) in a box at the start or end.
  const lay = cbState.layout || STANDARD_LAYOUT;
  const boxed = lay.KeyPoints !== "inline";
  const tagLine = cbSplitTagLine(summary);   // a last line of only #tags stays at the very end
  const split = splitSummary(tagLine.body);
  const points = keyPoints.length ? keyPoints : split.points;
  const inBox = boxed && points.length;
  const hasBlock = !!(lay.Style && lay.Style !== "standard" && cardBlockHTML(lay));
  let bodyText = hasBlock ? split.text
    : inBox ? (keyPoints.length ? tagLine.body : split.text)
    : keyPoints.length ? keyPoints.map((k) => "• " + k).join("\n") + "\n" + tagLine.body : tagLine.body;
  const tagsHtml = tagLine.tags.length ? `<div class="cbp-summary">${cbHighlightTags(tagLine.tags.join(" "))}</div>` : "";
  const cbBlock = cardBlockHTML(lay);
  const kpBox = !hasBlock && inBox ? `<div class="cbp-keypoints ckp ckp-${lay.KeyPoints}"><div class="cbp-keypoints-lbl">Key takeaways</div><ul>${points.map((k) => `<li>${esc(k)}</li>`).join("")}</ul></div>` : "";
  const place = cardSlots(lay, cbBlock ? `<div class="ckp-block">${cbBlock}</div>` : "", kpBox);
  if (place.takeawayLine) bodyText = [bodyText, place.takeawayLine].filter((x) => String(x || "").trim()).join("\n");
  const photo = cbState.photo ? `<div class="cimg-mid cbp-photo"><img src="${esc(cbState.photo)}" alt=""></div>` : "";

  const screen = $("cbPreviewScreen");
  screen.dataset.color = cbState.color === "blur" ? "dark" : cbState.color;
  screen.dataset.font = cbState.font;
  screen.innerHTML = `
    ${useBlurBg ? `<img class="cbp-bg-photo blurred" src="${esc(cbState.photo)}" alt=""><div class="cbp-bg-scrim"></div>` : ""}
    <div class="cbp-top">
      <button type="button" class="cbp-back" id="cbClosePreviewBtn" aria-label="Close preview">←</button>
      <div class="cbp-top-title">⚡ Preview</div>
      ${cbState.lastPayload ? `<button type="button" class="cbp-regen-btn" id="cbPreviewRegenBtn" title="Regenerate with AI">↻ Regenerate</button>` : ""}
      <span class="cbp-status-pill">Not posted yet</span>
    </div>
    <div class="cbp-body">
      ${place.slots.start}
      ${lay.Image === "top" ? photo : ""}
      ${lay.Tag ? cardTagHTML(lay) : `<span class="cbp-mode-pill">${modeLabel}</span>`}
      <div class="cbp-quote" aria-hidden="true"><svg width="26" height="20" viewBox="0 0 26 20" fill="currentColor"><path d="M10.5 0H2C.9 0 0 .9 0 2v8c0 1.1.9 2 2 2h4.2L4 20h4.5l3-8.2V2c0-1.1-.4-2-1-2zm14.5 0h-8.5c-1.1 0-2 .9-2 2v8c0 1.1.9 2 2 2h4.2L18.5 20H23l3-8.2V2c0-1.1-.4-2-1-2z"/></svg></div>
      <h2 class="cbp-title">${esc(title)}</h2>
      ${tagline ? `<div class="cbp-tagline">${esc(tagline)}</div>` : ""}
      <div class="cbp-author">
        <div class="cbp-av">${esc(initials(S.me.name))}</div>
        <div>
          <b>${esc(S.me.name)}</b>
          <small>${esc(S.me.role || "BONC Member")} · just now${location ? ` · 📍 ${esc(location)}` : ""}</small>
        </div>
      </div>
      ${lay.Image === "middle" ? photo : ""}
      ${place.slots.middle}
      <div class="cbp-summary">${cbHighlightTags(bodyText)}</div>
      ${place.slots.end}
      ${place.closing}
      ${tagsHtml}
      <div class="cbp-readtime"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>${rSec} sec read</div>
    </div>
    <div class="cbp-foot">
      <div class="cbp-foot-pills">
        <span class="cbp-stat-pill"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 21s-7.5-4.6-9.5-9.3C1.1 8.3 3.3 5 6.7 5c2 0 3.4 1.1 4.3 2.4h2C13.9 6.1 15.3 5 17.3 5c3.4 0 5.6 3.3 4.2 6.7C19.5 16.4 12 21 12 21z"/></svg> 0</span>
        <span class="cbp-stat-pill"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg> 0</span>
        <span class="cbp-stat-pill"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m17 1 4 4-4 4"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><path d="m7 23-4-4 4-4"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/></svg> 0</span>
        <span class="cbp-stat-pill ico-only"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 2 11 13"/><path d="m22 2-7 20-4-9-9-4 20-7z"/></svg></span>
        <span class="cbp-stat-pill ico-only"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 3h12v18l-6-4-6 4z"/></svg></span>
      </div>
      <span class="cbp-views">${ICON.eye} 0</span>
    </div>
  `;
  $("cbClosePreviewBtn").onclick = () => hide("cbPreviewModal");
  if ($("cbPreviewRegenBtn")) $("cbPreviewRegenBtn").onclick = cbRegenerateCurrent;
  show("cbPreviewModal");
}

function initCreateBiteTab() {
  if (!$("createBitePanel")) return;
  cbRenderFormatPick();
  cbRenderPostList();
  cbGoStep(1);

  $("cbBackBtn").onclick = () => {
    if (cbState.step === 2) cbGoStep(1);
    else setFeedTab("all");
  };
  $("cbChangeModeBtn").onclick = () => cbGoStep(1);
  $("cbWriteOwnBtn").onclick = () => {
    cbResetStep2Fields();
    cbState.mode = "own";
    cbGoStep(2);
    $("cbTitle2").focus();
  };

  $("cbBody").addEventListener("input", () => {
    const n = $("cbBody").value.trim().length;
    $("cbBodyCount").textContent = `${n.toLocaleString()} chars`;
  });
  $("cbBody").addEventListener("paste", (e) => {
    if ($("cbBodyFormat")?.value === "html") return;
    const pasted = (e.clipboardData || window.clipboardData)?.getData("text/plain") || "";
    const clean = stripHtml(pasted);
    if (clean !== pasted) {
      e.preventDefault();
      const ta = $("cbBody");
      const start = ta.selectionStart ?? ta.value.length;
      const end = ta.selectionEnd ?? ta.value.length;
      ta.value = ta.value.slice(0, start) + clean + ta.value.slice(end);
      ta.selectionStart = ta.selectionEnd = start + clean.length;
      ta.dispatchEvent(new Event("input"));
    }
  });

  $("cbFormatPick").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-cb-format]");
    if (!btn || cbState.busy) return;
    cbState.format = btn.dataset.cbFormat;
    cbRenderFormatPick();
  });
  $("cbFormatTicks").addEventListener("change", (e) => {
    const box = e.target.closest("[data-cb-tick]");
    if (!box) return;
    if (box.dataset.cbTick === "brief") cbState.addBrief = box.checked; else cbState.addTakeaway = box.checked;
  });

  $("cbClearBtn").onclick = () => {
    if (cbState.busy) return;
    cbState.selectedPostId = null;
    $("cbTitle").value = "";
    $("cbBody").value = "";
    $("cbContentId").value = "";
    $("cbIncludeFacts").value = "";
    $("cbBodyFormat").value = "auto";
    $("cbSourceType").value = "article";
    $("cbBody").dispatchEvent(new Event("input"));
    cbSetStatus("cbStep1Status", "", "");
    cbSetStatus("cbPostStatus", "", "");
    cbRenderPostList();
  };

  $("cbTitle").addEventListener("input", cbUpdateTitleHint);
  $("cbBody").addEventListener("input", cbUpdateTitleHint);   // fired when a post fills both

  $("cbSubmit").onclick = () => {
    const title = $("cbTitle").value.trim();
    const bodyText = $("cbBody").value.trim();
    if (!bodyText) {
      toast("Paste the article content first.");
      $("cbBody").focus();
      return;
    }
    const picked = cbState.selectedPostId ? postById(cbState.selectedPostId) : null;
    const payload = {
      Title: title,
      Body: bodyText,
      BodyFormat: $("cbBodyFormat").value || "auto",
      SourceType: $("cbSourceType").value || "article",
      Format: cbState.format,
      Advanced: !!$("cbAdvanced").checked,
      ...formatTicksPayload(cbState),
    };
    const cid = $("cbContentId").value.trim();
    if (cid) payload.ContentId = cid;
    const inc = ($("cbIncludeFacts").value || "").split("\n").map((s) => s.trim()).filter(Boolean).slice(0, 12);
    if (inc.length) payload.IncludeFacts = inc;
    cbRunAiCreate(payload, {
      mode: picked ? "post-ai" : "external-ai",
      sourcePost: picked,
      coverImage: picked ? (picked.coverImage || "") : "",
      statusTarget: "cbStep1Status",
    });
  };

  $("cbPostSearch").addEventListener("input", cbRenderPostList);
  $("cbPostFilters").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-post-filter]");
    if (!btn) return;
    cbState.postFilter = btn.dataset.postFilter;
    $("cbPostFilters").querySelectorAll(".cb-pill").forEach((x) => x.classList.toggle("active", x === btn));
    cbRenderPostList();
  });
  $("cbPostList").addEventListener("click", (e) => {
    const item = e.target.closest("[data-cb-pick-post]");
    if (!item || cbState.busy) return;
    const pid = item.dataset.cbPickPost;
    const deselect = cbState.selectedPostId === pid;
    cbState.selectedPostId = deselect ? null : pid;
    cbSetStatus("cbPostStatus", "", "");
    if (deselect) {
      $("cbTitle").value = "";
      $("cbBody").value = "";
      $("cbContentId").value = "";
      $("cbBodyFormat").value = "auto";
      $("cbSourceType").value = "article";
    } else {
      const post = postById(pid);
      if (post) {
        // Fill ALL fields from the selected article as clean plain text (no HTML tags)
        $("cbTitle").value = stripHtml(post.title || "");
        $("cbBody").value = stripHtml(post.body || "");
        $("cbBodyFormat").value = "text";
        $("cbSourceType").value = post.kind === "post" ? "post" : "article";
        $("cbContentId").value = post.id || "";
      }
    }
    $("cbBody").dispatchEvent(new Event("input"));
    cbRenderPostList();
  });
  $("cbClearSelectedPostBtn").onclick = () => {
    if (cbState.busy) return;
    $("cbClearBtn").click();
  };
  $("cbCreateFromPostBtn").onclick = () => {
    if (cbState.busy || !cbState.selectedPostId) return;
    const post = postById(cbState.selectedPostId);
    if (!post) return;
    const title = $("cbTitle").value.trim() || stripHtml(post.title || "");
    const bodyText = $("cbBody").value.trim() || stripHtml(post.body || "");
    cbRunAiCreate({
      Title: title,
      Body: bodyText,
      BodyFormat: $("cbBodyFormat").value || "text",
      SourceType: $("cbSourceType").value || (post.kind === "post" ? "post" : "article"),
      ContentId: $("cbContentId").value.trim() || post.id,
      Format: cbState.format,
      Advanced: !!$("cbAdvanced").checked,
      ...formatTicksPayload(cbState),
    }, { mode: "post-ai", sourcePost: post, coverImage: post.coverImage || "", statusTarget: "cbPostStatus" });
  };

  // Step 2 interactions
  $("cbSwatches").addEventListener("click", (e) => {
    const sw = e.target.closest("[data-color]");
    if (!sw) return;
    cbState.color = sw.dataset.color;
    cbUpdateCoverPreview();
  });

  $("cbFontPick").addEventListener("click", (e) => {
    const pill = e.target.closest("[data-font]");
    if (!pill) return;
    cbState.font = pill.dataset.font;
    $("cbFontPick").querySelectorAll(".cb-font-pill").forEach((b) => b.classList.toggle("active", b === pill));
    cbUpdateCoverPreview();
  });

  if ($("cbEditPhotoBtn")) {
    $("cbEditPhotoBtn").onclick = () => {
      $("cbPhotoUrlRow").hidden = !$("cbPhotoUrlRow").hidden;
      if (!$("cbPhotoUrlRow").hidden) {
        $("cbPhotoUrlInput").value = cbState.photo.startsWith("http") ? cbState.photo : "";
        $("cbPhotoUrlInput").focus();
      }
    };
  }
  $("cbAddPhotoBtn").onclick = () => {
    $("cbPhotoUrlRow").hidden = false;
    $("cbPhotoFile").click();
  };
  $("cbPhotoFile").onchange = (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (ev) => {
      compressImage(ev.target.result, (compressed) => {
        cbState.photo = compressed;
        cbState.photoFromPost = false;
        cbState.color = "blur";
        $("cbPhotoUrlRow").hidden = true;
        cbUpdateCoverPreview();
      });
    };
    reader.readAsDataURL(file);
  };
  $("cbApplyPhotoUrlBtn").onclick = () => {
    const url = ($("cbPhotoUrlInput").value || "").trim();
    if (!url) return;
    cbState.photo = url;
    cbState.photoFromPost = false;
    cbState.color = "blur";
    $("cbPhotoUrlRow").hidden = true;
    cbUpdateCoverPreview();
  };
  $("cbCancelPhotoUrlBtn").onclick = () => { $("cbPhotoUrlRow").hidden = true; };
  $("cbRemovePhotoBtn").onclick = () => {
    cbState.photo = "";
    cbState.photoFromPost = false;
    if (cbState.color === "blur") cbState.color = "blue";
    $("cbPhotoFile").value = "";
    cbUpdateCoverPreview();
  };

  $("cbAddTaglineBtn").onclick = () => {
    $("cbAddTaglineBtn").hidden = true;
    $("cbTaglineRow").hidden = false;
    $("cbTaglineInput").focus();
  };
  $("cbRemoveTaglineBtn").onclick = () => {
    $("cbTaglineInput").value = "";
    $("cbTaglineRow").hidden = true;
    $("cbAddTaglineBtn").hidden = false;
    cbUpdateCoverPreview();
  };
  $("cbTaglineInput").addEventListener("input", cbUpdateCoverPreview);

  $("cbAddKeyPointBtn").onclick = () => {
    if (cbState.keyPoints.length >= 3) return;
    cbState.keyPoints.push("");
    cbRenderKeyPoints();
    const inputs = $("cbKeyPointsList").querySelectorAll("input");
    if (inputs.length) inputs[inputs.length - 1].focus();
  };
  $("cbKeyPointsList").addEventListener("input", (e) => {
    const inp = e.target.closest("[data-kp-idx]");
    if (inp) cbState.keyPoints[+inp.dataset.kpIdx] = inp.value;
  });
  $("cbKeyPointsList").addEventListener("click", (e) => {
    const del = e.target.closest("[data-kp-del]");
    if (!del) return;
    cbState.keyPoints.splice(+del.dataset.kpDel, 1);
    cbRenderKeyPoints();
  });

  $("cbTitle2").addEventListener("input", cbUpdateStep2UI);
  $("cbSummary2").addEventListener("input", cbUpdateStep2UI);
  $("cbTranslateBtn").addEventListener("click", cbTranslateCurrent);
  $("cbUndoTranslateBtn").addEventListener("click", cbUndoTranslation);
  $("cbLanguage").addEventListener("change", () => {
    const v = $("cbLanguage").value;
    const l = langByCode(v);
    cbState.language = l ? { code: l.Code, name: l.Name } : { code: null, name: v || null };
    $("cbLangHint").textContent = v ? "set by you" : "pick the language you wrote in";
    $("cbTranslateTo").innerHTML = langOptionsHTML(null, { exclude: cbState.language.code });
    $("cbTranslateTo").value = cbState.language.code === "en" ? "hi" : "en";
  });
  $("cbInsertHashtagBtn").onclick = () => cbInsertIntoSummary("#");
  $("cbInsertMentionBtn").onclick = () => cbInsertIntoSummary("@");
  $("cbTerms").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-cb-term-tag]");
    if (!btn || btn.classList.contains("used")) return;
    cbInsertIntoSummary(btn.dataset.cbTermTag);
  });

  $("cbLayoutPick").addEventListener("click", (e) => {
    const next = layoutFromClick(e, cbState.layout);
    if (!next) return;
    cbState.layout = next; cbState.layoutPicked = true;
    cbRenderLayoutPick();
    if (!$("cbPreviewModal").hidden) cbOpenPreviewModal();
  });
  $("cbKeyPointsList").addEventListener("input", cbRenderLayoutPick);
  wireCardEditor($("cbCardEditor"), () => cbState, cbBite, cbRedrawCard,
    () => { if (!$("cbPreviewModal").hidden) cbOpenPreviewModal(); });
  $("cbOpenPreviewBtn").onclick = cbOpenPreviewModal;
  if ($("cbRegenBtn")) $("cbRegenBtn").onclick = cbRegenerateCurrent;
  $("cbPreviewModal").addEventListener("click", (e) => {
    if (e.target === $("cbPreviewModal")) hide("cbPreviewModal");
  });

  $("cbPostBiteBtn").onclick = async () => {
    const headline = $("cbTitle2").value.trim();
    const summary = $("cbSummary2").value.trim();
    const tagline = $("cbTaglineInput").value.trim();
    const location = $("cbLocation").value.trim();
    const keyPoints = cbState.keyPoints.map((s) => s.trim()).filter(Boolean);
    const hashtags = cbExtractHashtags(summary, cbState.result ? cbState.result.Hashtags : []);

    const btn = $("cbPostBiteBtn");
    btn.disabled = true;
    btn.textContent = "Posting Bite…";
    let d;
    try {
      const r = await fetch("/v1/bite/measure", {
        method: "POST",
        headers: headers(true),
        body: JSON.stringify({ Headline: headline, Summary: summary, Hashtags: hashtags }),
      });
      d = (await r.json()).Data;
    } catch { d = null; }
    btn.textContent = "⚡ Post Bite";
    if (!d || d.code || !d.Ok) {
      btn.disabled = false;
      const detail = d && d.Headline && d.Summary
        ? `Headline ${d.Headline.Length}/${d.Headline.Max}, Summary ${d.Summary.Length}/${d.Summary.Max}`
        : "Could not reach the Bite service.";
      cbSetStatus("cbStatus", `Could not post Bite: ${esc(detail)}`, "error");
      return;
    }

    btn.disabled = true;
    btn.textContent = stgOn() ? "Saving to the database…" : btn.textContent;
    const stg = await stgSaveIfOn(stgBiteBody({ headline, summary, hashtags, tagline, keyPoints, location }));
    btn.textContent = "⚡ Post Bite";
    if (stg.error) { btn.disabled = false; cbSetStatus("cbStatus", esc(stg.error), "error"); return; }
    const staging = stg.saved || null;

    const p = cbState.sourcePost;
    const old = p ? biteFor(p.id) : null;
    if (old) {
      const gone = await stgDeleteIfSaved(old);
      if (gone.error) toast(`New Bite saved, but the old one is still in the database. ${gone.error}`);
      old.status = "hidden";
    }
    const coverImage = cbState.photo || "";
    const gen = cbState.result ? {
      headline: cbState.result.Headline,
      summary: cbState.result.Summary,
      hashtags: cbState.result.Hashtags || [],
      model: cbState.result.Model,
      promptVersion: cbState.result.PromptVersion,
      format: cbState.result.Format || cbState.format,
      advanced: !!cbState.result.Advanced,
    } : null;

    const newBite = {
      id: "b-" + uid(),
      postId: p ? p.id : null,
      mine: true,
      sourceArticle: !p && cbState.sourceArticle ? cbState.sourceArticle : undefined,
      status: "published",
      authorName: S.me.name,
      authorRole: S.me.role,
      sourceType: p ? p.kind : "article",
      headline,
      summary,
      hashtags,
      tagline,
      keyPoints,
      location,
      language: cbState.language.code,
      languageName: cbState.language.name,
      cardColor: cbState.color,
      font: cbState.font,
      layout: layoutForSave(cbState.layout),
      createdAt: Date.now(),
      likes: old ? old.likes : 0,
      saves: old ? old.saves : 0,
      views: old ? old.views : 0,
      coverImage,
      format: (gen && gen.format) || cbState.format,
      advanced: !!(gen && gen.advanced),
      editedByAuthor: !gen || gen.headline !== headline || gen.summary !== summary,
      generated: gen,
      model: gen && gen.model,
      promptVersion: gen && gen.promptVersion,
      charCount: d.Summary.Length,
      dbBiteId: staging ? staging.BiteId : null,
    };
    S.bites.push(newBite);

    if (!Array.isArray(S.logs)) S.logs = [];
    S.logs.unshift({
      id: "log-" + uid(),
      biteId: newBite.id,
      postId: newBite.postId,
      postTitle: (p && (p.title || p.body.slice(0, 60))) || (cbState.sourceArticle && (cbState.sourceArticle.title || cbState.sourceArticle.body.slice(0, 60))) || headline,
      sourceType: newBite.sourceType,
      authorName: S.me.name,
      authorRole: S.me.role,
      createdAt: Date.now(),
      coverImage,
      headline,
      summary,
      hashtags,
      format: newBite.format,
      advanced: newBite.advanced,
      charCount: d.Summary.Length,
      headlineCharCount: d.Headline.Length,
      maxChars: LIMITS.max,
      headlineMaxChars: LIMITS.headline,
      status: "published",
      generationType: gen ? "AI Generated" : "Original / Manual",
      model: (gen && gen.model) || (lastServiceInfo && lastServiceInfo.model) || "BONC B&G AI",
      promptVersion: (gen && gen.promptVersion) || (lastServiceInfo && lastServiceInfo.prompt_version) || "1.0",
      timing: cbState.result && cbState.result.Timing,
      attempts: (cbState.result && cbState.result.Attempts) || 1,
      warnings: (cbState.result && cbState.result.Warnings) || [],
      likes: newBite.likes,
      saves: newBite.saves,
      views: newBite.views,
    });

    save();
    cbResetStep2Fields();
    $("cbClearBtn").click();
    cbGoStep(1);
    setFeedTab("bites");
    renderAll();
    renderAdmin();
    toast(staging ? `⚡ Bite posted and saved to the database (${staging.BiteId})` : "⚡ Your BONC Bite is live!");
  };
}

// ------------------------------------------------------------------ boot
function renderAll() {
  renderMe();
  renderBites();
  renderFeed();
}

initCreateBiteTab();
renderAll();
refreshService();
setInterval(refreshService, 5000);
syncEngagementStats();

// Check URL hash for direct deep linking (#admin or #home)
if (window.location.hash === "#admin") {
  showView("admin");
} else {
  showView("home");
}

// ---- Create a Bite: the WEB's window (index.html #webBiteModal). The app's is the Create BONC
// Bite tab (cbState). Next goes on in the Publish as BONC Bite editor (openBiteFlow). ----
const wbState = { tab: "pick", who: "ai", filter: "article", selected: null, format: DEFAULT_BITE_FORMAT,
                  addBrief: false, addTakeaway: false, photo: "" };
function openWebCreate() {
  show("webBiteModal");
  wbRender();
}
function wbRender() {
  const st = wbState, pick = st.tab === "pick", self = !pick && st.who === "self";
  $("wbPick").hidden = !pick; $("wbOwn").hidden = pick; $("wbAi").hidden = self;
  document.querySelectorAll("[data-wb-tab]").forEach((b) => { const on = b.dataset.wbTab === st.tab; b.classList.toggle("on", on); b.setAttribute("aria-selected", on); });
  document.querySelectorAll("[data-wb-who]").forEach((b) => { const on = b.dataset.wbWho === st.who; b.classList.toggle("on", on); b.setAttribute("aria-checked", on); });
  document.querySelectorAll("[data-wb-filter]").forEach((b) => b.classList.toggle("active", b.dataset.wbFilter === st.filter));
  $("wbFormats").innerHTML = BITE_FORMATS.map((f) => {
    const on = st.format === f.id;
    return `<button type="button" class="format-opt ${on ? "on" : ""}" role="radio" aria-checked="${on}" data-wb-format="${f.id}"
      title="${esc(f.hint)}">${formatIcon(f.shape)}<span>${esc(f.label)}<small>${esc(f.hint)}</small></span></button>`;
  }).join("");
  $("wbTicks").innerHTML = formatTicksHTML(st, "wb");
  wbRenderList();
  wbPreview();
}
function wbRenderList() {
  const q = ($("wbSearch").value || "").trim().toLowerCase();
  const posts = S.posts.filter((p) => p.kind === wbState.filter)
    .filter((p) => !q || (p.title || "").toLowerCase().includes(q) || (p.body || "").toLowerCase().includes(q))
    .sort((a, b) => b.createdAt - a.createdAt);
  $("wbList").innerHTML = posts.length ? posts.map((p) => {
    const txt = plainText(p.body, p.bodyFormat);
    const thumb = p.coverImage || defaultCoverFor(p);
    const on = wbState.selected === p.id;
    return `<button type="button" class="wb-item ${on ? "on" : ""}" data-wb-post="${esc(p.id)}" aria-pressed="${on}">
      ${thumb ? `<img src="${esc(thumb)}" alt="" loading="lazy">` : `<span class="wb-item-ph">📄</span>`}
      <span class="wb-item-meta"><b>${esc(p.title || txt.slice(0, 80))}</b><span>${esc(txt.slice(0, 180))}${txt.length > 180 ? "…" : ""}</span>
      <small>${esc(new Date(p.createdAt).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }))}</small></span></button>`;
  }).join("") : `<div class="muted wb-empty">Nothing here yet.</div>`;
}
function wbPreview() {
  const st = wbState, pick = st.tab === "pick", self = !pick && st.who === "self";
  $("wbTitleCount").textContent = `${$("wbTitle").value.length}/150`;
  $("wbBodyCount").textContent = `${$("wbBody").value.length.toLocaleString()}/10000`;
  const post = pick && st.selected ? postById(st.selected) : null;
  const title = post ? stripHtml(post.title || "") : $("wbTitle").value.trim();
  const text = post ? plainText(post.body, post.bodyFormat) : $("wbBody").value.trim();
  const img = post ? (post.coverImage || defaultCoverFor(post)) : st.photo;
  const name = (S.me && S.me.name) || "You";
  $("wbPrevName").textContent = name; $("wbPrevAv").textContent = initials(name);
  $("wbPrevTitle").textContent = title;
  $("wbPrevText").textContent = text ? (text.length > 320 ? text.slice(0, 320).trimEnd() + "…" : text)
    : title ? "" : pick ? "Pick an article or a Quick BONC: its title and text show up here." : "Your title and description show up here as you type.";
  $("wbPrevImg").hidden = !img;
  if (img) $("wbPrevImg").src = img; else $("wbPrevImg").removeAttribute("src");
  const order = isCardFormat(st.format) ? [st.addBrief && "brief", "block", st.addTakeaway && "takeaway"].filter(Boolean).join(" → ") : "";
  $("wbPrevFmt").innerHTML = self ? "✍️ Posted as you write it"
    : `⚡ AI writes a <b>${esc(formatLabel(st.format))}</b> Bite${order ? ` · ${esc(order)}` : ""}${$("wbAdvanced").checked ? " · Advanced" : ""}`;
  $("wbNext").disabled = pick ? !st.selected : !($("wbBody").value.trim() || (self && title));
}
function wbOwnPost() {
  const name = (S.me && S.me.name) || "You";
  return { id: "w-" + uid(), kind: "article", mine: true, authorName: name, authorRole: S.me && S.me.role,
           coverImage: wbState.photo || "", title: $("wbTitle").value.trim(), body: $("wbBody").value.trim(),
           bodyFormat: "text", createdAt: Date.now(), likes: 0 };
}
(function wireWebCreate() {
  if (!$("webBiteModal")) return;
  $("wbClose").onclick = () => hide("webBiteModal");
  $("wbTabs").addEventListener("click", (e) => { const b = e.target.closest("[data-wb-tab]"); if (b) { wbState.tab = b.dataset.wbTab; wbRender(); } });
  $("wbWho").addEventListener("click", (e) => { const b = e.target.closest("[data-wb-who]"); if (b) { wbState.who = b.dataset.wbWho; wbRender(); } });
  $("wbFilters").addEventListener("click", (e) => { const b = e.target.closest("[data-wb-filter]"); if (b) { wbState.filter = b.dataset.wbFilter; wbState.selected = null; wbRender(); } });
  $("wbSearch").addEventListener("input", wbRenderList);
  $("wbList").addEventListener("click", (e) => {
    const b = e.target.closest("[data-wb-post]"); if (!b) return;
    wbState.selected = wbState.selected === b.dataset.wbPost ? null : b.dataset.wbPost;
    wbRenderList(); wbPreview();
  });
  $("wbTitle").addEventListener("input", wbPreview);
  $("wbBody").addEventListener("input", wbPreview);
  $("wbAdvanced").addEventListener("change", wbPreview);
  $("wbFormats").addEventListener("click", (e) => { const b = e.target.closest("[data-wb-format]"); if (b) { wbState.format = b.dataset.wbFormat; wbRender(); } });
  $("wbTicks").addEventListener("change", (e) => {
    const box = e.target.closest("[data-wb-tick]"); if (!box) return;
    if (box.dataset.wbTick === "brief") wbState.addBrief = box.checked; else wbState.addTakeaway = box.checked;
    wbPreview();
  });
  $("wbPhotoBtn").onclick = () => $("wbPhotoFile").click();
  $("wbPhotoFile").addEventListener("change", () => {
    const f = $("wbPhotoFile").files && $("wbPhotoFile").files[0]; if (!f) return;
    const rd = new FileReader();
    rd.onload = () => { wbState.photo = String(rd.result || ""); wbShowPhoto(); };
    rd.readAsDataURL(f);
  });
  $("wbPhotoRemove").onclick = () => { wbState.photo = ""; $("wbPhotoFile").value = ""; wbShowPhoto(); };
  $("wbNext").onclick = () => {
    const st = wbState;
    const opts = { format: st.format, advanced: $("wbAdvanced").checked, addBrief: st.addBrief, addTakeaway: st.addTakeaway };
    if (st.tab === "pick") {
      const post = postById(st.selected); if (!post) return;
      hide("webBiteModal"); return openBiteFlow(post, opts);
    }
    hide("webBiteModal");
    openBiteFlow(wbOwnPost(), st.who === "self" ? { own: true } : opts);
  };
})();
function wbShowPhoto() {
  $("wbPhotoOn").hidden = !wbState.photo; $("wbPhotoBtn").hidden = !!wbState.photo;
  if (wbState.photo) $("wbPhotoImg").src = wbState.photo;
  wbPreview();
}
if ($("topCreateBiteBtn") && $("webBiteModal")) $("topCreateBiteBtn").onclick = openWebCreate;
