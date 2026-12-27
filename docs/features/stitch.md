# Stitch

Join videos from the Gallery, in an order you choose, into one new video
with hard cuts. Any clip can be trimmed first, and a single video can be
trimmed on its own.

## Using it

1. In the Gallery, tick two or more videos. Pictures in the selection are
   left out.
2. Press **🎞️ Stitch** in the selection bar.
3. Put the clips in order: drag a row, or use ↑ and ↓. **✕** leaves one
   out.
4. To trim a clip, press its **✂️** (see below).
5. Press **Stitch N videos**. A progress bar follows it. The panel can be
   closed; the stitch keeps going.

The new video appears in the Gallery as `stitched/stitch_<when>.mp4`, like
any other output: download it, like it, delete it.

Limits: 2 to 30 clips (or 1, trimmed), and one stitch at a time. Starting a second one while
the first runs is refused until it finishes or is cancelled.

## Trimming

**✂️** on a clip opens a player under it, with a **Start** and an **End**
in seconds. Type them, or play to a spot and press **⇤ Start here** or
**End here ⇥**. **▶ Play the kept part** loops just what will be kept, and
**Reset** keeps the whole clip again. A trimmed row shows its range.

With one video ticked, the selection bar shows **✂️ Trim** instead. The
panel opens on that clip's trim, and **Save trimmed copy** writes
`stitched/trim_<when>.mp4`. The original is never changed.

A trimmed clip is always re-encoded, so the cut lands on the exact frame.
A copy can only cut on a keyframe, up to a second or two away. A trim must
keep at least 0.1 s, and an end past the clip's end means the end.

## Copy or re-encode

- **Copy**: when nothing is trimmed and every clip has the same streams (codec, size, frame rate,
  pixel format, and the same audio or none), the clips are joined without
  re-encoding. That takes seconds and loses nothing. Clips from one model at
  one setting are the usual case.
- **Re-encode**: anything else, such as MiniMax beside Wan, two sizes, or
  sound on some clips and not others. Every clip is fitted inside the first
  clip's frame (letterboxed, not stretched) at its frame rate, and a silent
  clip gets silence when any other has sound. It takes about as long as the
  video plays. If a copy fails, the stitch re-encodes instead.

The stitched video carries no prompt or other tags, in step with ComfyUI's
`--disable-metadata`.

## Beside generation

Stitching runs FFmpeg on the CPU, in its own process, and never touches
ComfyUI, the GPU or the generation queue, so renders carry on. A re-encode
uses at most 2 CPU threads (`ENCODE_THREADS`), so it does not starve a
render of the CPU it also needs.

A stitched video has no recipe, so **Load settings** has nothing to load
for it, and Pic drop shows it only when it is liked.

## How it fits together

| Piece | Where |
| --- | --- |
| Probing, copy or encode, the job | `ember/web/stitch.py` |
| API: `GET /stitch`, `POST /stitch` (`ids`, optional `trims`), `POST /stitch/cancel` | `ember/web/routes/media.py`, gated on the Gallery feature |
| The panel | `webui/src/features/gallery/StitchPanel.tsx` |
| The selection bar button | `webui/src/features/gallery/Gallery.tsx` |

It needs `ffmpeg` and `ffprobe` on `PATH`; the Docker image has both. Without
them, starting a stitch answers with an error and nothing else changes.
