"""Small synchronous client for the ComfyUI HTTP + websocket API."""

import json
import time
import urllib.error
import urllib.request
import uuid

import requests
import websocket  # websocket-client, installed by ember.comfy.setup

from ember.logs import log
from ember.settings import (
    COMFY_HOST,
    COMFY_PORT,
    OUTPUT_DIR,
    WAN_COMFY_PORT,
    WAN_PARALLEL,
)


class ComfyUIError(RuntimeError):
    """A workflow was rejected or failed during execution."""


# Called with the list of paths a finished prompt wrote. A registry rather
# than a direct import because there are two separate consumers of the
# "done" event upstream (the still and the video executor) and only one
# producer — and because bookkeeping about generated files is not this
# module's business to know about.
_output_hooks = []


def on_output(fn) -> None:
    """Register fn(paths) to run whenever a prompt finishes writing outputs."""
    _output_hooks.append(fn)


def _rejection_detail(body: dict) -> str:
    """Why ComfyUI refused a workflow, in one line.

    Its top-level message for a rejected graph is always the same
    "Prompt outputs failed validation", which is true and useless. What
    actually went wrong is in `node_errors`, keyed by node id — usually a
    "value not in list" naming a model file ComfyUI cannot see. Reporting
    only the headline turns "the model folder symlink is stale" into a
    mystery, so the per-node reasons are appended.
    """
    message = (body.get("error") or {}).get("message", "")
    reasons = []
    for node_id, node in (body.get("node_errors") or {}).items():
        label = node.get("class_type") or f"node {node_id}"
        for item in node.get("errors") or []:
            text = item.get("message", "")
            extra = item.get("details", "")
            reasons.append(f"{label}: {text}{f' ({extra})' if extra else ''}")
    if reasons:
        # Deduplicated: one missing folder usually trips several nodes with
        # the identical complaint.
        seen = list(dict.fromkeys(reasons))
        return f"{message} — " + "; ".join(seen[:4]) if message else "; ".join(seen[:4])
    return message


def _fire_output_hooks(paths) -> None:
    """Run the registered hooks, swallowing anything they throw.

    Bookkeeping must never turn a finished job into a failed one — by the
    time this runs the images are already on disk.
    """
    for hook in _output_hooks:
        try:
            hook(paths)
        except Exception as exc:
            log.warning("Output hook %s failed: %s", hook, exc)


# The loader inputs big enough to be worth unloading for: diffusion models
# (13-35 GB) and text encoders (5-18 GB). Two deliberate omissions, both
# because /free is all-or-nothing — it unloads *everything*, so anything
# in this tuple can cost a full UNet reload:
#   • vae_name — VAEs are 0.25-1.4 GB. Krea 2 V1 and V2 use different ones
#     (qwen_image vs wan21), so including it would dump a 13 GB UNet the
#     two tabs otherwise share just to swap 254 MB. Leaving both VAEs
#     resident is far cheaper.
#   • lora_name — LoRAs are patches on top of these weights, so including
#     them would make every slider tweak look like a model swap.
_WEIGHT_INPUTS = ("unet_name", "clip_name")


def model_signature(workflow: dict) -> tuple:
    """Which base weights a graph loads — the key for detecting a swap.

    Derived from the workflow itself rather than tracked per tab, so a new
    tab gets swap handling for free and cannot forget to declare what it
    loads.
    """
    found = {}
    for node in workflow.values():
        inputs = node.get("inputs", {})
        for key in _WEIGHT_INPUTS:
            value = inputs.get(key)
            if isinstance(value, str):
                found.setdefault(key, set()).add(value)
    return tuple(sorted((k, tuple(sorted(v))) for k, v in found.items()))


class ComfyClient:
    """Small synchronous client for the ComfyUI HTTP + websocket API."""

    def __init__(self, host: str, port: int):
        self.base = f"http://{host}:{port}"
        self.ws_base = f"ws://{host}:{port}"

    def _get_json(self, path: str) -> dict:
        with urllib.request.urlopen(self.base + path, timeout=30) as resp:
            return json.loads(resp.read())

    def queue(self, workflow: dict, client_id: str) -> str:
        """Submit a workflow; return its prompt_id."""
        payload = json.dumps({"prompt": workflow, "client_id": client_id}).encode()
        req = urllib.request.Request(
            self.base + "/prompt", data=payload,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                result = json.loads(resp.read())
        except urllib.error.HTTPError as err:
            detail = err.read().decode(errors="replace")
            try:
                detail = _rejection_detail(json.loads(detail)) or detail
            except Exception:
                pass
            raise ComfyUIError(f"ComfyUI rejected the workflow: {detail}") from err
        except (urllib.error.URLError, OSError) as err:
            # Nothing listening: the server exited rather than refusing the
            # job. Raised as ComfyUIError so the UI reports it in the status
            # box like any other failure instead of an unhandled traceback.
            raise ComfyUIError(
                f"ComfyUI is not answering on {self.base} — the server has "
                "exited. This most often happens while swapping models. "
                "Check comfyui.log for its last words."
            ) from err
        prompt_id = result.get("prompt_id")
        if not prompt_id:
            raise ComfyUIError(f"No prompt_id in ComfyUI response: {result}")
        return prompt_id

    def interrupt(self) -> None:
        """Abort the prompt this instance is executing right now.

        How a running job is stopped from the queue panel. ComfyUI answers
        by aborting the *current* prompt only — anything else already
        submitted stays in its queue — which is exactly the granularity
        wanted here, because jobqueue submits one prompt at a time and
        stops feeding a batch the moment its job is cancelled.

        run() sees the abort as an `execution_interrupted` frame and
        raises ComfyUIError, so a cancel unwinds through the same path a
        failed node does.

        Never raises. A cancel that cannot reach ComfyUI has still taken
        the job off the queue, and turning that into a traceback would
        lose the part that did work.
        """
        req = urllib.request.Request(self.base + "/interrupt", data=b"",
                                     method="POST")
        try:
            with urllib.request.urlopen(req, timeout=15):
                pass
        except Exception as exc:      # noqa: BLE001 - best effort by design
            log.warning("Could not interrupt ComfyUI on %s: %s", self.base, exc)

    def upload_image(self, data: bytes, name: str) -> str:
        """Upload PNG bytes to ComfyUI's input folder.

        Returns the name (with subfolder, if any) that LoadImage
        nodes must use to reference the file.
        """
        return self._upload(data, name, "image/png")

    def upload_video(self, data: bytes, name: str) -> str:
        """Upload MP4 bytes to the input folder, for a LoadVideo node.

        The same endpoint: /upload/image stores whatever file it is sent,
        and is what ComfyUI's own LoadVideo uploads through.
        """
        return self._upload(data, name, "video/mp4")

    def _upload(self, data: bytes, name: str, mime: str) -> str:
        resp = requests.post(
            self.base + "/upload/image",
            files={"image": (name, data, mime)},
            data={"overwrite": "true"},
            timeout=120,
        )
        resp.raise_for_status()
        info = resp.json()
        stored = info.get("name", name)
        subfolder = info.get("subfolder")
        return f"{subfolder}/{stored}" if subfolder else stored

    def _vram_free(self) -> int:
        """Free VRAM across all devices, or -1 when it cannot be read."""
        try:
            stats = self._get_json("/system_stats")
        except Exception:
            return -1
        return sum(int(d.get("vram_free", 0)) for d in stats.get("devices", []))

    def free_models(self, settle_timeout: float = 45.0) -> bool:
        """Unload every model, and wait until ComfyUI has actually done it.

        The waiting is the point. /free only sets a flag that the prompt
        worker consumes between jobs, so submitting straight afterwards
        can win the race and execute with the previous models still
        resident — which is precisely the both-model-sets-loaded moment
        that gets the process OOM-killed. Polling free VRAM until it stops
        rising is the observable proxy for "the unload finished".

        Best-effort: returns False if the server never answered, and the
        caller carries on rather than blocking a job on a cleanup step.
        """
        before = self._vram_free()
        payload = json.dumps({"unload_models": True,
                              "free_memory": True}).encode()
        req = urllib.request.Request(
            self.base + "/free", data=payload,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30):
                pass
        except Exception as exc:
            log.warning("Could not ask ComfyUI to unload models: %s", exc)
            return False

        deadline = time.time() + settle_timeout
        last, stable = before, 0
        while time.time() < deadline:
            time.sleep(0.5)
            now = self._vram_free()
            if now < 0:
                return False       # server went away; ensure_alive handles it
            # Two consecutive unchanged readings after a rise means the
            # unload has finished rather than still being in progress.
            stable = stable + 1 if now == last else 0
            last = now
            if stable >= 2 and now >= before:
                log.info("Models unloaded — %.1f GB VRAM free (was %.1f)",
                         now / 1e9, max(before, 0) / 1e9)
                return True
        log.warning("Model unload did not settle within %.0fs — continuing",
                    settle_timeout)
        return False

    def _finished(self, prompt_id: str) -> bool:
        return prompt_id in self._get_json(f"/history/{prompt_id}")

    def output_images(self, prompt_id: str) -> list[str]:
        """Paths of the images a finished prompt wrote to OUTPUT_DIR."""
        entry = self._get_json(f"/history/{prompt_id}").get(prompt_id, {})
        status = entry.get("status", {})
        if status.get("status_str") == "error":
            errors = [m for m in status.get("messages", [])
                      if m and m[0] == "execution_error"]
            detail = (errors[0][1].get("exception_message")
                      if errors else "unknown execution error")
            raise ComfyUIError(f"Workflow failed: {detail}")
        paths = []
        for output in entry.get("outputs", {}).values():
            for image in output.get("images", []):
                if image.get("type") != "output":
                    continue
                path = OUTPUT_DIR / image.get("subfolder", "") / image["filename"]
                if path.exists():
                    paths.append(str(path))
        return paths

    def run(self, workflow: dict, timeout: int = 1200):
        """Generator that yields progress events, ending with a 'done' event.

        Events: {"type": "progress", "step": int, "total": int,
                 "node": str | None}
                {"type": "status", "text": str}
                {"type": "done", "images": [str, ...]}
        Uses the websocket API for live sampler progress and falls back to
        polling /history when the websocket is unavailable.
        """
        client_id = uuid.uuid4().hex
        ws = None
        try:
            ws = websocket.create_connection(
                f"{self.ws_base}/ws?clientId={client_id}", timeout=15
            )
        except Exception as exc:
            log.warning("Websocket unavailable (%s) — falling back to polling", exc)

        prompt_id = self.queue(workflow, client_id)
        deadline = time.time() + timeout
        try:
            if ws is not None:
                ws.settimeout(20)
                while True:
                    if time.time() > deadline:
                        raise ComfyUIError(
                            f"Timed out after {timeout}s waiting for the workflow"
                        )
                    try:
                        frame = ws.recv()
                    except websocket.WebSocketTimeoutException:
                        if self._finished(prompt_id):
                            break
                        continue
                    except websocket.WebSocketConnectionClosedException as err:
                        # The socket was open and went away mid-generation —
                        # the signature of ComfyUI being killed rather than
                        # failing a node, which reports execution_error.
                        raise ComfyUIError(
                            "ComfyUI closed the connection while the job was "
                            "running — the server exited mid-generation "
                            "(typically an out-of-memory kill during a model "
                            "load). Check comfyui.log for its last words."
                        ) from err
                    if isinstance(frame, bytes):  # binary preview frames — unused
                        continue
                    msg = json.loads(frame)
                    data = msg.get("data", {})
                    if data.get("prompt_id") not in (None, prompt_id):
                        continue  # event belongs to a different queued prompt
                    mtype = msg.get("type")
                    if mtype == "progress":
                        # `node` says which sampler the steps belong to:
                        # a two-stage graph (Wan 14B) counts 0..max twice,
                        # and eta.py times each stage on its own.
                        yield {"type": "progress",
                               "step": data.get("value", 0),
                               "total": data.get("max", 0),
                               "node": data.get("node")}
                    elif mtype == "execution_error":
                        raise ComfyUIError(
                            data.get("exception_message", "execution error")
                        )
                    elif mtype == "execution_interrupted":
                        raise ComfyUIError("Execution was interrupted")
                    elif mtype == "executing" and data.get("node") is None:
                        break  # this prompt finished
            else:
                while not self._finished(prompt_id):
                    if time.time() > deadline:
                        raise ComfyUIError(
                            f"Timed out after {timeout}s waiting for the workflow"
                        )
                    yield {"type": "status", "text": "generating..."}
                    time.sleep(2)
        finally:
            if ws is not None:
                ws.close()
        paths = self.output_images(prompt_id)
        _fire_output_hooks(paths)
        yield {"type": "done", "images": paths}


client = ComfyClient(COMFY_HOST, COMFY_PORT)

# Video jobs go to their own ComfyUI instance when EMBER_WAN_PARALLEL=1
# (so a quick image render never waits behind a 5-minute video); otherwise
# they share the main instance's queue.
wan_client = ComfyClient(COMFY_HOST, WAN_COMFY_PORT) if WAN_PARALLEL else client
