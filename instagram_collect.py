"""Download pictures from one or more Instagram accounts.

Run:  python instagram_collect.py
It asks for one or more Instagram usernames and a folder name, then saves
every picture from up to 150 of the accounts' own picture posts, newest
first (reels don't count; posts they are only tagged in are not used).
Nothing is filtered by caption or date: sort them by hand afterwards.
Videos are skipped.

Files are named <username>_<YYYYMMDD>_<media id>.<jpg|webp|png>; a rerun
skips the ones already there, and any picture identical to one already in
the folder is deleted.

Instagram only shows posts to a logged-in browser, so gallery-dl borrows the
cookies of one you are logged in with. Set $INSTAGRAM_COOKIES to a browser
name, optionally with a profile folder (firefox, chrome, "brave:Profile 4"...;
default: "brave:Profile 4", the Brave profile named Work 2) or to the
path of a cookies.txt file. Reading Brave/Chrome cookies on Linux needs the
secretstorage package as well.

Needs gallery-dl:  pip install gallery-dl secretstorage --index-url https://pypi.org/simple
"""
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

TOTAL = 150

BASE_DIR = Path(os.environ.get("INSTAGRAM_COLLECT_DIR")
                or Path(__file__).resolve().parent / "aws_sniper" / "in" / "folder").expanduser()
COOKIES = os.environ.get("INSTAGRAM_COOKIES") or "brave:Profile 4"   # Brave profile "Work 2"

# file type from the first bytes: Instagram links often say .heic for a JPEG
MAGIC = [(b"\xff\xd8\xff", ".jpg"), (b"\x89PNG", ".png"), (b"GIF8", ".gif")]


def cookie_args():
    path = Path(COOKIES).expanduser()
    if path.is_file():
        return ["--cookies", str(path)]
    return ["--cookies-from-browser", COOKIES]


def real_ext(data):
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    for magic, ext in MAGIC:
        if data.startswith(magic):
            return ext
    return None


def fetch(url, n, folder, name):
    """Let gallery-dl save the pictures of up to n picture posts; return the new files."""
    before = set(folder.iterdir())
    # /photos/ is not used: gallery-dl currently mistakes every post there for a reel
    subprocess.run(
        [sys.executable, "-m", "gallery_dl", *cookie_args(),
         "-o", "videos=false", "--post-filter", "type != 'reel'", "--post-range", f"1-{n}",
         "-D", str(folder), "-f", name + "_{date:%Y%m%d}_{media_id}.{extension}",
         url],
        env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    return sorted(set(folder.iterdir()) - before)


def tidy(new_files, have):
    """Fix extensions and delete repeats; return how many pictures were kept."""
    kept = 0
    for f in new_files:
        if not f.is_file():
            continue
        data = f.read_bytes()
        digest = hashlib.md5(data).hexdigest()
        ext = real_ext(data)
        if digest in have or ext is None:   # repeat, or not a picture
            f.unlink()
            continue
        have.add(digest)
        kept += 1
        if f.suffix.lower() != ext:
            f.rename(f.with_suffix(ext))
    return kept


def main():
    try:
        import gallery_dl  # noqa: F401
    except ImportError:
        sys.exit("gallery-dl isn't installed for this Python:\n  " + sys.executable +
                 "\nInstall it with:\n  python -m pip install gallery-dl secretstorage "
                 "--index-url https://pypi.org/simple")
    users = [u.strip().lstrip("@").strip("/").split("/")[-1]
             for u in re.split(r"[,\s]+", input("Instagram username(s): ")) if u.strip()]
    folder_name = input("Folder name: ").strip()
    if not users or not folder_name:
        sys.exit("At least one username and the folder name are needed.")

    folder = Path(folder_name).expanduser()
    if not folder.is_absolute():
        folder = BASE_DIR / folder_name
    folder.mkdir(parents=True, exist_ok=True)

    # repeats are checked against pictures already in the folder too
    have = {hashlib.md5(f.read_bytes()).hexdigest() for f in folder.iterdir() if f.is_file()}

    got = 0
    for u in users:
        print(f"Fetching pictures from {u}'s latest {TOTAL} picture posts...", flush=True)
        n = tidy(fetch(f"https://www.instagram.com/{u}/posts/", TOTAL, folder, u), have)
        print(f"  {n} new pictures", flush=True)
        got += n
    print(f"Done: {got} new pictures in {folder}")


if __name__ == "__main__":
    main()
