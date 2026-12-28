import { useCallback, useEffect, useRef, useState } from 'react'

/** A set of ids picked out of `items`, with Shift for a range.
 *
 *  Ids rather than indices, because the list under them moves: a delete
 *  renumbers it, a new file arrives at the front, and a scroll appends a
 *  page. An id names one file for as long as it exists.
 *
 *  Shift always *adds* everything between the tile and the last one
 *  touched. Removing is what the checkboxes and Clear are for. */
export function useSelection<T extends { id: string }>(items: readonly T[] | undefined) {
  const [selected, setSelected] = useState<Set<string>>(() => new Set())
  const anchor = useRef<number | null>(null)

  const toggle = useCallback(
    (index: number, range: boolean) => {
      if (!items) return
      const from = anchor.current
      setSelected((previous) => {
        const next = new Set(previous)
        if (range && from !== null) {
          const [lo, hi] = from <= index ? [from, index] : [index, from]
          for (let at = lo; at <= hi; at += 1) {
            const id = items[at]?.id
            if (id) next.add(id)
          }
          return next
        }
        const id = items[index]?.id
        if (!id) return previous
        if (next.has(id)) next.delete(id)
        else next.add(id)
        return next
      })
      anchor.current = index
    },
    [items],
  )

  const clear = useCallback(() => {
    setSelected(new Set())
    anchor.current = null
  }, [])

  return { selected, setSelected, toggle, clear }
}

/** Whether `el` is within `margin` of the viewport (or of whatever scroll
 *  container holds it — the observer's root is the viewport, and a box
 *  scrolled out of its container is out of the viewport too). */
export function useNear(el: Element | null, margin: string): boolean {
  const [near, setNear] = useState(false)
  useEffect(() => {
    if (!el) {
      setNear(false)
      return
    }
    const observer = new IntersectionObserver(
      (entries) => setNear(entries.some((entry) => entry.isIntersecting)),
      { rootMargin: margin },
    )
    observer.observe(el)
    return () => observer.disconnect()
  }, [el, margin])
  return near
}
