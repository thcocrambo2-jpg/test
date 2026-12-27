import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/api/client'
import type { MediaItem, StitchStatus, StitchTrim } from '@/api/types'
import { Alert, Button, Modal, ProgressBar, useToast } from '@/components/ui'
import { cx, fileName } from '@/lib/util'
import s from './stitch.module.css'

/** The most clips one stitch takes — ember/web/stitch.py MAX_CLIPS. */
export const MAX_STITCH = 30
/** The shortest piece a trim may keep — ember/web/stitch.py MIN_LENGTH. */
const MIN_LENGTH = 0.1

const seconds = (value: number) => `${value.toFixed(1)} s`

/*
 * 🎞️ Stitch, from the Gallery's selection bar: put the chosen videos in
 * order, trim any of them (✂️), and join them into one, with hard cuts.
 * One video on its own is a trim: a shorter copy beside the original. The join runs on the pod's
 * CPU beside the generation queue (ember/web/stitch.py), so this panel can
 * be closed while it works; the new video lands in the Gallery under
 * stitched/.
 */
export function StitchPanel({
  open,
  clips,
  onClose,
}: {
  open: boolean
  /** The selected videos, in the order the grid showed them. */
  clips: MediaItem[]
  onClose: () => void
}) {
  const [order, setOrder] = useState<MediaItem[]>(clips)
  /* Trims by clip id; a clip not in here is kept whole. */
  const [trims, setTrims] = useState<Record<string, StitchTrim>>({})
  /* The clip whose trim editor is open. */
  const [editing, setEditing] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const [startError, setStartError] = useState<string | null>(null)
  const dragFrom = useRef<number | null>(null)
  const [dragOver, setDragOver] = useState<number | null>(null)
  const toast = useToast()
  const client = useQueryClient()

  // A fresh order each time the panel is opened on a new selection.
  useEffect(() => {
    if (open) {
      setOrder(clips)
      setTrims({})
      setEditing(clips.length === 1 ? (clips[0]?.id ?? null) : null)
      setStartError(null)
    }
  }, [open, clips])

  const { data: job } = useQuery({
    queryKey: ['stitch'],
    queryFn: () => api.getStitch(),
    enabled: open,
    refetchInterval: (query) => (open && query.state.data?.status === 'running' ? 1000 : false),
    staleTime: 0,
  })
  const running = job?.status === 'running'

  // The finished video belongs in the Gallery the moment it exists.
  const announced = useRef<string | null>(null)
  useEffect(() => {
    if (job?.status === 'done' && job.id && announced.current !== job.id) {
      announced.current = job.id
      void client.invalidateQueries({ queryKey: ['gallery'] })
    }
  }, [job, client])

  function move(from: number, to: number) {
    if (to < 0 || to >= order.length || from === to) return
    const next = [...order]
    const [item] = next.splice(from, 1)
    next.splice(to, 0, item)
    setOrder(next)
  }

  async function start() {
    setStarting(true)
    setStartError(null)
    try {
      const cut = order.map((item) => trims[item.id] ?? null)
      const next: StitchStatus = await api.startStitch(
        order.map((item) => item.id),
        cut.some(Boolean) ? cut : undefined,
      )
      announced.current = null
      client.setQueryData(['stitch'], next)
    } catch (error) {
      setStartError(error instanceof Error ? error.message : String(error))
    } finally {
      setStarting(false)
    }
  }

  async function cancel() {
    try {
      client.setQueryData(['stitch'], await api.cancelStitch())
    } catch (error) {
      toast(error instanceof Error ? error.message : String(error))
    }
  }

  function setTrim(id: string, trim: StitchTrim | null) {
    setTrims((all) => {
      const next = { ...all }
      if (trim && (trim.start > 0 || trim.end !== null)) next[id] = trim
      else delete next[id]
      return next
    })
  }

  const tooMany = order.length > MAX_STITCH
  const single = order.length === 1
  const anyTrim = order.some((item) => trims[item.id])
  const canStart = !tooMany && (single ? anyTrim : order.length >= 2)
  const percent = Math.round((job?.progress ?? 0) * 100)

  return (
    <Modal open={open} onClose={onClose} title={single ? '✂️ Trim video' : '🎞️ Stitch videos'} width={620}>
      <div className={s.panel}>
        <p className={s.text}>
          {single
            ? 'Set where it starts and ends; a trimmed copy is saved and the original stays as it is.'
            : 'Joined top to bottom, with hard cuts. Drag to reorder, or use the arrows; ✂️ trims a clip.'}{' '}
          The new video lands in the Gallery under <code>stitched/</code>; renders keep running meanwhile.
        </p>

        <ol className={s.list}>
          {order.map((item, index) => (
            <li
              key={item.id}
              className={cx(s.item, dragOver === index && s.rowOver)}
              draggable={!running && editing !== item.id}
              onDragStart={() => {
                dragFrom.current = index
              }}
              onDragOver={(event) => {
                event.preventDefault()
                setDragOver(index)
              }}
              onDragLeave={() => setDragOver((at) => (at === index ? null : at))}
              onDrop={(event) => {
                event.preventDefault()
                if (dragFrom.current !== null) move(dragFrom.current, index)
                dragFrom.current = null
                setDragOver(null)
              }}
              onDragEnd={() => {
                dragFrom.current = null
                setDragOver(null)
              }}
            >
              <div className={s.row}>
              <span className={s.handle} aria-hidden>
                ⋮⋮
              </span>
              <span className={s.index}>{index + 1}</span>
              {item.thumbUrl ? (
                <img className={s.thumb} src={item.thumbUrl} alt="" />
              ) : (
                <video className={s.thumb} src={`${item.url}#t=0.1`} preload="metadata" muted playsInline />
              )}
              <span className={s.name} title={item.path}>
                {fileName(item.id)}
              </span>
              {trims[item.id] && (
                <span className={s.cut} title="Trimmed">
                  {seconds(trims[item.id].start)}–{trims[item.id].end === null ? 'end' : seconds(trims[item.id].end!)}
                </span>
              )}
              <span className={s.moves}>
                <Button
                  size="sm"
                  variant={editing === item.id ? 'primary' : 'ghost'}
                  iconOnly
                  disabled={running}
                  onClick={() => setEditing(editing === item.id ? null : item.id)}
                  aria-label="Trim"
                  title="Trim this clip"
                >
                  ✂️
                </Button>
                <Button size="sm" variant="ghost" iconOnly disabled={running || index === 0} onClick={() => move(index, index - 1)} aria-label="Move up">
                  ↑
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  iconOnly
                  disabled={running || index === order.length - 1}
                  onClick={() => move(index, index + 1)}
                  aria-label="Move down"
                >
                  ↓
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  iconOnly
                  disabled={running || order.length <= 1}
                  onClick={() => setOrder(order.filter((other) => other.id !== item.id))}
                  aria-label="Leave out"
                  title="Leave this one out"
                >
                  ✕
                </Button>
              </span>
              </div>
              {editing === item.id && (
                <TrimEditor
                  item={item}
                  trim={trims[item.id] ?? null}
                  disabled={running}
                  onChange={(trim) => setTrim(item.id, trim)}
                />
              )}
            </li>
          ))}
        </ol>

        {tooMany && <Alert tone="warning">At most {MAX_STITCH} videos in one stitch. Leave some out.</Alert>}
        {startError && <Alert tone="error">{startError}</Alert>}

        {running && (
          <ProgressBar
            step={percent}
            total={100}
            label={
              job?.mode !== 'encode'
                ? 'Joining…'
                : job?.trimmed
                  ? 'Re-encoding (trimmed clips are cut exactly)…'
                  : 'Re-encoding (the clips differ)…'
            }
          />
        )}
        {job?.status === 'done' && job.output && (
          <Alert tone="info">
            Done: <code>{job.output}</code> is in the Gallery{job.mode === 'copy' ? ', joined without re-encoding' : ''}.
          </Alert>
        )}
        {job?.status === 'failed' && <Alert tone="error">The last stitch failed: {job.error}</Alert>}
        {job?.status === 'cancelled' && <Alert tone="warning">The last stitch was cancelled.</Alert>}

        <div className={s.actions}>
          {running ? (
            <Button variant="danger" size="sm" onClick={() => void cancel()}>
              Cancel stitch
            </Button>
          ) : (
            <Button
              variant="primary"
              size="sm"
              loading={starting}
              disabled={!canStart}
              title={single && !anyTrim ? 'Trim it first: set a start or an end' : undefined}
              onClick={() => void start()}
            >
              {single ? 'Save trimmed copy' : `Stitch ${order.length} videos`}
            </Button>
          )}
          <Button size="sm" variant="ghost" onClick={onClose}>
            {running ? 'Close (it keeps going)' : 'Close'}
          </Button>
        </div>
      </div>
    </Modal>
  )
}

/*
 * ✂️ One clip's trim: watch it, and set the start and the end, typed or
 * taken from where the player is. Playing loops inside the kept part, so
 * what plays is what will be saved.
 */
function TrimEditor({
  item,
  trim,
  disabled,
  onChange,
}: {
  item: MediaItem
  trim: StitchTrim | null
  disabled: boolean
  onChange: (trim: StitchTrim | null) => void
}) {
  const video = useRef<HTMLVideoElement>(null)
  const [duration, setDuration] = useState(0)
  const start = trim?.start ?? 0
  const end = trim?.end ?? null
  const stop = end ?? duration
  const kept = Math.max(0, stop - start)
  const bad = duration > 0 && kept < MIN_LENGTH

  function update(nextStart: number, nextEnd: number | null) {
    const begin = Math.max(0, Math.min(nextStart, duration || nextStart))
    let finish = nextEnd
    if (finish !== null && duration > 0 && finish >= duration - 0.01) finish = null
    onChange({ start: Number(begin.toFixed(3)), end: finish === null ? null : Number(finish.toFixed(3)) })
  }

  function here() {
    return video.current?.currentTime ?? 0
  }

  function playKept() {
    const player = video.current
    if (!player) return
    player.currentTime = start
    void player.play()
  }

  return (
    <div className={s.editor}>
      <video
        ref={video}
        className={s.player}
        src={item.url}
        controls
        playsInline
        preload="metadata"
        onLoadedMetadata={(event) => setDuration(event.currentTarget.duration || 0)}
        onTimeUpdate={(event) => {
          const player = event.currentTarget
          if (!player.paused && end !== null && player.currentTime >= end) player.currentTime = start
        }}
      />
      <div className={s.trimRow}>
        <label className={s.field}>
          Start
          <input
            className={s.number}
            type="number"
            min={0}
            max={duration || undefined}
            step={0.1}
            value={start}
            disabled={disabled}
            onChange={(event) => update(Number(event.target.value) || 0, end)}
          />
        </label>
        <Button size="sm" variant="ghost" disabled={disabled} onClick={() => update(here(), end)}>
          ⇤ Start here
        </Button>
        <label className={s.field}>
          End
          <input
            className={s.number}
            type="number"
            min={0}
            max={duration || undefined}
            step={0.1}
            value={end ?? (duration ? Number(duration.toFixed(2)) : '')}
            disabled={disabled}
            onChange={(event) => update(start, event.target.value === '' ? null : Number(event.target.value))}
          />
        </label>
        <Button size="sm" variant="ghost" disabled={disabled} onClick={() => update(start, here())}>
          End here ⇥
        </Button>
      </div>
      <div className={s.trimRow}>
        <span className={cx(s.kept, bad && s.keptBad)}>
          {duration ? `Keeps ${seconds(kept)} of ${seconds(duration)}` : 'Loading…'}
          {bad && ` — keep at least ${seconds(MIN_LENGTH)}`}
        </span>
        <Button size="sm" variant="ghost" onClick={playKept}>
          ▶ Play the kept part
        </Button>
        <Button size="sm" variant="ghost" disabled={disabled || !trim} onClick={() => onChange(null)}>
          Reset
        </Button>
      </div>
    </div>
  )
}
