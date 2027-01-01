# Studio

A simple video editor, in the style of CapCut, for cutting Gallery videos
together. Add clips to a timeline, trim their ends, cut parts out of the
middle, put them in any order, use the same clip more than once, and
export one new video into the Gallery. The videos you cut from are never
changed.

Studio replaced the Gallery's Stitch panel. Videos that panel made stay in
`stitched/`.

## Opening it

- **Library → 🎬 Studio** in the navigation. It opens the project you had
  open last, or the project list.
- In the Gallery, tick one or more videos and press **🎬 Studio** in the
  selection bar. That makes a new project with those videos on the
  timeline. Pictures in the selection are left out.
- In the Gallery's viewer, **🎬 Studio** on a video makes a new project with
  just that video. On a video exported from Studio the button is **Open
  project** and reopens the project it came from.

Studio is shown to any licence with the Gallery.

## Editing

The screen has a preview on top, the timeline under it, and a row of tools.
The white line in the middle of the timeline is the playhead. The clips
move under it: grab the timeline anywhere (a clip or empty space) and
drag it left or right to move through the video, with the mouse or a
finger. The mouse wheel and the scroll bar work too, and it moves by
itself while playing.

| To | Do |
| --- | --- |
| Add clips | **＋ Add**. Liked videos are shown first; **All videos** and the search box find the rest. Tap videos to pick them (the number is the order they go in), then **Add N to timeline**. They go after the selected clip, or at the end. |
| Select a clip | Tap it. Tap it again, or tap an empty part of the timeline, to let go. |
| Trim a clip | Select it and drag the handle at either end. The preview shows the frame at the edge while you drag. |
| Untrim | Drag an end back out. Every piece keeps the whole video behind it, so pulling an end outward brings back what was cut, up to the video's own start or end. That holds for a split half and a duplicate too. |
| Cut out a middle part | Put the playhead at the start of the part and press **✂ Split**, then at its end and split again. Select the piece between and press **🗑 Delete**. The gap closes by itself. |
| Use a part twice | Select it and press **⧉ Duplicate**: the copy, trimmed the same way, goes right after it and is selected. Or add the same video again. |
| Reorder | Press and hold a clip without moving (about a third of a second) until it lifts, then drag it. The lifted clip follows the pointer, a line shows where it will land, and near either edge the timeline scrolls on by itself. A quick drag moves the timeline instead. **◀ Left** and **▶ Right** move the selected clip one place. |
| Undo | **↶ Undo** and **↷ Redo**, as many steps back as you like. |
| Zoom the timeline | The slider, **−** and **+**, Ctrl + mouse wheel, a trackpad pinch, or two fingers on a phone. |

With a keyboard:

| Key | Does |
| --- | --- |
| Space or K | Play / pause |
| S | Split at the playhead |
| Delete or Backspace | Delete the selected clip |
| D | Duplicate the selected clip |
| ← and → | One frame back or on; with Shift, one second |
| Home and End | To the start or the end |
| Ctrl+Z, Ctrl+Shift+Z (or Ctrl+Y) | Undo, redo |
| + and − | Zoom |
| Esc | Let go of the selection |

A piece is at least 0.1 s long, and a project holds up to 200 pieces.

## Projects

A project is saved on the pod as you edit (the bar says **Edited**, then
**Saved**), so you can close the page and carry on later, on any device.
Rename it in the bar. **☰ Projects** lists them all, newest change first,
to open or delete. Deleting a project deletes only the edits: the videos it
uses and any video exported from it stay in the Gallery.

If a video a project uses is deleted from the Gallery, its pieces stay on
the timeline, striped red and marked *Missing video*, and **Remove missing**
takes them out. A project cannot be exported while any piece is missing.

Saves are last-write-wins: the same project open on two devices at once
will overwrite each other's edits.

## Export

**Export** saves the project and renders it into
`studio/<project name>_<when>_<id>.mp4`, which appears in the Gallery like
any other video. A progress bar follows it, with **Cancel**. One export
runs at a time on the pod.

- The video has the shape of the first clip on the timeline. Clips of
  another shape are fitted inside it with black bars, never stretched or
  cropped. Its frame rate is the first clip's too.
- Cuts land on the exact frame. Trimmed pieces are re-encoded (H.264 at
  CRF 18, a small loss), and always from the original videos, so exporting
  again does not stack losses. When every piece is a whole clip and all of
  them have the same format, they are joined without re-encoding.
- Sound is kept from each clip. A clip with no sound gets silence when any
  other clip has sound.
- The video carries no prompt or other tags, in step with ComfyUI's
  `--disable-metadata`. It has no recipe, so **Load settings** has nothing
  to load for it, and Pic drop shows it only when it is liked.

## Beside generation

Export runs FFmpeg on the CPU in its own process and never touches ComfyUI,
the GPU or the generation queue, so renders carry on. A re-encode uses at
most 2 CPU threads (`ENCODE_THREADS` in `ember/web/stitch.py`). The
timeline's filmstrips are made the first time a video is put on a timeline,
two at a time, and kept.

The preview plays in the browser, with nothing rendered. It uses two video
players that take turns: while one plays a piece, the other waits on the
first frame of the next, and at the cut they swap.

## How it fits together

| Piece | Where |
| --- | --- |
| Projects, clip info, filmstrips, starting an export | `ember/web/studio.py` |
| The renderer (copy or encode, one at a time) | `ember/web/stitch.py` |
| API, gated on the Gallery feature | `ember/web/routes/studio.py` |
| The page, the project list and the clip picker | `webui/src/features/studio/Studio.tsx`, `Projects.tsx`, `AddClips.tsx` |
| The timeline | `webui/src/features/studio/Timeline.tsx` |
| The two-player preview | `webui/src/features/studio/usePlayer.ts` |
| The edits (split, trim, move, …) as pure functions | `webui/src/features/studio/model.ts` |

The API:

| Route | Does |
| --- | --- |
| `GET /studio/projects` | Every project, newest change first |
| `POST /studio/projects` | A new project: `{name?, clips?}` |
| `GET /studio/projects/{id}` | The project, and what the timeline needs about each of its videos |
| `PUT /studio/projects/{id}` | Replace its `name` and/or `clips` |
| `DELETE /studio/projects/{id}` | Delete it |
| `POST /studio/sources` | `{ids}` → each video's length, size, frame rate, sound and URLs |
| `GET /studio/strip/{path}` | A video's filmstrip: 12 frames side by side, 72 px high |
| `POST /studio/projects/{id}/export` | Start the export; 409 while another runs |
| `GET /studio/export`, `POST /studio/export/cancel` | The export's progress, and stopping it |

A piece is `{id, source, start, end}`: `source` is the video's Gallery path,
and `start` and `end` are seconds into it.

On disk, under the output folder:

| Path | Holds |
| --- | --- |
| `.studio/projects/<id>.json` | One project |
| `.studio/exports.json` | Each exported video → the project it came from |
| `.studio/strips/` | The filmstrips |
| `studio/` | Exported videos |

The dotted folders are never listed in the Gallery.

It needs `ffmpeg` and `ffprobe` on `PATH`; the Docker image has both.
Without them Studio cannot read the videos: they are added as missing,
and Export answers with an error.
