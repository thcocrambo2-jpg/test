import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/api/client'
import type { MediaItem, StitchStatus } from '@/api/types'
import { Alert, Button, Modal, ProgressBar, useToast } from '@/components/ui'
import { cx, fileName } from '@/lib/util'
import s from './stitch.module.css'

/** The most clips one stitch takes — ember/web/stitch.py MAX_CLIPS. */
export const MAX_STITCH = 30

/*
 * 🎞️ Stitch, from the Gallery's selection bar: put the chosen videos in
 * order and join them into one, with hard cuts. The join runs on the pod's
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
      const next: StitchStatus = await api.startStitch(order.map((item) => item.id))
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

  const tooMany = order.length > MAX_STITCH
  const percent = Math.round((job?.progress ?? 0) * 100)

  return (
    <Modal open={open} onClose={onClose} title="🎞️ Stitch videos" width={560}>
      <div className={s.panel}>
        <p className={s.text}>
          Joined top to bottom, with hard cuts. Drag to reorder, or use the arrows. The new video lands in the Gallery
          under <code>stitched/</code>; renders keep running meanwhile.
        </p>

        <ol className={s.list}>
          {order.map((item, index) => (
            <li
              key={item.id}
              className={cx(s.row, dragOver === index && s.rowOver)}
              draggable={!running}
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
              <span className={s.moves}>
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
                  disabled={running || order.length <= 2}
                  onClick={() => setOrder(order.filter((other) => other.id !== item.id))}
                  aria-label="Leave out"
                  title="Leave this one out"
                >
                  ✕
                </Button>
              </span>
            </li>
          ))}
        </ol>

        {tooMany && <Alert tone="warning">At most {MAX_STITCH} videos in one stitch. Leave some out.</Alert>}
        {startError && <Alert tone="error">{startError}</Alert>}

        {running && (
          <ProgressBar
            step={percent}
            total={100}
            label={job?.mode === 'encode' ? 'Re-encoding (the clips differ)…' : 'Joining…'}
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
            <Button variant="primary" size="sm" loading={starting} disabled={tooMany || order.length < 2} onClick={() => void start()}>
              Stitch {order.length} videos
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
