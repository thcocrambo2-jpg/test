import { useCallback, useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '@/api/client'
import type { StudioExport } from '@/api/types'
import { Button, Modal, ProgressBar, useToast } from '@/components/ui'
import { cx } from '@/lib/util'
import { PlayIcon, TrashIcon } from '@/features/gallery/icons'
import { AddClips } from './AddClips'
import { Projects, PROJECTS_KEY } from './Projects'
import { Timeline, ZOOM } from './Timeline'
import { usePlayer, type Player } from './usePlayer'
import {
  MAX_PIECES,
  clamp,
  clock,
  duplicate,
  insert,
  moveTo,
  pieceAt,
  piecesFor,
  remove,
  split,
  type Piece,
  type Sources,
} from './model'
import s from './studio.module.css'

/*
 * 🎬 Studio: cut Gallery videos together, CapCut style.
 *
 * One preview on top, one timeline under it, and a row of tools. Add clips
 * from the Gallery (liked first), trim a clip by dragging its ends, cut a
 * piece out of the middle with two splits and a delete, hold and drag to
 * reorder, duplicate to use a part again. Export renders one new video
 * into the Gallery; the videos you cut from are never changed.
 *
 * A project is kept on the pod and saved as you go, so it can be closed
 * and picked up later, on any device. The page remembers the project you
 * had open.
 */

const LAST_PROJECT = 'ember.studio.project'

/** What the Gallery hands over when it opens Studio. */
interface Arrival {
  add?: string[]
  open?: string
}

function defaultName(): string {
  const now = new Date()
  return `Edit · ${now.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })} ${now.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}`
}

export function Studio() {
  const location = useLocation()
  const navigate = useNavigate()
  const client = useQueryClient()
  const toast = useToast()
  const [projectId, setProjectId] = useState<string | null>(() => {
    try {
      return window.localStorage.getItem(LAST_PROJECT)
    } catch {
      return null
    }
  })
  const [listOpen, setListOpen] = useState(false)
  const [creating, setCreating] = useState(false)

  useEffect(() => {
    try {
      if (projectId) window.localStorage.setItem(LAST_PROJECT, projectId)
      else window.localStorage.removeItem(LAST_PROJECT)
    } catch {
      // Private mode: it just will not be remembered.
    }
  }, [projectId])

  const newProject = useCallback(
    async (ids: string[] = []) => {
      setCreating(true)
      try {
        let clips: Piece[] = []
        if (ids.length > 0) {
          const wanted = ids.slice(0, MAX_PIECES)
          const sources = await api.getStudioSources(wanted)
          clips = piecesFor(wanted, sources)
          const skipped = wanted.length - clips.length
          if (skipped > 0) toast(`${skipped} video${skipped === 1 ? '' : 's'} could not be read and ${skipped === 1 ? 'was' : 'were'} left out.`)
        }
        const project = await api.createStudioProject({ name: defaultName(), clips })
        void client.invalidateQueries({ queryKey: PROJECTS_KEY })
        setListOpen(false)
        setProjectId(project.id)
      } catch (failure) {
        toast(failure instanceof Error ? failure.message : 'The project could not be made.')
      } finally {
        setCreating(false)
      }
    },
    [client, toast],
  )

  /* Arriving from the Gallery: 🎬 Studio on a selection makes a project of
   * those videos; Open in Studio on an export opens its project. Taken
   * once, and cleared from the history entry so Back and a reload do not
   * make a second project. */
  const handled = useRef<string | null>(null)
  useEffect(() => {
    const arrival = location.state as Arrival | null
    if (!arrival || handled.current === location.key) return
    handled.current = location.key
    navigate(location.pathname, { replace: true, state: null })
    if (arrival.open) setProjectId(arrival.open)
    else if (arrival.add && arrival.add.length > 0) void newProject(arrival.add)
  }, [location, navigate, newProject])

  const list = (
    <Projects
      current={projectId}
      creating={creating}
      onOpen={(id) => {
        setListOpen(false)
        setProjectId(id)
      }}
      onNew={() => void newProject()}
      onDeleted={(id) => {
        if (id === projectId) setProjectId(null)
      }}
    />
  )

  if (!projectId) return list

  return (
    <>
      <Editor
        key={projectId}
        projectId={projectId}
        onProjects={() => setListOpen(true)}
        onGone={() => setProjectId(null)}
      />
      <Modal open={listOpen} onClose={() => setListOpen(false)} title="Studio projects" width={560}>
        {list}
      </Modal>
    </>
  )
}

type SaveState = 'saved' | 'dirty' | 'saving' | 'error'

function Editor({
  projectId,
  onProjects,
  onGone,
}: {
  projectId: string
  onProjects: () => void
  onGone: () => void
}) {
  const toast = useToast()
  const client = useQueryClient()
  const navigate = useNavigate()

  const [loaded, setLoaded] = useState(false)
  const [name, setName] = useState('')
  const [pieces, setPiecesState] = useState<Piece[]>([])
  const [sources, setSources] = useState<Sources>({})
  const [selected, setSelected] = useState<string | null>(null)
  const [pps, setPps] = useState(ZOOM.initial)
  const [picking, setPicking] = useState(false)
  const [adding, setAdding] = useState(false)
  const [saveState, setSaveState] = useState<SaveState>('saved')
  const [job, setJob] = useState<StudioExport | null>(null)
  const [, setHistoryTick] = useState(0)

  const piecesRef = useRef(pieces)
  piecesRef.current = pieces
  const nameRef = useRef(name)
  nameRef.current = name
  const history = useRef<{ past: Piece[][]; future: Piece[][] }>({ past: [], future: [] })
  const dirty = useRef(false)
  const saveTimer = useRef(0)
  const saving = useRef<Promise<boolean>>(Promise.resolve(true))

  const player = usePlayer(pieces, sources)
  // Read through refs by the load below, which must run once per project:
  // the parent hands a fresh onGone on every render.
  const onGoneRef = useRef(onGone)
  onGoneRef.current = onGone
  const toastRef = useRef(toast)
  toastRef.current = toast

  // ── loading and saving ────────────────────────────────────────────

  useEffect(() => {
    let live = true
    api
      .getStudioProject(projectId)
      .then(({ project, sources: known }) => {
        if (!live) return
        setName(project.name)
        setPiecesState(project.clips)
        setSources(known)
        const length = project.clips.reduce((sum, piece) => sum + piece.end - piece.start, 0)
        if (length > 0) setPps(clamp((window.innerWidth * 0.7) / length, 16, 120))
        setLoaded(true)
      })
      .catch((failure) => {
        if (!live) return
        toastRef.current(failure instanceof Error ? failure.message : 'That project could not be opened.')
        onGoneRef.current()
      })
    return () => {
      live = false
    }
  }, [projectId])

  /** Save now if anything changed. Saves go one after another, so an older
   *  one can never land after a newer one. Resolves false on a failure. */
  const saveNow = useCallback((): Promise<boolean> => {
    window.clearTimeout(saveTimer.current)
    saving.current = saving.current.then(async () => {
      if (!dirty.current) return true
      dirty.current = false
      setSaveState('saving')
      try {
        await api.saveStudioProject(projectId, { name: nameRef.current, clips: piecesRef.current })
        if (!dirty.current) setSaveState('saved')
        void client.invalidateQueries({ queryKey: PROJECTS_KEY })
        return true
      } catch {
        dirty.current = true
        setSaveState('error')
        return false
      }
    })
    return saving.current
  }, [client, projectId])

  const markDirty = useCallback(() => {
    dirty.current = true
    setSaveState('dirty')
    window.clearTimeout(saveTimer.current)
    saveTimer.current = window.setTimeout(() => void saveNow(), 800)
  }, [saveNow])

  // Leaving the page, or closing the tab, saves what is pending.
  useEffect(() => {
    const flush = () => {
      if (dirty.current) void saveNow()
    }
    window.addEventListener('pagehide', flush)
    return () => {
      window.removeEventListener('pagehide', flush)
      flush()
    }
  }, [saveNow])

  // ── edits and undo ────────────────────────────────────────────────

  const commit = useCallback(
    (next: Piece[], before: Piece[] = piecesRef.current) => {
      if (next === before) return
      const h = history.current
      h.past.push(before)
      if (h.past.length > 200) h.past.shift()
      h.future = []
      piecesRef.current = next
      setPiecesState(next)
      setHistoryTick((tick) => tick + 1)
      markDirty()
    },
    [markDirty],
  )

  const live = useCallback((next: Piece[]) => {
    piecesRef.current = next
    setPiecesState(next)
  }, [])

  function undo() {
    const h = history.current
    const previous = h.past.pop()
    if (!previous) return
    h.future.push(piecesRef.current)
    piecesRef.current = previous
    setPiecesState(previous)
    setHistoryTick((tick) => tick + 1)
    markDirty()
  }

  function redo() {
    const h = history.current
    const next = h.future.pop()
    if (!next) return
    h.past.push(piecesRef.current)
    piecesRef.current = next
    setPiecesState(next)
    setHistoryTick((tick) => tick + 1)
    markDirty()
  }

  // A selection whose piece has gone (undo, delete) is no selection.
  useEffect(() => {
    if (selected && !pieces.some((piece) => piece.id === selected)) setSelected(null)
  }, [pieces, selected])

  function doSplit() {
    const result = split(piecesRef.current, player.getTime())
    if (!result) {
      toast('Move the playhead inside a clip, away from its ends, to split it.')
      return
    }
    commit(result.pieces)
  }

  function doDelete() {
    if (!selected) return
    commit(remove(piecesRef.current, selected))
    setSelected(null)
  }

  function doDuplicate() {
    if (!selected) return
    const result = duplicate(piecesRef.current, selected)
    if (!result) {
      toast(`A project holds at most ${MAX_PIECES} pieces.`)
      return
    }
    commit(result.pieces)
    setSelected(result.copy)
  }

  function doMove(step: -1 | 1) {
    if (!selected) return
    const index = piecesRef.current.findIndex((piece) => piece.id === selected)
    if (index < 0) return
    commit(moveTo(piecesRef.current, selected, index + step))
  }

  async function doAdd(ids: string[]) {
    setAdding(true)
    try {
      const unknown = ids.filter((id) => !sources[id])
      const fetched = unknown.length > 0 ? await api.getStudioSources(unknown) : {}
      const known = { ...sources, ...fetched }
      const added = piecesFor(ids, known)
      const wasEmpty = piecesRef.current.length === 0
      setSources(known)
      if (added.length > 0) {
        commit(insert(piecesRef.current, added, selected))
        setSelected(added[0].id)
      }
      const skipped = ids.length - added.length
      if (skipped > 0) toast(`${skipped} video${skipped === 1 ? '' : 's'} could not be read and ${skipped === 1 ? 'was' : 'were'} left out.`)
      setPicking(false)
      if (wasEmpty) window.setTimeout(() => player.seek(0), 0)
    } catch (failure) {
      toast(failure instanceof Error ? failure.message : 'Those videos could not be added.')
    } finally {
      setAdding(false)
    }
  }

  function removeMissing() {
    commit(piecesRef.current.filter((piece) => !sources[piece.source]?.missing))
  }

  function step(direction: -1 | 1, big: boolean) {
    const t = player.getTime()
    const { index } = pieceAt(piecesRef.current, t)
    const fps = index >= 0 ? (sources[piecesRef.current[index].source]?.fps ?? 30) : 30
    player.seek(t + direction * (big ? 1 : 1 / fps))
  }

  function zoomBy(factor: number) {
    setPps((current) => clamp(current * factor, ZOOM.min, ZOOM.max))
  }

  // ── export ────────────────────────────────────────────────────────

  async function startExport() {
    player.pause()
    if (!(await saveNow())) {
      toast('The project could not be saved, so it was not exported. Try again.')
      return
    }
    try {
      setJob(await api.exportStudioProject(projectId))
    } catch (failure) {
      toast(failure instanceof Error ? failure.message : 'The export could not start.')
    }
  }

  async function cancelExport() {
    try {
      setJob(await api.cancelStudioExport())
    } catch {
      // The next poll says where it got to.
    }
  }

  // An export already running for this project, from before a reload.
  useEffect(() => {
    api
      .getStudioExport()
      .then((status) => {
        if (status.status === 'running' && status.project === projectId) setJob(status)
      })
      .catch(() => {})
  }, [projectId])

  useEffect(() => {
    if (job?.status !== 'running') return
    const timer = window.setInterval(() => {
      api
        .getStudioExport()
        .then(setJob)
        .catch(() => {})
    }, 700)
    return () => window.clearInterval(timer)
  }, [job?.status])

  const lastStatus = useRef<string | undefined>(undefined)
  useEffect(() => {
    if (!job) return
    if (lastStatus.current === 'running') {
      if (job.status === 'done') {
        void client.invalidateQueries({ queryKey: ['gallery'] })
        toast('Exported — the new video is in the Gallery.', {
          label: 'Open Gallery',
          run: () => navigate('/library/gallery'),
        })
      } else if (job.status === 'failed') {
        toast(`The export failed: ${job.error ?? 'unknown error'}`)
      }
    }
    lastStatus.current = job.status
  }, [job, client, navigate, toast])

  // ── keys ──────────────────────────────────────────────────────────

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      // An open modal takes the keys itself (see Modal); this is for the page.
      const target = event.target as HTMLElement | null
      if (target?.closest('input, textarea, select, [contenteditable="true"]')) return
      const mod = event.ctrlKey || event.metaKey
      const key = event.key.toLowerCase()
      if (mod && key === 'z') {
        event.preventDefault()
        if (event.shiftKey) redo()
        else undo()
        return
      }
      if (mod && key === 'y') {
        event.preventDefault()
        redo()
        return
      }
      if (mod || event.altKey) return
      // Space on a focused button would press it as well as play: let go
      // of the focus first, so the key does one thing.
      if (event.key === ' ' && target instanceof HTMLButtonElement) target.blur()
      switch (event.key) {
        case ' ':
        case 'k':
          event.preventDefault()
          player.toggle()
          break
        case 's':
        case 'S':
          event.preventDefault()
          doSplit()
          break
        case 'Delete':
        case 'Backspace':
          if (selected) {
            event.preventDefault()
            doDelete()
          }
          break
        case 'd':
        case 'D':
          doDuplicate()
          break
        case 'ArrowLeft':
          event.preventDefault()
          step(-1, event.shiftKey)
          break
        case 'ArrowRight':
          event.preventDefault()
          step(1, event.shiftKey)
          break
        case 'Home':
          player.seek(0)
          break
        case 'End':
          player.seek(player.total)
          break
        case 'Escape':
          setSelected(null)
          break
        case '+':
        case '=':
          zoomBy(1.25)
          break
        case '-':
          zoomBy(0.8)
          break
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  // ── drawing ───────────────────────────────────────────────────────

  const missing = pieces.filter((piece) => sources[piece.source]?.missing).length
  const first = pieces.map((piece) => sources[piece.source]).find((source) => source && !source.missing)
  const aspect = first?.width && first?.height ? first.width / first.height : 16 / 9
  const running = job?.status === 'running'
  const canUndo = history.current.past.length > 0
  const canRedo = history.current.future.length > 0
  const selectedIndex = selected ? pieces.findIndex((piece) => piece.id === selected) : -1

  return (
    <div className={s.studio}>
      <div className={s.bar}>
        <Button size="sm" variant="ghost" onClick={onProjects} title="All projects">
          ☰ Projects
        </Button>
        <input
          className={s.name}
          value={name}
          size={Math.max(12, name.length + 1)}
          maxLength={80}
          disabled={!loaded}
          onChange={(event) => {
            setName(event.target.value)
            markDirty()
          }}
          onBlur={() => void saveNow()}
          aria-label="Project name"
        />
        <span className={cx(s.saveState, saveState === 'error' && s.saveError)}>
          {saveState === 'saving'
            ? 'Saving…'
            : saveState === 'dirty'
              ? 'Edited'
              : saveState === 'error'
                ? 'Not saved'
                : loaded
                  ? 'Saved'
                  : 'Opening…'}
        </span>
        <span className={s.spacer} />
        <Button
          size="sm"
          variant="primary"
          disabled={!loaded || pieces.length === 0 || missing > 0 || running}
          loading={running}
          onClick={() => void startExport()}
          title={missing > 0 ? 'Remove the missing pieces first' : 'Render one new video into the Gallery'}
        >
          Export
        </Button>
      </div>

      {running && (
        <div className={s.exportRow}>
          <div className={s.exportBar}>
            <ProgressBar
              step={Math.round((job.progress ?? 0) * 100)}
              total={100}
              detail={job.mode === 'copy' ? 'Joining…' : 'Rendering…'}
            />
          </div>
          <Button size="sm" variant="ghost" onClick={() => void cancelExport()}>
            Cancel
          </Button>
        </div>
      )}

      {missing > 0 && (
        <div className={s.missing}>
          <span>
            {missing} piece{missing === 1 ? ' uses a video that has' : 's use videos that have'} been
            deleted from the Gallery.
          </span>
          <Button size="sm" variant="danger" onClick={removeMissing}>
            <TrashIcon /> Remove missing
          </Button>
        </div>
      )}

      <div className={s.stage}>
        <div className={s.frame} style={{ aspectRatio: String(aspect) }}>
          <video
            ref={player.videoA}
            className={cx(s.video, player.active === 0 && s.videoOn)}
            playsInline
            preload="auto"
            onClick={player.toggle}
          />
          <video
            ref={player.videoB}
            className={cx(s.video, player.active === 1 && s.videoOn)}
            playsInline
            preload="auto"
            onClick={player.toggle}
          />
          {loaded && pieces.length === 0 && (
            <div className={s.stageEmpty}>
              <Button variant="primary" onClick={() => setPicking(true)}>
                ＋ Add clips
              </Button>
              <span>Pick videos from the Gallery — liked ones first.</span>
            </div>
          )}
        </div>
      </div>

      <div className={s.transport}>
        <Button size="sm" variant="ghost" iconOnly onClick={() => player.seek(0)} aria-label="To the start" title="To the start (Home)">
          ⏮
        </Button>
        <Button
          size="sm"
          variant="primary"
          iconOnly
          onClick={player.toggle}
          disabled={pieces.length === 0}
          aria-label={player.playing ? 'Pause' : 'Play'}
          title={player.playing ? 'Pause (Space)' : 'Play (Space)'}
        >
          {player.playing ? '⏸' : <PlayIcon />}
        </Button>
        <Clock player={player} />
        <span className={s.spacer} />
        <Button
          size="sm"
          variant="ghost"
          iconOnly
          onClick={() => player.setMuted(!player.muted)}
          aria-pressed={player.muted}
          aria-label={player.muted ? 'Sound on' : 'Mute'}
          title={player.muted ? 'Sound on' : 'Mute the preview'}
        >
          {player.muted ? '🔇' : '🔊'}
        </Button>
      </div>

      <Timeline
        pieces={pieces}
        sources={sources}
        pps={pps}
        selected={selected}
        player={player}
        onSelect={setSelected}
        onLive={live}
        onCommit={(before, next) => commit(next, before)}
        onZoom={(next) => setPps(clamp(next, ZOOM.min, ZOOM.max))}
        onAdd={() => setPicking(true)}
      />

      <div className={s.tools}>
        <ToolButton icon="＋" label="Add" onClick={() => setPicking(true)} title="Add clips from the Gallery" disabled={!loaded} />
        <ToolButton icon="✂" label="Split" onClick={doSplit} title="Split at the playhead (S)" disabled={pieces.length === 0} />
        <ToolButton icon="🗑" label="Delete" onClick={doDelete} title="Delete the selected piece (Delete)" disabled={!selected} danger />
        <ToolButton icon="⧉" label="Duplicate" onClick={doDuplicate} title="Duplicate the selected piece (D)" disabled={!selected} />
        <ToolButton icon="◀" label="Left" onClick={() => doMove(-1)} title="Move the selected piece left" disabled={selectedIndex <= 0} />
        <ToolButton icon="▶" label="Right" onClick={() => doMove(1)} title="Move the selected piece right" disabled={selectedIndex < 0 || selectedIndex >= pieces.length - 1} />
        <ToolButton icon="↶" label="Undo" onClick={undo} title="Undo (Ctrl+Z)" disabled={!canUndo} />
        <ToolButton icon="↷" label="Redo" onClick={redo} title="Redo (Ctrl+Shift+Z)" disabled={!canRedo} />
        <span className={s.zoom}>
          <Button size="sm" variant="ghost" iconOnly onClick={() => zoomBy(0.8)} aria-label="Zoom out" title="Zoom out (−)">
            −
          </Button>
          <input
            type="range"
            min={Math.log(ZOOM.min)}
            max={Math.log(ZOOM.max)}
            step={0.01}
            value={Math.log(pps)}
            onChange={(event) => setPps(Math.exp(Number(event.target.value)))}
            aria-label="Zoom"
          />
          <Button size="sm" variant="ghost" iconOnly onClick={() => zoomBy(1.25)} aria-label="Zoom in" title="Zoom in (+)">
            +
          </Button>
        </span>
      </div>

      <p className={s.hint}>
        Tap a clip to select it, then drag its ends to trim. To cut out a middle part, split
        at both ends of it and delete the piece between. Press and hold a clip to move it.
      </p>

      <AddClips open={picking} onClose={() => setPicking(false)} onAdd={(ids) => void doAdd(ids)} busy={adding} />
    </div>
  )
}

function ToolButton({
  icon,
  label,
  title,
  onClick,
  disabled,
  danger,
}: {
  icon: string
  label: string
  title: string
  onClick: () => void
  disabled?: boolean
  danger?: boolean
}) {
  return (
    <button
      type="button"
      className={cx(s.tool, danger && s.toolDanger)}
      onClick={onClick}
      disabled={disabled}
      title={title}
    >
      <span className={s.toolIcon} aria-hidden>
        {icon}
      </span>
      <span className={s.toolLabel}>{label}</span>
    </button>
  )
}

/** The time under the playhead and the whole length, following playback
 *  frame by frame without re-rendering the page. */
function Clock({ player }: { player: Player }) {
  const [now, setNow] = useState(player.getTime())
  const { subscribe } = player
  useEffect(() => subscribe(setNow), [subscribe])
  useEffect(() => setNow(player.time), [player.time])
  return (
    <span className={s.clock}>
      <span className={s.clockNow}>{clock(now)}</span>
      <span className={s.clockTotal}> / {clock(player.total)}</span>
    </span>
  )
}
