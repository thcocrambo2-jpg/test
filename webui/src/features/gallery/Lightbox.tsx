import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate } from 'react-router-dom'
import { api } from '@/api/client'
import { useSchemas, useSession } from '@/api/queries'
import type { MediaItem, TabSchema } from '@/api/types'
import { Button, Pill, useToast } from '@/components/ui'
import { useHandoff } from '@/store/handoff'
import { writeTabState } from '@/store/tabState'
import { presetValuesKey } from '@/components/PresetBar'
import { useImageToken } from '@/components/SettingsToken'
import { cx, fileName, relativeTime, saveFile, useCopy } from '@/lib/util'
import {
  CheckIcon,
  CopyIcon,
  DownloadIcon,
  FlipHIcon,
  FlipVIcon,
  HeartIcon,
  RefineIcon,
  ResetIcon,
  RotateIcon,
  ToolsIcon,
  TrashIcon,
  ZoomInIcon,
  PlayIcon,
  ZoomOutIcon,
} from './icons'
import { TokenMenu } from './TokenMenu'
import { useImageView } from './useImageView'
import { useSwipe } from './useSwipe'
import s from './gallery.module.css'

/*
 * One picture, a filmstrip, and nothing in the way.
 *
 * Arrow keys, Escape, a filmstrip that scrolls the active thumb into view,
 * and a delete that asks first.
 */
/** How far either side of the current picture to warm the cache.
 *
 *  Two, not ten: these are multi-megabyte lossless PNGs, and a lookahead
 *  wider than anyone arrows in the time one takes to arrive is bandwidth
 *  spent on pictures that will be evicted before they are looked at. */
const PREFETCH_AHEAD = 2

/** URLs already handed to the browser to fetch, so no picture is asked for
 *  twice however fast the arrow key is held.
 *
 *  Bookkeeping only — a set of strings. The bytes live in the HTTP cache,
 *  where `/media` puts them for a day (`Cache-Control: private,
 *  max-age=86400`), which is both a better cache than anything kept here
 *  and one that does not hold decoded bitmaps at ~4 bytes a pixel.
 *
 *  Capped so a long browse does not grow it without end. Evicting a URL
 *  does not evict the file: the worst an eviction costs is one re-request
 *  that the HTTP cache answers immediately. */
const PREFETCHED = new Set<string>()
const PREFETCH_MEMORY = 200

function prefetch(url: string): void {
  if (PREFETCHED.has(url)) return
  if (PREFETCHED.size >= PREFETCH_MEMORY) {
    // A Set iterates in insertion order, so the first key is the oldest.
    const oldest = PREFETCHED.values().next().value
    if (oldest !== undefined) PREFETCHED.delete(oldest)
  }
  PREFETCHED.add(url)
  const image = new Image()
  image.src = url
}

export function Lightbox({
  items,
  index,
  onIndex,
  onClose,
  onDelete,
  onLike,
  onShown,
  noRecipes = false,
}: {
  items: MediaItem[]
  index: number
  onIndex: (next: number) => void
  onClose: () => void
  onDelete?: (item: MediaItem) => void
  /** Heart or un-heart the file on screen. The Gallery's; a tab's own
   *  results do not offer it. */
  onLike?: (item: MediaItem) => void
  /** Told the index each time a file is on screen, so the Gallery can load
   *  the next page before the arrows run out of files. */
  onShown?: (index: number) => void
  /** The files are not generated ones (the Gallery's Uploads section), so
   *  nothing that reads a recipe or refines a picture is offered. */
  noRecipes?: boolean
}) {
  const item = items[index]
  const stripRef = useRef<HTMLDivElement>(null)
  const stageRef = useRef<HTMLImageElement>(null)
  const { copied, copy } = useCopy()
  /* A second copier, not the one the path pill uses: copying the prompt
   * should not light up the path's "Copied", or the other way round. */
  const promptCopy = useCopy()
  /* Said out loud when a copy does not land. A phone on plain HTTP has no
   * clipboard API at all (see `copyText`), and a button that fails silently
   * there is one you go on pressing while the paste keeps handing back
   * whatever the phone was holding before. */
  const toast = useToast()
  const navigate = useNavigate()
  /* 🎬 Studio works on Gallery videos, so the Gallery feature grants it. */
  const { data: session } = useSession()
  const canStudio = !session || (session.features.includes('gallery') && !session.guest)
  const reuse = useReuse(item)
  const refine = useRefine(noRecipes ? undefined : item)
  const settings = useImageToken(item)
  const [saving, setSaving] = useState(false)
  const still = item !== undefined && item.kind !== 'video'
  const view = useImageView(item?.url ?? '', item?.width ?? 0, item?.height ?? 0)
  /* The zoom / rotate / flip toolbar, off until asked for. Kept for as long
   * as the dialog is open, so paging on does not put it away again — but not
   * past closing it: the next picture opened starts as just a picture. */
  const [tools, setTools] = useState(false)

  /** Save the file on screen. The button exists because the alternative is
   *  right-click → Save image as…, which is not a gesture a phone has. */
  async function save() {
    setSaving(true)
    try {
      await saveFile(item.url, fileName(item.id))
    } catch (error) {
      toast(error instanceof Error ? error.message : 'That file could not be downloaded')
    } finally {
      setSaving(false)
    }
  }

  /* Which full-resolution file is actually on screen.
   *
   * Held as the URL rather than a boolean so it falsifies itself in the
   * same render that `index` changes: a `useEffect` resetting a flag runs
   * *after* paint, which is one frame of the previous picture's `ready`
   * state applied to the next picture's `src` — a flash of nothing. */
  const [loaded, setLoaded] = useState<string | null>(null)
  const ready = item?.kind === 'video' || loaded === item?.url

  /* The view's shortcuts, read through a ref so the handler below is not
   * rebound — and the body's scroll lock not dropped and retaken — on every
   * zoom step. */
  const viewKeys = useRef<(event: KeyboardEvent) => boolean>(() => false)
  viewKeys.current = (event) => {
    if (still && !event.ctrlKey && !event.metaKey && !event.altKey && (event.key === 't' || event.key === 'T')) {
      setTools((on) => !on)
      return true
    }
    if (onLike && item && !event.ctrlKey && !event.metaKey && !event.altKey && (event.key === 'l' || event.key === 'L')) {
      onLike(item)
      return true
    }
    if (!still) return false
    return view.onKey(event)
  }

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (viewKeys.current(event)) return
      if (event.key === 'Escape') onClose()
      if (event.key === 'ArrowLeft') onIndex(Math.max(0, index - 1))
      if (event.key === 'ArrowRight') onIndex(Math.min(items.length - 1, index + 1))
    }
    window.addEventListener('keydown', onKeyDown)
    const previous = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', onKeyDown)
      document.body.style.overflow = previous
    }
  }, [index, items.length, onClose, onIndex])

  /* Read through a ref, like the keys above, so a new callback each render
   * does not count as a new picture. */
  const shown = useRef(onShown)
  shown.current = onShown
  useEffect(() => {
    shown.current?.(index)
  }, [index, items.length])

  const swipe = useSwipe({
    enabled: !view.zoomed,
    onPrev: () => index > 0 && onIndex(index - 1),
    onNext: () => index < items.length - 1 && onIndex(index + 1),
  })

  // Scroll the active thumb into view by asking the DOM where it is, rather
  // than by computing a pixel offset from a thumb width we would then have to
  // keep in sync with the stylesheet.
  useEffect(() => {
    const strip = stripRef.current
    const active = strip?.children[index] as HTMLElement | undefined
    active?.scrollIntoView({ block: 'nearest', inline: 'center' })
  }, [index])

  // A cached picture can finish loading before React attaches `onLoad`, and
  // then the event never fires and the stage stays at opacity 0 forever.
  // `complete` is the same question asked after the fact.
  useEffect(() => {
    if (item && stageRef.current?.complete) setLoaded(item.url)
  }, [item])

  /* Fetch the neighbours, so arrowing lands on something already in the
   * browser's cache instead of starting a multi-megabyte download.
   *
   * Deliberately *after* the current picture has loaded: these share one
   * connection with the thing being looked at, and starving that to warm
   * something nobody has asked for yet would trade the visible wait for a
   * longer one. `ready` is also set on error, so a file that 404s does not
   * wedge the lookahead.
   *
   * Nothing is cancelled on the way out. A prefetch that is still in flight
   * when you arrow past it is one you very likely still want — the browser
   * caps its own concurrency, and `prefetch` refuses to ask twice. */
  useEffect(() => {
    if (!ready) return
    for (let offset = -PREFETCH_AHEAD; offset <= PREFETCH_AHEAD; offset += 1) {
      if (offset === 0) continue
      const neighbour = items[index + offset]
      // A video's `url` is the whole file and its `thumbUrl` is that same
      // file again (gallery_index does not frame-grab), so prefetching one
      // means pulling the entire clip to show a tile. Left to the <video>.
      if (!neighbour || neighbour.kind === 'video') continue
      prefetch(neighbour.url)
    }
  }, [ready, index, items])

  if (!item) return null

  return createPortal(
    <div className={s.lightbox} role="dialog" aria-modal="true" aria-label="Image viewer">
      <header className={s.lightboxHead}>
        <span className={s.lightboxTitle}>{item.prompt || item.path}</span>
        <div className={s.lightboxActions}>
          <Pill>
            {index + 1} / {items.length}
          </Pill>
          {/* First of the actions, where a thumb finds it on a phone: the
              viewer is where a phone likes things, since a tap on a tile
              opens it rather than reaching the tile's own heart. */}
          {onLike && (
            <Button
              size="sm"
              variant="ghost"
              iconOnly
              className={cx(item.liked && s.likeButtonOn)}
              onClick={() => onLike(item)}
              aria-pressed={Boolean(item.liked)}
              aria-label={item.liked ? 'Unlike' : 'Like'}
              title={item.liked ? 'Remove from Favourites (L)' : 'Add to Favourites (L)'}
            >
              <HeartIcon filled={item.liked} alone />
            </Button>
          )}
          {still && (
            <Button
              size="sm"
              variant="ghost"
              iconOnly
              className={cx(tools && s.toolsOn)}
              onClick={() => setTools((on) => !on)}
              aria-pressed={tools}
              aria-label="Zoom, rotate and flip"
              title="Zoom, rotate and flip (T)"
            >
              <ToolsIcon />
            </Button>
          )}
          {reuse.can && (
            <Button
              size="sm"
              variant="primary"
              loading={reuse.busy}
              onClick={() => {
                void reuse.load().then((loaded) => {
                  if (loaded) onClose()
                })
              }}
              aria-label={`Load the settings this was made with into ${reuse.label}`}
              title={`Load the settings this was made with into ${reuse.label}`}
            >
              <span aria-hidden="true">▶️</span>
              <span className={s.btnLabel}>Load these settings</span>
            </Button>
          )}
          {item.prompt && (
            <Button
              size="sm"
              variant="ghost"
              iconOnly
              onClick={() => {
                void promptCopy.copy(item.prompt ?? '').then((landed) => {
                  if (!landed) toast('Could not reach the clipboard.')
                })
              }}
              aria-label="Copy prompt"
              title={promptCopy.copied ? 'Prompt copied' : 'Copy prompt'}
            >
              {promptCopy.copied ? <CheckIcon /> : <CopyIcon />}
            </Button>
          )}
          {/* Beside Copy prompt, since it is the other half of "take this
            * picture's recipe away with you": the words, and everything. */}
          {settings.can && <TokenMenu settings={settings} />}
          <Button
            size="sm"
            variant="ghost"
            loading={saving}
            onClick={() => void save()}
            aria-label={`Download ${fileName(item.id)}`}
            title={`Download ${fileName(item.id)}`}
          >
            <DownloadIcon />
            <span className={s.btnLabel}>Download</span>
          </Button>
          {item.kind === 'video' && canStudio && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                onClose()
                navigate('/library/studio', {
                  state: item.studio ? { open: item.studio } : { add: [item.id] },
                })
              }}
              aria-label={item.studio ? 'Open the Studio project it came from' : 'Edit in Studio'}
              title={
                item.studio
                  ? 'Open the Studio project this video was exported from'
                  : 'Trim and cut this video in Studio, as a new project'
              }
            >
              <span aria-hidden="true">🎬</span>
              <span className={s.btnLabel}>{item.studio ? 'Open project' : 'Studio'}</span>
            </Button>
          )}
          {onDelete && (
            <Button
              size="sm"
              variant="danger"
              onClick={() => onDelete(item)}
              aria-label="Delete"
              title="Delete"
            >
              <TrashIcon />
              <span className={s.btnLabel}>Delete</span>
            </Button>
          )}
          <Button size="sm" variant="ghost" iconOnly onClick={onClose} aria-label="Close">
            ✕
          </Button>
        </div>
      </header>

      <div
        className={s.lightboxStage}
        onClick={onClose}
        onClickCapture={swipe.onClickCapture}
        onTouchStart={swipe.onTouchStart}
        onTouchEnd={swipe.onTouchEnd}
        onTouchCancel={swipe.onTouchCancel}
      >
        {/* The ends of the stage, as prev and next.
         *
         * Nothing is drawn — see `.edge` in the stylesheet for why, and for
         * why they sit *under* a video rather than over it. They stop
         * propagation because the stage they sit in closes the dialog on a
         * click, which is the behaviour the middle of the stage keeps.
         *
         * Absent at the ends of the strip rather than present and inert: a
         * pointer cursor over a button that does nothing is a worse answer
         * than the backdrop underneath, which at least closes. */}
        {!view.zoomed && index > 0 && (
          <button
            type="button"
            className={cx(s.edge, s.edgeLeft, item.kind === 'video' && s.edgeUnder)}
            aria-label="Previous"
            title="Previous"
            onClick={(event) => {
              event.stopPropagation()
              onIndex(index - 1)
            }}
          />
        )}
        {!view.zoomed && index < items.length - 1 && (
          <button
            type="button"
            className={cx(s.edge, s.edgeRight, item.kind === 'video' && s.edgeUnder)}
            aria-label="Next"
            title="Next"
            onClick={(event) => {
              event.stopPropagation()
              onIndex(index + 1)
            }}
          />
        )}
        {item.kind === 'video' ? (
          <video
            className={cx(s.lightboxImage, s.stageVideo)}
            src={item.url}
            controls
            autoPlay
            loop
            onClick={(event) => event.stopPropagation()}
          />
        ) : (
          /* Two layers, and each one has a box it can be right about.
           *
           * Underneath, the 512px thumbnail, stretched across the whole
           * stage and fitted with `object-fit` — so it paints exactly the
           * rectangle the original will land on, and it has that box from
           * the first frame rather than waiting on a size it has not
           * downloaded yet. It is already in cache, because the grid tile
           * that opened this used the same URL. It cannot be right-clicked:
           * `pointer-events: none` in the stylesheet, so "Copy image" in the
           * moment before the full-resolution file lands cannot quietly hand
           * over a 512px WebP. The only picture on offer is the original.
           *
           * On top, the original, revealed once it has decoded. It is sized
           * by its own dimensions against the same box, so the two agree on
           * where the picture goes to within a fraction of a pixel — it is a
           * sharpen, not a reflow. */
          <div
            /* A new frame per picture, so the next one arrives at Fit rather
             * than easing out of the last one's zoom and turn. */
            key={item.url}
            ref={view.ref}
            className={cx(
              s.stageFrame,
              view.zoomed && s.stageZoomed,
              view.moving && s.stageMoving,
            )}
            style={view.style}
            onClick={(event) => event.stopPropagation()}
            /* Zoomed in, a drag is a pan, and the browser's own drag of the
             * <img> would take the gesture instead. */
            onDragStart={(event) => {
              if (view.zoomed) event.preventDefault()
            }}
            {...view.handlers}
          >
            {item.thumbUrl && (
              <img className={s.stageThumb} src={item.thumbUrl} alt="" aria-hidden="true" />
            )}
            <img
              ref={stageRef}
              className={cx(s.lightboxImage, s.stageFull, ready && s.stageReady)}
              src={item.url}
              alt={item.prompt ?? ''}
              onLoad={() => setLoaded(item.url)}
              onError={() => setLoaded(item.url)}
            />
          </div>
        )}
        {still && tools && (
          <div
            className={s.viewTools}
            role="toolbar"
            aria-label="Zoom, rotate and flip"
            onClick={(event) => event.stopPropagation()}
          >
            <button
              type="button"
              className={s.viewTool}
              onClick={view.zoomOut}
              disabled={view.atMin}
              aria-label="Zoom out"
              title="Zoom out (−)"
            >
              <ZoomOutIcon />
            </button>
            <button
              type="button"
              className={cx(s.viewTool, s.viewZoom)}
              onClick={view.fitView}
              aria-label="Fit to screen"
              title="Fit to screen"
            >
              {view.label}
            </button>
            <button
              type="button"
              className={s.viewTool}
              onClick={view.zoomIn}
              disabled={view.atMax}
              aria-label="Zoom in"
              title="Zoom in (+)"
            >
              <ZoomInIcon />
            </button>
            <span className={s.viewSep} aria-hidden="true" />
            <button
              type="button"
              className={s.viewTool}
              onClick={(event) => view.rotate(event.shiftKey ? -1 : 1)}
              aria-label="Rotate right"
              title="Rotate right (R) · Shift rotates left"
            >
              <RotateIcon />
            </button>
            <button
              type="button"
              className={cx(s.viewTool, view.flippedH && s.viewToolOn)}
              onClick={view.flipH}
              aria-pressed={view.flippedH}
              aria-label="Flip horizontally"
              title="Flip horizontally (H)"
            >
              <FlipHIcon />
            </button>
            <button
              type="button"
              className={cx(s.viewTool, view.flippedV && s.viewToolOn)}
              onClick={view.flipV}
              aria-pressed={view.flippedV}
              aria-label="Flip vertically"
              title="Flip vertically (V)"
            >
              <FlipVIcon />
            </button>
            {refine.can && (
              <>
                <span className={s.viewSep} aria-hidden="true" />
                <button
                  type="button"
                  className={s.viewTool}
                  disabled={refine.busy}
                  onClick={() => {
                    void refine.load().then((loaded) => {
                      if (loaded) onClose()
                    })
                  }}
                  aria-label="Refine in Ember Lite"
                  title="Refine in ⚡ Ember Lite — opens it with this picture as the start image"
                >
                  <RefineIcon />
                </button>
              </>
            )}
            {/* Always there, and only enabled once there is something to
                undo. Appearing on the first change slid every button left of
                it along by its width, from under the finger that had just
                pressed one. */}
            <span className={s.viewSep} aria-hidden="true" />
            <button
              type="button"
              className={cx(s.viewTool, s.viewReset)}
              onClick={view.reset}
              disabled={!view.changed}
              aria-label="Reset view"
              title="Reset view (0)"
            >
              <ResetIcon />
            </button>
          </div>
        )}
      </div>

      <div>
        <div className={s.strip} ref={stripRef}>
          {items.map((entry, position) => (
            <button
              key={entry.id}
              type="button"
              className={cx(s.thumb, position === index && s.thumbActive)}
              onClick={() => onIndex(position)}
              aria-label={`${entry.kind === 'video' ? 'Video' : 'Image'} ${position + 1}`}
            >
              {/* A clip with no thumbnail has no picture to show here: its
                  url is the .mp4, which an <img> draws as a broken image.
                  A mark instead, rather than a <video> per clip — a strip
                  can hold hundreds once the grid has scrolled a while. */}
              {entry.kind === 'video' && !entry.thumbUrl ? (
                <span className={s.thumbVideo}>
                  <PlayIcon />
                </span>
              ) : (
                <img src={entry.thumbUrl ?? entry.url} alt="" loading="lazy" />
              )}
            </button>
          ))}
        </div>
        <div className={cx(s.lightboxHead, s.lightboxFoot)}>
          <div className={s.lightboxMeta}>
            {/* Stills only. A clip's real size is not on hand — the API
             *  measures a video by its thumbnail, which carries its shape
             *  and not its dimensions — and "512 × 288" under a 1280 × 720
             *  clip is worse than saying nothing. */}
            {item.kind !== 'video' && (
              <span>
                {item.width} × {item.height}
              </span>
            )}
            {item.seed != null && <span>seed {item.seed}</span>}
            <span>{relativeTime(item.createdAt)}</span>
          </div>
          <Pill
            tone={copied ? 'success' : 'default'}
            onClick={() => {
              void copy(item.path).then((landed) => {
                if (!landed) toast('Could not reach the clipboard.')
              })
            }}
          >
            {copied ? 'Copied' : item.path}
          </Pill>
        </div>
      </div>
    </div>,
    document.body,
  )
}

/** A recipe's image fields, fetched back into the Files the form holds.
 *
 *  The server hands each one back as the URL of the copy it kept when the
 *  run was submitted (sources.py). An image field holds a File and nothing
 *  else — see `fileFromUrl` in RecentStrip for why — so the URL is turned
 *  into one here, before the handoff, rather than teaching the form a
 *  second kind of value. A source that will not come back is dropped: the
 *  drop zone stays empty, which is what every recipe did before.
 *
 *  An images field comes back as a list of URLs and goes in as a list of
 *  Files in the same order. One that will not come back is left out and
 *  the rest close up behind it; if none do, the field is left alone. */
async function withSources(
  schema: TabSchema,
  values: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  const out = { ...values }
  await Promise.all(
    schema.fields
      .filter((field) => field.type === 'image' && typeof values[field.name] === 'string')
      .map(async (field) => {
        const file = await sourceFile(values[field.name] as string)
        if (file) out[field.name] = file
        else delete out[field.name]
      }),
  )
  await Promise.all(
    schema.fields
      .filter((field) => field.type === 'images' && Array.isArray(values[field.name]))
      .map(async (field) => {
        const urls = (values[field.name] as unknown[]).filter(
          (url): url is string => typeof url === 'string',
        )
        const files = (await Promise.all(urls.map(sourceFile))).filter(
          (file): file is File => file !== null,
        )
        if (files.length > 0) out[field.name] = files
        else delete out[field.name]
      }),
  )
  return out
}

/** One kept source, fetched back into a File; null when it will not come. */
async function sourceFile(url: string): Promise<File | null> {
  try {
    const response = await fetch(url)
    if (!response.ok) throw new Error(response.statusText)
    const blob = await response.blob()
    return new File([blob], fileName(url), { type: blob.type || 'image/png' })
  } catch {
    return null
  }
}

/** "Load these settings" for one generated file.
 *
 *  Every finished prompt files a recipe under the path it wrote (recipes.py),
 *  so a picture can be traced back to the controls that made it. Every
 *  control comes back as recorded, and Seed comes back as the number that
 *  picture actually ran on — but Random seed is left alone, so the next
 *  Generate makes *another* picture like it rather than that one again. The
 *  seed is there for the case where the exact frame is what was wanted:
 *  untick Random seed and run. See the apply route for why pinning it was
 *  the wrong default.
 *
 *  Nothing is the ordinary answer. Anything generated before this pod started
 *  keeping recipes, or copied into the output folder by hand, has none — and
 *  a recipe for a tab this licence does not grant can be read but not loaded,
 *  which is what `canLoad` says.
 */
function useReuse(item: MediaItem | undefined) {
  const { data: schemas } = useSchemas()
  const schema = schemas?.find((candidate) => candidate.key === item?.tab)
  const { busy, load } = useLoadInto(schema, () => api.applyRecipe(schema!.key, item!.id), {
    loaded: 'Settings loaded.',
    empty: 'No recipe on file for that one.',
  })
  return { can: Boolean(item && schema), busy, load, label: schema?.label ?? '' }
}

/** The ⚡ Ember Lite tab's key: the refine's tab, and the Gallery's. */
const EMBER_LITE = 'zimage_t2i'

/** "⚡ Refine in Ember Lite" for one picture made with the refine off.
 *
 *  Opens Ember Lite ready to refine it — the picture as the start image,
 *  its prompt (or the realism prompt for an edit, or for a picture with no
 *  recipe), its seed, the refine's denoise, steps and size — which is the
 *  run the refine tick would have made (pipelines/zimage/refine.py). The
 *  server builds it, from the picture's recipe and its pixel count.
 *
 *  Offered on stills only, and only for a licence with the Ember Lite tab,
 *  which is what `schemas` holding it says. Not on Ember Lite's own output,
 *  refined pictures included: "Load these settings" already opens that run
 *  again, start image and all. */
function useRefine(item: MediaItem | undefined) {
  const { data: schemas } = useSchemas()
  const schema = schemas?.find((candidate) => candidate.key === EMBER_LITE)
  const { busy, load } = useLoadInto(schema, () => api.applyRefine(EMBER_LITE, item!.id), {
    loaded: 'Ready to refine — press Generate.',
    empty: 'That picture could not be opened.',
  })
  const can = Boolean(item && schema && item.kind !== 'video' && item.tab !== EMBER_LITE)
  return { can, busy, load }
}

/** One apply answer, handed to `schema`'s form and shown.
 *
 *  `ask` asks the server for the values; `notes` are the two toasts. Shared
 *  by the two buttons that open a tab from a picture. */
function useLoadInto(
  schema: TabSchema | undefined,
  ask: () => Promise<{
    values: Record<string, unknown>
    preset: { name: string; values: Record<string, unknown> } | null
  }>,
  notes: { loaded: string; empty: string },
) {
  const navigate = useNavigate()
  const offer = useHandoff((state) => state.offer)
  const toast = useToast()
  const [busy, setBusy] = useState(false)

  /** True when the values actually went somewhere, so the caller can shut
   *  the dialog on the way out. Worth reporting rather than assuming: from
   *  a tab's own output panel the navigation below is to the route already
   *  on screen and moves nothing, so closing is the only thing that says
   *  the click was heard. */
  async function load(): Promise<boolean> {
    if (!schema) return false
    setBusy(true)
    try {
      const { values, preset } = await ask()
      if (Object.keys(values).length === 0) {
        toast(notes.empty)
        return false
      }
      /* The preset dropdown follows the recipe: the preset that run started
       * from, with its values as the baseline the "Preset:" hints measure
       * against — or nothing, for a run on none. Left alone, it went on
       * naming whatever preset the tab was on before, over a form that no
       * longer held it. Default marked applied as the token loader does. */
      writeTabState(`preset.applied.${schema.key}`, false, () => true)
      writeTabState(`preset.chosen.${schema.key}`, '', () => preset?.name ?? '')
      writeTabState<Record<string, unknown> | null>(
        presetValuesKey(schema.key),
        null,
        () => preset?.values ?? null,
      )
      offer(schema.key, await withSources(schema, values))
      navigate(schema.route)
      /* Said, because the dialog closing is the only other sign: for
       * "Load these settings" the box now holds the number this picture
       * ran on and the control above it says, quite correctly, that it is
       * being ignored — somebody who came for that exact frame would
       * otherwise not know they are one tick away from it. */
      toast(notes.loaded)
      return true
    } catch (error) {
      toast(error instanceof Error ? error.message : String(error))
      return false
    } finally {
      setBusy(false)
    }
  }

  return { busy, load }
}
