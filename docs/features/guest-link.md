# The guest link

The guest link is this app for one other person. It is the ordinary UI on
a second link, over the same ComfyUI, the same models and the same queue,
but whoever opens it sees only the pictures they uploaded and the files
they generated.

It is for **admin licences only** (the licence server's word, as for
[Pic drop](pic-drop.md)), and **off** unless the environment asks for it.

## Turning it on

Set `EMBER_GUEST_LINK=1` on an admin licence and restart. The app then logs a second line:

```
>>> GUEST LINK: https://<words>.trycloudflare.com/#k=<key>
```

Send the whole link, because the part after `#` is its key. The owner's
header has a **👥 Guest link** button that shows the link, closes it and
opens a new one without a restart. Closing it leaves the guest's files and
their queued jobs alone. Both the address and the key are new every time it
opens.

**The owner's link demands its key too while this is set**, as with
`EMBER_UI_REQUIRE_TOKEN`. Otherwise a guest who came across the owner's
address could open it. So a script, or the chat app, that calls the API has
to send the key, in an `x-ember-key` header. `EMBER_UI_KEY` keeps that key
the same across restarts.

On a licence that is not an admin's no guest link opens, the button is not
shown, and the three `/api/v1/guest` routes answer 403. The owner's link
still demands its key, because that is decided before the licence is known.

| Variable | Default | Effect |
| --- | --- | --- |
| `EMBER_GUEST_LINK` | unset | `1` opens the guest link at start |
| `EMBER_GUEST_TABS` | `krea_v2_t2i,minimax_r2v` | The tabs it offers, as feature keys. One the licence does not grant stays closed. The Gallery is always there. |
| `EMBER_GUEST_MAX_JOBS` | `5` | How many unfinished jobs the guest may have at once |
| `EMBER_UI_KEY` | unset | A fixed key for the owner's link, 16 characters or more |

## What a guest gets

| | Owner | Guest |
| --- | --- | --- |
| Gallery, uploads, results | everything | their own |
| The queue | everything, with the guest's jobs tagged **Guest** | their own jobs, and the owner's as "Another job" |
| Cancel | any job | their own |
| Freeze, reorder, clear finished | yes | no |
| Presets | use and, on an admin licence, save | use |
| Studio, Prompt Library, Face LoRA, Auto prompt, plans | as licensed | no |

Guest jobs wait in front of all the owner's, in the order they were sent,
even when the owner presses **Run next**. The running job is never
interrupted. **Freeze** does not hold them.

Worth knowing before sending it:

- Everybody who has the link is the same guest and shares one gallery.
- The model, LoRA and preset **names** on an open tab are visible.
- Files made before this existed have no owner on record, and count as the
  owner's.
- The limit counts jobs, and one job can be a batch.

## How it holds

There are two layers, and each works without the other.

1. **The gate** (`Gate` in `ember/web/guestlink.py`) serves the app on
   `127.0.0.1:7875` and lets through only the routes in `ROUTES`. It lists
   what is allowed, so a new route is closed to guests until it is added.
2. **The guest context** (`ember/guest.py`). The gate runs each request with
   `guest.active()` true, and the functions underneath the routes ask it:

| Question | Where |
| --- | --- |
| Which tabs exist | `features.enabled` |
| May this generated file be opened | `gallery_index.safe_path` |
| Is this kept picture theirs | `sources.path`, and the list in `.sources/guest.json` |
| May this upload be submitted | `_upload_path` in `ember/web/routes/common.py` |
| What does the queue say, and who may cancel | `ember/generation/queue.py`, "Guests" |

A generated file is the guest's when its recipe says `"guest": true`. That
is written by the job that made the file. No recipe means it is not theirs.

`scripts/check_guest.py` builds the app, gives both people uploads, jobs
and files, and has the guest ask for each of the owner's. A new route
fails it until the route is put on one side or the other. See
[The checks](../development/checks.md).
