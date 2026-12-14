"""Download the pictures on an Instagram "popular" page you saved from your browser.

1. Open https://www.instagram.com/popular/keyword+keyword/ in your browser,
   logged in, and scroll until enough posts have loaded.
2. Save the page with Ctrl+S as "Webpage, Complete". ("HTML only" saves the
   page as first sent, before any post loaded, so it has no pictures.)
3. Run:  python instagram_popular.py
   It asks for the saved .html file and a folder name, then saves the
   picture of each of the first 100 posts on the page, reel thumbnails
   included, in the largest size the page offers.

Only the picture the grid shows is saved, so a multi-picture post gives its
first picture. Video posts and reels show a playing video instead of a
picture: their video is downloaded and one representative frame is saved
as the thumbnail (needs imageio-ffmpeg, or ffmpeg on the PATH).
Each picture comes straight from Instagram's image servers,
which need no login (nothing is sent to instagram.com itself); if the saved
page only points to its own copy in the <page>_files folder, that is used.

Files are named <keyword>_<NNN>_<post code>[_reel].<jpg|webp|png>, NNN being
the post's place on the page. A rerun skips posts already saved, and any
picture identical to one already in the folder is not saved again.

"""
import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

from instagram_collect import BASE_DIR, real_ext

POSTS = 100

POST_LINK = re.compile(r"/(p|reel|reels)/([A-Za-z0-9_-]+)")
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def largest(srcset, src):
    """The biggest web address in an <img>'s srcset, else its src if that is one."""
    best, best_w = (src if (src or "").startswith("http") else None), 0
    for part in (srcset or "").split(","):
        bits = part.strip().split()
        if not bits or not bits[0].startswith("http"):
            continue
        w = bits[1] if len(bits) > 1 else ""
        width = int(w[:-1]) if w.endswith("w") and w[:-1].isdigit() else 0
        if width > best_w:
            best, best_w = bits[0], width
    return best


class Grid(HTMLParser):
    """Collects post code -> (is_reel, url, local copy, is_video) for posts with a picture
    or a video (whose url is then the video's)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []     # open <a> tags: post match or None
        self.posts = {}     # in page order

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a":
            m = POST_LINK.search(a.get("href") or "")
            self.links.append(m)
        elif tag == "img":
            post = next((m for m in reversed(self.links) if m), None)
            src = a.get("src") or ""
            url = largest(a.get("srcset"), src)
            local = src if src and not src.startswith(("http", "data:")) else None
            if post and (url or local) and post.group(2) not in self.posts:
                self.posts[post.group(2)] = (post.group(1) != "p", url, local, False)
        elif tag == "video":
            post = next((m for m in reversed(self.links) if m), None)
            url = a.get("src") or ""
            if post and url.startswith("http") and post.group(2) not in self.posts:
                self.posts[post.group(2)] = (True, url, None, True)

    def handle_endtag(self, tag):
        if tag == "a" and self.links:
            self.links.pop()


def ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        return shutil.which("ffmpeg")


def thumbnail(video):
    """A representative frame of a video, as JPEG bytes (None if it can't be made)."""
    exe = ffmpeg()
    if not exe:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "v.mp4", Path(tmp) / "t.jpg"
        src.write_bytes(video)
        subprocess.run([exe, "-loglevel", "error", "-i", str(src), "-vf", "thumbnail",
                        "-frames:v", "1", "-q:v", "2", str(out)])
        return out.read_bytes() if out.is_file() else None


def keyword(page_text, file):
    """The page's search words, from its address if the saved file kept it."""
    m = re.search(r"instagram\.com/popular/([^/\"'?#\s]+)", page_text)
    words = urllib.parse.unquote_plus(m.group(1)) if m else file.stem
    return re.sub(r"\W+", "_", words.lower()).strip("_") or "popular"


def main():
    page = Path(input("Saved page (.html): ").strip().strip("'\"")).expanduser()
    folder_name = input("Folder name: ").strip()
    if not page.is_file() or not folder_name:
        sys.exit("A saved .html file and a folder name are needed.")

    folder = Path(folder_name).expanduser()
    if not folder.is_absolute():
        folder = BASE_DIR / folder_name
    folder.mkdir(parents=True, exist_ok=True)

    text = page.read_text("utf-8", "replace")
    grid = Grid()
    grid.feed(text)
    posts = list(grid.posts.items())[:POSTS]
    if not posts:
        sys.exit("No posts found in that file. Save it again with Ctrl+S as "
                 "\"Webpage, Complete\" after the posts have loaded.")
    prefix = keyword(text, page)
    videos = sum(1 for _, (*_, is_video) in posts if is_video)
    print(f"{len(posts)} posts on the page ({videos} shown as videos); saving to {folder}",
          flush=True)
    if videos and not ffmpeg():
        print("  ffmpeg not found: video posts will be skipped "
              "(pip install imageio-ffmpeg)", flush=True)

    have = {hashlib.md5(f.read_bytes()).hexdigest() for f in folder.iterdir() if f.is_file()}
    saved = skipped = failed = 0
    for i, (code, (is_reel, url, local, is_video)) in enumerate(posts, 1):
        if any(folder.glob(f"*_{code}*")):
            skipped += 1
            continue
        data = None
        if url:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA})
                data = urllib.request.urlopen(req, timeout=30).read()
                time.sleep(0.5)
            except Exception as exc:
                print(f"  {code}: download failed ({exc})", flush=True)
        if data is None and local:
            copy = page.parent / urllib.parse.unquote(local)
            if copy.is_file():
                data = copy.read_bytes()
        if data is not None and is_video:
            data = thumbnail(data)
            if data is None:
                print(f"  {code}: no frame could be taken from its video", flush=True)
        if data is None:
            failed += 1
            continue
        ext = real_ext(data)
        digest = hashlib.md5(data).hexdigest()
        if ext is None or digest in have:
            skipped += 1
            continue
        have.add(digest)
        name = f"{prefix}_{i:03d}_{code}{'_reel' if is_reel else ''}{ext}"
        (folder / name).write_bytes(data)
        saved += 1
        print(f"  {name}", flush=True)
    print(f"Done: {saved} saved, {skipped} already there or repeats, {failed} failed")


if __name__ == "__main__":
    main()
