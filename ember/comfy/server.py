"""GPU detection + ComfyUI server launch.

GPUs are detected dynamically — nothing is hardcoded to cuda:0/cuda:1.
With two GPUs the workflow (workflow.py) pins the text encoder + VAE to
gpu:1, leaving all of gpu:0 to the ~13 GB diffusion model. With one GPU,
ComfyUI's built-in dynamic VRAM management handles everything by itself,
so the app never fails because a second GPU is missing.

GPU detection runs at import time (mirroring the original startup order),
so importing this module on a machine without an NVIDIA GPU raises.
"""

import json
import os
import platform
import subprocess
import time
import urllib.request

from ember.comfy.setup import attention_args, runtime_python
from ember.logs import log
from ember.settings import (
    COMFY_DIR,
    COMFY_HOST,
    COMFY_LOG,
    COMFY_PORT,
    KREA_RESERVE_VRAM_GB,
    OUTPUT_DIR,
    TEMP_DIR,
    WAN_COMFY_PORT,
    WAN_PARALLEL,
    WAN_RESERVE_VRAM_GB,
)


def detect_gpus() -> list[str]:
    """Return the names of visible NVIDIA GPUs (empty list if none)."""
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30,
        )
        if result.returncode != 0:
            return []
        return [line.strip() for line in result.stdout.splitlines() if line.strip()]
    except (OSError, subprocess.TimeoutExpired):
        return []


GPUS = detect_gpus()
GPU_COUNT = len(GPUS)
for _i, _name in enumerate(GPUS):
    log.info("GPU %d: %s", _i, _name)
if GPU_COUNT == 0:
    raise RuntimeError(
        "No NVIDIA GPU visible (nvidia-smi returned nothing). "
        "Deploy this pod with at least one NVIDIA GPU attached."
    )
log.info(
    "Placement plan: diffusion model → gpu:0%s",
    ", text encoder + VAE → gpu:1" if GPU_COUNT >= 2
    else " (single GPU: dynamic VRAM management handles offloading)",
)


def _is_wsl() -> bool:
    """True when the running kernel is WSL2's — Docker Desktop's included.

    The same two suffixes ComfyUI's own model_management.is_wsl() tests.
    Mirrored rather than imported: ComfyUI runs as a subprocess under its
    own interpreter (runtime_python), so its modules are not importable
    from this process.
    """
    return platform.uname().release.endswith(
        ("-Microsoft", "microsoft-standard-WSL2")
    )


def dynamic_vram_args() -> tuple[str, ...]:
    """--enable-dynamic-vram where ComfyUI would otherwise switch it off.

    ComfyUI's main.py gates DynamicVRAM — the comfy-aimdo weight streaming
    that is what lets a model larger than VRAM run at all — behind
    `not is_wsl()`. Docker Desktop's VM kernel ends in
    'microsoft-standard-WSL2', so a container running there trips a check
    meant for ComfyUI started inside a WSL distro: aimdo imports, logs its
    version, and is then never initialised. The legacy static loader takes
    over, and Krea 2 on an 8 GB card dies with 'Allocation on device' —
    the same workflow that works run natively on Windows, where is_wsl()
    is False and the streaming path is on.

    The flag is main.py's own escape hatch for this ("Enable dynamic VRAM
    on systems where it's not enabled by default"). Passed only under WSL
    so a Linux host keeps ComfyUI's unforced behaviour: there DynamicVRAM
    is already on by default, and forcing it would also suppress the
    torch < 2.8 fallback main.py prints instead of initialising aimdo.
    """
    return ("--enable-dynamic-vram",) if _is_wsl() else ()


def _server_alive(timeout: float = 3.0, port: int = COMFY_PORT) -> bool:
    try:
        with urllib.request.urlopen(
            f"http://{COMFY_HOST}:{port}/system_stats", timeout=timeout
        ):
            return True
    except Exception:
        return False


def start_comfyui(port: int = COMFY_PORT, log_path=COMFY_LOG, extra_args=()):
    """Start ComfyUI as a background process (reuses a live server on restart).

    `extra_args` lets callers pass flags like --reserve-vram when a second
    instance (the Wan video server, EMBER_WAN_PARALLEL=1) has to share the
    GPU with this one.
    """
    if _server_alive(port=port):
        log.info("ComfyUI already running on port %d — reusing it", port)
        return None
    env = os.environ.copy()
    env.pop("CUDA_VISIBLE_DEVICES", None)  # make sure ComfyUI sees every GPU
    # stdout below is a log FILE, and Python picks the encoding for a
    # redirected stream from the ANSI code page rather than from the
    # console — cp1252 on a typical Windows machine even when the console
    # itself is UTF-8. One non-ASCII byte from any custom node then raises
    # UnicodeEncodeError inside the print, Python reports "lost sys.stderr"
    # and ComfyUI dies with exit 1 before it has served anything.
    #
    # That is not hypothetical: RES4LYF's helper_sigma_preview_image_preproc
    # holds a Δ in a line that also trips SyntaxWarning, so the warning text
    # carries the character. The warning is emitted only while the module is
    # compiled to bytecode, which makes this a first-import failure — and a
    # permanent one, because the process dies before the .pyc can be written,
    # so the next start compiles it again and fails the same way.
    #
    # setdefault, not assignment: a caller who has deliberately set an
    # encoding keeps it.
    env.setdefault("PYTHONIOENCODING", "utf-8")
    # Not sys.executable: compiled with Nuitka that is this binary, and
    # ComfyUI needs a real interpreter (see bootstrap.runtime_python).
    cmd = [
        runtime_python(), "main.py",
        "--listen", COMFY_HOST,
        "--port", str(port),
        "--output-directory", str(OUTPUT_DIR),
        "--temp-directory", str(TEMP_DIR / "comfy_temp"),
        "--disable-auto-launch",
        # Keeps the prompt and workflow out of saved PNGs and videos
        # (SaveImage, SaveVideo). Nothing here reads them back: recipes
        # live in OUTPUT_DIR/.recipes.jsonl.
        "--disable-metadata",
        # Here rather than at the call sites so the Wan instance and the
        # ensure_alive() restart get them too, not just the main one.
        *dynamic_vram_args(),
        *attention_args(),
        *[str(a) for a in extra_args],
    ]
    log.info("Starting ComfyUI on port %d (logs → %s)", port, log_path)
    log_handle = open(log_path, "a")
    return subprocess.Popen(
        cmd, cwd=COMFY_DIR, env=env,
        stdout=log_handle, stderr=subprocess.STDOUT,
    )


def log_tail(log_path=COMFY_LOG, lines: int = 20) -> str:
    """The last `lines` of a ComfyUI log, for reporting why it stopped.

    When the server is killed rather than raising, its last words are the
    only evidence there is — and they live in a file nobody reads until
    something breaks. Surfacing them beats "Connection refused".
    """
    try:
        return "\n".join(
            log_path.read_text(errors="replace").splitlines()[-lines:]
        )
    except OSError:
        return f"<could not read {log_path}>"


def ensure_alive(port: int = COMFY_PORT, log_path=COMFY_LOG) -> tuple[bool, str]:
    """Check the server is up, restarting it once if it is not.

    ComfyUI is only waited for at startup, so a mid-session death (an OOM
    kill during a model swap, a segfault in a custom node) left every
    later job failing with a bare ECONNREFUSED and the app needing a
    manual restart. This makes that recoverable and, more importantly,
    legible: the returned message carries the log tail explaining the
    exit.

    Returns (alive, message). The message is empty while nothing was
    wrong, so a healthy path stays silent.
    """
    if _server_alive(port=port):
        return True, ""
    tail = log_tail(log_path)
    log.error("ComfyUI on port %d is not responding — it exited. "
              "Last log lines:\n%s", port, tail)
    # Restart with the same VRAM reservation the original instance had, or
    # the two parallel instances stop respecting each other's budget.
    extra_args = ()
    if WAN_PARALLEL:
        reserve = (WAN_RESERVE_VRAM_GB if port == WAN_COMFY_PORT
                   else KREA_RESERVE_VRAM_GB)
        extra_args = ("--reserve-vram", str(reserve))
    try:
        process = start_comfyui(port=port, log_path=log_path,
                                extra_args=extra_args)
        wait_for_comfyui(process, port=port, log_path=log_path)
    except Exception as exc:
        return False, (
            f"❌ ComfyUI (port {port}) died and could not be restarted: {exc}\n\n"
            f"Its last log lines were:\n{tail}"
        )
    log.info("ComfyUI on port %d restarted", port)
    return True, (
        f"⚠️ ComfyUI (port {port}) had died and was restarted — the first job "
        "will be slow while models reload. Its last log lines before the "
        f"exit were:\n{tail}"
    )


def node_registered(class_type: str, port: int = COMFY_PORT) -> bool:
    """True if the running ComfyUI has that node class registered.

    /object_info/<class> is the cheap form of the endpoint — it returns
    just that node's schema (an empty object when it is unknown) instead
    of the multi-megabyte full listing.
    """
    try:
        with urllib.request.urlopen(
            f"http://{COMFY_HOST}:{port}/object_info/{class_type}", timeout=30
        ) as resp:
            return bool(json.loads(resp.read()))
    except Exception:
        return False


def node_has_input(class_type: str, name: str,
                   port: int = COMFY_PORT) -> bool:
    """True if the running ComfyUI's `class_type` takes an input `name`.

    For a pack whose newer release adds an input: ComfyUI ignores inputs a
    node does not declare, so an old checkout would run the graph and
    silently drop the setting rather than refuse it.
    """
    try:
        with urllib.request.urlopen(
            f"http://{COMFY_HOST}:{port}/object_info/{class_type}", timeout=30
        ) as resp:
            spec = json.loads(resp.read()).get(class_type, {})
        declared = spec.get("input", {})
        return any(name in declared.get(kind, {})
                   for kind in ("required", "optional"))
    except Exception:
        return False


def _custom_node_traceback(log_path, needle: str) -> str:
    """The traceback ComfyUI logged for a custom node it could not import.

    ComfyUI ends a failed import with a 'Cannot import <path> module for
    custom nodes: ...' line, so find that and walk back to the Traceback
    header above it.
    """
    try:
        lines = log_path.read_text(errors="replace").splitlines()
    except OSError:
        return ""
    for i, line in enumerate(lines):
        if "Cannot import" in line and needle in line:
            start = i
            for j in range(i - 1, max(0, i - 80), -1):
                if lines[j].lstrip().startswith("Traceback"):
                    start = j
                    break
            return "\n".join(lines[start:i + 1])
    # No import error logged — fall back to anything mentioning the pack.
    hits = [ln for ln in lines if needle.lower() in ln.lower()]
    return "\n".join(hits[-15:])


def verify_custom_node(class_type: str, needle: str, node_dir,
                       log_path=COMFY_LOG, port: int = COMFY_PORT) -> bool:
    """Log whether a custom node loaded, with the traceback when it did not.

    Without this a failed import is silent until a workflow is submitted
    and ComfyUI rejects it with a bare "node not found" — the real cause
    only ever reaches comfyui.log, which nobody reads until something
    breaks. Purely diagnostic: it never raises and never blocks startup.
    """
    try:
        if node_registered(class_type, port):
            log.info("Custom node %s is registered", class_type)
            return True
        log.error(
            "Custom node %s did NOT load — ComfyUI will reject the workflow "
            "that uses it.", class_type,
        )
        log.error("  files on disk: %s (nodes.py present: %s)",
                  node_dir, (node_dir / "nodes.py").exists())
        detail = _custom_node_traceback(log_path, needle)
        log.error("  ComfyUI said:\n%s",
                  detail or f"<nothing about {needle} in {log_path}>")
        return False
    except Exception as exc:  # diagnostics must never break startup
        log.warning("Could not verify custom node %s: %s", class_type, exc)
        return False


def verify_core_node(class_type: str, since: str,
                     port: int = COMFY_PORT) -> bool:
    """Log whether a *core* node is registered — which is a version check.

    verify_custom_node explains a pack that failed to import. This is the
    other way a node can be missing: the ComfyUI checkout predates the
    release the node first shipped in. That is a pin problem rather than
    an import problem, so the message names the release and the thing that
    moves the checkout (bootstrap.repin_checkout, which runs on every start
    and logs why it could not). Diagnostic like its sibling: it never
    raises and never blocks startup — the tab still refuses at generation
    time with a message of its own; this says why, once, where somebody
    reading the startup log will see it.
    """
    try:
        if node_registered(class_type, port):
            log.info("Core node %s is registered", class_type)
            return True
        log.error(
            "Core node %s is NOT registered — the ComfyUI checkout at %s "
            "predates %s, which is where it first shipped. The tab built on "
            "it will refuse every job until the checkout is moved to the "
            "revision scripts/PINS.json records (the app tries on every "
            "start; look above for why it could not).",
            class_type, COMFY_DIR, since,
        )
        return False
    except Exception as exc:  # diagnostics must never break startup
        log.warning("Could not verify core node %s: %s", class_type, exc)
        return False


def wait_for_comfyui(process, timeout: int = 300,
                     port: int = COMFY_PORT, log_path=COMFY_LOG) -> None:
    """Block until the ComfyUI API answers; raise with the log tail if it dies."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if process is not None and process.poll() is not None:
            tail = log_path.read_text()[-3000:] if log_path.exists() else "<no log>"
            raise RuntimeError(
                f"ComfyUI exited during startup (code {process.returncode}). "
                f"Log tail:\n{tail}"
            )
        if _server_alive(port=port):
            with urllib.request.urlopen(
                f"http://{COMFY_HOST}:{port}/system_stats", timeout=10
            ) as resp:
                stats = json.loads(resp.read())
            for dev in stats.get("devices", []):
                log.info(
                    "ComfyUI device: %s (%.1f GB VRAM)",
                    dev.get("name"), dev.get("vram_total", 0) / 1e9,
                )
            log.info("ComfyUI API on port %d is ready", port)
            return
        time.sleep(2)
    raise TimeoutError(f"ComfyUI did not answer within {timeout}s — check {log_path}")
