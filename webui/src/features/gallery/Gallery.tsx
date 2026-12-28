import { useEffect, useMemo, useRef, useState } from 'react'
import { useQueryClient, type InfiniteData, type QueryClient } from '@tanstack/react-query'
import { api } from '@/api/client'
import { galleryFeedKey, useGalleryFeed, useSchemas } from '@/api/queries'
import type { GalleryOrder, GalleryPage, MediaItem, MediaKind } from '@/api/types'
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
import { cx, fileName, relativeTime } from '@/lib/util'
import { uniqueNames, type ZipEntry } from '@/lib/zip'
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
  TrashIcon,
  VideoIcon,
} from './icons'
import { recipeToken } from '@/components/SettingsToken'
import { DOWNLOAD_CONCURRENCY, fetchBlob, pool, saveEntries } from './download'
import { Lightbox } from './Lightbox'
import { useNear, useSelection } from './selection'
import { MAX_STITCH, StitchPanel } from './StitchPanel'
import { COLUMN, Tile, tileHeight, type Density } from './Tile'
import { Uploads } from './Uploads'
import s from './gallery.module.css'

type Filter = 'all' | MediaKind
type Section = 'generated' | 'uploads'

/** What the count and the empty state call the files under each filter. */
const NOUN: Record<Filter, [one: string, many: string]> = {
  all: ['file', 'files'],
  image: ['image', 'images'],
  video: ['video', 'videos'],
}

/** How far below the screen the next page starts loading. About two
 *  screens on a phone, so a steady scroll does not meet the bottom. */
const LOAD_AHEAD = '1500px 0px'

/** How close to the end of what is loaded the viewer has to be before it
 *  asks for the next page, so arrowing on never meets the end either. */
const VIEWER_LOAD_AHEAD = 5

/** How long typing in the search box rests before it is asked. */
const SEARCH_DEBOUNCE_MS = 300

/** The Gallery page: what you have made, and what you have uploaded. */
export function Gallery() {
  const [section, setSection] = useTabState<Section>('gallery.section', 'generated')
  const [density, setDensity] = useTabState<Density>('gallery.density', 'comfortable')

  const densityControl = (
    <Segmented
      value={density}
      ariaLabel="Tile size"
      onChange={setDensity}
      /* Marks, not words: the grid each size gives is the clearest name for
         it, and three words would not fit a phone's width on one row. */
      options={[
        { value: 'compact', label: <CompactIcon />, title: 'Compact' },
        { value: 'comfortable', label: <ComfortableIcon />, title: 'Comfortable' },
        { value: 'large', label: <LargeIcon />, title: 'Large' },
      ]}
    />
  )

  return (
    <>
      <div className={s.sections}>
        <Segmented
          value={section}
          ariaLabel="Section"
          onChange={setSection}
          options={[
            { value: 'generated', label: 'Generated' },
            { value: 'uploads', label: 'Uploads' },
          ]}
        />
      </div>
      {section === 'generated' ? (
        <Generated density={density} densityControl={densityControl} />
      ) : (
        <Uploads density={density} densityControl={densityControl} />
      )}
    </>
  )
}

/** Patch every cached `['gallery']` entry: the grid's pages and the single
 *  pages the reuse strip under the image inputs reads. */
function patchGallery(queryClient: QueryClient, change: (items: MediaItem[]) => MediaItem[]) {
  queryClient.setQueriesData<GalleryPage | InfiniteData<GalleryPage>>(
    { queryKey: ['gallery'] },
    (data) => {
      if (!data) return data
      if ('pages' in data) {
        return { ...data, pages: data.pages.map((page) => ({ ...page, items: change(page.items) })) }
      }
      return { ...data, items: change(data.items) }
    },
  )
}

/** Everything that has been made, browsable.
 *
 *  A masonry of `aspect-ratio` tiles, loaded a page at a time as you
 *  scroll, with a density control because "how many at once" is a
 *  preference and not a constant. */
function Generated({
  density,
  densityControl,
}: {
  density: Density
  densityControl: React.ReactNode
}) {
  /* Stills, clips or both; favourites only; a search; the order. All asked
   * of the server rather than applied to what is loaded: the listing is
   * paged, so narrowing what is in hand would leave a handful of matches
   * and more pages that skip the rest. A narrowed listing is a different
   * list, so changing any of them starts it from the top. */
  const [filter, setFilterState] = useTabState<Filter>('gallery.filter', 'all')
  const [likedOnly, setLikedOnlyState] = useTabState<boolean>('gallery.liked', false)
  const [order, setOrderState] = useTabState<GalleryOrder>('gallery.order', 'newest')
  const [query, setQueryState] = useTabState<string>('gallery.query', '')
  const [draft, setDraft] = useState(query)
  /* Which file the lightbox is showing, by id and not by position: the
   * listing moves under it as new files arrive and pages are added. The
   * lightbox is not kept across tab switches — arriving on a page to find
   * a full-screen viewer already open is a jump-scare. */
  const [openId, setOpenId] = useState<string | null>(null)
  const kind = filter === 'all' ? undefined : filter
  const feed = useGalleryFeed(kind, likedOnly, query, order)
  const { data, isLoading, error, hasNextPage, isFetchingNextPage, fetchNextPage } = feed
  const queryClient = useQueryClient()
  const toast = useToast()
  const confirm = useConfirm()
  const { data: schemas } = useSchemas()

  /* Every loaded page, run together. Deduplicated, because the cursor is
   * an offset: a file arriving at the front between two page loads pushes
   * the last one of a page into the next, and it would be drawn twice. */
  const items = useMemo(() => {
    if (!data) return undefined
    const seen = new Set<string>()
    const out: MediaItem[] = []
    for (const page of data.pages) {
      for (const item of page.items) {
        if (seen.has(item.id)) continue
        seen.add(item.id)
        out.push(item)
      }
    }
    return out
  }, [data])
  const total = data?.pages[0]?.total ?? 0

  /* The selection: a gesture about to be acted on, not a setting, so it is
   * not kept across tab switches. It spans everything loaded. */
  const { selected, setSelected, toggle, clear } = useSelection(items)
  const [busy, setBusy] = useState<null | 'download' | 'delete'>(null)
  /* 🎞️ Stitch: the selected videos, in grid order, handed to the panel
   * when it opens. A copy, so the panel's order is not reset by a refetch. */
  const [stitchClips, setStitchClips] = useState<MediaItem[] | null>(null)

  const selecting = selected.size > 0
  /* What the selection bar's heart does: un-heart only when every picked
   * file already has one, so a mixed selection is liked whole. */
  const allLiked = selecting && (items ?? []).every((item) => !selected.has(item.id) || item.liked)
  /* Only the videos in a selection can be stitched; pictures are left out. */
  const selectedVideos = (items ?? []).filter((item) => selected.has(item.id) && item.kind === 'video')

  /* What the lightbox has been shown, kept for as long as it is open, so a
   * refresh that pushes the file you are looking at out of the loaded pages
   * does not take it off the screen. A ref rather than state: it is written
   * from what has just been rendered, and re-rendering because of it would
   * be a loop. */
  const held = useRef<MediaItem[]>([])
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

  /* The file being looked at has gone — deleted from another browser.
   * Gated on `items`, because "not arrived yet" is not the same answer. */
  useEffect(() => {
    if (openId !== null && items && viewIndex < 0) setOpenId(null)
  }, [openId, items, viewIndex])

  const [gridEl, setGridEl] = useState<HTMLDivElement | null>(null)
  const [topEl, setTopEl] = useState<HTMLDivElement | null>(null)
  const [endEl, setEndEl] = useState<HTMLDivElement | null>(null)
  const columnCount = useColumnCount(gridEl, COLUMN[density].width, COLUMN[density].fewest)
  const columns = useMemo(
    () => packColumns(items ?? [], columnCount, tileHeight),
    [items, columnCount],
  )

  /* Infinite scroll: the next page is asked for as the end of the grid
   * comes within LOAD_AHEAD of the screen. `isFetchingNextPage` is in the
   * dependencies so that a page which arrives and still leaves the end in
   * range asks for the one after it; the observer alone would not say so
   * again, since nothing about the intersection changed. Not after an
   * error, which would retry forever — the footer offers a button. */
  const nearEnd = useNear(endEl, LOAD_AHEAD)
  const nextFailed = feed.isFetchNextPageError
  useEffect(() => {
    if (nearEnd && hasNextPage && !isFetchingNextPage && !nextFailed) void fetchNextPage()
  }, [nearEnd, hasNextPage, isFetchingNextPage, nextFailed, fetchNextPage])

  /** The lightbox has come within VIEWER_LOAD_AHEAD of the end of what is
   *  loaded. Asked from there too, because with the viewer open the grid's
   *  end is under an overlay and nobody is scrolling it. */
  function onViewerIndex(index: number) {
    if (index >= viewing.length - VIEWER_LOAD_AHEAD && hasNextPage && !isFetchingNextPage) {
      void fetchNextPage()
    }
  }

  /* Noticing that a generation happened while this page was open.
   *
   * The store counts the files the stream tells it about, and this watches
   * that number. Refreshing is not always the kind thing to do, so two
   * states wait it out and offer the count as a button instead:
   *
   *   * something is selected — a grid reflowing under a half-made
   *     selection is its own small hostility.
   *   * you have scrolled down the grid — the new files go in at the top,
   *     and every tile you are reading would slide down under you.
   *
   * An open lightbox is not one of them. It holds its file by id, so the
   * list is free to move, and the strip along its bottom grows as a batch
   * lands — which is what watching a batch in the viewer is for. */
  const mediaRevision = useQueue((state) => state.mediaRevision)
  const counted = useRef(mediaRevision)
  const [pending, setPending] = useState(0)
  const atTop = useNear(topEl, '200px 0px')
  const holding = selecting || (!atTop && openId === null)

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

  /** Back to the top of a fresh listing: the first page only, since
   *  refetching every page loaded so far would be a dozen requests to put
   *  back files nobody is looking at. */
  function startOver() {
    setOpenId(null)
    clear()
    topEl?.scrollIntoView({ block: 'start' })
    void queryClient.resetQueries({ queryKey: galleryFeedKey(kind, likedOnly, query, order) })
  }

  /** Take the held refresh, and go to the top to do it: that is where the
   *  new files are when the listing is newest first. */
  function showNew() {
    setPending(0)
    startOver()
    void queryClient.invalidateQueries({ queryKey: ['gallery'] })
  }

  /** Start a narrowed listing from the top. */
  function restart() {
    setOpenId(null)
    clear()
    topEl?.scrollIntoView({ block: 'start' })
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

  function setOrder(next: GalleryOrder) {
    if (next === order) return
    setOrderState(next)
    restart()
  }

  /* The search box asks once typing rests, not on every key. */
  useEffect(() => {
    if (draft === query) return
    const timer = window.setTimeout(() => {
      setQueryState(draft)
      restart()
    }, SEARCH_DEBOUNCE_MS)
    return () => window.clearTimeout(timer)
    // `restart` is a fresh function every render, and is not what should
    // restart the timer.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft, query, setQueryState])

  /** Heart or un-heart `ids`.
   *
   *  Painted at once and told to the server after, because a heart that
   *  waits a round trip over the tunnel feels broken on a phone. The
   *  favourites listing is only marked stale, not refetched: un-hearting
   *  the picture you are looking at in Favourites should not whisk it off
   *  the screen from under your thumb. */
  async function like(ids: string[], liked: boolean) {
    if (ids.length === 0) return
    const wanted = new Set(ids)
    patchGallery(queryClient, (list) =>
      list.map((item) => (wanted.has(item.id) ? { ...item, liked } : item)),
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

  /** Take deleted files off the screen now, rather than after the refetch:
   *  out of every cached page, out of what the lightbox holds, and out of
   *  the selection. */
  function drop(ids: Iterable<string>) {
    const gone = new Set(ids)
    patchGallery(queryClient, (list) => list.filter((item) => !gone.has(item.id)))
    held.current = held.current.filter((item) => !gone.has(item.id))
    setSelected((previous) => {
      if (![...previous].some((id) => gone.has(id))) return previous
      return new Set([...previous].filter((id) => !gone.has(id)))
    })
  }

  /** Delete one file, from the lightbox, and move on to the next one —
   *  clearing out a batch should not mean reopening the viewer each time. */
  async function remove(item: MediaItem) {
    const confirmed = await confirm({
      title: 'Delete permanently?',
      body: 'Delete this file? This cannot be undone.',
      confirmLabel: 'Delete',
      tone: 'danger',
    })
    if (!confirmed) return
    const at = viewing.findIndex((entry) => entry.id === item.id)
    const after = viewing[at + 1] ?? viewing[at - 1] ?? null
    try {
      await api.deleteMedia(item.id)
    } catch (error) {
      toast(error instanceof Error ? error.message : 'That file could not be deleted')
      return
    }
    drop([item.id])
    setOpenId(after?.id ?? null)
    void queryClient.invalidateQueries({ queryKey: ['gallery'] })
    toast('Deleted')
  }

  /** Save the selection, each file with its settings token beside it, as one
   *  zip. A token is named after its picture, `Krea_00012_.png` beside
   *  `Krea_00012_.txt`, so a folder sorted by name keeps the pair together.
   *  Fetched a few at a time, in parallel; the zip keeps the grid's order. */
  async function downloadSelected() {
    const chosen = (items ?? []).filter((item) => selected.has(item.id))
    if (chosen.length === 0 || busy) return
    setBusy('download')
    try {
      // Deduped up front so a token follows its picture's final name.
      const names = uniqueNames(chosen.map((item) => fileName(item.id)))
      const fetched = await pool(chosen, DOWNLOAD_CONCURRENCY, async (item) => {
        const blob = await fetchBlob(item.url)
        if (!blob) return null
        const schema = schemas?.find((candidate) => candidate.key === item.tab)
        let token: string | null = null
        try {
          token = schema ? await recipeToken(schema, item.id) : null
        } catch {
          /* A picture without its token is still worth having. */
        }
        return { blob, token }
      })
      const entries: ZipEntry[] = []
      let files = 0
      let tokens = 0
      fetched.forEach((result, i) => {
        if (!result) return
        entries.push({ name: names[i], data: result.blob })
        files += 1
        if (result.token !== null) {
          entries.push({
            name: names[i].replace(/\.[^.]+$/, '') + '.txt',
            data: new Blob([`${result.token}\n`]),
          })
          tokens += 1
        }
      })
      if (files === 0) {
        toast('None of those files could be read')
        return
      }
      await saveEntries(entries, 'ember')
      const saved =
        files === chosen.length
          ? `Saved ${files} file${files === 1 ? '' : 's'}`
          : `Saved ${files} of ${chosen.length} files (the rest could not be read)`
      toast(tokens > 0 ? `${saved} and ${tokens} settings token${tokens === 1 ? '' : 's'}` : saved)
    } catch (error) {
      toast(error instanceof Error ? error.message : 'The files could not be saved')
    } finally {
      setBusy(null)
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
    setBusy('delete')
    try {
      const result = await api.deleteMediaMany(ids)
      const failed = new Set(result.failed)
      drop(ids.filter((id) => !failed.has(id)))
      clear()
      setOpenId(null)
      void queryClient.invalidateQueries({ queryKey: ['gallery'] })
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
      setBusy(null)
    }
  }

  const searching = query.trim() !== ''

  return (
    <>
      <div ref={setTopEl} className={s.topMark} aria-hidden="true" />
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
                title={
                  hasNextPage
                    ? 'Select every file loaded so far — scroll down to load more'
                    : 'Select every file'
                }
              >
                {hasNextPage ? 'Select loaded' : 'Select all'}
              </Button>
              <Button size="sm" variant="ghost" onClick={clear}>
                Clear
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={busy !== null}
                onClick={() => void like([...selected], !allLiked)}
                aria-pressed={allLiked}
                title={allLiked ? 'Remove these from Favourites' : 'Add these to Favourites'}
              >
                <HeartIcon filled={allLiked} /> {allLiked ? 'Unlike' : 'Like'}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                loading={busy === 'download'}
                disabled={busy !== null && busy !== 'download'}
                onClick={() => void downloadSelected()}
                title={`Download ${selected.size} file${selected.size === 1 ? '' : 's'}`}
              >
                <DownloadIcon /> Download
              </Button>
              {selectedVideos.length >= 1 && (
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={busy !== null || selectedVideos.length > MAX_STITCH}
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
                loading={busy === 'delete'}
                disabled={busy !== null && busy !== 'delete'}
                onClick={() => void removeSelected()}
                title={`Delete ${selected.size} file${selected.size === 1 ? '' : 's'}`}
              >
                <TrashIcon /> Delete
              </Button>
            </div>
          ) : (
            <span className={s.count}>
              {data
                ? `${total} ${likedOnly ? 'liked ' : ''}${NOUN[filter][total === 1 ? 0 : 1]}${
                    searching ? ' found' : ''
                  }`
                : ' '}
            </span>
          )}
          {pending > 0 && (
            <button
              type="button"
              className={s.newWork}
              onClick={showNew}
              title="Reload the gallery and go back to the top"
            >
              {pending === 1 ? '1 new file' : `${pending} new files`}
            </button>
          )}
        </div>
        <div className={s.barRight}>
          <input
            type="search"
            className={s.search}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Escape') setDraft('')
            }}
            placeholder="Search prompts"
            aria-label="Search prompts and file names"
          />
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
          <Button
            size="sm"
            variant="ghost"
            onClick={() => setOrder(order === 'newest' ? 'oldest' : 'newest')}
            title={order === 'newest' ? 'Newest first — show oldest first' : 'Oldest first — show newest first'}
          >
            {order === 'newest' ? '↓ Newest' : '↑ Oldest'}
          </Button>
          {densityControl}
        </div>
      </div>

      {error && !nextFailed && <Alert tone="error">{(error as Error).message}</Alert>}

      {isLoading ? (
        <div className={s.skeletonGrid}>
          {Array.from({ length: 8 }, (_, index) => (
            <Skeleton key={index} style={{ aspectRatio: '3 / 4' }} radius="var(--r-md)" />
          ))}
        </div>
      ) : items && items.length > 0 ? (
        <div className={cx(s.grid, feed.isPlaceholderData && s.gridStale)} ref={setGridEl}>
          {columns.map((column, at) => (
            <div key={at} className={s.column}>
              {column.map((index) => {
                const item = items[index]
                return (
                  <Tile
                    key={item.id}
                    item={item}
                    selected={selected.has(item.id)}
                    anySelected={selecting}
                    onSelect={(range) => toggle(index, range)}
                    onOpen={() => setOpenId(item.id)}
                    onLike={() => void like([item.id], !item.liked)}
                    meta={relativeTime(item.createdAt)}
                  />
                )
              })}
            </div>
          ))}
        </div>
      ) : searching ? (
        <EmptyState
          icon="🔍"
          title={`Nothing matches “${query.trim()}”`}
          action={
            <Button size="sm" onClick={() => setDraft('')}>
              Clear search
            </Button>
          }
        >
          The search looks through prompts and file names.
        </EmptyState>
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

      {/* The end of the grid, which the scroll watches. Below it, what the
          end means: more on the way, a page that would not come, or the
          whole listing. */}
      <div ref={setEndEl} className={s.feedEnd}>
        {isFetchingNextPage ? (
          <span className={s.count}>Loading more…</span>
        ) : nextFailed ? (
          <Button size="sm" onClick={() => void fetchNextPage()}>
            Could not load more — try again
          </Button>
        ) : items && items.length > 0 && !hasNextPage && (data?.pages.length ?? 0) > 1 ? (
          <span className={s.count}>That is everything — {total} in all</span>
        ) : null}
      </div>

      <StitchPanel open={stitchClips !== null} clips={stitchClips ?? []} onClose={() => setStitchClips(null)} />

      {viewIndex >= 0 && (
        <Lightbox
          items={viewing}
          index={viewIndex}
          onIndex={(next) => setOpenId(viewing[next]?.id ?? null)}
          onClose={() => setOpenId(null)}
          onDelete={(item) => void remove(item)}
          onLike={(item) => void like([item.id], !item.liked)}
          onShown={onViewerIndex}
        />
      )}
    </>
  )
}
