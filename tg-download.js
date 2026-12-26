// 1. open console
// 2. allow pasting
// 3. paste the code below and enter
// 4. open content and click download

(() => {
  window.__tgDl?.(); // remove the old button if run twice
  const VIEWER = '.media-viewer-whole, #MediaViewer';
  let selected = null, busy = false;

  const btn = document.createElement('button');
  btn.style.cssText = `position:fixed;right:24px;bottom:90px;z-index:2147483647;
    padding:12px 18px;border:0;border-radius:24px;background:#3390ec;color:#fff;
    font:600 15px sans-serif;cursor:pointer;box-shadow:0 2px 10px #0006`;
  document.documentElement.append(btn);

  const isMedia = el => {
    if (!el.matches('img, video') || !(el.currentSrc || el.src)) return false;
    const r = el.getBoundingClientRect();
    return r.width >= 100 && r.height >= 100; // skips avatars and emoji
  };

  function current() {
    for (const viewer of document.querySelectorAll(VIEWER)) {
      const media = [...viewer.querySelectorAll('img, video')].filter(el => {
        const r = el.getBoundingClientRect(), x = r.left + r.width / 2;
        return isMedia(el) && x > 0 && x < innerWidth;
      });
      const found = media.filter(el => el.tagName === 'VIDEO').pop() || media.pop();
      if (found) return found;
    }
    return selected?.isConnected ? selected : null;
  }

  function onPick(e) {
    if (e.target === btn || e.target.closest?.(VIEWER)) return;
    const el = document.elementsFromPoint(e.clientX, e.clientY).find(isMedia);
    if (!el) return;
    if (selected) selected.style.outline = '';
    selected = el;
    el.style.outline = '3px solid #3390ec';
  }
  window.addEventListener('pointerdown', onPick, true);

  function refresh() {
    if (busy) return;
    const el = current();
    btn.style.opacity = el ? 1 : 0.6;
    btn.textContent = !el ? 'Click a picture or video'
      : el.tagName === 'VIDEO' ? '⬇ Download video' : '⬇ Download picture';
  }
  refresh();
  const timer = setInterval(refresh, 300);

  window.__tgDl = () => {
    clearInterval(timer);
    window.removeEventListener('pointerdown', onPick, true);
    if (selected) selected.style.outline = '';
    btn.remove();
  };

  function save(url, name) {
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    a.click();
  }

  async function fetchVideo(url) {
    const parts = [];
    let pos = 0, total = Infinity, type = 'video/mp4';
    while (pos < total) {
      const res = await fetch(url, { headers: { Range: `bytes=${pos}-` } });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      type = res.headers.get('Content-Type') || type;
      const data = new Uint8Array(await res.arrayBuffer());
      const m = /bytes (\d+)-\d+\/(\d+)/.exec(res.headers.get('Content-Range') || '');
      if (!m) {
        if (pos === 0 && res.status === 200) return new Blob([data], { type });
        throw new Error('Missing Content-Range');
      }
      const start = Number(m[1]);
      total = Number(m[2]);
      const end = Math.min(start + data.length, total);
      if (start > pos || end <= pos) throw new Error('Unexpected chunk');
      parts.push(data.subarray(pos - start, end - start));
      pos = end;
      btn.textContent = Math.round(pos / total * 100) + '%';
    }
    return new Blob(parts, { type });
  }

  btn.addEventListener('click', async e => {
    e.stopPropagation();
    const el = current();
    if (!el || busy) return;
    busy = true;
    const url = el.currentSrc || el.src;
    const isVideo = el.tagName === 'VIDEO';
    let name = `telegram-${Date.now()}.${isVideo ? 'mp4' : 'jpg'}`;
    try {
      if (url.includes('stream/')) {
        try { name = JSON.parse(decodeURIComponent(url.split('stream/')[1])).fileName || name; } catch {}
      }
      if (!isVideo || url.startsWith('blob:')) {
        save(url, name);
      } else {
        btn.textContent = '0%';
        const blobUrl = URL.createObjectURL(await fetchVideo(url));
        save(blobUrl, name);
        setTimeout(() => URL.revokeObjectURL(blobUrl), 60000);
      }
      btn.textContent = '✓ Saved';
    } catch (err) {
      console.error('[tg-download]', err);
      btn.textContent = '✗ Failed';
    }
    setTimeout(() => { busy = false; }, 1500);
  });
})();