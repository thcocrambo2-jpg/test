import { useEffect, useLayoutEffect, useMemo, useRef, useState, type PointerEvent } from 'react'
import { cx } from '@/lib/util'
import { clock, layout, lengthOf, moveTo, trim, type Piece, type Sources } from './model'
import type { Player } from './usePlayer'
import s from './studio.module.css'

/*
 * 🎬 The timeline, CapCut style.
 *
 * The playhead stays in the middle and the pieces move under it: the scroll
 * position *is* the time (time = scrollLeft / pixels-per-second), with half
 * the width of padding at each end so the first and last frame can both
 * reach the middle. Moving the timeline seeks; playing moves it.
 *
 * Gestures, the same for mouse, pen and touch:
 *
 * - Drag anywhere to move the timeline left or right. Touch screens scroll
 *   it natively; a mouse or pen drags it here.
 * - Tap a piece to select it, tap empty space to let go.
 * - A selected piece has a handle at each end: drag one to trim that end,
 *   in or out. A piece keeps the whole of its video behind it, so pulling
 *   an end outward brings back what was cut, up to the video's own start
 *   or end — a split half, or a duplicate, included.
 * - Press and hold a piece until it lifts, then drag it to a new place.
 * - Ctrl + wheel, a trackpad pinch or two fingers zoom.
 *
 * Every drag is captured on the scroller, so one move handler and one up
 * handler see all of them, and near either edge the timeline scrolls on
 * by itself while a piece or an end is being dragged.
 */

const ROW_HEIGHT = 56
const MIN_PPS = 8
const MAX_PPS = 400
const LONG_PRESS_MS = 320
const MOVE_SLOP = 6
const EDGE = 56

export const ZOOM = { min: MIN_PPS, max: MAX_PPS, initial: 60 }

type Drag =
  | {
      kind: 'trim'
      id: string
      edge: 'start' | 'end'
      /** Pointer x on screen, and in the track, when the drag began. */
      x0: number
      content0: number
      scroll0: number
      before: Piece[]
      piece: Piece
      duration: number
      fps: number
      current: Piece[]
    }
  | {
      kind: 'reorder'
      id: string
      before: Piece[]
      /** Pointer x in the row, in pixels — where the lifted piece is drawn. */
      at: number
      dropAt: number
    }

interface Pan {
  pointerId: number
  x0: number
  y0: number
  scroll0: number
  moved: boolean
  touch: boolean
  onPiece: boolean
}

interface Press {
  id: string
  pointerId: number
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
  const [panning, setPanning] = useState(false)
  const [pressing, setPressing] = useState<string | null>(null)
  const dragRef = useRef<Drag | null>(null)
  const pan = useRef<Pan | null>(null)
  const press = useRef<Press | null>(null)
  /** Set for a moment after a pan, so the click that ends it is not a seek. */
  const panned = useRef(false)
  /** The scrollLeft this component set last, so its own scroll event is
   *  not taken for the user scrolling. */
  const expected = useRef<number | null>(null)
  /** A scroll to apply once the DOM has the new widths: a trim that grows
   *  the track can need a scroll the old track was too short for. */
  const pendingScroll = useRef<number | null>(null)
  const lastX = useRef<number | null>(null)
  const autoFrame = useRef(0)
  const ppsRef = useRef(pps)
  ppsRef.current = pps
  const halfRef = useRef(half)
  halfRef.current = half
  const onZoomRef = useRef(onZoom)
  onZoomRef.current = onZoom
  const piecesRef = useRef(pieces)
  piecesRef.current = pieces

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

  // Playing (or any seek) moves the timeline under the playhead.
  const { subscribe } = player
  useEffect(
    () =>
      subscribe((t) => {
        if (!dragRef.current && !pan.current?.moved) setScroll(t * ppsRef.current)
      }),
    [subscribe],
  )

  // A zoom, a resize or an edit keeps the same moment under the playhead.
  useLayoutEffect(() => {
    if (!dragRef.current) setScroll(player.getTime() * pps)
  }, [pps, half, total])

  // A drag's scroll that had to wait for the new widths.
  useLayoutEffect(() => {
    if (pendingScroll.current !== null) {
      setScroll(pendingScroll.current)
      pendingScroll.current = null
    }
  }, [pieces])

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
      // A drag owns the finger: the timeline must not scroll under it.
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

  /** Pointer x → pixels from the left end of the track's pieces. */
  function rowX(clientX: number): number {
    const el = scroller.current
    if (!el) return 0
    return clientX - el.getBoundingClientRect().left + el.scrollLeft - halfRef.current
  }

  function capture(pointerId: number) {
    try {
      scroller.current?.setPointerCapture(pointerId)
    } catch {
      // The pointer has already gone up; the drag ends on its own.
    }
  }

  // ── drags: trim and move ──────────────────────────────────────────

  function onHandleDown(event: PointerEvent<HTMLSpanElement>, piece: Piece, edge: 'start' | 'end') {
    if (event.button !== 0) return
    // The handle's own drag: not a pan, not a press on the piece under it.
    event.stopPropagation()
    event.preventDefault()
    cancelPress()
    pan.current = null
    capture(event.pointerId)
    player.pause()
    const source = sources[piece.source]
    const fps = source?.fps ?? 30
    lastX.current = event.clientX
    setDragState({
      kind: 'trim',
      id: piece.id,
      edge,
      x0: event.clientX,
      content0: rowX(event.clientX),
      scroll0: scroller.current?.scrollLeft ?? 0,
      before: pieces,
      piece,
      duration: source?.duration ?? piece.end,
      fps,
      current: pieces,
    })
    startAuto()
    player.peek(piece.source, edge === 'start' ? piece.start : piece.end - 1 / fps)
  }

  /** Carry a drag to the pointer at `clientX`. */
  function dragTo(clientX: number) {
    const d = dragRef.current
    if (!d) return
    const rate = ppsRef.current
    if (d.kind === 'trim') {
      let value: number
      if (d.edge === 'end') {
        // In track pixels, so the auto-scroll near an edge carries it on.
        value = d.piece.end + (rowX(clientX) - d.content0) / rate
      } else {
        value = d.piece.start + (clientX - d.x0) / rate
      }
      const next = trim(d.before, d.id, d.edge, value, d.duration)
      const moved = next.find((piece) => piece.id === d.id)
      if (!moved) return
      if (d.edge === 'start') {
        // Keep everything right of the handle still on screen, so the edge
        // follows the pointer instead of the rest of the timeline sliding.
        const want = d.scroll0 - (moved.start - d.piece.start) * rate
        setScroll(want)
        pendingScroll.current = want
        player.peek(moved.source, moved.start)
      } else {
        player.peek(moved.source, Math.max(moved.start, moved.end - 1 / d.fps))
      }
      dragRef.current = { ...d, current: next }
      onLive(next)
      return
    }
    // Moving: the drop lands before the first other piece whose middle is
    // right of the pointer, against the pieces as drawn (the lifted one
    // still in its old place).
    const at = rowX(clientX)
    const drawn = layout(d.before)
    let dropAt = 0
    for (let i = 0; i < d.before.length; i++) {
      if (d.before[i].id === d.id) continue
      if (at < (drawn.starts[i] + lengthOf(d.before[i]) / 2) * rate) break
      dropAt++
    }
    setDragState({ ...d, at, dropAt })
  }

  function endDrag() {
    const d = dragRef.current
    if (!d) return
    stopAuto()
    setDragState(null)
    if (d.kind === 'trim') {
      if (d.current !== d.before) onCommit(d.before, d.current)
    } else {
      const next = moveTo(d.before, d.id, d.dropAt)
      if (next !== d.before) onCommit(d.before, next)
    }
    const el = scroller.current
    player.seek(el ? el.scrollLeft / ppsRef.current : player.getTime())
  }

  /* While a piece or an end is dragged near either edge, the timeline
   * scrolls on by itself — faster the closer to the edge — so a piece can
   * travel further than the screen is wide. The start handle is left out:
   * its drag already moves the timeline to keep the rest still. */
  function startAuto() {
    stopAuto()
    const tick = () => {
      const d = dragRef.current
      const el = scroller.current
      const x = lastX.current
      if (!d || !el || x === null) return
      if (d.kind === 'reorder' || d.edge === 'end') {
        const rect = el.getBoundingClientRect()
        const speed =
          x < rect.left + EDGE
            ? -Math.ceil((rect.left + EDGE - x) / 3)
            : x > rect.right - EDGE
              ? Math.ceil((x - rect.right + EDGE) / 3)
              : 0
        if (speed !== 0) {
          setScroll(el.scrollLeft + speed)
          dragTo(x)
        }
      }
      autoFrame.current = requestAnimationFrame(tick)
    }
    autoFrame.current = requestAnimationFrame(tick)
  }

  function stopAuto() {
    cancelAnimationFrame(autoFrame.current)
    autoFrame.current = 0
  }

  // ── tap, hold and pan ─────────────────────────────────────────────

  function cancelPress() {
    if (press.current) window.clearTimeout(press.current.timer)
    press.current = null
    setPressing(null)
  }

  function onPieceDown(event: PointerEvent<HTMLDivElement>, piece: Piece) {
    if (event.button !== 0 || dragRef.current) return
    cancelPress()
    const pointerId = event.pointerId
    const x = event.clientX
    setPressing(piece.id)
    press.current = {
      id: piece.id,
      pointerId,
      timer: window.setTimeout(() => {
        const held = press.current
        press.current = null
        setPressing(null)
        if (!held) return
        // Held still long enough: lift it. Not a pan any more.
        pan.current = null
        capture(held.pointerId)
        player.pause()
        onSelect(held.id)
        navigator.vibrate?.(12)
        lastX.current = x
        setDragState({
          kind: 'reorder',
          id: held.id,
          before: piecesRef.current,
          at: rowX(x),
          dropAt: piecesRef.current.findIndex((p) => p.id === held.id),
        })
        startAuto()
      }, LONG_PRESS_MS),
    }
  }

  function onPieceUp(piece: Piece) {
    if (!press.current) return
    // Let go before the hold, without moving: a tap.
    cancelPress()
    onSelect(selected === piece.id ? null : piece.id)
  }

  function onDown(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || dragRef.current) return
    const el = scroller.current
    if (!el) return
    pan.current = {
      pointerId: event.pointerId,
      x0: event.clientX,
      y0: event.clientY,
      scroll0: el.scrollLeft,
      moved: false,
      touch: event.pointerType === 'touch',
      onPiece: Boolean((event.target as HTMLElement).closest('[data-piece]')),
    }
  }

  function onMove(event: PointerEvent<HTMLDivElement>) {
    lastX.current = event.clientX
    if (dragRef.current) {
      dragTo(event.clientX)
      return
    }
    const p = pan.current
    if (!p) return
    const dx = event.clientX - p.x0
    if (!p.moved) {
      if (Math.hypot(dx, event.clientY - p.y0) < MOVE_SLOP) return
      // It moved: a pan, not a tap and not a hold.
      p.moved = true
      cancelPress()
      if (!p.touch) {
        capture(p.pointerId)
        setPanning(true)
      }
    }
    // A touch screen scrolls natively; a mouse or pen is moved from here.
    if (!p.touch) scroller.current!.scrollLeft = p.scroll0 - dx
  }

  function onUp() {
    if (dragRef.current) {
      endDrag()
      pan.current = null
      return
    }
    const p = pan.current
    pan.current = null
    setPanning(false)
    if (!p) return
    if (p.moved) {
      panned.current = true
      window.setTimeout(() => {
        panned.current = false
      }, 0)
    } else if (!p.onPiece) {
      onSelect(null) // a tap on empty space
    }
  }

  function onCancel() {
    cancelPress()
    pan.current = null
    setPanning(false)
    if (dragRef.current) endDrag()
  }

  useEffect(
    () => () => {
      cancelPress()
      stopAuto()
    },
    [],
  )

  // ── drawing ───────────────────────────────────────────────────────

  const width = Math.max(total * pps, 1)
  const ticks = useMemo(() => rulerTicks(total, pps), [total, pps])
  const reorder = drag?.kind === 'reorder' ? drag : null
  /* Where the drop mark goes: between pieces of the list without the one
   * being moved, drawn against the real layout. */
  let dropX: number | null = null
  let lifted: Piece | null = null
  if (reorder) {
    const rest = reorder.before.filter((piece) => piece.id !== reorder.id)
    const restLayout = layout(rest)
    dropX = reorder.dropAt < rest.length ? restLayout.starts[reorder.dropAt] : restLayout.total
    // Shown against the pieces as drawn, which still include the moving one.
    const from = reorder.before.findIndex((piece) => piece.id === reorder.id)
    if (reorder.dropAt > from && from >= 0) dropX += lengthOf(reorder.before[from])
    lifted = reorder.before[from] ?? null
  }
  const liftedWidth = lifted ? Math.min(140, Math.max(56, lengthOf(lifted) * pps)) : 0

  return (
    <div className={s.timeline}>
      <div
        ref={scroller}
        className={cx(s.scroller, panning && s.panning, reorder && s.moving)}
        onScroll={onScroll}
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerCancel={onCancel}
      >
        <div className={s.track} style={{ width: width + half * 2 }}>
          <div
            className={s.ruler}
            style={{ left: half, width }}
            onClick={(event) => {
              if (!panned.current) player.seek(rowX(event.clientX) / pps)
            }}
          >
            {ticks.map((tick) => (
              <span key={tick.t} className={cx(s.tick, tick.major && s.tickMajor)} style={{ left: tick.t * pps }}>
                {tick.major && <span className={s.tickLabel}>{clock(tick.t, false)}</span>}
              </span>
            ))}
          </div>
          <div className={s.row} style={{ left: half, width, height: ROW_HEIGHT }}>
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
                    pressing === piece.id && s.piecePressing,
                    source?.missing && s.pieceMissing,
                  )}
                  style={{ left: starts[index] * pps, width: w }}
                  onPointerDown={(event) => onPieceDown(event, piece)}
                  onPointerUp={() => onPieceUp(piece)}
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
                        aria-label="Trim the start"
                      />
                      <span
                        className={cx(s.handle, s.handleEnd)}
                        onPointerDown={(event) => onHandleDown(event, piece, 'end')}
                        aria-label="Trim the end"
                      />
                    </>
                  )}
                </div>
              )
            })}
            {dropX !== null && <span className={s.dropMark} style={{ left: dropX * pps }} />}
            {reorder && lifted && (
              <div
                className={s.lifted}
                style={{ left: reorder.at - liftedWidth / 2, width: liftedWidth }}
                aria-hidden
              >
                <Filmstrip
                  piece={lifted}
                  width={liftedWidth}
                  pps={liftedWidth / lengthOf(lifted)}
                  source={sources[lifted.source]}
                />
                <span className={s.pieceLabel}>{lengthOf(lifted).toFixed(1)}s</span>
              </div>
            )}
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
