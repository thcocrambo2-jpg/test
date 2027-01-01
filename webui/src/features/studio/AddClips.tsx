import { useEffect, useMemo, useRef, useState } from 'react'
import { useGalleryFeed } from '@/api/queries'
import type { MediaItem } from '@/api/types'
import { Button, EmptyState, Modal, Segmented } from '@/components/ui'
import { useTabState } from '@/store/tabState'
import { cx } from '@/lib/util'
import { HeartIcon } from '@/features/gallery/icons'
import s from './studio.module.css'

/*
 * ＋ Add clips: pick Gallery videos for the timeline.
 *
 * Liked first, because that is where the keepers are; All is one tap away.
 * Tap to pick and tap again to unpick. The number on a picked tile is the
 * order they go onto the timeline. The same video can go on more than once:
 * add it again, or use Duplicate on the timeline.
 */
export function AddClips({
  open,
  onClose,
  onAdd,
  busy,
}: {
  open: boolean
  onClose: () => void
  onAdd: (ids: string[]) => void
  busy: boolean
}) {
  const [liked, setLiked] = useTabState<'liked' | 'all'>('studio.pick.liked', 'liked')
  const [typed, setTyped] = useState('')
  const [query, setQuery] = useState('')
  const [picked, setPicked] = useState<string[]>([])
  const endRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(typed.trim()), 300)
    return () => window.clearTimeout(timer)
  }, [typed])

  useEffect(() => {
    if (!open) setPicked([])
  }, [open])

  const feed = useGalleryFeed('video', liked === 'liked', query, 'newest')
  const items = useMemo(() => {
    const seen = new Set<string>()
    const out: MediaItem[] = []
    for (const page of feed.data?.pages ?? []) {
      for (const item of page.items) {
        if (seen.has(item.id)) continue
        seen.add(item.id)
        out.push(item)
      }
    }
    return out
  }, [feed.data])

  // The next page, when the end of the grid scrolls into view.
  useEffect(() => {
    const el = endRef.current
    if (!el || !open) return
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting) && feed.hasNextPage && !feed.isFetchingNextPage) {
        void feed.fetchNextPage()
      }
    }, { rootMargin: '400px 0px' })
    observer.observe(el)
    return () => observer.disconnect()
  }, [open, feed, items.length])

  function toggle(id: string) {
    setPicked((current) =>
      current.includes(id) ? current.filter((other) => other !== id) : [...current, id],
    )
  }

  return (
    <Modal open={open} onClose={onClose} title="Add clips" width={760} className={s.pickModal}>
      <div className={s.pickBar}>
        <Segmented
          value={liked}
          onChange={setLiked}
          ariaLabel="Which videos"
          options={[
            { value: 'liked', label: <><HeartIcon filled /> Liked</> },
            { value: 'all', label: 'All videos' },
          ]}
        />
        <input
          className={s.pickSearch}
          type="search"
          placeholder="Search prompts"
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          aria-label="Search prompts"
        />
      </div>

      <div className={s.pickGrid}>
        {items.map((item) => {
          const order = picked.indexOf(item.id)
          return (
            <button
              key={item.id}
              type="button"
              className={cx(s.pickTile, order >= 0 && s.pickTileOn)}
              onClick={() => toggle(item.id)}
              title={item.prompt || item.path}
              aria-pressed={order >= 0}
            >
              {item.thumbUrl ? (
                <img src={item.thumbUrl} alt="" loading="lazy" />
              ) : (
                <video src={`${item.url}#t=0.1`} preload="metadata" muted playsInline />
              )}
              {order >= 0 && <span className={s.pickOrder}>{order + 1}</span>}
              {item.liked && (
                <span className={s.pickHeart} aria-hidden>
                  <HeartIcon filled alone />
                </span>
              )}
            </button>
          )
        })}
        <div ref={endRef} className={s.pickEnd} />
      </div>

      {feed.isLoading && <div className={s.pickNote}>Loading videos…</div>}
      {feed.isError && <div className={s.pickNote}>The videos could not be loaded.</div>}
      {!feed.isLoading && items.length === 0 && !feed.isError && (
        <EmptyState icon={liked === 'liked' ? '♡' : '🎞️'} title={liked === 'liked' ? 'No liked videos' : 'No videos'}>
          {query
            ? 'Nothing matches that search.'
            : liked === 'liked'
              ? 'Heart videos in the Gallery to find them here, or look through all of them.'
              : 'Videos you make appear here.'}
          {liked === 'liked' && (
            <div style={{ marginTop: 12 }}>
              <Button size="sm" onClick={() => setLiked('all')}>
                Show all videos
              </Button>
            </div>
          )}
        </EmptyState>
      )}

      <div className={s.pickFoot}>
        <span className={s.pickCount}>
          {picked.length === 0 ? 'Tap videos to pick them' : `${picked.length} picked`}
        </span>
        {picked.length > 0 && (
          <Button size="sm" variant="ghost" onClick={() => setPicked([])}>
            Clear
          </Button>
        )}
        <Button size="sm" variant="ghost" onClick={onClose}>
          Cancel
        </Button>
        <Button
          size="sm"
          variant="primary"
          disabled={picked.length === 0}
          loading={busy}
          onClick={() => onAdd(picked)}
        >
          Add {picked.length || ''} to timeline
        </Button>
      </div>
    </Modal>
  )
}
