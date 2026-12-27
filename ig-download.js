// 1. open console
// 2. allow pasting
// 3. paste the code below and enter
// 4. open a post or reel and click download

(() => {
  window.__igDl?.(); // remove the old buttons if run twice
  const CODE = /\/(?:p|reels?|tv)\/(?!audio\/)([\w-]{5,})/;
  let busy = false;

  const box = document.createElement('div');
  box.style.cssText = 'position:fixed;right:24px;bottom:90px;z-index:2147483647;display:flex;gap:8px';
  const makeBtn = text => {
    const b = document.createElement('button');
    b.textContent = text;
    b.style.cssText = `padding:12px 18px;border:0;border-radius:24px;background:#e1306c;
      color:#fff;font:600 15px sans-serif;cursor:pointer;box-shadow:0 2px 10px #0006`;
    box.append(b);
    return b;
  };
  const one = makeBtn('⬇ Download'), all = makeBtn('⬇ Whole post');
  document.documentElement.append(box);

  // Biggest picture or video currently visible on screen
  function currentMedia() {
    const dialog = [...document.querySelectorAll('[role="dialog"]')]
      .filter(d => d.querySelector('article, video')).pop();
    let best = null, bestArea = 0;
    for (const el of (dialog || document).querySelectorAll('img, video')) {
      const r = el.getBoundingClientRect();
      if (r.width < 200 || r.height < 200) continue;
      const link = el.closest('a[href]');
      if (link && CODE.test(link.href) && !el.closest('article')) continue; // grid thumbnail
      const l = Math.max(r.left, 0), t = Math.max(r.top, 0);
      const w = Math.min(r.right, innerWidth) - l, h = Math.min(r.bottom, innerHeight) - t;
      if (w <= 0 || h <= 0 || w * h <= bestArea) continue;
      if (!document.elementsFromPoint(l + w / 2, t + h / 2).includes(el)) continue;
      best = el;
      bestArea = w * h;
    }
    return best;
  }

  function currentCode(el) {
    const fromUrl = location.pathname.match(CODE);
    if (fromUrl) return fromUrl[1];
    for (const a of el?.closest('article')?.querySelectorAll('a[href]') || []) {
      const m = a.href.match(CODE);
      if (m) return m[1];
    }
    return null;
  }

  async function getPost(code) {
    const abc = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_';
    const short = code.length > 28 ? code.slice(0, -28) : code;
    let id = 0n;
    for (const c of short) id = id * 64n + BigInt(abc.indexOf(c));
    const res = await fetch(`/api/v1/media/${id}/info/`, {
      headers: { 'X-IG-App-ID': '936619743392459' }, credentials: 'include',
    });
    if (!res.ok) throw new Error('Instagram API HTTP ' + res.status);
    const post = (await res.json()).items?.[0];
    if (!post) throw new Error('Post not found');
    return post;
  }

  const fileOf = url => (url || '').split('?')[0].split('/').pop();
  const largest = list => list.reduce((a, b) =>
    (b.width || 0) * (b.height || 0) > (a.width || 0) * (a.height || 0) ? b : a);

  // Which slide of a multi-picture post is on screen
  function currentSlide(slides, el) {
    if (slides.length === 1) return slides[0];
    const shown = [el?.currentSrc, el?.src, el?.poster].map(fileOf).filter(Boolean);
    const match = slides.find(s =>
      s.image_versions2?.candidates?.some(c => shown.includes(fileOf(c.url))));
    if (match) return match;
    const videos = slides.filter(s => s.video_versions?.length);
    if (el?.tagName === 'VIDEO' && videos.length === 1) return videos[0];
    return slides[Number(new URLSearchParams(location.search).get('img_index')) - 1];
  }

  async function save(item, name) {
    const isVideo = !!item.video_versions?.length;
    const url = largest(isVideo ? item.video_versions : item.image_versions2.candidates).url;
    console.log('[ig-download]', url);
    const res = await fetch(url, { credentials: 'omit' });
    if (!res.ok) throw new Error('File HTTP ' + res.status);
    const blob = await res.blob();
    const ext = isVideo ? 'mp4' : (blob.type.split('/')[1] || 'jpg').replace('jpeg', 'jpg');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `${name}.${ext}`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  }

  async function run(btn, whole) {
    if (busy) return;
    busy = true;
    const label = btn.textContent;
    try {
      const el = currentMedia(), code = currentCode(el);
      if (!code) throw new Error('No post found, open the post or reel first');
      btn.textContent = 'Loading…';
      const post = await getPost(code);
      const slides = post.carousel_media || [post];
      const slide = whole ? null : currentSlide(slides, el);
      if (!whole && !slide) throw new Error('Could not tell which slide is showing, use Whole post');
      const picked = whole ? slides : [slide];
      for (const [i, item] of picked.entries()) {
        if (picked.length > 1) btn.textContent = `${i + 1}/${picked.length}`;
        await save(item, `${post.user?.username || 'instagram'}-${code}-${slides.indexOf(item) + 1}`);
        await new Promise(r => setTimeout(r, 400));
      }
      btn.textContent = '✓ Saved';
    } catch (err) {
      console.error('[ig-download]', err);
      btn.textContent = '✗ Failed';
    }
    setTimeout(() => { btn.textContent = label; busy = false; }, 1500);
  }

  one.onclick = e => { e.stopPropagation(); run(one, false); };
  all.onclick = e => { e.stopPropagation(); run(all, true); };
  window.__igDl = () => box.remove();
})();
