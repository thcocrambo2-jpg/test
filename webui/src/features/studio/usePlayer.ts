import { useCallback, useEffect, useRef, useState } from 'react'
import { clamp, layout, pieceAt, type Piece, type Sources } from './model'

/*
 * 🎬 Plays a Studio timeline in the browser, with nothing rendered.
 *
 * Two <video> elements take turns. The one on screen plays the current
 * piece from its start to its end; the other is already loaded with the
 * next piece, sat on its first frame. At the cut the two swap: the waiting
 * one starts and is shown, and the one that just finished loads the piece
 * after that. So a cut is a swap of two elements that are both ready,
 * rather than a seek the viewer sits through.
 *
 * Time is "timeline time", seconds from the start of the first piece.
 * It changes on every animation frame while playing, which is far too
 * often to put through React: components that follow it (the timeline's
 * scroll, the clock) `subscribe`, and `time` — the React state — is only
 * brought up to date on a seek and a few times a second while playing.
 */

export interface Player {
  videoA: React.RefObject<HTMLVideoElement>
  videoB: React.RefObject<HTMLVideoElement>
  /** Which of the two is on screen. */
  active: 0 | 1
  playing: boolean
  /** Timeline time, as React state. See above. */
  time: number
  total: number
  muted: boolean
  setMuted(muted: boolean): void
  getTime(): number
  /** Called with the time on every frame while playing, and on a seek. */
  subscribe(listener: (time: number) => void): () => void
  play(): void
  pause(): void
  toggle(): void
  seek(time: number): void
  /** Show one frame of a video, away from the timeline — what a trim
   *  drag shows. The next seek or play puts the timeline back. */
  peek(source: string, at: number): void
}

/* How close to a piece's end counts as the end. A frame at 60 fps is 17 ms,
 * and the animation frame that notices lands up to one frame late. */
const END_SLACK = 0.02

export function usePlayer(pieces: Piece[], sources: Sources): Player {
  const videoA = useRef<HTMLVideoElement>(null)
  const videoB = useRef<HTMLVideoElement>(null)
  const [active, setActive] = useState<0 | 1>(0)
  const [playing, setPlaying] = useState(false)
  const [time, setTime] = useState(0)
  const [muted, setMutedState] = useState(false)

  const piecesRef = useRef(pieces)
  const sourcesRef = useRef(sources)
  const startsRef = useRef<number[]>([])
  const totalRef = useRef(0)
  const activeRef = useRef<0 | 1>(0)
  const playingRef = useRef(false)
  const mutedRef = useRef(false)
  const timeRef = useRef(0)
  /** Index of the piece the on-screen video is playing. */
  const currentRef = useRef(0)
  /** Which piece each video is loaded with, by id; null for none or a peek. */
  const loadedRef = useRef<[string | null, string | null]>([null, null])
  const peekingRef = useRef(false)
  const frameRef = useRef(0)
  const listeners = useRef(new Set<(time: number) => void>())
  const lastState = useRef(0)
  /** The time each video should be at once its metadata arrives. */
  const wanted = useRef(new WeakMap<HTMLVideoElement, number>())

  const { starts, total } = layout(pieces)
  startsRef.current = starts
  totalRef.current = total
  piecesRef.current = pieces
  sourcesRef.current = sources

  const videos = useCallback(
    (): [HTMLVideoElement | null, HTMLVideoElement | null] => [videoA.current, videoB.current],
    [],
  )

  const emit = useCallback((t: number, force = false) => {
    timeRef.current = t
    for (const listener of listeners.current) listener(t)
    const now = performance.now()
    if (force || !playingRef.current || now - lastState.current > 120) {
      lastState.current = now
      setTime(t)
    }
  }, [])

  /** Point `video` at `source`, `at` seconds in. */
  const load = useCallback((video: HTMLVideoElement | null, source: string, at: number) => {
    if (!video) return
    const url = sourcesRef.current[source]?.url
    if (!url) {
      if (video.getAttribute('src')) {
        video.removeAttribute('src')
        video.load()
      }
      return
    }
    wanted.current.set(video, at)
    if (video.getAttribute('src') !== url) {
      video.src = url
      video.addEventListener(
        'loadedmetadata',
        () => {
          const target = wanted.current.get(video)
          if (target !== undefined) video.currentTime = target
        },
        { once: true },
      )
    } else if (video.readyState >= 1) {
      video.currentTime = at
    }
  }, [])

  const stopLoop = useCallback(() => {
    cancelAnimationFrame(frameRef.current)
    frameRef.current = 0
  }, [])

  const pause = useCallback(() => {
    playingRef.current = false
    setPlaying(false)
    stopLoop()
    for (const video of videos()) video?.pause()
    emit(timeRef.current, true)
  }, [emit, stopLoop, videos])

  /** Load the piece at `t` on screen and the one after it off screen. */
  const place = useCallback(
    (t: number) => {
      const list = piecesRef.current
      const clamped = clamp(t, 0, totalRef.current)
      peekingRef.current = false
      if (list.length === 0) {
        for (const video of videos()) video?.pause()
        emit(0, true)
        return
      }
      const { index, offset } = pieceAt(list, clamped)
      const on = activeRef.current
      const off = (1 - on) as 0 | 1
      const [a, b] = on === 0 ? videos() : [...videos()].reverse()
      load(a, list[index].source, list[index].start + offset)
      loadedRef.current[on] = list[index].id
      currentRef.current = index
      const next = list[index + 1]
      if (next) {
        b?.pause()
        load(b, next.source, next.start)
        loadedRef.current[off] = next.id
      } else {
        loadedRef.current[off] = null
      }
      emit(clamped, true)
    },
    [emit, load, videos],
  )

  const loop = useCallback(() => {
    if (!playingRef.current) return
    const list = piecesRef.current
    const index = currentRef.current
    const piece = list[index]
    const on = activeRef.current
    const video = videos()[on]
    if (!piece || !video) {
      pause()
      return
    }
    const length = piece.end - piece.start
    const into = video.currentTime - piece.start
    if (into >= length - END_SLACK || video.ended) {
      const nextIndex = index + 1
      if (nextIndex >= list.length) {
        emit(totalRef.current, true)
        pause()
        return
      }
      // The cut: start the waiting video, show it, and load the one after
      // the next into the video that has just finished.
      const off = (1 - on) as 0 | 1
      const waiting = videos()[off]
      const next = list[nextIndex]
      if (loadedRef.current[off] !== next.id) load(waiting, next.source, next.start)
      if (waiting) {
        waiting.muted = mutedRef.current
        void waiting.play().catch(() => {})
      }
      video.pause()
      activeRef.current = off
      setActive(off)
      currentRef.current = nextIndex
      loadedRef.current[off] = next.id
      const after = list[nextIndex + 1]
      if (after) {
        load(video, after.source, after.start)
        loadedRef.current[on] = after.id
      } else {
        loadedRef.current[on] = null
      }
      emit(startsRef.current[nextIndex], true)
    } else {
      emit(startsRef.current[index] + clamp(into, 0, length))
    }
    frameRef.current = requestAnimationFrame(loop)
  }, [emit, load, pause, videos])

  const play = useCallback(() => {
    const list = piecesRef.current
    if (list.length === 0) return
    if (timeRef.current >= totalRef.current - END_SLACK * 2) {
      place(0)
    } else if (peekingRef.current || loadedRef.current[activeRef.current] !== list[currentRef.current]?.id) {
      place(timeRef.current)
    }
    const video = videos()[activeRef.current]
    if (!video) return
    video.muted = mutedRef.current
    playingRef.current = true
    setPlaying(true)
    void video.play().catch(() => {
      // Refused (no user gesture yet, or the file is gone): stop cleanly
      // rather than run the loop against a video that is not moving.
      if (playingRef.current) pause()
    })
    stopLoop()
    frameRef.current = requestAnimationFrame(loop)
  }, [loop, pause, place, stopLoop, videos])

  const seek = useCallback(
    (t: number) => {
      const wasPlaying = playingRef.current
      if (wasPlaying) {
        stopLoop()
        for (const video of videos()) video?.pause()
      }
      place(t)
      if (wasPlaying) {
        const video = videos()[activeRef.current]
        void video?.play().catch(() => {})
        frameRef.current = requestAnimationFrame(loop)
      }
    },
    [loop, place, stopLoop, videos],
  )

  const peek = useCallback(
    (source: string, at: number) => {
      if (playingRef.current) pause()
      peekingRef.current = true
      const on = activeRef.current
      load(videos()[on], source, at)
      loadedRef.current[on] = null
    },
    [load, pause, videos],
  )

  const toggle = useCallback(() => {
    if (playingRef.current) pause()
    else play()
  }, [pause, play])

  const setMuted = useCallback(
    (next: boolean) => {
      mutedRef.current = next
      setMutedState(next)
      const video = videos()[activeRef.current]
      if (video) video.muted = next
    },
    [videos],
  )

  const subscribe = useCallback((listener: (time: number) => void) => {
    listeners.current.add(listener)
    return () => {
      listeners.current.delete(listener)
    }
  }, [])

  const getTime = useCallback(() => timeRef.current, [])

  /* An edit changes what is where: stop, and show the frame now under the
   * playhead. Not during a trim drag's peek — the editor seeks when the
   * drag ends. */
  useEffect(() => {
    if (playingRef.current) pause()
    if (!peekingRef.current) place(Math.min(timeRef.current, totalRef.current))
    // Sources join the list when clips are added; the pieces are what move.
  }, [pieces, sources, pause, place])

  useEffect(() => stopLoop, [stopLoop])

  return {
    videoA,
    videoB,
    active,
    playing,
    time,
    total,
    muted,
    setMuted,
    getTime,
    subscribe,
    play,
    pause,
    toggle,
    seek,
    peek,
  }
}
