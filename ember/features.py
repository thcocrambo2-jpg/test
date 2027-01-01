"""Feature flags — which tabs are built and which assets are downloaded.

Every tab is a feature with a stable key. A feature that is off costs
nothing at all: its routes refuse, its custom node packs are not
installed, and its weights are not downloaded.

**The license decides, and nothing else.** The set comes from the
`features` array on the license document, returned by the license server
in the acquire response. There is no environment variable that can switch
a tab on or off — a licence one variable away from being bypassed is not
a licence, and an env override that could only turn things *off* still
left the download bill and the entitlement disagreeing about what a pod
was for.

    features: ["krea_t2i", "gallery", "wan_i2v"]   exactly those tabs
    features: []                                   nothing
    field absent / null                            the defaults below

The server resolves that array from the license's plan before sending it,
so what arrives here is always a flat list of keys. This module knows
nothing about plans, prices or tiers, and should not learn.

The absent case exists for keys issued before entitlements did. It is a
fallback, not a mode: it logs a warning, because "whatever this build
happens to default to" is a moving target and every real key should say
what it grants.

The one thing that can override the licence is `Feature.enabled` in the
registry below, and it can only ever say *no*: a tab switched off there is
not built even for a licence that grants it. That is a build-time kill
switch for a tab that is written but not launched — changing it means
shipping a new binary, so it is nothing a licence can be talked into.

Order of operations is why resolve() is called rather than run on import:
the answer is not known until the license check in app.py has returned,
which is after most modules have been imported. Every caller in the app
asks through enabled() at call time, so a value that only exists after
step 2 still reaches all of them.
"""

from dataclasses import dataclass
from enum import Enum

from ember import guest
from ember.logs import log


class Key(str, Enum):
    """The feature keys, as constants rather than loose strings.

    Every one of these is also a wire value — it appears in license
    documents, in the licence server's catalogue, and in the acquire
    response — so the *value* is the contract and must never change. The
    member name is local and can be renamed freely.

    A `str` subclass on purpose, not a bare Enum: the keys arrive from the
    server as plain strings and land in plain-string dicts, and inheriting
    from str means `Key.WAN_I2V == "wan_i2v"`, `d["wan_i2v"]` and
    `d[Key.WAN_I2V]` are all interchangeable. Nothing has to convert at the
    boundary, and a caller that still passes a literal keeps working.

    `str, Enum` rather than 3.11's StrEnum because build.sh compiles with
    whatever python3 the pod has; the explicit __str__ is what makes
    f-strings and log output print "wan_i2v" instead of "Key.WAN_I2V" on
    every version, which StrEnum would have given for free.
    """

    KREA_T2I = "krea_t2i"
    KREA_V2_T2I = "krea_v2_t2i"
    ZIMAGE_T2I = "zimage_t2i"
    QWEN21_T2I = "qwen21_t2i"
    ANIMA_T2I = "anima_t2i"
    MOSS_T2I = "moss_t2i"
    GALLERY = "gallery"
    KREA_EDIT = "krea_edit"
    KREA_V2_EDIT = "krea_v2_edit"
    KREA_EDIT_V2 = "krea_edit_v2"
    QWEN21_EDIT = "qwen21_edit"
    QWEN_EDIT_2511 = "qwen_edit_2511"
    WAN_I2V = "wan_i2v"
    MINIMAX_I2V = "minimax_i2v"
    MINIMAX_T2V = "minimax_t2v"
    MINIMAX_R2V = "minimax_r2v"
    COMMUNITY_PROMPTS = "community_prompts"
    ZIMAGE_REFINE = "zimage_refine"
    FACE_LORA = "face_lora"

    __str__ = str.__str__


@dataclass(frozen=True)
class Feature:
    """One gateable tab.

    key     stable id — used in the license document's `features` array,
            in the license-validator's FEATURE registry, and in the logs.
            Never change one once it ships: a key is compiled into every
            binary that has gone out, so renaming one drops that tab for
            anyone on an older build. The label is the safe thing to
            reword. There is no alias map — an old key is simply unknown.
    label   the tab title *this build ships with*. The server sends one
            too, from the features collection, and that wins — see
            label_for(). This is the fallback: what the tab is called on a
            dry run, against a server too old to send labels, or for a key
            the catalogue does not describe. Keep it readable rather than
            treating it as dead weight; it is what a customer sees whenever
            the network answer is missing.
    default whether it is on for a license that names no features at all.
    enabled whether this build will construct the tab **at all**. False is
            a kill switch for a tab that is written but not launched, or
            one being withdrawn: no licence can turn it back on, so it
            costs nothing to leave the code in place while the feature
            waits. It is deliberately not the same lever as the licence
            server's `enabled` flag on the features collection — that one
            decides what the pricing page advertises and never touches an
            entitlement, this one decides what this binary can build. A
            licence granting a disabled feature is honoured for everything
            else it grants and logs that this one was dropped.
    needs   asset groups download_everything must fetch for this tab.

    `key` and `needs` are separate namespaces that happen to overlap. A key
    names a *tab*; a group names a *set of weights* several tabs can share,
    and downloads.py is keyed on the latter. Renaming a tab therefore never
    touches a download — which is why "krea_v2_t2i" needs the group still
    called "v2".
    """

    key: Key
    label: str
    default: bool = False
    enabled: bool = True
    needs: tuple[str, ...] = ()


# Asset groups rather than a per-feature file list, because several
# features share one set of weights: Single and Edit both decode with the
# same Qwen image VAE ("krea2"), the two V2 tabs with the Wan 2.1 VAE
# ("v2"), and all four share the text encoder. downloads.py works from the
# union of the groups the enabled features asked for, so enabling Edit on
# its own still fetches the pieces it cannot run without, and enabling both
# Single and Edit fetches them once.
#
# "catalog" is the one group whose contents are not fixed here or in a
# pipeline's constants.py: it is every model and LoRA the catalogue
# (ember.licensing.catalog, from the licence server) lists for the enabled
# features
# that name it. Each Krea tab names it, so do Z-Image, both Qwen 2.1
# tabs, Qwen Edit 2511, Anima and MOSS, and so do the MiniMax tabs for their
# LoRAs; downloads.download_catalog reads the
# lists of exactly
# those that are on — so a feature's own models are what it pulls in, not
# a group-wide set, and a file two tabs share is fetched once.
FEATURES = (
    Feature(Key.KREA_T2I, "🎨 Krea2", default=True,
            needs=("text_encoder", "krea2", "catalog")),
    Feature(Key.KREA_V2_T2I, "🔶 Krea2 V2", default=True,
            needs=("text_encoder", "v2", "catalog")),
    # Its own text encoder, VAE and upscale model ("zimage"); the diffusion
    # model is a catalogue record, like Krea's, and so are its LoRAs.
    Feature(Key.ZIMAGE_T2I, "⚡ Ember Lite", needs=("zimage", "catalog")),
    # Qwen 2.1 Reference's encoder and VAE ("qwen21") and a catalogue
    # model; a licence with both tabs fetches the files once.
    Feature(Key.QWEN21_T2I, "🌄 Qwen 2.1", needs=("qwen21", "catalog")),
    # Its own text encoder ("anima"), the Qwen image VAE it shares with
    # Krea ("krea2"), and a catalogue model.
    Feature(Key.ANIMA_T2I, "🌸 Anima", needs=("anima", "krea2", "catalog")),
    # Its own text encoder, VAE and 8-step LoRA ("moss") and a catalogue
    # model.
    Feature(Key.MOSS_T2I, "🌿 MOSS", needs=("moss", "catalog")),
    Feature(Key.GALLERY, "🖼️ Gallery", default=True),
    Feature(Key.KREA_EDIT, "✨ Krea2 Edit",
            needs=("text_encoder", "krea2", "edit_lora", "catalog")),
    # The same instruction-edit recipe on the V2 pipeline, so it needs the
    # "v2" VAE rather than "krea2" — and the edit LoRA, which is the one
    # pipeline file the two edit tabs do share.
    Feature(Key.KREA_V2_EDIT, "🔷 Krea2 V2 Edit",
            needs=("text_encoder", "v2", "edit_lora", "catalog")),
    # The same tab on the Identity / General Edit V2 LoRAs ("edit_lora_v2")
    # in place of v1.2. Those are licensed for non-commercial use only, so
    # the licence server keeps it on no plan until a commercial licence is
    # in place.
    Feature(Key.KREA_EDIT_V2, "💠 Krea2 Edit V2",
            needs=("text_encoder", "v2", "edit_lora_v2", "catalog")),
    # Its own text encoder and VAE ("qwen21"); the diffusion model is a
    # catalogue record, like Z-Image's, and so are its LoRAs.
    Feature(Key.QWEN21_EDIT, "🧩 Qwen 2.1 Reference",
            needs=("qwen21", "catalog")),
    # Qwen-Image-Edit-2511: its own text encoder and Lightning LoRAs
    # ("qwen_edit"), the Qwen image VAE it shares with Krea ("krea2"), and
    # a catalogue model and LoRA list, like Qwen 2.1's.
    Feature(Key.QWEN_EDIT_2511, "🪄 Qwen Edit 2511",
            needs=("qwen_edit", "krea2", "catalog")),
    # "catalog" for its checkpoints, which are catalogue models — the
    # built-in pair when the licence server lists none (catalog.py).
    Feature(Key.WAN_I2V, "🎬 Wan Video", needs=("wan", "catalog")),
    # Two tabs, one graph, one download. The core MiniMax node takes an
    # optional first frame, so text-to-video is image-to-video without the
    # upload — sold as two features, but the weights they need are the same
    # ~56 GB, which is why both name the one group. "catalog" is for their
    # checkpoints and LoRA lists, fetched per tab like the Krea tabs'.
    Feature(Key.MINIMAX_I2V, "🎥 MiniMax I2V",
            needs=("minimax", "catalog")),
    Feature(Key.MINIMAX_T2V, "🎞️ MiniMax T2V",
            needs=("minimax", "catalog")),
    # Reference to video: the same shared encoder and VAEs, and a ref2va
    # checkpoint from the catalogue (Eros Max's beta5 is one). "minimax"
    # also brings the fl2v turbo LoRA, which this tab never loads — 2 GB a
    # licence granted only this tab carries for nothing.
    Feature(Key.MINIMAX_R2V, "🖼️ MiniMax R2V",
            needs=("minimax", "catalog")),
    # Reads the library through the licence server, so it needs no weights
    # of its own. Its cards load into whichever tab made them; a card for
    # a tab this licence does not grant still shows its picture, it just
    # cannot be used.
    Feature(Key.COMMUNITY_PROMPTS, "🌟 Prompt Library", default=True),
    # Not a tab: the ⚡ Ember Lite refine section on the image tabs, which
    # re-renders every result with Z-Image. Z-Image's pipeline files
    # ("zimage") and its own catalogue list for the model ("catalog"), so
    # a key can have the refine without the Ember Lite tab. See ADDONS.
    Feature(Key.ZIMAGE_REFINE, "⚡ Ember Lite refine",
            needs=("zimage", "catalog")),
    # Train a face LoRA on Krea 2 Raw and publish it as a private LoRA.
    # For hand-picked licences only, never on a plan. No weights of its
    # own: training reuses the Krea2 V2 tab's model and fetches what else
    # it needs at the first run (ember/trainer), so needs=() and the route
    # gate is the whole of it — see ember/web/routes/face_lora.py.
    Feature(Key.FACE_LORA, "🎭 Face LoRA"),
)

# Features that switch fields on other tabs on rather than a tab of their
# own (Field.feature). They have no schema, no route and no navigation
# entry; scripts/check_routes.py exempts them from "every key owns a tab".
ADDONS = (Key.ZIMAGE_REFINE,)

BY_KEY = {feature.key: feature for feature in FEATURES}

# Every key in the enum must have a Feature behind it, or enabled() would
# quietly answer False for a tab that exists — the exact silent-empty-UI
# failure _state() refuses to allow. Checked at import because it can only
# ever be broken by editing this file.
_missing = [key for key in Key if key not in BY_KEY]
if _missing:
    raise RuntimeError(
        f"features.Key has no entry in FEATURES: {', '.join(_missing)}"
    )

# Populated by resolve(). Empty until then, which is a state the readers
# below refuse to answer from rather than guess at — see _state().
_enabled: dict[str, bool] = {}
_resolved = False
# Tab titles the server sent, by feature key. Empty on a dry run and
# against a server too old to send them, which is why every read goes
# through label_for() and falls back to the registry rather than reading
# this directly.
_labels: dict[str, str] = {}


def resolve(entitlements: list[str] | None,
            labels: dict[str, str] | None = None) -> None:
    """Work out which features are on from the license, and cache it.

    `entitlements` is the license document's `features` array as returned
    by the license server (licensing.entitlements()). None means the
    document said nothing, and the registry defaults apply.

    `labels` is the matching tab titles from the server's features
    collection (licensing.feature_labels()), which is the source of truth
    for what a tab is called — see label_for(). Optional because the dry
    run resolves features without ever contacting the server.

    Unknown keys are warned about and ignored rather than rejected: the
    server and this registry deploy separately, so a key issued for a tab
    this build does not have yet must not stop the app from starting.

    A feature marked `enabled=False` in the registry is forced off at the
    end, whatever the licence said — see Feature.enabled.
    """
    global _resolved

    if entitlements is None:
        state = {feature.key: feature.default for feature in FEATURES}
        log.warning(
            "This license does not list any features — falling back to the "
            "built-in defaults (%s). Set a `features` array on the license "
            "to control this.",
            ", ".join(key for key, on in state.items() if on),
        )
    else:
        state = {feature.key: False for feature in FEATURES}
        for raw in entitlements:
            key = str(raw).strip().lower().replace("-", "_").replace(" ", "_")
            if not key:
                continue
            if key not in state:
                log.warning(
                    "This license grants unknown feature %r — ignoring it. "
                    "This build knows: %s", raw, ", ".join(BY_KEY),
                )
                continue
            state[key] = True

    # Applied after both branches, so it holds for the defaults as much as
    # for a licence: a tab switched off in this build is off, and saying so
    # in the log is the only way the difference between "not granted" and
    # "not shipped yet" is visible from a pod.
    withheld = [feature.key for feature in FEATURES
                if not feature.enabled and state.get(feature.key)]
    if withheld:
        log.warning(
            "Feature(s) %s are granted but disabled in this build — not "
            "building their tabs.", ", ".join(withheld),
        )
    for feature in FEATURES:
        if not feature.enabled:
            state[feature.key] = False

    _enabled.clear()
    _enabled.update(state)

    # Blank and non-string values are dropped rather than stored, so
    # label_for() never has to re-check them and a feature row with an
    # empty name in Atlas falls back to the registry instead of rendering
    # a nameless tab.
    _labels.clear()
    for key, label in (labels or {}).items():
        if isinstance(label, str) and label.strip():
            _labels[str(key)] = label.strip()

    _resolved = True


def _state() -> dict[str, bool]:
    """The resolved flags, or a loud failure if nothing resolved them.

    Raising beats returning "everything off": the symptom of the latter is
    a pod that boots, downloads nothing and shows an empty UI, which reads
    as a licensing problem and is really a call-order bug in app.py.
    """
    if not _resolved:
        raise RuntimeError(
            "features.resolve() has not been called — the license "
            "entitlements are not known yet. app.py must call it straight "
            "after licensing.acquire_or_exit()."
        )
    return _enabled


def enabled(key: str | Key) -> bool:
    """True if `key` is switched on. Unknown keys are off, and say so.

    Call this rather than caching the result in a module constant:
    entitlements are resolved after the license check, i.e. after most
    modules have already been imported, and a constant captured at import
    time would still be holding a default.
    """
    state = _state()
    if key not in BY_KEY:
        log.warning("Unknown feature %r treated as disabled", key)
        return False
    # An add-on gates a field, not a tab, so it follows the tab it is on.
    return state.get(key, False) and (key in ADDONS or guest.allows(key))


def label_for(key: str | Key) -> str:
    """What to title this feature's tab, server first.

    The features collection on the licence server is the source of truth,
    so a tab can be renamed in Atlas and every pod picks the new name up
    on its next start with nothing rebuilt. Three things have to keep
    working when that answer is not there, and all of them land on the
    registry label:

      * the dry run (`--features`), which never calls the server at all
      * a server too old to send `feature_info`
      * a key the catalogue does not describe, which is the same
        deploy-skew case the rest of this module already tolerates

    Unknown keys are title-cased rather than raising. This is called while
    the Blocks tree is being built, and a tab with an ugly name beats a UI
    that will not construct.
    """
    label = _labels.get(key)
    if label:
        return label
    known = BY_KEY.get(key)
    if known is not None:
        return known.label
    return key.replace("_", " ").title()


def assets() -> frozenset[str]:
    """The union of asset groups the enabled features need downloaded."""
    state = _state()
    return frozenset(
        group
        for feature in FEATURES
        if state.get(feature.key)
        for group in feature.needs
    )


def needs(group: str) -> bool:
    """True if any enabled feature needs this asset group."""
    return group in assets()


def enabled_needing(group: str) -> tuple[Key, ...]:
    """Enabled feature keys whose `needs` include this group, in registry order.

    For a group whose contents depend on *which* features asked for it
    rather than only on whether any did — "catalog", where each feature
    brings its own model and LoRA lists.
    """
    state = _state()
    return tuple(f.key for f in FEATURES
                 if state.get(f.key) and group in f.needs)


def enabled_keys() -> tuple[Key, ...]:
    """Enabled feature keys, in registry order."""
    state = _state()
    return tuple(f.key for f in FEATURES
                 if state.get(f.key) and guest.allows(f.key))


def summary() -> str:
    """One line naming what is on and what is off, for the startup log."""
    state = _state()
    on = [f.key for f in FEATURES if state.get(f.key)]
    off = [f.key for f in FEATURES if not state.get(f.key)]
    return (f"on: {', '.join(on) or '(nothing)'}"
            f" · off: {', '.join(off) or '(nothing)'}")
