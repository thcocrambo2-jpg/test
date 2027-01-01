import { useEffect, useLayoutEffect, useMemo, useRef, useState, type PointerEvent } from 'react'
import { cx } from '@/lib/util'
import {
  clock,
  layout,
  lengthOf,
  moveTo,
  trim,
  type Piece,
  type Sources,
} from './model'
import type { Player } from './usePlayer'
import s from './studio.module.css'

/*
 * 🎬 The timeline, CapCut style.
 *
 * The playhead stays in the middle and the pieces scroll under it: the
 * scroll position *is* the time (time = scrollLeft / pixels-per-second),
 * with half the width of padding at each end so the first and last frame
 * can both reach the middle. Scrolling seeks; playing scrolls.
 *
 * - Tap a piece to select it. A selected piece has a handle at each end:
 *   drag one to trim that end. The preview shows the frame at the edge
 *   while you drag.
 * - Press and hold a piece to pick it up, then drag it to a new place.
 * - Ctrl + wheel (or a trackpad pinch), or two fingers, zoom.
 *
 * Pointer events throughout, so mouse, pen and touch take the same path.
 */

const ROW_HEIGHT = 56
const MIN_PPS = 8
const MAX_PPS = 400
const LONG_PRESS_MS = 350
const MOVE_SLOP = 8

export const ZOOM = { min: MIN_PPS, max: MAX_PPS, initial: 60 }

type Drag =
  | {
      kind: 'trim'
      id: string
      edge: 'start' | 'end'
      x0: number
      scroll0: number
      before: Piece[]
      piece: Piece
      duration: number
      fps: number
      current: Piece[]
    }
  | { kind: 'reorder'; id: string; before: Piece[]; x: number; dropAt: number }

interface Press {
  id: string
  x0: number
  y0: number
  pointerId: number
  target: HTMLElement
  timer: number
}

export function Timeline({
  pieces,
  sources,
  pps,
  selected,
  player,
  onSelect,
  onLive,
  onCommit,
  onZoom,
  onAdd,
}: {
  pieces: Piece[]
  sources: Sources
  pps: number
  selected: string | null
  player: Player
  onSelect: (id: string | null) => void
  /** A change mid-drag: shown, but not yet an undo step. */
  onLive: (next: Piece[]) => void
  /** The end of a drag: one undo step, from `before` to `next`. */
  onCommit: (before: Piece[], next: Piece[]) => void
  onZoom: (pps: number) => void
  onAdd: () => void
}) {
  const scroller = useRef<HTMLDivElement>(null)
  const [half, setHalf] = useState(200)
  const [drag, setDrag] = useState<Drag | null>(null)
  const dragRef = useRef<Drag | null>(null)
  const press = useRef<Press | null>(null)
  /** The scrollLeft this component set last, so its own scroll event is
   *  not taken for the user scrolling. */
  const expected = useRef<number | null>(null)
  const ppsRef = useRef(pps)
  ppsRef.current = pps
  const onZoomRef = useRef(onZoom)
  onZoomRef.current = onZoom

  const { starts, total } = useMemo(() => layout(pieces), [pieces])

  function setDragState(next: Drag | null) {
    dragRef.current = next
    setDrag(next)
  }

  function setScroll(x: number) {
    const el = scroller.current
    if (!el) return
    const max = Math.max(0, el.scrollWidth - el.clientWidth)
    const target = Math.max(0, Math.min(max, x))
    expected.current = Math.round(target)
    el.scrollLeft = target
  }

  // Half the visible width, as padding at each end.
  useLayoutEffect(() => {
    const el = scroller.current
    if (!el) return
    const measure = () => setHalf(Math.round(el.clientWidth / 2))
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  // Playing (or any seek) scrolls the timeline under the playhead.
  const { subscribe } = player
  useEffect(
    () =>
      subscribe((t) => {
        if (!dragRef.current) setScroll(t * ppsRef.current)
      }),
    [subscribe],
  )

  // A zoom, a resize or an edit keeps the same moment under the playhead.
  useLayoutEffect(() => {
    if (!dragRef.current) setScroll(player.getTime() * pps)
  }, [pps, half, total])

  function onScroll() {
    const el = scroller.current
    if (!el || dragRef.current) return
    if (expected.current !== null && Math.abs(el.scrollLeft - expected.current) <= 1) {
      expected.current = null
      return
    }
    expected.current = null
    if (player.playing) player.pause()
    player.seek(el.scrollLeft / ppsRef.current)
  }

  /* Wheel and touch listeners that must be able to preventDefault, which
   * React's own (passive) ones cannot. */
  useEffect(() => {
    const el = scroller.current
    if (!el) return
    let pinch: { distance: number; pps: number } | null = null
    const distance = (event: TouchEvent) =>
      Math.hypot(
        event.touches[0].clientX - event.touches[1].clientX,
        event.touches[0].clientY - event.touches[1].clientY,
      )
    const onWheel = (event: WheelEvent) => {
      if (event.ctrlKey || event.metaKey) {
        event.preventDefault()
        onZoomRef.current(ppsRef.current * Math.exp(-event.deltaY * 0.01))
      } else if (Math.abs(event.deltaY) > Math.abs(event.deltaX)) {
        event.preventDefault()
        el.scrollLeft += event.deltaY
      }
    }
    const onTouchStart = (event: TouchEvent) => {
      if (event.touches.length === 2) pinch = { distance: distance(event), pps: ppsRef.current }
    }
    const onTouchMove = (event: TouchEvent) => {
      // A drag owns the finger: the timeline must not pan under it.
      if (dragRef.current) {
        event.preventDefault()
        return
      }
      if (pinch && event.touches.length === 2) {
        event.preventDefault()
        onZoomRef.current((pinch.pps * distance(event)) / pinch.distance)
      }
    }
    const onTouchEnd = (event: TouchEvent) => {
      if (event.touches.length < 2) pinch = null
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    el.addEventListener('touchstart', onTouchStart, { passive: true })
    el.addEventListener('touchmove', onTouchMove, { passive: false })
    el.addEventListener('touchend', onTouchEnd, { passive: true })
    return () => {
      el.removeEventListener('wheel', onWheel)
      el.removeEventListener('touchstart', onTouchStart)
      el.removeEventListener('touchmove', onTouchMove)
      el.removeEventListener('touchend', onTouchEnd)
    }
  }, [])

  /** Pointer x → timeline seconds. */
  function timeAt(clientX: number): number {
    const el = scroller.current
    if (!el) return 0
    const rect = el.getBoundingClientRect()
    return (clientX - rect.left + el.scrollLeft - half) / ppsRef.current
  }

  // ── trimming ──────────────────────────────────────────────────────

  function onHandleDown(event: PointerEvent<HTMLSpanElement>, piece: Piece, edge: 'start' | 'end') {
    if (event.button !== 0) return
    event.stopPropagation()
    event.preventDefault()
    event.currentTarget.setPointerCapture(event.pointerId)
    player.pause()
    const source = sources[piece.source]
    setDragState({
      kind: 'trim',
      id: piece.id,
      edge,
      x0: event.clientX,
      scroll0: scroller.current?.scrollLeft ?? 0,
      before: pieces,
      piece,
      duration: source?.duration ?? piece.end,
      fps: source?.fps ?? 30,
      current: pieces,
    })
    player.peek(piece.source, edge === 'start' ? piece.start : piece.end - 1 / (source?.fps ?? 30))
  }

  function onHandleMove(event: PointerEvent<HTMLSpanElement>) {
    const d = dragRef.current
    if (!d || d.kind !== 'trim') return
    const delta = (event.clientX - d.x0) / ppsRef.current
    const value = (d.edge === 'start' ? d.piece.start : d.piece.end) + delta
    const next = trim(d.before, d.id, d.edge, value, d.duration)
    const moved = next.find((piece) => piece.id === d.id)
    if (!moved) return
    if (d.edge === 'start') {
      // Keep everything right of the handle still on screen, so the edge
      // follows the finger instead of the rest of the timeline sliding.
      setScroll(d.scroll0 - (moved.start - d.piece.start) * ppsRef.current)
      player.peek(moved.source, moved.start)
    } else {
      player.peek(moved.source, Math.max(moved.start, moved.end - 1 / d.fps))
    }
    dragRef.current = { ...d, current: next }
    onLive(next)
  }

  function onHandleUp() {
    const d = dragRef.current
    if (!d || d.kind !== 'trim') return
    setDragState(null)
    if (d.current !== d.before) onCommit(d.before, d.current)
    const el = scroller.current
    player.seek(el ? el.scrollLeft / ppsRef.current : player.getTime())
  }

  // ── tap to select, press and hold to move ─────────────────────────

  function cancelPress() {
    if (press.current) window.clearTimeout(press.current.timer)
    press.current = null
  }

  function onPieceDown(event: PointerEvent<HTMLDivElement>, piece: Piece) {
    if (event.button !== 0 || dragRef.current) return
    cancelPress()
    const target = event.currentTarget
    const pointerId = event.pointerId
    const x = event.clientX
    press.current = {
      id: piece.id,
      x0: x,
      y0: event.clientY,
      pointerId,
      target,
      timer: window.setTimeout(() => {
        const held = press.current
        press.current = null
        if (!held) return
        try {
          held.target.setPointerCapture(held.pointerId)
        } catch {
          return // the finger has already lifted
        }
        player.pause()
        onSelect(held.id)
        navigator.vibrate?.(12)
        setDragState({
          kind: 'reorder',
          id: held.id,
          before: pieces,
          x: held.x0,
          dropAt: pieces.findIndex((p) => p.id === held.id),
        })
      }, LONG_PRESS_MS),
    }
  }

  function onPieceMove(event: PointerEvent<HTMLDivElement>) {
    const held = press.current
    if (held && Math.hypot(event.clientX - held.x0, event.clientY - held.y0) > MOVE_SLOP) {
      cancelPress() // a scroll, not a hold
      return
    }
    const d = dragRef.current
    if (!d || d.kind !== 'reorder') return
    const el = scroller.current
    if (el) {
      // Near an edge, carry on scrolling so a piece can travel far.
      const rect = el.getBoundingClientRect()
      if (event.clientX < rect.left + 48) setScroll(el.scrollLeft - 14)
      else if (event.clientX > rect.right - 48) setScroll(el.scrollLeft + 14)
    }
    // Against the pieces as drawn, the moving one still in its old place:
    // the drop lands before the first other piece whose middle is right
    // of the pointer.
    const at = timeAt(event.clientX)
    const drawn = layout(d.before)
    let dropAt = 0
    for (let i = 0; i < d.before.length; i++) {
      if (d.before[i].id === d.id) continue
      if (at < drawn.starts[i] + lengthOf(d.before[i]) / 2) break
      dropAt++
    }
    setDragState({ ...d, x: event.clientX, dropAt })
  }

  function onPieceUp(piece: Piece) {
    if (press.current) {
      // Let go before the hold: a tap.
      cancelPress()
      onSelect(selected === piece.id ? null : piece.id)
      return
    }
    const d = dragRef.current
    if (!d || d.kind !== 'reorder') return
    setDragState(null)
    const next = moveTo(d.before, d.id, d.dropAt)
    if (next !== d.before) onCommit(d.before, next)
    const el = scroller.current
    if (el) player.seek(el.scrollLeft / ppsRef.current)
  }

  function onPieceCancel() {
    cancelPress()
    const d = dragRef.current
    if (d?.kind === 'reorder') setDragState(null)
  }

  useEffect(() => cancelPress, [])

  // ── drawing ───────────────────────────────────────────────────────

  const width = Math.max(total * pps, 1)
  const ticks = useMemo(() => rulerTicks(total, pps), [total, pps])
  const reorder = drag?.kind === 'reorder' ? drag : null
  /* Where the drop mark goes: between pieces of the list without the one
   * being moved, drawn against the real layout. */
  let dropX: number | null = null
  if (reorder) {
    const rest = reorder.before.filter((piece) => piece.id !== reorder.id)
    const restLayout = layout(rest)
    dropX = reorder.dropAt < rest.length ? restLayout.starts[reorder.dropAt] : restLayout.total
    // Shown against the pieces as drawn, which still include the moving one.
    const from = reorder.before.findIndex((piece) => piece.id === reorder.id)
    if (reorder.dropAt > from && from >= 0) dropX += lengthOf(reorder.before[from])
  }

  return (
    <div className={s.timeline}>
      <div
        ref={scroller}
        className={s.scroller}
        onScroll={onScroll}
        onPointerDown={(event) => {
          // Anywhere but on a piece lets go of the selection.
          if (!(event.target as HTMLElement).closest('[data-piece]')) onSelect(null)
        }}
      >
        <div className={s.track} style={{ width: width + half * 2 }}>
          <div
            className={s.ruler}
            style={{ left: half, width }}
            onClick={(event) => player.seek(timeAt(event.clientX))}
          >
            {ticks.map((tick) => (
              <span key={tick.t} className={cx(s.tick, tick.major && s.tickMajor)} style={{ left: tick.t * pps }}>
                {tick.major && <span className={s.tickLabel}>{clock(tick.t, false)}</span>}
              </span>
            ))}
          </div>
          <div
            className={s.row}
            style={{ left: half, width, height: ROW_HEIGHT }}
          >
            {pieces.map((piece, index) => {
              const source = sources[piece.source]
              const isSelected = piece.id === selected
              const isMoving = reorder?.id === piece.id
              const w = Math.max(2, lengthOf(piece) * pps)
              return (
                <div
                  key={piece.id}
                  data-piece
                  className={cx(
                    s.piece,
                    isSelected && s.pieceSelected,
                    isMoving && s.pieceMoving,
                    source?.missing && s.pieceMissing,
                  )}
                  style={{ left: starts[index] * pps, width: w }}
                  onPointerDown={(event) => onPieceDown(event, piece)}
                  onPointerMove={onPieceMove}
                  onPointerUp={() => onPieceUp(piece)}
                  onPointerCancel={onPieceCancel}
                  onContextMenu={(event) => event.preventDefault()}
                  title={source?.prompt || piece.source}
                >
                  <Filmstrip piece={piece} width={w} pps={pps} source={source} />
                  <span className={s.pieceLabel}>
                    {source?.missing ? 'Missing video' : `${lengthOf(piece).toFixed(1)}s`}
                  </span>
                  {isSelected && !isMoving && (
                    <>
                      <span
                        className={cx(s.handle, s.handleStart)}
                        onPointerDown={(event) => onHandleDown(event, piece, 'start')}
                        onPointerMove={onHandleMove}
                        onPointerUp={onHandleUp}
                        onPointerCancel={onHandleUp}
                        aria-label="Trim the start"
                      />
                      <span
                        className={cx(s.handle, s.handleEnd)}
                        onPointerDown={(event) => onHandleDown(event, piece, 'end')}
                        onPointerMove={onHandleMove}
                        onPointerUp={onHandleUp}
                        onPointerCancel={onHandleUp}
                        aria-label="Trim the end"
                      />
                    </>
                  )}
                </div>
              )
            })}
            {dropX !== null && <span className={s.dropMark} style={{ left: dropX * pps }} />}
            {pieces.length === 0 && (
              <button type="button" className={s.addFirst} onClick={onAdd}>
                ＋ Add clips
              </button>
            )}
          </div>
        </div>
      </div>
      <div className={s.playhead} aria-hidden />
    </div>
  )
}

/* Frames across a piece at their own shape, each the frame of the strip
 * nearest that point of the video. Capped so a long piece at a deep zoom
 * is a few dozen boxes, not thousands: past the cap each frame sits in the
 * middle of a wider box. */
function Filmstrip({
  piece,
  width,
  pps,
  source,
}: {
  piece: Piece
  width: number
  pps: number
  source: Sources[string] | undefined
}) {
  if (!source || source.missing || !source.stripUrl || !source.duration) return null
  const frames = source.frames ?? 12
  const aspect = source.width && source.height ? source.width / source.height : 16 / 9
  const frameWidth = Math.max(16, Math.round(ROW_HEIGHT * aspect))
  const count = Math.min(48, Math.max(1, Math.ceil(width / frameWidth)))
  const boxWidth = Math.max(frameWidth, width / count)
  const tiles = []
  for (let k = 0; k < count; k++) {
    const at = piece.start + ((k + 0.5) * boxWidth) / pps
    const index = Math.min(frames - 1, Math.max(0, Math.floor((at / source.duration) * frames)))
    tiles.push(
      <span key={k} className={s.tile} style={{ width: boxWidth }}>
        <span
          className={s.stripFrame}
          style={{
            width: frameWidth,
            backgroundImage: `url("${source.stripUrl}")`,
            backgroundSize: `${frames * frameWidth}px ${ROW_HEIGHT}px`,
            backgroundPosition: `${-index * frameWidth}px 0`,
          }}
        />
      </span>,
    )
  }
  return <span className={s.strip}>{tiles}</span>
}

function rulerTicks(total: number, pps: number): { t: number; major: boolean }[] {
  const steps = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300]
  const major = steps.find((step) => step * pps >= 64) ?? 600
  const minor = major / (major >= 2 ? (major % 5 === 0 ? 5 : 2) : 2)
  const out: { t: number; major: boolean }[] = []
  const end = total + major
  for (let i = 0; i * minor <= end && out.length < 4000; i++) {
    const t = Math.round(i * minor * 1000) / 1000
    out.push({ t, major: Math.abs(t / major - Math.round(t / major)) < 1e-6 })
  }
  return out
}
