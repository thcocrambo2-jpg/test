"""Image to prompt for the sniper page's second tab: a vision model on
Bedrock writes an image-generation prompt for a photo.

Bedrock's OpenAI-compatible endpoint (bedrock-mantle), signed with the
account's AWS keys; the regular Converse route is refused for this account.
Same request as tmp/gpt-img2prompt/run.py.

Everything lives in img2prompt/ next to this file, so copying the
aws_sniper folder carries it along: the base prompts
(every base_prompt_gpt_<name>.md, read fresh each time, so a new v3 is a
new file and nothing else), the uploaded pictures in images/ (named
by content hash, so the same picture is stored once, and any can be
picked again), and history.json with every generation (which picture,
tokens, cost, the prompt it wrote), so totals survive restarts. Deleting
a picture deletes its file and every prompt written for it; only each
prompt's time, account and cost stay (history.json "removed"), so the
totals and the Credit card still count money that was really spent. Prices are
Bedrock's standard on-demand rates in us-east-1 from the AWS Pricing API
(2026-11-19).
"""

import base64
import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

HERE = Path(__file__).resolve().parent
DATA = HERE / "img2prompt"
LOG_FILE = DATA / "history.json"
IMAGES = DATA / "images"
REGION = "us-east-1"
MAX_TOKENS = 3000
MAX_IMAGE = 15 * 1024 * 1024
STARTED = time.time()            # "this session" = since the server started

# $ per million tokens, input / output.
MODELS = {
    "qwen": {"id": "qwen.qwen3-vl-235b-a22b-instruct", "label": "Qwen3-VL 235B",
             "in": 0.53, "out": 2.66},
    "kimi": {"id": "moonshotai.kimi-k2.5", "label": "Kimi K2.5",
             "in": 0.60, "out": 3.00},
}
DEFAULT_MODEL = "qwen"
# Base prompts are the files img2prompt/base_prompt_gpt_<name>.md; <name>
# (letters, digits, _ or -) is what the tab shows. An optional first line
# <!-- what it does --> becomes the chip's description and isn't sent.
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
DESC_RE = re.compile(r"^\s*<!--(.*?)-->[ \t]*\r?\n?", re.S)
# A line starting "#extra" marks a part added on top of the prompt it was
# copied from (a note for whoever reads the file): it is never sent.
EXTRA_RE = re.compile(r"^[ \t]*#extra\b.*(?:\r?\n|$)", re.M)
DEFAULT_PROMPT = "v1"
FORMATS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}
MIME = {ext: mime for mime, ext in FORMATS.items()}
ID_RE = re.compile(r"^[0-9a-f]{16}$")

ASK = "Write the prompt for this photograph."
CHANGES = ("\n\nThe user's changes, in their own words:\n%s\n\n"
           "These changes have the highest priority and override both the photo and the "
           "rule to copy the body exactly. Where a change conflicts with the photo (body "
           "shape or size, outfit, setting, lighting, pose, hair, anything), follow the "
           "change and use its wording on the scales the rules give (e.g. 'small bust' "
           "means bust size small, with shape and garment fit to match). Describe "
           "the new version in the same detail and style the rules ask for, as if it were in "
           "the photo; drop every detail of the replaced part. Keep everything the changes "
           "don't mention exactly as in the photo. Never mention that anything was changed.")


def _natural(name: str):
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", name)]


def prompts(data: Path = DATA, prefix: str = "base_prompt_gpt_") -> dict:
    """{name: description} of every <prefix><name>.md in data, v2 before v10."""
    found = {}
    for path in data.glob(prefix + "*.md"):
        m = NAME_RE.match(path.name[len(prefix):-3])
        if not m or not path.is_file():
            continue
        try:
            d = DESC_RE.match(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        found[m.group(0)] = " ".join(d.group(1).split()) if d else ""
    return {k: found[k] for k in sorted(found, key=_natural)}


def base_prompt(version: str, data: Path = DATA, prefix: str = "base_prompt_gpt_") -> str:
    """The base prompt's text as sent: without its <!-- description --> line."""
    if not NAME_RE.match(version):
        raise ValueError("Unknown base prompt %s." % version)
    path = data / ("%s%s.md" % (prefix, version))
    try:
        text = EXTRA_RE.sub("", DESC_RE.sub("", path.read_text(encoding="utf-8"), count=1)).strip()
    except OSError:
        raise ValueError("Base prompt %s not found: %s is missing." % (version, path)) from None
    if not text:
        raise ValueError("Base prompt %s is empty: %s." % (version, path))
    return text


def cost(model: str, tokens_in: int, tokens_out: int) -> float:
    m = MODELS[model]
    return ((tokens_in or 0) * m["in"] + (tokens_out or 0) * m["out"]) / 1e6


class Log:
    """history.json: {"records": [...], "images": {id: {...}},
    "removed": [{time, account, cost}] of prompts deleted with their picture}."""

    def __init__(self, path: Path = LOG_FILE, images: Path = IMAGES):
        self.lock = threading.Lock()
        self.path, self.dir = path, images
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        self.records = saved.get("records", [])
        self.images = saved.get("images", {})
        self.removed = saved.get("removed", [])

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.part")
        tmp.write_text(json.dumps({"records": self.records, "images": self.images,
                                   "removed": self.removed}, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def add(self, rec: dict) -> None:
        with self.lock:
            if "image" not in rec or rec["image"] in self.images:
                self.records.append(rec)
            else:                         # its picture was deleted while the model was writing
                self.removed.append(_spend(rec))
            self._save()

    def delete_image(self, iid: str) -> dict:
        """Forget the picture and every prompt written for it; their spend stays counted."""
        with self.lock:
            e = self.images.pop(iid, None)
            if e is None:
                raise ValueError("That picture isn't stored here any more.")
            gone = [r for r in self.records if r.get("image") == iid]
            self.records = [r for r in self.records if r.get("image") != iid]
            self.removed.extend(_spend(r) for r in gone)
            self._save()
        try:
            (self.dir / ("%s.%s" % (iid, e["ext"]))).unlink()
        except FileNotFoundError:
            pass
        return {"id": iid, "name": e["name"], "prompts": len(gone),
                "cost": sum(r["cost"] for r in gone)}

    def _costed(self) -> list:
        """Everything ever paid for: kept prompts and deleted ones."""
        return self.records + self.removed

    def add_image(self, iid: str, entry: dict) -> dict:
        with self.lock:
            old = self.images.get(iid)
            if old:                       # the same picture again: just move it to the front
                old["used"] = time.time()
            else:
                self.images[iid] = entry
            self._save()
            return dict(self.images[iid], id=iid)

    def find(self, t):
        with self.lock:
            return next((dict(r) for r in self.records if str(r["time"]) == str(t)), None)

    def mark_queued(self, t, sent: dict) -> None:
        with self.lock:
            for r in self.records:
                if r["time"] == t:
                    r.setdefault("queued", []).append(sent)
            self._save()

    def touch(self, iid: str) -> None:
        with self.lock:
            if iid in self.images:
                self.images[iid]["used"] = time.time()
                self._save()

    def image(self, iid: str):
        with self.lock:
            e = self.images.get(iid)
            return dict(e, id=iid) if e else None

    def image_list(self) -> list:
        with self.lock:
            counts = {}
            for r in self.records:
                counts[r.get("image")] = counts.get(r.get("image"), 0) + 1
            return sorted((dict(e, id=i, prompts=counts.get(i, 0)) for i, e in self.images.items()),
                          key=lambda e: -e.get("used", e["added"]))

    def spent(self, account: str = None, since: float = 0) -> float:
        with self.lock:
            return sum(r["cost"] for r in self._costed()
                       if r["time"] >= since and (account is None or r["account"] == account))

    def totals(self) -> dict:
        with self.lock:
            paid = self._costed()
            session = [r for r in paid if r["time"] >= STARTED]
            return {"session": sum(r["cost"] for r in session), "session_count": len(session),
                    "total": sum(r["cost"] for r in paid), "count": len(paid),
                    "since": min((r["time"] for r in paid), default=None),
                    "session_started": STARTED}

    def recent(self, n: int = 300) -> list:
        with self.lock:
            return list(reversed(self.records[-n:]))


def _spend(rec: dict) -> dict:
    return {"time": rec["time"], "account": rec["account"], "cost": rec["cost"]}


LOG = Log()


def config() -> dict:
    try:
        neg = {"text": negative(), "file": str(NEGATIVE_FILE)}
    except ValueError as exc:
        neg = {"text": "", "file": str(NEGATIVE_FILE), "error": str(exc)}
    found = prompts()
    return {"models": MODELS, "default_model": DEFAULT_MODEL, "prompts": found,
            "default_prompt": DEFAULT_PROMPT if DEFAULT_PROMPT in found else next(iter(found), None),
            "prompt_dir": str(DATA), "region": REGION, "totals": LOG.totals(),
            "records": LOG.recent(), "images": LOG.image_list(),
            "negative": neg}


def upload(body: dict, log: "Log" = None) -> dict:
    log = log or LOG
    mime = str(body.get("type") or "")
    if mime not in FORMATS:
        raise ValueError("Use a JPEG, PNG, WebP or GIF image (got %s)." % (mime or "unknown type"))
    data = base64.b64decode(str(body.get("data") or ""), validate=True)
    if not data:
        raise ValueError("Empty image.")
    if len(data) > MAX_IMAGE:
        raise ValueError("Image over %d MB." % (MAX_IMAGE // 2 ** 20))
    iid = hashlib.sha256(data).hexdigest()[:16]
    ext = FORMATS[mime]
    log.dir.mkdir(parents=True, exist_ok=True)
    path = log.dir / ("%s.%s" % (iid, ext))
    if not path.exists():
        path.write_bytes(data)
    now = time.time()
    return log.add_image(iid, {"name": str(body.get("name") or "image")[:200], "ext": ext,
                               "size": len(data), "added": now, "used": now})


def delete_image(body: dict) -> dict:
    iid = str(body.get("id") or "")
    if not ID_RE.match(iid):
        raise ValueError("Bad picture id.")
    return LOG.delete_image(iid)


def image_file(iid: str, log: "Log" = None):
    """(bytes, mime) of a stored picture, or None."""
    log = log or LOG
    e = log.image(iid) if ID_RE.match(iid or "") else None
    path = e and log.dir / ("%s.%s" % (iid, e["ext"]))
    if not path or not path.is_file():
        return None
    return path.read_bytes(), MIME[e["ext"]]


def generate(session, account: str, body: dict) -> dict:
    """One stored picture, one model, one base prompt -> one prompt.
    session: boto3 session for the account in REGION."""
    model = str(body.get("model") or DEFAULT_MODEL)
    version = str(body.get("prompt") or DEFAULT_PROMPT)
    if model not in MODELS:
        raise ValueError("Unknown model %s." % model)
    system = base_prompt(version)
    iid = str(body.get("image") or "")
    found = image_file(iid)
    if not found:
        raise ValueError("That picture isn't stored here any more: upload it again.")
    data, mime = found
    LOG.touch(iid)
    changes = "\n".join(l.strip() for l in str(body.get("changes") or "").splitlines()
                        if l.strip() and not l.strip().startswith("#"))

    ask = ASK + (CHANGES % changes if changes else "")
    out = ask_model(session, account, model, system, [
        image_part(data, mime), {"type": "text", "text": ask}])
    rec = {"time": time.time(), "account": account, "image": iid, "name": LOG.image(iid)["name"],
           "model": model, "prompt": version, "changes": changes,
           "prompt_sha": hashlib.sha256(system.encode()).hexdigest()[:8], **out}
    LOG.add(rec)
    return rec


def image_part(data: bytes, mime: str) -> dict:
    return {"type": "image_url", "image_url": {
        "url": "data:%s;base64,%s" % (mime, base64.b64encode(data).decode())}}


def ask_model(session, account: str, model: str, system: str, content: list,
              max_tokens: int = MAX_TOKENS) -> dict:
    """One Bedrock chat call -> tokens, cost, seconds, finish reason and text."""
    req = {"model": MODELS[model]["id"], "max_tokens": max_tokens, "messages": [
        {"role": "system", "content": system},
        {"role": "user", "content": content},
    ]}
    creds = session.get_credentials()
    if creds is None:
        raise ValueError("No AWS keys for account %s." % account)
    t = time.time()
    try:
        r = _chat(creds.get_frozen_credentials(), req)
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:400].decode(errors="replace")
        if "length limit exceeded" in detail:      # Bedrock's request cap, about 3.5 MB
            size = len(json.dumps(req)) / 2 ** 20
            raise RuntimeError("Too big for Bedrock (%.1f MB request, the limit is about 3.5 MB): "
                               "upload the picture again and the page shrinks it%s." % (
                                   size, ", or use fewer references" if len(content) > 2 else "")) from None
        raise RuntimeError("Bedrock said HTTP %d: %s" % (exc.code, detail)) from None
    except (OSError, ValueError) as exc:     # no network, timeout, a reply that isn't JSON
        raise RuntimeError("Bedrock didn't answer: %s" % exc) from None
    choice = r["choices"][0]
    usage = r.get("usage") or {}
    tin, tout = usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0
    return {"tokens_in": tin, "tokens_out": tout, "cost": cost(model, tin, tout),
            "seconds": round(time.time() - t, 1), "stop": choice.get("finish_reason"),
            "text": (choice["message"].get("content") or "").strip()}


# ── sending a prompt to the app's queue ──────────────────────────────

APP_TAB = "krea_v2_t2i"             # the default tab, and the only one the Image/Text to prompt pages use
APP_PRESET = "Natural Raw 2"        # Krea 2 V2's preset unless the page picks another; batch 1 always
# The text-to-image tabs a prompt can be queued on: feature key -> name.
# Their size control is called aspect, resolution or output_size (SIZE_FIELDS).
QUEUE_TABS = {"krea_v2_t2i": "Krea 2 V2", "zimage_t2i": "Ember Lite",
              "qwen21_t2i": "Qwen 2.1", "moss_t2i": "Moss"}
TAB_PRESETS = {APP_TAB: APP_PRESET}  # a tab's preset when the page names none; else the app's default
NO_PRESET = "-"                      # the page's "no preset": the tab's own defaults
SIZE_FIELDS = ("aspect", "resolution", "output_size")
NEGATIVE_FILE = DATA / "negative.json"
APP_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")    # the tunnel turns away python-urllib


def negative(path: Path = NEGATIVE_FILE) -> str:
    """negative.json's "negative" (this tab's, or another tab's own file);
    '' (keep the preset's own) while it's empty or missing."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    try:
        value = json.loads(text).get("negative")
    except (ValueError, AttributeError):
        raise ValueError("%s isn't valid JSON: fix it, or nothing can be queued." % path) from None
    return value.strip() if isinstance(value, str) else ""


def _app(origin: str, key: str, method: str, path: str, body=None, tab: str = APP_TAB):
    headers = {"User-Agent": APP_UA, "Accept": "application/json"}
    if key:
        headers["x-ember-key"] = key
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(origin + "/api/v1" + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:300].decode(errors="replace")
        if exc.code == 401:
            raise RuntimeError("The app asks for its access key (401): the instance's link has no working #k= key.") from None
        if exc.code in (403, 404) and path.startswith(("/schema/", "/tabs/", "/presets/")):
            raise RuntimeError("This instance's licence has no %s tab (%d)." % (QUEUE_TABS.get(tab, tab), exc.code)) from None
        raise RuntimeError("The app said HTTP %d: %s" % (exc.code, detail)) from None
    except (OSError, ValueError) as exc:
        raise RuntimeError("Can't reach the app at %s (%s)." % (origin, getattr(exc, "reason", exc))) from None


def _tab(raw) -> str:
    tab = str(raw or "").strip() or APP_TAB
    if tab not in QUEUE_TABS:
        raise ValueError("Prompts can't be queued on the %s tab." % tab)
    return tab


def size_key(label: str, seen=()) -> str:
    """A size choice's short name: its ratio ("3:4 (Portrait Standard)",
    "1140×1472 (3:4)" and "3:4 · 1792×2400" are all "3:4"), or the whole
    label when it has none or another choice already took that ratio.
    chat.html's page sends this back; Text/Image to prompt send labels."""
    m = re.search(r"\d+:\d+", label)
    return m.group(0) if m and m.group(0) not in seen else label


def _sizes(choices: list) -> list:
    """[{key, label}] for a tab's size choices, in the app's order."""
    out, seen = [], set()
    for c in choices:
        k = size_key(c, seen)
        seen.add(k)
        out.append({"key": k, "label": c})
    return out


def _schema(origin: str, key: str, tab: str) -> dict:
    return _app(origin, key, "GET", "/schema/" + tab, tab=tab) or {}


def _size_field(schema: dict):
    """(name, choices) of the tab's size control, or (None, [])."""
    fields = {f.get("name"): f for f in schema.get("fields") or []}
    for name in SIZE_FIELDS:
        if name in fields:
            return name, [str(c) for c in fields[name].get("choices") or []]
    return None, []


def _presets(origin: str, key: str, schema: dict, tab: str):
    """([preset names], the app's default) for the tab's preset list."""
    ptab = schema.get("presetTab")
    if not ptab:
        return [], None
    p = _app(origin, key, "GET", "/presets/" + ptab, tab=tab) or {}
    return [r["name"] for r in p.get("presets") or []], p.get("default")


def _pick_preset(want, names: list, default, tab: str) -> str:
    """The preset a job uses: the page's pick, else TAB_PRESETS', else the
    app's default; '' for none (the tab's own defaults)."""
    want = str(want or "").strip()
    if want == NO_PRESET:
        return ""
    if want:
        if want not in names:
            raise ValueError("Preset %s isn't on offer on this instance's %s tab." % (want, QUEUE_TABS[tab]))
        return want
    fixed = TAB_PRESETS.get(tab)
    if fixed:
        return fixed                       # checked when it's applied, as before
    return default if default in names else ""


def _apply(origin: str, key: str, tab: str, preset: str) -> dict:
    return _app(origin, key, "POST", "/schema/%s/apply" % tab, {"preset": preset}, tab=tab).get("values") or {}


def app_options(origin: str, key: str, tab=None, preset=None) -> dict:
    """A tab on the instance: its presets and which one a job would use, that
    preset's steps and size, and the sizes the tab accepts (aspects: labels,
    sizes: [{key, label}])."""
    tab = _tab(tab)
    schema = _schema(origin, key, tab)
    field, choices = _size_field(schema)
    names, default = _presets(origin, key, schema, tab)
    try:
        chosen = _pick_preset(preset, names, default, tab)
    except ValueError:
        chosen = _pick_preset(None, names, default, tab)    # a preset gone from the list: show what would run instead
    has = not chosen or chosen in names
    values = _apply(origin, key, tab, chosen) if chosen and has else {}
    size = values.get(field) if field else None
    return {"tab": tab, "tab_name": QUEUE_TABS[tab], "preset": chosen or None, "has_preset": has,
            "presets": names, "default_preset": default, "size_field": field,
            "preset_steps": values.get("steps"), "preset_aspect": size,
            "preset_size_key": next((s["key"] for s in _sizes(choices) if s["label"] == size), None),
            "aspects": choices, "sizes": _sizes(choices)}


def _aspects(origin: str, key: str, tab: str = APP_TAB) -> list:
    """The tab's size choices, as the app labels them ("3:4 (Portrait Standard)")."""
    return _size_field(_schema(origin, key, tab))[1]


MAX_STEPS = 150


def _steps(raw):
    """The page's step override: None keeps the preset's own."""
    if raw in (None, ""):
        return None
    try:
        n = int(raw)
    except (TypeError, ValueError):
        raise ValueError("Steps must be a whole number.") from None
    if not 1 <= n <= MAX_STEPS:
        raise ValueError("Steps must be between 1 and %d." % MAX_STEPS)
    return n


def send_to_queue(origin: str, key: str, instance: str, body: dict) -> dict:
    """The record's prompt -> a job on the page's tab (Krea 2 V2, Natural Raw 2,
    batch 1, the page's steps/aspect if set), moved to the top."""
    rec = LOG.find(body.get("time"))
    if not rec:
        raise ValueError("That prompt isn't in the history any more.")
    if not rec["text"] or rec["text"].startswith("SKIP:"):
        raise ValueError("The model skipped this picture: there is no prompt to queue.")
    result = queue_text(origin, key, instance, rec["text"], body)
    LOG.mark_queued(rec["time"], result["sent"])
    return result


def queue_text(origin: str, key: str, instance: str, text: str, body: dict,
               negative_file: Path = NEGATIVE_FILE) -> dict:
    """A prompt -> a job on body's tab (Krea 2 V2 unless it names another),
    with body's preset (else the tab's: see _pick_preset), batch 1, body's
    steps / size if set and negative_file's negative (each page passes its
    own), moved to the top of the instance's queue. The size may be a label
    or a size_key."""
    tab = _tab(body.get("tab"))
    name = QUEUE_TABS[tab]
    steps = _steps(body.get("steps"))
    schema = _schema(origin, key, tab)
    field, choices = _size_field(schema)
    want, size = str(body.get("aspect") or "").strip(), None
    if want:                                               # the app would quietly use its default instead
        if not field:
            raise ValueError("The %s tab has no size control." % name)
        sizes = _sizes(choices)
        size = next((s["label"] for s in sizes if want in (s["label"], s["key"])), None)
        if not size:
            raise ValueError("This instance's %s tab has no %s size (it offers %s)."
                             % (name, want, ", ".join(s["key"] for s in sizes) or "none"))
    names, default = _presets(origin, key, schema, tab)
    preset = _pick_preset(body.get("preset"), names, default, tab)
    values = {}
    if preset:
        values = _apply(origin, key, tab, preset)
        if not values:
            raise ValueError("Preset %s isn't on offer on this instance's %s tab." % (preset, name))
    values.update(prompt=text, batch_count=1)      # everything else: the preset's own, or the tab's
    if steps is not None:
        values["steps"] = steps                            # the page's override beats the preset
    if size:
        values[field] = size                               # so does the size
    neg = negative(negative_file)
    if neg:
        values["negative"] = neg
    job = _app(origin, key, "POST", "/tabs/%s/generate" % tab, {"values": values, "preset": preset},
               tab=tab)["jobId"]
    moved = _app(origin, key, "POST", "/jobs/%s/move" % job, {"to": "top"})
    sent = {"time": time.time(), "instance": instance, "job": job, "tab": tab, "tab_name": name,
            "preset": preset or "none", "aspect": values.get(field) if field else None,
            "steps": values.get("steps"), "negative": "negative.json" if neg else "preset"}
    return {"sent": sent, "message": (moved or {}).get("message") or ""}


def _chat(cred, body: dict) -> dict:
    url = "https://bedrock-mantle.%s.api.aws/v1/chat/completions" % REGION
    data = json.dumps(body)
    req = AWSRequest(method="POST", url=url, data=data, headers={"Content-Type": "application/json"})
    SigV4Auth(cred, "bedrock-mantle", REGION).add_auth(req)
    with urllib.request.urlopen(urllib.request.Request(url, data=data.encode(), headers=dict(req.headers),
                                                       method="POST"), timeout=300) as resp:
        return json.load(resp)
