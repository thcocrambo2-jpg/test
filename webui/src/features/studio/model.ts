import type { StudioPiece, StudioSource } from '@/api/types'

/*
 * 🎬 Studio's timeline, as data.
 *
 * A timeline is an ordered list of pieces, each the part of one Gallery
 * video to keep: `source` and its `start` and `end` in seconds. Pieces play
 * one after another with hard cuts, so a piece's place on the timeline is
 * the sum of the lengths before it. The same video may be used by any
 * number of pieces.
 *
 * Every edit here is pure: it takes the list and returns a new one, or the
 * same one when there was nothing to do, which is what lets the editor keep
 * undo as a stack of lists.
 */

export type Piece = StudioPiece
export type Sources = Record<string, StudioSource>

/** The shortest piece — ember/web/stitch.py MIN_LENGTH. */
export const MIN_PIECE = 0.1
/** A project's most pieces — ember/web/studio.py MAX_PIECES. */
export const MAX_PIECES = 200

export function newId(): string {
  return Math.random().toString(36).slice(2, 12).padEnd(10, '0')
}

export function lengthOf(piece: Piece): number {
  return piece.end - piece.start
}

/** Where each piece starts on the timeline, and the whole length. */
export function layout(pieces: Piece[]): { starts: number[]; total: number } {
  const starts: number[] = []
  let at = 0
  for (const piece of pieces) {
    starts.push(at)
    at += lengthOf(piece)
  }
  return { starts, total: at }
}

/** The piece playing at timeline time `t`, and how far into it. Past the
 *  end is the end of the last piece. -1 when there are no pieces. */
export function pieceAt(pieces: Piece[], t: number): { index: number; offset: number } {
  let at = 0
  for (let index = 0; index < pieces.length; index++) {
    const length = lengthOf(pieces[index])
    if (t < at + length || index === pieces.length - 1) {
      return { index, offset: Math.max(0, Math.min(length, t - at)) }
    }
    at += length
  }
  return { index: -1, offset: 0 }
}

/** New pieces for whole videos. Videos that are missing are left out. */
export function piecesFor(ids: string[], sources: Sources): Piece[] {
  const out: Piece[] = []
  for (const id of ids) {
    const source = sources[id]
    if (!source || source.missing || !source.duration) continue
    out.push({ id: newId(), source: id, start: 0, end: round(source.duration) })
  }
  return out
}

/** Put `added` after the piece with id `after`, or at the end. */
export function insert(pieces: Piece[], added: Piece[], after: string | null): Piece[] {
  if (added.length === 0) return pieces
  const at = after === null ? -1 : pieces.findIndex((piece) => piece.id === after)
  if (at < 0) return [...pieces, ...added].slice(0, MAX_PIECES)
  return [...pieces.slice(0, at + 1), ...added, ...pieces.slice(at + 1)].slice(0, MAX_PIECES)
}

/** Cut the piece under `t` in two at `t`. Null when `t` is too close to
 *  either end of it for both halves to be a piece. */
export function split(
  pieces: Piece[],
  t: number,
): { pieces: Piece[]; left: string; right: string } | null {
  const { index, offset } = pieceAt(pieces, t)
  if (index < 0) return null
  const piece = pieces[index]
  if (offset < MIN_PIECE || lengthOf(piece) - offset < MIN_PIECE) return null
  const cut = round(piece.start + offset)
  const left = { ...piece, end: cut }
  const right = { ...piece, id: newId(), start: cut }
  return {
    pieces: [...pieces.slice(0, index), left, right, ...pieces.slice(index + 1)],
    left: left.id,
    right: right.id,
  }
}

export function remove(pieces: Piece[], id: string): Piece[] {
  return pieces.filter((piece) => piece.id !== id)
}

/** A copy of the piece, right after it. */
export function duplicate(pieces: Piece[], id: string): { pieces: Piece[]; copy: string } | null {
  const index = pieces.findIndex((piece) => piece.id === id)
  if (index < 0 || pieces.length >= MAX_PIECES) return null
  const copy = { ...pieces[index], id: newId() }
  return { pieces: [...pieces.slice(0, index + 1), copy, ...pieces.slice(index + 1)], copy: copy.id }
}

/** Move a piece so it lands at index `to` of the list without it. */
export function moveTo(pieces: Piece[], id: string, to: number): Piece[] {
  const from = pieces.findIndex((piece) => piece.id === id)
  if (from < 0) return pieces
  const rest = pieces.filter((piece) => piece.id !== id)
  const at = Math.max(0, Math.min(rest.length, to))
  if (at === from) return pieces
  return [...rest.slice(0, at), pieces[from], ...rest.slice(at)]
}

/** One edge of a piece moved to `value` seconds into its video, kept
 *  inside the video and at least MIN_PIECE long. */
export function trim(
  pieces: Piece[],
  id: string,
  edge: 'start' | 'end',
  value: number,
  duration: number,
): Piece[] {
  return pieces.map((piece) => {
    if (piece.id !== id) return piece
    if (edge === 'start') {
      return { ...piece, start: round(clamp(value, 0, piece.end - MIN_PIECE)) }
    }
    const limit = duration > 0 ? duration : piece.end
    return { ...piece, end: round(clamp(value, piece.start + MIN_PIECE, limit)) }
  })
}

export function clamp(value: number, low: number, high: number): number {
  return Math.max(low, Math.min(high, value))
}

/** To the millisecond, which is what the server keeps. */
export function round(value: number): number {
  return Math.round(value * 1000) / 1000
}

/** 75.4 → "1:15.4"; 3 → "0:03.0". */
export function clock(seconds: number, tenths = true): string {
  // Rounded once, first, so 59.96 is "1:00.0" and never "0:60.0".
  const steps = tenths ? Math.round(Math.max(0, seconds) * 10) : Math.floor(Math.max(0, seconds)) * 10
  const minutes = Math.floor(steps / 600)
  const rest = (steps - minutes * 600) / 10
  const secs = tenths ? rest.toFixed(1).padStart(4, '0') : String(Math.floor(rest)).padStart(2, '0')
  return `${minutes}:${secs}`
}
