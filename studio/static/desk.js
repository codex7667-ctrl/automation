"use strict";
const $ = (s) => document.querySelector(s);
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const url = (v) => (/^https?:\/\//i.test(String(v)) ? esc(v) : "#");
const labels = {
  discover: "Topic desk",
  production: "Production",
  library: "Video library",
  models: "Models",
  channels: "Channels",
};
let S,
  route = "",
  filter = "All topics",
  sort = "score",
  basis = "video",
  page = 0,
  editing = null,
  busy = false,
  signature = "",
  fetching = false;
const count = (n) =>
  n == null
    ? "—"
    : Intl.NumberFormat(undefined, {
        notation: "compact",
        maximumFractionDigits: 1,
      }).format(n);
const duration = (n) =>
  n == null
    ? ""
    : Math.floor(n / 60) + ":" + String(Math.floor(n % 60)).padStart(2, "0");
const when = (t) =>
  t
    ? new Date(t).toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      })
    : "Awaiting first refresh";
const section = (title, sub, action = "") =>
  '<div class="head"><div><h1>' +
  esc(title) +
  "</h1><p>" +
  esc(sub) +
  "</p></div>" +
  action +
  "</div>";
const btn = (text, action, id = "", style = "") =>
  '<button type="button" class="btn ' +
  style +
  '" data-action="' +
  action +
  '" data-id="' +
  esc(id) +
  '">' +
  esc(text) +
  "</button>";
const badge = (s, dim = false) =>
  '<span class="badge ' + (dim ? "dim" : "") + '">' + esc(s) + "</span>";
function note(text) {
  $("#notice").textContent = text;
  $("#notice").hidden = !text;
}
async function api(path, data) {
  let r = await fetch("/api/" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Studio-Token": S.csrf },
    body: JSON.stringify(data),
  });
  let res = await r.json().catch(() => ({}));
  if (!r.ok)
    throw Error(
      res.error ||
        "The studio could not complete the request. Reload if your session expired.",
    );
  return res;
}
let activity = null;
let liveFeed = false;
let workspaceOnline = false;
let serverTime = 0;
let receivedAt = 0;

async function readActivity() {
  try {
    const response = await fetch('/static/build-activity.json', {
      cache: 'no-store', signal: AbortSignal.timeout(7500),
    });
    if (!response.ok) throw Error();
    const report = await response.json();
    if (!Number.isFinite(report.checked) || !report.jobs) throw Error();
    activity = report;
    serverTime = Date.parse(response.headers.get('Date')) / 1000 || Date.now() / 1000;
    receivedAt = performance.now();
    liveFeed = true;
  } catch {
    liveFeed = false;
  }
}
function clockTime(seconds) {
  return new Date(seconds * 1000).toLocaleTimeString(undefined, {
    hour: '2-digit', minute: '2-digit', second: '2-digit',
  });
}
function workerSignal(j) {
  if (j.status !== "running" && j.status !== "queued") return "";
  if (!workspaceOnline) return "Connection lost";
  const now = serverTime + (performance.now() - receivedAt) / 1000;
  if (!liveFeed || !activity || now - activity.checked > 20) return "Live check unavailable";
  const record = activity.jobs[j.id];
  if (record?.status !== j.status || record.stage !== j.stage) return "Checking worker";
  return {
    stopped: "Worker stopped",
    unassigned: "No worker on this build",
    unconfirmed: "Worker status unknown",
  }[record.state] || "";
}

function jobActivity(j, signal) {
  const record = activity?.jobs[j.id];
  const active = j.status === "running" || j.status === "queued";
  if (!active && !record) return "";
  const point = record?.checkpoint;
  let label = j.stage, detail = "", tone = "quiet";
  if (signal) {
    label = signal;
    tone = "warn";
    detail = {
      "Connection lost": "Reconnecting to the Codespace. Showing the last report.",
      "Worker stopped": "The studio worker is no longer running.",
      "No worker on this build": "The studio worker is no longer holding this episode.",
    }[signal] || "Waiting for a fresh worker check.";
  } else if (j.status === "queued") {
    label = "In queue";
    detail = "Waiting for the worker to pick up this build.";
  } else if (j.status === "running") {
    label = "Worker present";
    tone = "live";
    detail = j.stage;
    if (j.stage === "Writing" && point && point.scenes < point.total) {
      detail = point.planned ? "Writing scene " + (point.scenes + 1) + " of " + point.total : "Planning the story";
      if (record.state === "model") detail += " · Waiting for the local model to reply";
    }
    const idleMinutes = Math.floor((activity.checked - Math.max(j.updated, point?.at || 0)) / 60);
    if (idleMinutes >= 2) detail += " · No new checkpoint or stage for " + idleMinutes + " min";
  }
  const cpu = !signal && active && record?.state === "model" && record.local_cpu;
  const usage = cpu ? '<small class="cpu-sample">Local model used ' + esc(cpu.used.toFixed(1)) + ' CPU seconds in the last ' + esc(cpu.window) + ' seconds</small>' : '';
  const check = activity?.checked && active ? '<small>Last check ' + esc(clockTime(activity.checked)) + '</small>' : '';
  const events = (record?.events || []).slice(-4).reverse().map(([at, text]) =>
    '<li><time datetime="' + new Date(at * 1000).toISOString() + '">' + esc(clockTime(at)) + '</time><span>' + esc(text) + '</span></li>'
  ).join('');
  return '<section class="build-activity" aria-label="Build activity"><div class="activity-top"><h4>Build activity</h4>' + check + '</div>' +
    '<p class="worker-signal ' + tone + '"><i aria-hidden="true"></i><strong>' + esc(label) + '</strong></p>' +
    (detail ? '<p class="work-detail">' + esc(detail) + '</p>' : '') + usage +
    (point ? '<small>Last checkpoint ' + esc(when(point.at * 1000)) + '</small>' : '') +
    (events ? '<ul class="build-log" aria-label="Recent build events">' + events + '</ul>' : '') + '</section>';
}
async function load(force = false) {
  if (fetching) return;
  fetching = true;
  try {
    const [r] = await Promise.all([
      fetch("/api/state", { cache: "no-store", signal: AbortSignal.timeout(12000) }),
      location.hash === "#production" ? readActivity() : Promise.resolve(),
    ]);
    if (!r.ok) throw Error();
    S = await r.json();
    workspaceOnline = true;
    $("#health").innerHTML = '<span class="dot"></span> Workspace online';
    render(force);
  } catch {
    $("#health").textContent = "Reconnecting…";
    workspaceOnline = false;
    if (!S) note("Waiting for the Codespace connection.");
    else if (route === "production") render(false);
  } finally {
    fetching = false;
  }
}
function revenue(t) {
  return (
    S.revenue.rows.find((r) => r.category === t.category && r.format === basis)
      ?.rpm ?? null
  );
}
function discover() {
  const featured = S.topics.find((t) => t.article === "Taj Mahal");
  let list = S.topics.filter(
    (t) => filter === "All topics" || t.category === filter,
  );
  list.sort((a, b) =>
    sort === "rpm"
      ? (revenue(b) ?? -1) - (revenue(a) ?? -1) || b.score - a.score
      : sort === "views"
        ? (b.views ?? -1) - (a.views ?? -1)
        : b.score - a.score,
  );
  page = Math.max(0, Math.min(page, Math.ceil(list.length / 8) - 1));
  const start = page * 8;
  let h = section(
    "Topic desk",
    "Find a story and choose how to tell it.",
    btn(S.scanning ? "Refreshing…" : "↻  Refresh topics", "refresh"),
  );
  if (featured)
    h +=
      '<article class="hero"><div class="hero-copy"><span class="kicker">Featured research · Culture</span><h2>' +
      esc(featured.title) +
      "</h2>" +
      btn("Plan this video  →", "plan", featured.id, "warm") +
      '</div><div class="featurepic"><img src="/static/taj-mahal.webp" alt="The Taj Mahal reflected in its garden pool"><button type="button" class="photo" data-action="credit">Photo credit</button></div></article>';
  h +=
    '<div class="section-title"><h2>Research board</h2><div class="controls"><label class="micro">Rank by <select id="sort"><option value="score">Topic opportunity</option><option value="views">7-day readership</option><option value="rpm">My channel RPM</option></select></label><select id="basis" aria-label="Format for measured RPM"><option value="video">Video RPM</option><option value="short">Shorts RPM</option></select></div></div><div class="filters">' +
    ["All topics", ...S.categories]
      .map(
        (c) =>
          '<button class="chip ' +
          (filter === c ? "on" : "") +
          '" aria-pressed="' +
          (filter === c) +
          '" data-action="filter" data-id="' +
          esc(c) +
          '">' +
          esc(c) +
          "</button>",
      )
      .join("") +
    "</div>";
  h +=
    '<div class="panel"><div class="topic headrow"><span>Story & source</span><span>Opportunity</span><span>My RPM</span><span></span></div>' +
    list
      .slice(start, start + 8)
      .map(
        (t) =>
          '<div class="topic"><div><span class="tag">' +
          esc(t.category) +
          "</span><h3>" +
          esc(t.title) +
          '</h3><div class="micro"><a target="_blank" rel="noopener" href="' +
          url(t.url) +
          '">' +
          esc(t.source) +
          " ↗</a> · " +
          esc(
            t.published ||
              (t.views == null
                ? "Readership unavailable"
                : count(t.views) + " reads / 7d"),
          ) +
          " · " +
          esc(t.fit.join(" / ")) +
          '</div></div><div class="score data">' +
          t.score +
          '<div class="meter"><i style="width:' +
          t.score +
          '%"></i></div></div><small class="data">' +
          (revenue(t) == null ? "—" : "$" + revenue(t).toFixed(2)) +
          '</small><button class="circle" data-action="plan" data-id="' +
          esc(t.id) +
          '" aria-label="Plan ' +
          esc(t.title) +
          '">→</button></div>',
      )
      .join("") +
    (list.length
      ? ""
      : '<div class="empty">No source-backed topics available in this category yet. Refresh to check the sources.</div>') +
    "</div>";
  h +=
    '<div class="footrow"><small>' +
    list.length +
    " topics · Updated " +
    esc(when(S.updated)) +
    '</small><div class="controls">' +
    (page ? btn("Previous", "prev") : "") +
    (start + 8 < list.length ? btn("More topics →", "next") : "") +
    '</div></div><details><summary>How topics are ranked</summary><p class="muted">The score combines article freshness, source depth, advertiser-relevant themes and available Wikipedia readership over seven days. My RPM uses your connected channel’s reported revenue and views for this niche and format. A dash means there is no measurement yet.</p></details>';
  if (S.warnings.length)
    h += '<p class="warn">' + esc(S.warnings.join(" · ")) + "</p>";
  return h;
}
function statusLine(e) {
  if (e.state === "Rendering")
    return (
      e.scenes +
      " scenes written · " +
      e.rendered_scenes +
      " picture segments started"
    );
  if (e.state === "Ready")
    return (duration(e.duration) || "") + " · " + e.format;
  return e.scenes + " of " + e.total + " scenes written";
}
function production() {
  let h = section(
    "Production",
    "Follow each build from script to finished film.",
  );
  const rows = S.jobs.map((j) => {
    let e = S.episodes.find((i) => i.id === j.episode);
    const signal = workerSignal(j);
    return (
      '<article class="line"><div class="split"><h3>' +
      esc(e?.title || j.episode) +
      "</h3>" +
      badge(signal || j.stage, j.status === "failed" || Boolean(signal)) +
      "</div><small>" +
      esc(
        j.kind === "upload"
          ? "Channel upload"
          : e
            ? statusLine(e)
            : "Waiting for worker",
      ) +
      " · " +
      "Queued " + esc(when(j.created * 1000)) +
      "</small>" +
      (j.status === "running" && e
        ? '<progress value="' +
          (j.stage.startsWith("Rendering") ? e.rendered_scenes : e.scenes) +
          '" max="' +
          e.total +
          '"></progress>'
        : "") +
      jobActivity(j, signal) +
      (j.error ? '<p class="warn">' + esc(j.error) + "</p>" : "") +
      (j.status === "failed"
        ? btn("Retry from checkpoint", "retry", j.id)
        : j.status === "done" && e?.state === "Ready"
          ? btn("Watch video", "watch", e.id)
          : "") +
      "</article>"
    );
  });
  const separate = S.episodes.filter(
    (e) =>
      !S.jobs.some((j) => j.episode === e.id) &&
      ["Writing", "Rendering", "Saved draft"].includes(e.state),
  );
  return (
    h +
    '<div class="stack">' +
    (rows.join("") ||
      '<div class="empty panel">Your build queue is empty. <a href="#discover">Choose a topic</a> to start a Short or video.</div>') +
    "</div>" +
    (separate.length
      ? '<div class="section-title"><h2>Other saved productions</h2></div><div class="stack">' +
        separate
          .map(
            (e) =>
              '<div class="line"><div class="split"><b>' +
              esc(e.title) +
              "</b>" +
              badge(e.state, true) +
              "</div><small>" +
              esc(statusLine(e)) +
              "</small></div>",
          )
          .join("") +
        "</div>"
      : "")
  );
}
function library() {
  let eps = S.episodes.filter((e) => e.state === "Ready");
  return (
    section(
      "Video library",
      eps.length + " finished videos in your Codespace.",
    ) +
    '<div class="cards">' +
    eps
      .map(
        (e) =>
          '<article class="card">' +
          (e.cover
            ? '<img loading="lazy" class="cover" src="/media/' +
              esc(e.id) +
              '/cover.jpg" alt="">'
            : "") +
          '<div class="meta"><span class="tag">' +
          esc(e.format) +
          "</span><small>" +
          duration(e.duration) +
          "</small></div><h3>" +
          esc(e.title) +
          '</h3><div class="controls">' +
          btn("▶ Watch", "watch", e.id) +
          btn("Upload", "upload", e.id) +
          "</div></article>",
      )
      .join("") +
    (eps.length ? "" : '<p class="empty">Completed builds appear here.</p>') +
    "</div>"
  );
}
function models() {
  return (
    section(
      "Models",
      "Writers share each episode’s source, outline and saved scenes.",
    ) +
    '<div class="section-title"><h2>Writing order</h2></div><div class="stack">' +
    (S.models
      .filter((m) => m.role === "Writer")
      .map(
        (m, i) =>
          '<div class="line"><div class="split"><div><span class="tag">' +
          (i ? "Fallback " + i : "First choice") +
          " · " +
          esc(m.provider) +
          "</span><h3>" +
          esc(m.name) +
          "</h3></div>" +
          badge(m.state, m.state !== "Ready") +
          "</div>" +
          (m.state === "Cooling down"
            ? "<small>Eligible again " + esc(when(m.resume * 1000)) + "</small>"
            : "") +
          "</div>",
      )
      .join("") ||
      '<div class="empty panel">No writer is available. Start Ollama or configure a provider key.</div>') +
    '</div><div class="section-title"><h2>Picture & sound</h2></div><div class="cards">' +
    S.models
      .filter((m) => m.role !== "Writer")
      .map(
        (m) =>
          '<div class="card"><span class="tag">' +
          esc(m.role) +
          "</span><h3>" +
          esc(m.name) +
          "</h3>" +
          badge(m.state) +
          "</div>",
      )
      .join("") +
    '</div><details><summary>Configure writers</summary><p class="muted">The studio detects local Ollama models. Set STUDIO_OLLAMA_MODELS to choose their order. Add GEMINI_API_KEY or GROQ_API_KEY as Codespaces secrets for additional writers, then restart the Codespace. A configured cloud key is checked when a job uses it.</p></details>'
  );
}

function pubOptions(prefs) {
  return (
    '<div class="formrow"><strong>Upload destinations</strong><div class="checks">' +
    ["youtube", "facebook"]
      .map(
        (k) =>
          '<label><input class="target" type="checkbox" value="' +
          k +
          '" ' +
          (S.channels[k].connected ? "" : "disabled") +
          " " +
          (S.channels[k].connected && prefs.targets.includes(k)
            ? "checked"
            : "") +
          "> " +
          (k === "youtube" ? "YouTube" : "Facebook Page") +
          "</label>",
      )
      .join("") +
    '</div><small>Connect accounts in Channels. Leave both unchecked to keep the video in your library.</small></div><div class="formrow"><label>Visibility <select class="privacy"><option value="private">Private on YouTube / unpublished on Facebook</option><option value="public" ' +
    (prefs.public ? "selected" : "") +
    '>Public</option></select></label><label><input class="kids" type="checkbox" ' +
    (prefs.kids ? "checked" : "") +
    "> Made for kids on YouTube</label></div>"
  );
}
function options(el) {
  return {
    targets: Array.from(el.querySelectorAll(".target:checked"), (i) => i.value),
    public: el.querySelector(".privacy").value === "public",
    kids: el.querySelector(".kids").checked,
  };
}
function channelsView() {
  let h = section(
    "Channels",
    "Connect your accounts and choose what happens after a build.",
  );
  h +=
    '<div class="cards">' +
    ["youtube", "facebook"]
      .map((k) => {
        let a = S.channels[k];
        let yt = k === "youtube";
        return (
          '<article class="card"><div class="split"><h2>' +
          (yt ? "YouTube" : "Facebook Page") +
          "</h2>" +
          badge(a.connected ? "Authorized" : "Disconnected", !a.connected) +
          '</div><p class="sub">' +
          esc(
            a.connected
              ? a.name
              : yt
                ? "Upload Shorts and full videos to your channel."
                : "Upload Reels and full videos to your Page.",
          ) +
          "</p>" +
          (yt
            ? '<label class="muted"><input type="checkbox" id="earn"> Include measured revenue analytics</label>'
            : "") +
          '<div class="formrow">' +
          btn(
            a.connected
              ? "Reconnect account"
              : a.configured
                ? "Connect account"
                : "Set up connection",
            a.configured ? "connect" : "setup",
            k,
            "primary",
          ) +
          '</div><details id="setup-' +
          k +
          '"><summary>Connection settings</summary><p class="muted">' +
          (yt
            ? "Create a Google Web application OAuth client and enable YouTube Data API v3 and YouTube Analytics API. Add the client JSON as YOUTUBE_CLIENT_JSON."
            : "Add FB_APP_ID and FB_APP_SECRET for your Meta app. Enable Facebook Login with pages_show_list, pages_read_engagement and pages_manage_posts. Choose your Page after authorization.") +
          '</p><p class="muted">Register this callback with the provider.</p><code>' +
          esc(a.callback) +
          '</code><p><a target="_blank" rel="noopener" href="https://github.com/settings/codespaces">Codespaces secrets ↗</a> · <a target="_blank" rel="noopener" href="' +
          (yt
            ? "https://console.cloud.google.com/apis/credentials"
            : "https://developers.facebook.com/apps/") +
          '">Provider console ↗</a></p><small>After changing Codespaces secrets, restart the Codespace.</small></details></article>'
        );
      })
      .join("") +
    "</div>";
  if (S.pages.length)
    h +=
      '<div class="line"><h3>Choose your Facebook Page</h3><select id="pagechoice">' +
      S.pages
        .map(
          (p) =>
            '<option value="' + esc(p.id) + '">' + esc(p.name) + "</option>",
        )
        .join("") +
      "</select> " +
      btn("Use this Page", "choose-page") +
      "</div>";
  h +=
    '<div class="section-title"><h2>Automatic uploads</h2></div><div class="card" id="defaults"><p>Apply these defaults to new builds. You can change them for each video before queuing it.</p>' +
    pubOptions(S.preferences) +
    btn("Save upload defaults", "save-defaults", "", "primary") +
    '</div><div class="section-title"><h2>Channel RPM</h2>' +
    btn("Sync revenue", "sync") +
    '</div><div class="card"><p class="muted">USD per 1,000 video views or 1,000 engaged Shorts views. Uses YouTube revenue data for videos made in this workspace over 28 complete days.</p>' +
    (S.revenue.rows.length
      ? S.revenue.rows
          .map(
            (r) =>
              "<p>" +
              esc(r.category) +
              " · " +
              esc(r.format) +
              " <b>$" +
              r.rpm.toFixed(2) +
              "</b> · " +
              count(r.views) +
              " views</p>",
          )
          .join("")
      : "<small>No measured RPM available. Enable revenue analytics when connecting YouTube, then sync after videos have earned views.</small>") +
    "</div>";
  return h;
}
function render(force) {
  let dest = location.hash.slice(1);
  if (!labels[dest]) dest = "discover";
  const changed = dest !== route;
  route = dest;
  const data =
    route === "discover"
      ? [
          S.topics,
          S.updated,
          S.scanning,
          S.warnings,
          S.revenue,
          filter,
          sort,
          basis,
          page,
        ]
      : route === "production"
        ? [S.jobs, S.episodes, activity?.checked, liveFeed, workspaceOnline, Math.floor(performance.now() / 5000)]
        : route === "library"
          ? S.episodes
          : route === "models"
            ? S.models
            : [S.channels, S.preferences, S.pages, S.revenue];
  const sig = route + JSON.stringify(data);
  if (!force && !changed && sig === signature) return;
  signature = sig;
  $("#place").textContent = labels[route];
  document.title = labels[route] + " · Small Sky Studio";
  document.querySelectorAll("[data-nav]").forEach((a) => {
    a.classList.toggle("active", a.dataset.nav === route);
    if (a.dataset.nav === route) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  let n = S.jobs.filter((j) => ["queued", "running"].includes(j.status)).length;
  $("#navcount").textContent = n || "";
  $("#view").innerHTML = {
    discover,
    production,
    library,
    models,
    channels: channelsView,
  }[route]();
  if (route === "discover") {
    $("#sort").value = sort;
    $("#basis").value = basis;
  }
  if (changed) {
    window.scrollTo(0, 0);
    note("");
  }
}
function modal(html) {
  $("#modal").innerHTML = html;
  let d = $("#dialog");
  if (!d.open) d.showModal();
}
function closeModal() {
  $("#dialog").close();
  $("#modal").innerHTML = "";
  editing = null;
}
function spokenNames(value) {
  const entries = value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean).map((line) => {
    const parts = line.split("=").map((part) => part.trim());
    if (parts.length !== 2 || !parts[0] || !parts[1]) throw new Error("Enter each name as name = spoken spelling.");
    return parts;
  });
  return Object.fromEntries(entries);
}
function showPlan(id) {
  const t = S.topics.find((t) => t.id === id);
  if (!t) return;
  editing = { id, mode: "build" };
  modal(
    '<span class="tag">' +
      esc(t.category) +
      "</span><h2>" +
      esc(t.title) +
      '</h2><div class="micro"><a href="' +
      url(t.url) +
      '" target="_blank" rel="noopener">Research source ↗</a> · ' +
      esc(t.fit.join(" / ")) +
      '</div><div class="formrow"><strong>Video format</strong><select id="format"><option value="short">Short · vertical 9:16</option><option value="video">Video · widescreen 16:9</option></select></div><div class="formrow"><strong>Story length</strong><select id="length"></select><small id="timing"></small></div>' +
      '<div class="formrow"><label for="script-mode"><strong>Script</strong></label><select id="script-mode"><option value="writer">Write with connected models</option><option value="notes">Use source notes (faster on CPU)</option></select></div>' +
      '<div class="formrow"><label for="art-mode"><strong>Illustrations</strong></label><select id="art-mode"><option value="drawn">Drawn documentary panels (CPU)</option><option value="ai">AI-painted panels (slower)</option></select></div>' +
      '<div class="formrow"><label for="narrator"><strong>Narrator</strong></label><select id="narrator"><option value="">Channel voice</option><option value="M1">Voice M1</option><option value="F1">Voice F1</option></select></div>' +
      '<details><summary>Pronunciation guide</summary><div class="formrow"><label for="spoken-names">One name = spoken spelling per line</label><textarea id="spoken-names" rows="2" placeholder="Vijayanagara = Vijaya Nagara"></textarea></div></details>' +
      pubOptions(S.preferences) +
      '<p id="feedback" class="warn" role="status"></p><div class="actions">' +
      btn("Cancel", "close") +
      btn("Queue build →", "build", "", "primary") +
      "</div>",
  );
  lengths();
}
function lengths() {
  const short = $("#format").value === "short";
  $("#length").innerHTML = (short ? [4] : [12, 24, 40, 60])
    .map(
      (n) =>
        "<option " +
        (!short && n === 40 ? "selected" : "") +
        ' value="' +
        n +
        '">' +
        n +
        " illustrated scenes</option>",
    )
    .join("");
  $("#timing").textContent = short
    ? "Four short narration passages with vertical framing."
    : "The voiceover determines running time. More scenes take longer to render.";
}
function upload(id) {
  let e = S.episodes.find((x) => x.id === id);
  editing = { id, mode: "upload" };
  modal(
    '<span class="tag">Channel upload</span><h2>' +
      esc(e.title) +
      "</h2>" +
      pubOptions(S.preferences) +
      '<p id="feedback" class="warn" role="status"></p><div class="actions">' +
      btn("Cancel", "close") +
      btn("Queue upload", "send", "", "primary") +
      "</div>",
  );
}
function watch(id) {
  let e = S.episodes.find((x) => x.id === id);
  modal(
    '<span class="tag">' +
      esc(e.format) +
      " · " +
      duration(e.duration) +
      "</span><h2>" +
      esc(e.title) +
      '</h2><video controls playsinline preload="metadata" poster="/media/' +
      esc(id) +
      '/cover.jpg" src="/media/' +
      esc(id) +
      '/video.mp4"></video><div class="actions"><a class="btn" href="/media/' +
      esc(id) +
      '/video.mp4?download=1">Download MP4</a>' +
      btn("Close", "close") +
      "</div>",
  );
}
async function act(a, id, el) {
  if (a === "credit") {
    modal('<h2>Photograph credit</h2><p>Taj Mahal, Agra, India. Photograph by Yann, edited by King of Hearts and Jbarta. Resized and converted to WebP for the studio.</p><p><a href="https://commons.wikimedia.org/wiki/File:Taj_Mahal,_Agra,_India_edit3.jpg" target="_blank" rel="noopener">Original photograph ↗</a> · <a href="https://creativecommons.org/licenses/by-sa/3.0/" target="_blank" rel="noopener">CC BY-SA 3.0 ↗</a></p><div class="actions">'+btn('Close','close')+'</div>');
    return;
  }
  if (a === "close") {
    closeModal();
    return;
  }
  if (a === "filter") {
    filter = id;
    page = 0;
    render(true);
    return;
  }
  if (a === "prev" || a === "next") {
    page += a === "next" ? 1 : -1;
    render(true);
    return;
  }
  if (a === "plan") {
    showPlan(id);
    return;
  }
  if (a === "watch") {
    watch(id);
    return;
  }
  if (a === "upload") {
    upload(id);
    return;
  }
  if (a === "setup") {
    const details = $("#setup-" + id);
    details.open = true;
    details.scrollIntoView({ block: "nearest" });
    return;
  }
  if (busy) return;
  busy = true;
  el.disabled = true;
  try {
    if (a === "refresh") {
      await api("discover", {});
      note("Refreshing source research…");
    } else if (a === "connect") {
      let r = await api("connect/" + id, {
        revenue: $("#earn")?.checked || false,
      });
      location.assign(r.url);
      return;
    } else if (a === "choose-page") {
      await api("page", { page: $("#pagechoice").value });
      note("Facebook Page connected.");
    } else if (a === "save-defaults") {
      await api("preferences", options($("#defaults")));
      note("Upload defaults saved.");
    } else if (a === "sync") {
      await api("revenue", {});
      note("Revenue sync complete.");
    } else if (a === "retry") {
      await api("retry", { job: id });
      note("");
    } else if (a === "build" || a === "send") {
      let p = options($("#modal"));
      if (a === "build")
        await api("build", {
          ...p,
          topic: editing.id,
          format: $("#format").value,
          scenes: Number($("#length").value),
          source_notes: $("#script-mode").value === "notes",
          voice: $("#narrator").value || null,
          art_mode: $("#art-mode").value,
          pronunciations: spokenNames($("#spoken-names").value),
        });
      else await api("publish", { ...p, episode: editing.id });
      closeModal();
      location.hash = "production";
    }
    await load(true);
  } catch (e) {
    if ($("#dialog").open && $("#feedback"))
      $("#feedback").textContent = e.message;
    else note(e.message);
  } finally {
    busy = false;
    el.disabled = false;
  }
}
document.addEventListener("click", (e) => {
  let el = e.target.closest("[data-action]");
  if (el) act(el.dataset.action, el.dataset.id, el);
});
document.addEventListener("change", (e) => {
  if (e.target.id === "format") lengths();
  if (e.target.id === "sort" || e.target.id === "basis") {
    sort = $("#sort").value;
    basis = $("#basis").value;
    page = 0;
    render(true);
  }
});
$("#dialog").addEventListener("close", () => {
  $("#modal").innerHTML = "";
  editing = null;
});
window.addEventListener("hashchange", () => {
  if (S) render(true);
  if (location.hash === "#production") load();
});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") load();
});
load().then(() => {
  if (new URLSearchParams(location.search).get("connection") === "failed")
    note(
      "Authorization was incomplete. Check your app credentials, callback and permissions, then reconnect.",
    );
});
setInterval(() => {
  if (document.visibilityState === "visible") load();
}, 5000);
