import type { MediaItem } from '@/api/types'
import { cx } from '@/lib/util'
import { HeartIcon, PlayIcon } from './icons'
import s from './gallery.module.css'

export type Density = 'comfortable' | 'compact' | 'large'

/** The narrowest a column may get, in px, and the fewest columns there may
 *  be. The grid fits as many as it can and shares the leftover width between
 *  them. The floor is what keeps the three sizes apart on a narrow screen,
 *  where every width would otherwise bottom out at the same count. */
export const COLUMN: Record<Density, { width: number; fewest: number }> = {
  large: { width: 420, fewest: 1 },
  comfortable: { width: 280, fewest: 2 },
  compact: { width: 180, fewest: 3 },
}

/** A tile's height in column widths. A file with no recorded size is drawn
 *  square, so it is packed as one. */
export function tileHeight(item: MediaItem) {
  return item.width > 0 && item.height > 0 ? item.height / item.width : 1
}

/** One file in a Gallery grid: generated output or one of the user's
 *  uploads, which is drawn as a MediaItem with no heart. */
export function Tile({
  item,
  selected,
  anySelected,
  onSelect,
  onOpen,
  onLike,
  meta,
}: {
  item: MediaItem
  selected: boolean
  /** Something on this page is selected, so every checkbox stays visible —
   *  hunting for a hover target while picking a set is the wrong game. */
  anySelected: boolean
  onSelect: (range: boolean) => void
  onOpen: () => void
  /** Absent for uploads, which cannot be hearted. */
  onLike?: () => void
  /** The line along the bottom, shown on hover. */
  meta: string
}) {
  const ratio = item.width > 0 && item.height > 0 ? `${item.width} / ${item.height}` : '1 / 1'
  return (
    <div
      className={cx(s.tile, selected && s.tileSelected, item.liked && s.tileLiked)}
      style={{ ['--ratio' as string]: ratio }}
      role="button"
      tabIndex={0}
      /* A plain click still opens the picture — that is what a gallery tile
       * is for. The checkbox is the selection gesture, Shift+click anywhere
       * on a tile is the shortcut for it, and once something is selected
       * every click selects. */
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
        if (onLike && (event.key === 'l' || event.key === 'L')) onLike()
      }}
    >
      {/* The 512px WebP, not the multi-megabyte original. A clip with no
          thumbnail cannot go in an <img> (no browser decodes an .mp4 as
          one), so it gets a <video> asking for the frame a tenth of a
          second in; muted and playsInline because iOS paints nothing
          otherwise. */}
      {item.kind === 'video' && !item.thumbUrl ? (
        <video
          className={s.image}
          src={`${item.url}#t=0.1`}
          preload="metadata"
          muted
          playsInline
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
      {item.kind === 'video' && (
        <span className={s.playBadge} title="Video">
          <PlayIcon />
        </span>
      )}
      {onLike && (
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
      )}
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
        <span className={s.meta}>{meta}</span>
      </div>
    </div>
  )
}
