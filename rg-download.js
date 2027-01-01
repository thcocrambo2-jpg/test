// 1. open console
// 2. allow pasting
// 3. paste the code below and enter
// 4. scroll to a gif or open one and click download

(() => {
  window.__rgDl?.(); // remove the old button if run twice
  const API = 'https://api.redgifs.com/v2';
  let token = null, busy = false;

  const btn = document.createElement('button');
  btn.style.cssText = `position:fixed;right:24px;bottom:90px;z-index:2147483647;
    padding:12px 18px;border:0;border-radius:24px;background:#e4445d;color:#fff;
    font:600 15px sans-serif;cursor:pointer;box-shadow:0 2px 10px #0006`;
  document.documentElement.append(btn);

  // Biggest video or picture currently visible on screen
  function currentMedia() {
    let best = null, bestArea = 0;
    for (const el of document.querySelectorAll('video, img')) {
      const r = el.getBoundingClientRect();
      if (r.width < 150 || r.height < 150) continue;
      const l = Math.max(r.left, 0), t = Math.max(r.top, 0);
      const w = Math.min(r.right, innerWidth) - l, h = Math.min(r.bottom, innerHeight) - t;
      if (w <= 0 || h <= 0 || w * h <= bestArea) continue;
      best = el;
      bestArea = w * h;
    }
    return best;
  }

  // Gif id from the page URL, a nearby link or the media file name
  function currentId(el) {
    const fromUrl = location.pathname.match(/\/(?:watch|ifr)\/(\w+)/i);
    if (fromUrl && document.querySelectorAll('video').length <= 1) return fromUrl[1].toLowerCase();
    for (const src of [el?.currentSrc, el?.src, el?.poster]) {
      const m = (src || '').match(/redgifs\.com\/([A-Za-z]+?)(?:-[\w-]+)?\.(?:mp4|jpg|jpeg|png|webp|gif)/);
      if (m) return m[1].toLowerCase();
    }
    const link = el?.closest('a[href*="/watch/"]')?.href.match(/\/watch\/(\w+)/);
    if (link) return link[1].toLowerCase();
    return fromUrl?.[1].toLowerCase() || null;
  }

  async function api(path) {
    for (let tries = 0; tries < 2; tries++) {
      if (!token) token = (await (await fetch(`${API}/auth/temporary`)).json()).token;
      const res = await fetch(API + path, { headers: { Authorization: `Bearer ${token}` } });
      if (res.status === 401) { token = null; continue; }
      if (!res.ok) throw new Error('RedGifs API HTTP ' + res.status);
      return res.json();
    }
    throw new Error('RedGifs API login failed');
  }

  async function fetchFile(url) {
    const res = await fetch(url, { credentials: 'omit' });
    if (!res.ok) throw new Error('File HTTP ' + res.status);
    const total = Number(res.headers.get('Content-Length')) || 0;
    const reader = res.body.getReader(), parts = [];
    let got = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      parts.push(value);
      got += value.length;
      if (total) btn.textContent = Math.round(got / total * 100) + '%';
    }
    return new Blob(parts, { type: res.headers.get('Content-Type') || '' });
  }

  function refresh() {
    if (busy) return;
    const id = currentId(currentMedia());
    btn.style.opacity = id ? 1 : 0.6;
    btn.textContent = id ? '⬇ Download' : 'Scroll to a gif';
  }
  refresh();
  const timer = setInterval(refresh, 300);

  window.__rgDl = () => { clearInterval(timer); btn.remove(); };

  btn.addEventListener('click', async e => {
    e.stopPropagation();
    if (busy) return;
    const id = currentId(currentMedia());
    if (!id) return;
    busy = true;
    try {
      btn.textContent = 'Loading…';
      const { gif } = await api(`/gifs/${id}`);
      const url = gif.urls.hd || gif.urls.sd;
      console.log('[rg-download]', url);
      const ext = url.split('?')[0].split('.').pop();
      const name = `${gif.userName || 'redgifs'}-${gif.id}.${ext}`;
      try {
        const blobUrl = URL.createObjectURL(await fetchFile(url));
        const a = document.createElement('a');
        a.href = blobUrl;
        a.download = name;
        a.click();
        setTimeout(() => URL.revokeObjectURL(blobUrl), 60000);
      } catch (err) {
        console.warn('[rg-download] direct download blocked, opening file instead', err);
        window.open(url, '_blank');
      }
      btn.textContent = '✓ Saved';
    } catch (err) {
      console.error('[rg-download]', err);
      btn.textContent = '✗ Failed';
    }
    setTimeout(() => { busy = false; }, 1500);
  });
})();
