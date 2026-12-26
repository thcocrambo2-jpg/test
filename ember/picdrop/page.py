"""The Pic drop page: one HTML document, served by ember.picdrop.server.

Kept as a string rather than a file so the compiled build carries it with
no data-file flag (build.sh compiles what app.py imports). __KEY__ is
replaced with the run's key when it is served. Styled with the web UI's
dark tokens (webui/src/theme/tokens.css) and laid out like its Gallery.
"""

PAGE = r'''<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta name="robots" content="noindex, nofollow">
<title>Pic drop</title>
<style>
  :root {
    --c-bg: #1a1a1a; --c-bg-sunken: #141414; --c-panel: #282828; --c-panel-hover: #2f2f2f;
    --c-elevated: #303030; --c-border: #3e3e3e; --c-border-strong: #525252;
    --c-text: #eff1f6; --c-text-muted: #b3b3b3; --c-text-faint: #7d7d7d; --c-text-on-accent: #1a1a1a;
    --c-accent: #ffa116; --c-accent-hover: #ffb03d; --c-accent-soft: rgba(255,161,22,.16); --c-accent-line: rgba(255,161,22,.42);
    --c-success: #00b8a3; --c-error: #ff375f;
    --c-on-media: #fff; --c-media-ground: #000; --c-media-scrim: rgba(0,0,0,.78); --c-media-chip: rgba(0,0,0,.62);
    --c-overlay: rgba(8,8,8,.9);
    --font-sans: "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    --font-mono: ui-monospace, "SFMono-Regular", "JetBrains Mono", Menlo, monospace;
    --t-xs: .75rem; --t-sm: .8125rem; --t-md: .875rem; --t-lg: 1rem;
    --s-1: .25rem; --s-2: .5rem; --s-3: .75rem; --s-4: 1rem; --s-5: 1.25rem; --s-6: 1.5rem; --s-8: 2rem;
    --r-sm: 6px; --r-md: 8px; --r-lg: 12px;
    --e-out: cubic-bezier(.22,1,.36,1); --d-fast: 110ms;
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--c-bg); color: var(--c-text); font: var(--t-md)/1.5 var(--font-sans); }
  main { max-width: 1600px; margin: 0 auto; padding: var(--s-5) var(--s-5) var(--s-8); }
  h1 { font-size: var(--t-lg); margin: 0; font-weight: 600; }
  h2 { font-size: var(--t-md); font-weight: 600; margin: 0; }
  section { margin-bottom: var(--s-8); }
  .top { display: flex; align-items: center; justify-content: space-between; gap: var(--s-3); flex-wrap: wrap; margin-bottom: var(--s-4); }
  .drop { display: block; border: 1.5px dashed var(--c-border-strong); border-radius: var(--r-lg); background: var(--c-panel);
    padding: var(--s-6); text-align: center; color: var(--c-text-muted); cursor: pointer; margin-bottom: var(--s-4);
    transition: border-color var(--d-fast) var(--e-out), background var(--d-fast) var(--e-out); }
  .drop:hover, .drop.over { border-color: var(--c-accent); background: var(--c-accent-soft); color: var(--c-text); }
  .drop strong { color: var(--c-accent); }
  .progress { font-family: var(--font-mono); font-size: var(--t-xs); color: var(--c-text-muted); margin: -8px 0 var(--s-4); min-height: 1em; }
  .bar { display: flex; align-items: center; justify-content: space-between; gap: var(--s-3); flex-wrap: wrap; margin-bottom: var(--s-3); }
  .count { font-size: var(--t-xs); color: var(--c-text-muted); font-family: var(--font-mono); }
  select { background: var(--c-panel); color: var(--c-text); border: 1px solid var(--c-border); border-radius: var(--r-sm); padding: 3px 8px; font: inherit; font-size: var(--t-sm); }
  .grid { display: flex; align-items: flex-start; gap: var(--s-3); }
  .column { flex: 1 1 0; min-width: 0; display: flex; flex-direction: column; gap: var(--s-3); }
  .tile { position: relative; border-radius: var(--r-md); overflow: hidden; border: 1px solid var(--c-border);
    background: var(--c-bg-sunken); cursor: zoom-in; line-height: 0;
    transition: border-color var(--d-fast) var(--e-out), transform var(--d-fast) var(--e-out); }
  .tile:hover { border-color: var(--c-accent); transform: translateY(-2px); }
  .tile img, .tile video { width: 100%; height: auto; display: block; min-height: 80px; }
  .chip { position: absolute; left: var(--s-2); bottom: var(--s-2); background: var(--c-media-chip); color: var(--c-on-media);
    font: 500 var(--t-xs)/1.4 var(--font-mono); padding: 2px 6px; border-radius: var(--r-sm); max-width: calc(100% - 70px);
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .copy { position: absolute; right: var(--s-2); top: var(--s-2); border: 0; border-radius: var(--r-sm); background: var(--c-media-scrim);
    color: var(--c-on-media); font: 500 var(--t-xs)/1 var(--font-sans); padding: 6px 8px; cursor: pointer; opacity: 0; transition: opacity var(--d-fast) var(--e-out); }
  .del { position: absolute; left: var(--s-2); top: var(--s-2); border: 0; border-radius: var(--r-sm); background: var(--c-media-scrim);
    color: var(--c-on-media); font: 500 var(--t-xs)/1 var(--font-sans); padding: 6px 8px; cursor: pointer; opacity: 0; transition: opacity var(--d-fast) var(--e-out); }
  .del:hover { background: var(--c-error); }
  .tile:hover .copy, .tile:hover .del, .copy.done { opacity: 1; }
  @media (hover: none) { .copy, .del { opacity: 1; } }
  .copy.done { background: var(--c-success); color: #fff; }
  .play { position: absolute; right: var(--s-2); bottom: var(--s-2); background: var(--c-media-chip); color: var(--c-on-media);
    font: 500 var(--t-xs)/1.4 var(--font-sans); padding: 2px 6px; border-radius: var(--r-sm); }
  .empty { color: var(--c-text-faint); text-align: center; padding: var(--s-8); border: 1px solid var(--c-border); border-radius: var(--r-lg); }
  .lb { position: fixed; inset: 0; background: var(--c-overlay); display: none; align-items: center; justify-content: center; z-index: 50; }
  .lb.open { display: flex; }
  .lb img, .lb video { max-width: 94vw; max-height: 86vh; border-radius: var(--r-md); background: var(--c-media-ground); }
  .lb .meta { position: fixed; left: 0; right: 0; bottom: var(--s-4); text-align: center; color: var(--c-text-muted); font: var(--t-xs) var(--font-mono); }
  .lb .meta a { color: var(--c-accent); }
  .lb .nav { position: fixed; top: 50%; transform: translateY(-50%); border: 0; background: var(--c-media-scrim); color: #fff;
    width: 44px; height: 44px; border-radius: 50%; font-size: 20px; cursor: pointer; }
  .lb .prev { left: var(--s-4); } .lb .next { right: var(--s-4); }
  .lb .close { position: fixed; top: var(--s-4); right: var(--s-4); border: 0; background: var(--c-media-scrim); color: #fff;
    width: 36px; height: 36px; border-radius: 50%; font-size: 18px; cursor: pointer; }
</style>
</head>
<body>
<main>
  <div class="top">
    <h1>📤 Pic drop</h1>
    <span class="count">updates every 10 s</span>
  </div>

  <section>
    <label class="drop" id="drop">
      <input type="file" id="file" accept="image/*,video/*" multiple hidden>
      <div><strong>Drop pictures here</strong>, paste, or click to pick files</div>
      <div class="count" style="margin-top:4px">Each one gets its own link, and lands on Ember’s Recent uploads strip</div>
    </label>
    <div class="progress" id="progress"></div>
    <div class="bar"><h2>Uploads</h2><span class="count" id="count-uploads"></span></div>
    <div class="grid" id="grid-uploads"></div>
  </section>

  <section>
    <div class="bar">
      <h2>From your uploads, or ❤️ liked</h2>
      <span><select id="folder" hidden></select> <span class="count" id="count-outputs"></span></span>
    </div>
    <div class="grid" id="grid-outputs"></div>
  </section>
</main>

<div class="lb" id="lb">
  <button class="close" id="lb-close" aria-label="Close">✕</button>
  <button class="nav prev" id="lb-prev" aria-label="Previous">‹</button>
  <div id="lb-media"></div>
  <button class="nav next" id="lb-next" aria-label="Next">›</button>
  <div class="meta" id="lb-meta"></div>
</div>

<script>
const KEY = "__KEY__";
const BASE = "/" + KEY;
let data = { uploads: [], outputs: [] };
let folder = "";
let shown = [];
let lbIndex = -1;
const renderedSig = { uploads: "", outputs: "" };

const $ = (id) => document.getElementById(id);
const fullUrl = (u) => location.origin + u;
const fmtSize = (b) => b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1e3)) + " KB";
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function load() {
  try {
    const r = await fetch(BASE + "/api/list", { cache: "no-store" });
    if (!r.ok) return;
    data = await r.json();
    render();
  } catch (e) {}
}

function columnsFor(width) { return Math.max(1, Math.min(6, Math.floor(width / 260))); }

function render(force) {
  renderGrid("uploads", data.uploads, force);
  const folders = [...new Set(data.outputs.map((x) => x.folder).filter(Boolean))].sort();
  const sel = $("folder");
  sel.hidden = folders.length < 2;
  if (!folders.includes(folder)) folder = "";
  sel.innerHTML = '<option value="">All folders</option>' +
    folders.map((f) => `<option value="${esc(f)}"${f === folder ? " selected" : ""}>${esc(f)}</option>`).join("");
  renderGrid("outputs", folder ? data.outputs.filter((x) => x.folder === folder) : data.outputs, force);
}

function renderGrid(which, list, force) {
  $("count-" + which).textContent = list.length + (list.length === 1 ? " item" : " items");
  const grid = $("grid-" + which);
  const cols = columnsFor(grid.clientWidth || window.innerWidth);
  const sig = folder + "|" + cols + "|" + list.map((x) => x.url + x.mtime + (x.why || "")).join(",");
  if (sig === renderedSig[which] && !force) return;
  renderedSig[which] = sig;
  grid.innerHTML = "";
  if (!list.length) {
    grid.innerHTML = `<div class="empty" style="flex:1">${which === "uploads"
      ? "Nothing uploaded yet."
      : "Nothing yet — renders made from your uploads, and anything you ❤️ in Ember’s Gallery, show up here on their own."}</div>`;
    return;
  }
  const columns = Array.from({ length: cols }, () => {
    const c = document.createElement("div"); c.className = "column"; grid.appendChild(c); return c;
  });
  list.forEach((item, i) => {
    const tile = document.createElement("div");
    tile.className = "tile";
    const media = item.kind === "video"
      ? `<video src="${item.url}#t=0.1" preload="metadata" muted playsinline></video><span class="play">▶ video</span>`
      : `<img src="${item.url}" loading="lazy" decoding="async" alt="">`;
    const label = item.why ? item.why : item.folder;
    tile.innerHTML = media +
      `<span class="chip" title="${esc(item.rel)}">${label ? esc(label) + " · " : ""}${fmtSize(item.size)}</span>` +
      `<button class="copy">Copy link</button>` +
      (which === "uploads" ? `<button class="del">Delete</button>` : "");
    tile.addEventListener("click", (e) => {
      if (e.target.classList.contains("copy") || e.target.classList.contains("del")) return;
      shown = list;
      openLb(i);
    });
    tile.querySelector(".copy").addEventListener("click", (e) => {
      e.stopPropagation();
      copy(fullUrl(item.url), e.target);
    });
    const del = tile.querySelector(".del");
    if (del) del.addEventListener("click", (e) => { e.stopPropagation(); removeUpload(item, del); });
    columns[i % cols].appendChild(tile);
  });
}

async function removeUpload(item, btn) {
  if (!confirm("Delete " + item.name + "? Its link stops working. What was made from it stays.")) return;
  btn.disabled = true; btn.textContent = "Deleting…";
  try {
    const r = await fetch(BASE + "/upload/" + encodeURIComponent(item.name), { method: "DELETE" });
    $("progress").textContent = r.ok ? "Deleted " + item.name + "." : "Could not delete " + item.name + " (HTTP " + r.status + ").";
  } catch (e) {
    $("progress").textContent = "Could not delete " + item.name + " (network error).";
  }
  await load();
}

async function copy(text, btn) {
  try { await navigator.clipboard.writeText(text); }
  catch (e) {
    const t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select();
    document.execCommand("copy"); t.remove();
  }
  btn.textContent = "Copied"; btn.classList.add("done");
  setTimeout(() => { btn.textContent = "Copy link"; btn.classList.remove("done"); }, 1400);
}

function openLb(i) {
  lbIndex = i;
  const item = shown[i];
  if (!item) return;
  $("lb-media").innerHTML = item.kind === "video"
    ? `<video src="${item.url}" controls autoplay playsinline></video>`
    : `<img src="${item.url}" alt="">`;
  $("lb-meta").innerHTML = `${esc(item.rel)}${item.why ? " · " + esc(item.why) : ""} · ${fmtSize(item.size)} · ` +
    `${new Date(item.mtime * 1000).toLocaleString()} · ` +
    `<a href="${item.url}" target="_blank" rel="noreferrer">open</a> · <a href="#" id="lb-copy">copy link</a>`;
  $("lb-copy").onclick = (e) => {
    e.preventDefault(); copy(fullUrl(item.url), e.target);
    setTimeout(() => { e.target.textContent = "copy link"; }, 1400);
  };
  $("lb").classList.add("open");
}
function closeLb() { $("lb").classList.remove("open"); $("lb-media").innerHTML = ""; lbIndex = -1; }
function step(d) { if (lbIndex < 0 || !shown.length) return; openLb((lbIndex + d + shown.length) % shown.length); }
$("lb-close").onclick = closeLb;
$("lb-prev").onclick = (e) => { e.stopPropagation(); step(-1); };
$("lb-next").onclick = (e) => { e.stopPropagation(); step(1); };
$("lb").addEventListener("click", (e) => { if (e.target.id === "lb" || e.target.id === "lb-media") closeLb(); });
document.addEventListener("keydown", (e) => {
  if (lbIndex < 0) return;
  if (e.key === "Escape") closeLb();
  if (e.key === "ArrowLeft") step(-1);
  if (e.key === "ArrowRight") step(1);
});
$("folder").addEventListener("change", (e) => { folder = e.target.value; render(true); });

function upload(file) {
  return new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", BASE + "/upload?name=" + encodeURIComponent(file.name || "pasted.png"));
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) $("progress").textContent = `Uploading ${file.name || "picture"} — ${Math.round(100 * e.loaded / e.total)}%`;
    };
    xhr.onload = () => {
      let msg = "";
      try { const j = JSON.parse(xhr.responseText); msg = j.detail || j.error || ""; } catch (e) {}
      resolve(xhr.status === 200 ? null : (msg || "HTTP " + xhr.status));
    };
    xhr.onerror = () => resolve("network error");
    xhr.send(file);
  });
}
async function uploadAll(files) {
  files = [...files].filter((f) => /^(image|video)\//.test(f.type) || /\.(png|jpe?g|webp|gif|avif|heic|bmp|mp4|webm|mov|mkv)$/i.test(f.name));
  if (!files.length) { $("progress").textContent = "Only pictures and videos."; return; }
  const errors = [];
  for (const [i, f] of files.entries()) {
    $("progress").textContent = `Uploading ${i + 1}/${files.length}…`;
    const err = await upload(f);
    if (err) errors.push(`${f.name}: ${err}`);
    await load();
  }
  $("progress").textContent = errors.length ? "Failed — " + errors.join("; ") : `Uploaded ${files.length} file${files.length > 1 ? "s" : ""}.`;
}
$("file").addEventListener("change", (e) => { uploadAll(e.target.files); e.target.value = ""; });
const drop = $("drop");
["dragenter", "dragover"].forEach((t) => document.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => document.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
document.addEventListener("drop", (e) => { if (e.dataTransfer.files.length) uploadAll(e.dataTransfer.files); });
document.addEventListener("paste", (e) => {
  const files = [...(e.clipboardData?.files || [])];
  if (files.length) uploadAll(files);
});

let resizeT;
window.addEventListener("resize", () => { clearTimeout(resizeT); resizeT = setTimeout(() => render(), 150); });
load();
setInterval(load, 10000);
</script>
</body>
</html>
'''
