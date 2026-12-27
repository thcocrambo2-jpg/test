import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '@/api/client'
import { useGallery, useSchemas } from '@/api/queries'
import type { GalleryPage, MediaItem, MediaKind } from '@/api/types'
import {
  Alert,
  Button,
  EmptyState,
  Segmented,
  Skeleton,
  useConfirm,
  useToast,
} from '@/components/ui'
import { packColumns, useColumnCount } from '@/lib/masonry'
import { cx, fileName, relativeTime, saveBlob, useCopy } from '@/lib/util'
import { buildZip, uniqueNames, type ZipEntry } from '@/lib/zip'
import { useQueue } from '@/store/queue'
import { useTabState } from '@/store/tabState'
import {
  AllIcon,
  ComfortableIcon,
  CompactIcon,
  DownloadIcon,
  HeartIcon,
  ImageIcon,
  LargeIcon,
  PlayIcon,
  TrashIcon,
  VideoIcon,
} from './icons'
import { recipeToken } from '@/components/SettingsToken'
import { Lightbox } from './Lightbox'
import { MAX_STITCH, StitchPanel } from './StitchPanel'
import s from './gallery.module.css'

/** `20261031-142305`: a zip name that sorts by when it was saved and does not
 *  collide with the one saved a minute ago. */
function zipStamp(when: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return (
    `${when.getFullYear()}${pad(when.getMonth() + 1)}${pad(when.getDate())}-` +
    `${pad(when.getHours())}${pad(when.getMinutes())}${pad(when.getSeconds())}`
  )
}

type Density = 'comfortable' | 'compact' | 'large'
type Filter = 'all' | MediaKind

/** What the count and the empty state call the files under each filter. */
const NOUN: Record<Filter, [one: string, many: string]> = {
  all: ['file', 'files'],
  image: ['image', 'images'],
  video: ['video', 'videos'],
}

/** The narrowest a column may get, in px, and the fewest columns there may
 *  be. The grid fits as many as it can and shares the leftover width between
 *  them. The floor is what keeps the three sizes apart on a narrow screen,
 *  where every width would otherwise bottom out at the same count. */
const COLUMN: Record<Density, { width: number; fewest: number }> = {
  large: { width: 420, fewest: 1 },
  comfortable: { width: 280, fewest: 2 },
  compact: { width: 180, fewest: 3 },
}

// Hoisted because `useTabState` holds its initial value in a dependency list.
const NO_STACK: string[] = []

/** Everything that has been made, browsable.
 *
 *  A masonry of `aspect-ratio` tiles that reflows with the page rather than
 *  a fixed pixel height no media query can reach, plus a density control,
 *  because "how many at once" is a preference and not a constant. */
export function Gallery() {
  /* Where you were, and how you had it looking.
   *
   * Paging to the fourth screen and picking a density is work, and this page
   * unmounts the instant you glance at a generate tab, so both live in
   * `tabState`. The cursor pays for itself twice: `useGallery` is keyed by it,
   * so returning inside the 30s staleTime repaints from cache with no request
   * at all.
   *
   * The lightbox is deliberately not among them. Arriving on a page to find a
   * full-screen viewer already open is a jump-scare, and it would re-take the
   * `document.body` scroll lock on the way in. */
  const [cursor, setCursor] = useTabState<string | null>('gallery.cursor', null)
  const [stack, setStack] = useTabState<string[]>('gallery.stack', NO_STACK)
  const [density, setDensity] = useTabState<Density>('gallery.density', 'comfortable')
  /* Stills, clips or both. Asked of the server rather than applied to the
   * page: the cursor is an offset into the listing, so hiding the clips from
   * a page of fifty would leave a handful of pictures and an Older button
   * that skips past the rest. A narrowed listing is a different list, so
   * changing the filter starts it from the top. */
  const [filter, setFilterState] = useTabState<Filter>('gallery.filter', 'all')
  /* Favourites only, on top of the kind: "my liked videos" is one question.
   * Asked of the server for the same reason as the kind. */
  const [likedOnly, setLikedOnlyState] = useTabState<boolean>('gallery.liked', false)
  /* Which file the lightbox is showing, by id and not by position.
   *
   * An index would be a position into a list that moves under it: the
   * listing is newest first, so a file finishing while you are looking at
   * one slides every index along by one and you are silently looking at a
   * different picture. That is what used to make an open lightbox hold the
   * refresh off — and holding it off is why the strip along the bottom did
   * not grow as a batch landed. An id names one file for as long as it
   * exists, so the list is free to move. */
  const [openId, setOpenId] = useState<string | null>(null)
  const { data, isLoading, error } = useGallery(
    cursor,
    filter === 'all' ? undefined : filter,
    likedOnly,
  )
  const queryClient = useQueryClient()
  const toast = useToast()
  const confirm = useConfirm()
  const { data: schemas } = useSchemas()

  /* The selection.
   *
   * A set of path ids rather than indices, because the list under them
   * moves: a delete renumbers every page, and the cursor is an offset into
   * the whole listing. An id names one file for as long as it exists.
   *
   * Cleared when the page turns. Ids are absolute so a selection *could*
   * span pages, but "3 selected" over a screen showing none of them is a
   * count nobody can act on.
   *
   * Not kept across tab switches either, unlike the cursor and the density
   * above: a selection is a gesture about to be acted on, not a setting. */
  const [selected, setSelected] = useState<Set<string>>(() => new Set())
  const [busy, setBusy] = useState(false)
  const anchor = useRef<number | null>(null)
  /* 🎞️ Stitch: the selected videos, in grid order, handed to the panel
   * when it opens. A copy, so the panel's order is not reset by a refetch. */
  const [stitchClips, setStitchClips] = useState<MediaItem[] | null>(null)

  useEffect(() => {
    setSelected(new Set())
    anchor.current = null
  }, [cursor])

  const items = data?.items
  const selecting = selected.size > 0
  /* What the selection bar's heart does: un-heart only when every picked
   * file already has one, so a mixed selection is liked whole. */
  const allLiked = selecting && (items ?? []).every((item) => !selected.has(item.id) || item.liked)
  /* Only the videos in a selection can be stitched; pictures are left out. */
  const selectedVideos = (items ?? []).filter((item) => selected.has(item.id) && item.kind === 'video')
  /* What the lightbox has been shown, kept for as long as it is open.
   *
   * A page holds 50 files and new ones arrive at the front, so a refresh
   * pushes the last one off the end — and being at the end of the page is
   * not a reason for the picture you are looking at to disappear. Anything
   * that has dropped out of the fresh page is carried along behind it,
   * which also keeps the neighbours the arrows move through intact.
   *
   * A ref rather than state: it is written from what has just been
   * rendered, and re-rendering because of it would be a loop. */
  const held = useRef<MediaItem[]>([])
  /* The fresh page, followed by whatever has since fallen off the end of
   * it. Newest first either way, because files only ever arrive at the
   * front and only ever leave from the back. */
  const viewing = useMemo(() => {
    if (openId === null) return items ?? []
    if (!items) return held.current
    const fresh = new Set(items.map((item) => item.id))
    return [...items, ...held.current.filter((item) => !fresh.has(item.id))]
  }, [items, openId])
  const viewIndex = openId === null ? -1 : viewing.findIndex((item) => item.id === openId)

  useEffect(() => {
    held.current = openId === null ? [] : viewing
  }, [openId, viewing])

  /* The file being looked at has gone — deleted from another browser, or
   * from this one before the lightbox was told to close. Nothing can be
   * rendered for it, so stop claiming it is open. Gated on `items`,
   * because "the page has not arrived yet" is not the same answer. */
  useEffect(() => {
    if (openId !== null && items && viewIndex < 0) setOpenId(null)
  }, [openId, items, viewIndex])

  const [gridEl, setGridEl] = useState<HTMLDivElement | null>(null)
  const columnCount = useColumnCount(gridEl, COLUMN[density].width, COLUMN[density].fewest)
  // Heights are in column widths, which is all the comparison needs; the
  // tile's own bar overlays the picture and adds nothing. Indices, not ids,
  // because selection keys on the index; the lightbox keys on an id.
  const columns = useMemo(
    () => packColumns(items ?? [], columnCount, tileHeight),
    [items, columnCount],
  )

  /** Toggle one tile, or — with Shift — add everything between it and the
   *  last one touched. The range is what makes this worth having over
   *  clicking forty checkboxes, and it is the gesture every file manager
   *  uses.
   *
   *  Shift always *adds*. It is tempting to let the anchor's own state
   *  decide, so that shift-dragging back over a selection clears it, but
   *  that is drag-select's rule and not shift-click's: here it turns the
   *  ordinary "click the first, shift-click the last" into a range that
   *  deselects itself, because the first one is by then selected. Removing
   *  is what the checkboxes and Clear are for. */
  const toggle = useCallback(
    (index: number, range: boolean) => {
      if (!items) return
      const from = anchor.current
      setSelected((previous) => {
        const next = new Set(previous)
        if (range && from !== null) {
          const [lo, hi] = from <= index ? [from, index] : [index, from]
          for (let at = lo; at <= hi; at += 1) {
            const id = items[at]?.id
            if (id) next.add(id)
          }
          return next
        }
        const id = items[index]?.id
        if (!id) return previous
        if (next.has(id)) next.delete(id)
        else next.add(id)
        return next
      })
      anchor.current = index
    },
    [items],
  )

  /* Noticing that a generation happened while this page was open.
   *
   * `useGallery` caches for 30 seconds and nothing invalidated it but a
   * delete, so a picture finished with the gallery open never appeared —
   * while `refetchOnWindowFocus` is off (main.tsx) on the strength of a
   * comment claiming this already worked. It does now: the store counts
   * the files the stream tells it about, and this watches that number.
   *
   * Refreshing is not always the kind thing to do, though, so there are
   * two states it waits out rather than yanking the list:
   *
   *   * something is selected — ids survive a refetch, but a grid
   *     reflowing under a half-made selection is its own small hostility.
   *   * you have paged back — `cursor` is an offset into the whole
   *     listing, so a file arriving at the front shifts every page after
   *     it, and refreshing where someone is reading deals a different
   *     hand mid-sentence.
   *
   * In those, the count is held and offered as a button. Everywhere else —
   * the ordinary case, page one, nothing selected — the picture simply
   * appears, which is what a gallery left open during a batch is for.
   *
   * An open lightbox used to be a third, and the strip along its bottom
   * paid for it: a clip finishing while you watched another one did not
   * join the strip until you had closed the viewer and let the held
   * refresh through. It was on the list because the position into the list
   * was an index. It is an id now — see `openId` — so a list that moves
   * moves the picture along with it, and the strip fills as the batch
   * lands. The count is still offered as a button, but the button is in
   * the toolbar underneath a full-screen overlay, which is the other half
   * of why holding here was the wrong thing to do. */
  const mediaRevision = useQueue((state) => state.mediaRevision)
  const counted = useRef(mediaRevision)
  const [pending, setPending] = useState(0)
  const holding = selected.size > 0 || cursor !== null

  useEffect(() => {
    const delta = mediaRevision - counted.current
    counted.current = mediaRevision
    if (delta > 0) setPending((count) => count + delta)
  }, [mediaRevision])

  useEffect(() => {
    if (pending === 0 || holding) return
    setPending(0)
    void queryClient.invalidateQueries({ queryKey: ['gallery'] })
  }, [pending, holding, queryClient])

  /** Take the held refresh, and go to the front of the listing to do it:
   *  that is where the new files are, because the whole listing is newest
   *  first. */
  function showNew() {
    setPending(0)
    setOpenId(null)
    setSelected(new Set())
    anchor.current = null
    setStack([])
    setCursor(null)
    void queryClient.invalidateQueries({ queryKey: ['gallery'] })
  }

  /** Start a narrowed listing from the top. */
  function restart() {
    setOpenId(null)
    setSelected(new Set())
    anchor.current = null
    setStack([])
    setCursor(null)
  }

  function setFilter(next: Filter) {
    if (next === filter) return
    setFilterState(next)
    restart()
  }

  function setLikedOnly(next: boolean) {
    if (next === likedOnly) return
    setLikedOnlyState(next)
    restart()
  }

  /** Heart or un-heart `ids`.
   *
   *  Painted at once and told to the server after, because a heart that
   *  waits a round trip over the tunnel feels broken on a phone. Every
   *  cached page under `['gallery']` is patched — the grid, the reuse strip
   *  under the image inputs, the other filters — so whichever one is
   *  looked at next already agrees.
   *
   *  The favourites listing is only marked stale, not refetched: un-hearting
   *  the picture you are looking at in Favourites should not whisk it off
   *  the screen from under your thumb. It goes the next time the list is
   *  loaded, and a slip of the finger can be put right before then. */
  async function like(ids: string[], liked: boolean) {
    if (ids.length === 0) return
    const wanted = new Set(ids)
    queryClient.setQueriesData<GalleryPage>({ queryKey: ['gallery'] }, (page) =>
      page && {
        ...page,
        items: page.items.map((item) => (wanted.has(item.id) ? { ...item, liked } : item)),
      },
    )
    try {
      await api.likeMedia(ids, liked)
      void queryClient.invalidateQueries({
        queryKey: ['gallery'],
        predicate: (query) => query.queryKey[2] === 'liked',
        refetchType: 'none',
      })
    } catch (error) {
      // Back to what the pod actually has.
      void queryClient.invalidateQueries({ queryKey: ['gallery'] })
      toast(error instanceof Error ? error.message : 'That could not be saved')
    }
  }

  /** Delete one file, from the lightbox. */
  async function remove(item: MediaItem) {
    const confirmed = await confirm({
      title: 'Delete permanently?',
      body: 'Delete this file? This cannot be undone.',
      confirmLabel: 'Delete',
      tone: 'danger',
    })
    if (!confirmed) return
    await api.deleteMedia(item.id)
    await queryClient.invalidateQueries({ queryKey: ['gallery'] })
    setOpenId(null)
    toast('Deleted')
  }

  /** Save the selection, each file with its settings token beside it, as one
   *  zip.
   *
   *  One zip and not one download per file, because a browser set to ask
   *  where to save each download asks once per file — fifty dialogs for a
   *  page. A token is named after its picture, `Krea_00012_.png` beside
   *  `Krea_00012_.txt`, so a folder sorted by name keeps the pair together;
   *  a file with no recipe goes in alone. A single file with no token is
   *  saved as itself, there being nothing to pair it with.
   *
   *  Fetched serially so `busy` clears when the archive is handed over, not
   *  when the first fetch resolved.
   *
   *  Only what is on this page can be saved, which is the same rule the
   *  selection itself follows: it is cleared when the page turns. */
  async function downloadSelected() {
    const chosen = (items ?? []).filter((item) => selected.has(item.id))
    if (chosen.length === 0 || busy) return
    setBusy(true)
    try {
      // Deduped up front so a token follows its picture's final name.
      const names = uniqueNames(chosen.map((item) => fileName(item.id)))
      const entries: ZipEntry[] = []
      let files = 0
      let tokens = 0
      for (const [i, item] of chosen.entries()) {
        try {
          const response = await fetch(item.url)
          if (!response.ok) throw new Error(response.statusText)
          entries.push({ name: names[i], data: await response.blob() })
          files += 1
        } catch {
          /* Counted, not thrown: one unreadable file should not cost the
           * other thirty-nine. */
          continue
        }
        const schema = schemas?.find((candidate) => candidate.key === item.tab)
        try {
          const token = schema ? await recipeToken(schema, item.id) : null
          if (token !== null) {
            entries.push({ name: names[i].replace(/\.[^.]+$/, '') + '.txt', data: new Blob([`${token}\n`]) })
            tokens += 1
          }
        } catch {
          /* A picture without its token is still worth having. */
        }
      }
      if (files === 0) {
        toast('None of those files could be read')
        return
      }
      if (entries.length === 1) {
        saveBlob(entries[0].data, entries[0].name)
      } else {
        saveBlob(await buildZip(entries), `ember-${zipStamp(new Date())}.zip`)
      }
      const saved =
        files === chosen.length
          ? `Saved ${files} file${files === 1 ? '' : 's'}`
          : `Saved ${files} of ${chosen.length} files (the rest could not be read)`
      toast(tokens > 0 ? `${saved} and ${tokens} settings token${tokens === 1 ? '' : 's'}` : saved)
    } catch (error) {
      toast(error instanceof Error ? error.message : 'The files could not be saved')
    } finally {
      setBusy(false)
    }
  }

  /** Delete the selection. One request, one confirmation, one refetch. */
  async function removeSelected() {
    const ids = [...selected]
    if (ids.length === 0 || busy) return
    const what = ids.length === 1 ? 'this file' : `these ${ids.length} files`
    const confirmed = await confirm({
      title: 'Delete permanently?',
      body: `Delete ${what}? This cannot be undone.`,
      confirmLabel: 'Delete',
      tone: 'danger',
    })
    if (!confirmed) return
    setBusy(true)
    try {
      const result = await api.deleteMediaMany(ids)
      await queryClient.invalidateQueries({ queryKey: ['gallery'] })
      setSelected(new Set())
      anchor.current = null
      setOpenId(null)
      // Partial success is a normal outcome here, so it gets said out loud
      // rather than rounded up to "Deleted".
      toast(
        result.failed.length === 0
          ? `Deleted ${result.deleted} file${result.deleted === 1 ? '' : 's'}`
          : `Deleted ${result.deleted}; ${result.failed.length} could not be removed`,
      )
    } catch (error) {
      toast(error instanceof Error ? error.message : String(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <div className={s.bar}>
        <div className={s.barLeft}>
          {selecting ? (
            /* The count's slot, taken over while there is a selection. A
             * second bar would push the pictures down the moment you touched
             * one, and the thing being counted is the same thing. */
            <div className={s.selectBar}>
              <span className={s.count}>{selected.size} selected</span>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => setSelected(new Set((items ?? []).map((item) => item.id)))}
                disabled={!items || selected.size === items.length}
                /* "all" only when there is nothing else to be all of. It
                 * selects what is on screen, and a gallery with an Older
                 * button has more than that. */
                title="Select every file on this page"
              >
                {data?.nextCursor || stack.length > 0 ? 'Select page' : 'Select all'}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>
                Clear
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={busy}
                onClick={() => void like([...selected], !allLiked)}
                aria-pressed={allLiked}
                title={allLiked ? 'Remove these from Favourites' : 'Add these to Favourites'}
              >
                <HeartIcon filled={allLiked} /> {allLiked ? 'Unlike' : 'Like'}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                loading={busy}
                onClick={() => void downloadSelected()}
                title={`Download ${selected.size} file${selected.size === 1 ? '' : 's'}`}
              >
                <DownloadIcon /> Download
              </Button>
              {selectedVideos.length >= 1 && (
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={busy || selectedVideos.length > MAX_STITCH}
                  onClick={() => setStitchClips(selectedVideos)}
                  title={
                    selectedVideos.length > MAX_STITCH
                      ? `At most ${MAX_STITCH} videos in one stitch`
                      : selectedVideos.length === 1
                        ? 'Trim this video into a shorter copy'
                        : `Trim and join these ${selectedVideos.length} videos into one`
                  }
                >
                  {selectedVideos.length === 1 ? '✂️ Trim' : '🎞️ Stitch'}
                </Button>
              )}
              <Button
                size="sm"
                variant="danger"
                loading={busy}
                onClick={() => void removeSelected()}
                title={`Delete ${selected.size} file${selected.size === 1 ? '' : 's'}`}
              >
                <TrashIcon /> Delete
              </Button>
            </div>
          ) : (
            <span className={s.count}>
              {data
                ? `${data.total} ${likedOnly ? 'liked ' : ''}${NOUN[filter][data.total === 1 ? 0 : 1]}`
                : ' '}
            </span>
          )}
          {pending > 0 && (
            <button
              type="button"
              className={s.newWork}
              onClick={showNew}
              title="Reload the gallery and go back to the newest files"
            >
              {pending === 1 ? '1 new file' : `${pending} new files`}
            </button>
          )}
        </div>
        <div className={s.barRight}>
          <Segmented
            value={filter}
            ariaLabel="Show"
            onChange={setFilter}
            options={[
              {
                value: 'all',
                label: (
                  <span className={s.filterLabel}>
                    <AllIcon />
                    All
                  </span>
                ),
              },
              {
                value: 'image',
                label: (
                  <span className={s.filterLabel}>
                    <ImageIcon />
                    Images
                  </span>
                ),
              },
              {
                value: 'video',
                label: (
                  <span className={s.filterLabel}>
                    <VideoIcon />
                    Videos
                  </span>
                ),
              },
            ]}
          />
          {/* A toggle and not a fourth segment: it narrows whichever kind is
              chosen rather than replacing it. */}
          <Button
            size="sm"
            variant="ghost"
            iconOnly
            className={cx(likedOnly && s.likedFilterOn)}
            onClick={() => setLikedOnly(!likedOnly)}
            aria-pressed={likedOnly}
            aria-label="Favourites only"
            title={likedOnly ? 'Showing favourites — show everything' : 'Show favourites only'}
          >
            <HeartIcon filled={likedOnly} alone />
          </Button>
          <Segmented
            value={density}
            ariaLabel="Tile size"
            onChange={setDensity}
            /* Marks, not words: the grid each size gives is the clearest
               name for it, and three words beside the filter's three would
               not fit a phone's width on one row. */
            options={[
              { value: 'compact', label: <CompactIcon />, title: 'Compact' },
              { value: 'comfortable', label: <ComfortableIcon />, title: 'Comfortable' },
              { value: 'large', label: <LargeIcon />, title: 'Large' },
            ]}
          />
        </div>
      </div>

      {error && <Alert tone="error">{(error as Error).message}</Alert>}

      {isLoading ? (
        <div className={s.skeletonGrid}>
          {Array.from({ length: 8 }, (_, index) => (
            <Skeleton key={index} style={{ aspectRatio: '3 / 4' }} radius="var(--r-md)" />
          ))}
        </div>
      ) : data && data.items.length > 0 ? (
        <div className={s.grid} ref={setGridEl}>
          {columns.map((column, at) => (
            <div key={at} className={s.column}>
              {column.map((index) => {
                const item = data.items[index]
                return (
                  <Tile
                    key={item.id}
                    item={item}
                    selected={selected.has(item.id)}
                    anySelected={selecting}
                    onSelect={(range) => toggle(index, range)}
                    onOpen={() => setOpenId(item.id)}
                    onLike={() => void like([item.id], !item.liked)}
                  />
                )
              })}
            </div>
          ))}
        </div>
      ) : likedOnly ? (
        <EmptyState
          icon="♡"
          title={`No liked ${NOUN[filter][1]} yet`}
          action={
            <Button size="sm" onClick={() => setLikedOnly(false)}>
              Show everything
            </Button>
          }
        >
          Tap the heart on a picture, here or in the viewer, to keep it in Favourites.
        </EmptyState>
      ) : filter === 'all' ? (
        <EmptyState icon="🖼️" title="Nothing here yet">
          Everything you generate lands here automatically, newest first.
        </EmptyState>
      ) : (
        <EmptyState
          icon={filter === 'video' ? '🎬' : '🖼️'}
          title={`No ${NOUN[filter][1]} yet`}
          action={
            <Button size="sm" onClick={() => setFilter('all')}>
              Show everything
            </Button>
          }
        />
      )}

      {data && (data.nextCursor || stack.length > 0) && (
        <div className={s.pager}>
          <Button
            disabled={stack.length === 0}
            onClick={() => {
              const previous = [...stack]
              const back = previous.pop() ?? null
              setStack(previous)
              setCursor(back)
            }}
          >
            ‹ Newer
          </Button>
          <Button
            disabled={!data.nextCursor}
            onClick={() => {
              setStack([...stack, cursor ?? ''])
              setCursor(data.nextCursor)
            }}
          >
            Older ›
          </Button>
        </div>
      )}

      <StitchPanel open={stitchClips !== null} clips={stitchClips ?? []} onClose={() => setStitchClips(null)} />

      {viewIndex >= 0 && (
        <Lightbox
          items={viewing}
          index={viewIndex}
          onIndex={(next) => setOpenId(viewing[next]?.id ?? null)}
          onClose={() => setOpenId(null)}
          onDelete={(item) => void remove(item)}
          onLike={(item) => void like([item.id], !item.liked)}
        />
      )}
    </>
  )
}

/** A tile's height in column widths. A file with no recorded size is drawn
 *  square, so it is packed as one. */
function tileHeight(item: MediaItem) {
  return item.width > 0 && item.height > 0 ? item.height / item.width : 1
}

function Tile({
  item,
  selected,
  anySelected,
  onSelect,
  onOpen,
  onLike,
}: {
  item: MediaItem
  selected: boolean
  /** Something on this page is selected, so every checkbox stays visible —
   *  hunting for a hover target while picking a set is the wrong game. */
  anySelected: boolean
  onSelect: (range: boolean) => void
  onOpen: () => void
  onLike: () => void
}) {
  const { copied, copy } = useCopy()
  return (
    <div
      className={cx(s.tile, selected && s.tileSelected, item.liked && s.tileLiked)}
      style={{ ['--ratio' as string]: `${item.width} / ${item.height}` }}
      role="button"
      tabIndex={0}
      /* A plain click still opens the picture — that is what a gallery tile
       * is for, and putting the whole grid into a "selection mode" to delete
       * two files is a mode nobody asked for. The checkbox is the selection
       * gesture, and Shift+click anywhere on a tile is the shortcut for it
       * once a range is what you mean. */
      onClick={(event) => {
        if (event.shiftKey || anySelected) {
          event.preventDefault()
          onSelect(event.shiftKey)
          return
        }
        onOpen()
      }}
      onKeyDown={(event) => {
        if (event.key === 'Enter') onOpen()
        if (event.key === ' ') {
          event.preventDefault()
          onSelect(false)
        }
        if (event.key === 'l' || event.key === 'L') onLike()
      }}
    >
      {/* The 512px WebP, not the multi-megabyte original: a page of tiles is
          the one place the size difference is measured in tens of megabytes.
          `?? item.url` is gallery_index's no-backfill policy showing through
          — anything generated before thumbnails existed has no thumb and
          serves the original, exactly as it did before.

          A clip with no thumbnail is the one case that cannot go in an
          <img>, and for a long time it did: the src was an .mp4, no browser
          has ever decoded one as an image, and what the grid showed was the
          broken-image state — which, because `alt` is the prompt, rendered
          as a paragraph of the prompt where the picture should be. So it
          gets a <video> instead. `#t=0.1` is a media fragment asking for the
          frame a tenth of a second in, which is what makes the browser paint
          a frame rather than a black rectangle; `preload="metadata"` keeps
          that to a range request or two rather than the whole file. Muted
          and playsInline because iOS will not paint a frame otherwise.

          This is the fallback, not the plan. gallery_index now grabs the
          opening frame with ffmpeg when a clip is generated, so a clip made
          on a pod that has one takes the <img> path above like everything
          else. This is what is left: clips from before that, and pods
          without ffmpeg. */}
      {item.kind === 'video' && !item.thumbUrl ? (
        <video
          className={s.image}
          src={`${item.url}#t=0.1`}
          preload="metadata"
          muted
          playsInline
          /* The name the <img>'s `alt` would have carried. A tile is a
             button, and a button whose only content is an unlabelled
             <video> is announced as nothing at all. */
          aria-label={item.prompt || item.path}
        />
      ) : (
        <img
          className={s.image}
          src={item.thumbUrl ?? item.url}
          alt={item.prompt ?? ''}
          loading="lazy"
        />
      )}
      {/* A still frame out of a clip is a still. Without this the only thing
          separating the two in a mixed grid is finding out on click. */}
      {item.kind === 'video' && (
        <span className={s.playBadge} title="Video">
          <PlayIcon />
        </span>
      )}
      {/* Top right, beside the clip marker. A given heart always shows, so
          Favourites can be seen at a glance on any screen; an empty one only
          on hover, which a phone does not have — there a tap opens the
          picture, and the viewer's heart is the way to give one. */}
      <button
        type="button"
        className={cx(s.heart, item.liked && s.heartOn)}
        onClick={(event) => {
          event.stopPropagation()
          onLike()
        }}
        aria-pressed={Boolean(item.liked)}
        aria-label={item.liked ? 'Unlike' : 'Like'}
        title={item.liked ? 'Remove from Favourites (L)' : 'Add to Favourites (L)'}
      >
        <HeartIcon filled={item.liked} alone />
      </button>
      <label
        className={cx(s.pick, (selected || anySelected) && s.pickShown)}
        onClick={(event) => event.stopPropagation()}
      >
        <input
          type="checkbox"
          checked={selected}
          aria-label={`Select ${item.path}`}
          onClick={(event) => {
            event.stopPropagation()
            onSelect(event.shiftKey)
          }}
          onChange={() => {}}
        />
      </label>
      <div className={s.tileBar}>
        <span className={s.meta}>{relativeTime(item.createdAt)}</span>
        <Button
          size="sm"
          variant="ghost"
          onClick={(event) => {
            event.stopPropagation()
            copy(item.path)
          }}
        >
          {copied ? 'Copied' : 'Path'}
        </Button>
      </div>
    </div>
  )
}
