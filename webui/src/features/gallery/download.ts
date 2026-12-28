import { saveBlob } from '@/lib/util'
import { buildZip, type ZipEntry } from '@/lib/zip'

/** How many files are fetched at once for a bulk download. Enough to fill
 *  the tunnel without one huge clip holding up the rest; not so many that
 *  a phone opens fifty connections at once. */
export const DOWNLOAD_CONCURRENCY = 4

/** `20261031-142305`: a zip name that sorts by when it was saved and does not
 *  collide with the one saved a minute ago. */
export function zipStamp(when: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return (
    `${when.getFullYear()}${pad(when.getMonth() + 1)}${pad(when.getDate())}-` +
    `${pad(when.getHours())}${pad(when.getMinutes())}${pad(when.getSeconds())}`
  )
}

/** `fn` over `items`, at most `limit` at a time, answers in input order. */
export async function pool<T, R>(
  items: readonly T[],
  limit: number,
  fn: (item: T, index: number) => Promise<R>,
): Promise<R[]> {
  const out = new Array<R>(items.length)
  let next = 0
  async function worker() {
    while (next < items.length) {
      const at = next
      next += 1
      out[at] = await fn(items[at], at)
    }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker))
  return out
}

/** One file's bytes, or null when it will not come. Counted by the caller,
 *  not thrown: one unreadable file should not cost the other thirty-nine. */
export async function fetchBlob(url: string): Promise<Blob | null> {
  try {
    const response = await fetch(url)
    if (!response.ok) throw new Error(response.statusText)
    return await response.blob()
  } catch {
    return null
  }
}

/** Hand `entries` over: one file as itself, more as one zip. One zip and
 *  not one download per file, because a browser set to ask where to save
 *  asks once per file. */
export async function saveEntries(entries: ZipEntry[], prefix: string): Promise<void> {
  if (entries.length === 1) {
    saveBlob(entries[0].data, entries[0].name)
    return
  }
  saveBlob(await buildZip(entries), `${prefix}-${zipStamp(new Date())}.zip`)
}
