# Pic drop

Pic drop is a second, small page that runs beside the app. You upload
pictures on it, and it shows only what is linked to them: the pictures
themselves, the outputs made from them, and outputs you liked in the
Gallery. Everything else the pod has generated stays out of it.

It is for **admin licences only** (the licence server's word, the same
one that lets a licence save presets), and it is **off** until asked for.
Every customer runs the same binary, and this page serves pictures under
a link of its own.

## Turning it on

Two ways, both admin-only:

- **From the app, during a run.** An admin licence sees a **📤 Pic drop**
  button in the header. It opens a panel with Start and Stop and, while
  it runs, the link with Copy and Open. A green dot on the button means
  it is running. Started this way it runs until Stop or the app's next
  restart; it does not come back on by itself.
- **At boot.** Set `EMBER_PICDROP=1` in the container's environment. With
  aws_sniper, put `EMBER_PICDROP=1` in `aws_sniper/.env`: new instances
  get it through the user data, and **Apply .env & restart** gives it to
  a running one. On a licence that is not an admin's, the variable is
  ignored and the log says so.

The button calls `GET /api/v1/picdrop`, `POST /api/v1/picdrop/start` and
`POST /api/v1/picdrop/stop` (`ember/web/routes/picdrop.py`). Those answer
403 to any licence that is not an admin's, so hiding the button is not
the only thing in the way; `scripts/check_routes.py` checks it.

When it starts the app logs one more line:

```
>>> PIC DROP: https://<words>.trycloudflare.com/<key>/
```

The same link is written to `BASE_DIR/picdrop/link.txt`, and removed on
Stop. Both parts change every time Pic drop starts: the tunnel address,
and the key, which is a fresh random token. The key is the only thing that protects the
page, so anyone with the whole link can upload and see what the page
shows.

## What it shows

1. **Uploads**: every picture or video uploaded through the page, each
   with its own link (hover a tile and press **Copy link**).
2. **From your uploads, or ❤️ liked**: generated files whose recipe names
   one of those uploads, and generated files liked in the Gallery. Each
   tile says which of the two it is.

Every other generated file answers 404, even to someone who has its
path. The set is worked out again on every request, so a new render from
an uploaded picture, or a heart given or taken back in the Gallery, shows
up or goes at the page's next refresh, which happens every 10 seconds.

An uploaded PNG, JPEG or WebP is also put on the app's **Recent uploads**
strip under every image input. Pick it there and the recipe of whatever
you make records it, which is how the page finds that output. A video,
or a format the image tabs do not take, is kept and linked but cannot be
used as a source.

## Deleting an upload

Hover an upload and press **Delete**, then confirm. That removes Pic
drop's copy, so its link answers 404, and takes it off the Recent uploads
strip. What was already made from it stays on the page: its name is kept
in `BASE_DIR/picdrop/retired.json`. The app's kept copy of the picture
also stays, so **Load settings** on those outputs still works, until the
sources store drops it like any other.

## How it fits together

| Piece | Where |
| --- | --- |
| Server, what is visible, uploads | `ember/picdrop/server.py` |
| The page | `ember/picdrop/page.py` |
| Start, stop, status | `start()`, `stop()`, `status()` in `ember/picdrop/server.py` |
| Header button and panel | `webui/src/features/shell/PicdropButton.tsx` |
| Its API (admin only) | `ember/web/routes/picdrop.py` |
| Started at boot by | `ember/web/serve.py`, after the app's own link is printed |
| The boot switch | `EMBER_PICDROP` in `ember/settings.py` |
| Outputs made from an upload | `recipes.keys_using` in `ember/generation/recipes.py` |
| Recent uploads strip | `sources.keep`, `sources.note_upload` and `sources.forget_upload` |
| Deleting an upload | `remove_upload()` in `ember/picdrop/server.py` |
| Likes | `ember/web/likes.py` (`OUTPUT_DIR/.likes.json`) |

It listens on `127.0.0.1:7870` only. Its cloudflared tunnel runs inside
the container, as the app's does, so neither Docker nor a security group
needs that port open.

Uploads are kept on the volume under `BASE_DIR/picdrop/uploads/`, listed
in `BASE_DIR/picdrop/index.json` with the name the app's sources store
gave each one. On start, picture files left directly in
`BASE_DIR/picdrop/` (where the first, stand-alone Pic drop kept them) are
moved into `uploads/` and listed.

The app's sources store drops a picture no recipe names about a day
after it was last used, so an upload nothing was made from leaves the
Recent uploads strip after that. Pic drop's own copy stays.
