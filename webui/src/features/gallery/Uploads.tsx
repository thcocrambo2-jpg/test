import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '@/api/client'
import { useUploads } from '@/api/queries'
import type { MediaItem, UploadItem } from '@/api/types'
import { Alert, Button, EmptyState, Skeleton, useConfirm, useToast } from '@/components/ui'
import { packColumns, useColumnCount } from '@/lib/masonry'
import { relativeTime } from '@/lib/util'
import { uniqueNames, type ZipEntry } from '@/lib/zip'
import { useQueue } from '@/store/queue'
import { DOWNLOAD_CONCURRENCY, fetchBlob, pool, saveEntries } from './download'
import { DownloadIcon, TrashIcon } from './icons'
import { Lightbox } from './Lightbox'
import { useSelection } from './selection'
import { COLUMN, Tile, tileHeight, type Density } from './Tile'
import s from './gallery.module.css'

/** The name a kept upload is saved under: its digest, cut down. The full
 *  64 characters say nothing a shorter one does not. */
function saveName(name: string): string {
  const [stem, ext] = name.split('.')
  return `upload-${stem.slice(0, 12)}.${ext}`
}

/** An upload, drawn as the MediaItem the grid and the viewer already know. */
function asMedia(upload: UploadItem): MediaItem {
  return {
    id: upload.name,
    url: upload.url,
    thumbUrl: upload.thumbUrl,
    path: saveName(upload.name),
    width: upload.width,
    height: upload.height,
    kind: 'image',
    createdAt: upload.usedAt,
  }
}

function sizeText(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} KB`
}

/** The pictures you have given runs, off your disk or clipboard.
 *
 *  The same store the "Recent uploads" strip under every image input reads,
 *  listed whole rather than the last two dozen, so it can be cleaned out.
 *  Each tile says how many generated files were made from it: those are the
 *  ones whose "Load these settings" comes back without its start image
 *  once the upload is deleted. */
export function Uploads({ density, densityControl }: { density: Density; densityControl: ReactNode }) {
  const { data, isLoading, error } = useUploads()
  const queryClient = useQueryClient()
  const toast = useToast()
  const confirm = useConfirm()
  const uploads = data?.items
  const items = useMemo(() => uploads?.map(asMedia), [uploads])
  const byName = useMemo(() => new Map((uploads ?? []).map((upload) => [upload.name, upload])), [uploads])
  const { selected, setSelected, toggle, clear } = useSelection(items)
  const [busy, setBusy] = useState<null | 'download' | 'delete'>(null)
  const [openId, setOpenId] = useState<string | null>(null)
  const openIndex = openId === null || !items ? -1 : items.findIndex((item) => item.id === openId)
  const selecting = selected.size > 0

  /* A run submitted with a new picture adds one to the list. */
  const submitRevision = useQueue((state) => state.submitRevision)
  useEffect(() => {
    void queryClient.invalidateQueries({ queryKey: ['uploads'] })
  }, [submitRevision, queryClient])

  const [gridEl, setGridEl] = useState<HTMLDivElement | null>(null)
  const columnCount = useColumnCount(gridEl, COLUMN[density].width, COLUMN[density].fewest)
  const columns = useMemo(() => packColumns(items ?? [], columnCount, tileHeight), [items, columnCount])

  /** Delete `names`, after saying what that costs. */
  async function removeNames(names: string[]): Promise<boolean> {
    if (names.length === 0 || busy) return false
    const uses = names.reduce((sum, name) => sum + (byName.get(name)?.uses ?? 0), 0)
    const what = names.length === 1 ? 'this upload' : `these ${names.length} uploads`
    const confirmed = await confirm({
      title: 'Delete permanently?',
      body:
        `Delete ${what}? This cannot be undone.` +
        (uses > 0
          ? ` ${uses} generated file${uses === 1 ? ' was' : 's were'} made from ${
              names.length === 1 ? 'it' : 'them'
            }: those stay, but "Load these settings" on them will come back without the start image.`
          : ''),
      confirmLabel: 'Delete',
      tone: 'danger',
    })
    if (!confirmed) return false
    setBusy('delete')
    try {
      const result = await api.deleteUploads(names)
      const failed = new Set(result.failed)
      queryClient.setQueryData<{ items: UploadItem[] }>(['uploads'], (previous) =>
        previous && {
          items: previous.items.filter((upload) => !names.includes(upload.name) || failed.has(upload.name)),
        },
      )
      void queryClient.invalidateQueries({ queryKey: ['uploads'] })
      void queryClient.invalidateQueries({ queryKey: ['recentUploads'] })
      toast(
        result.failed.length === 0
          ? `Deleted ${result.deleted} upload${result.deleted === 1 ? '' : 's'}`
          : `Deleted ${result.deleted}; ${result.failed.length} could not be removed`,
      )
      return true
    } catch (error) {
      toast(error instanceof Error ? error.message : String(error))
      return false
    } finally {
      setBusy(null)
    }
  }

  async function removeSelected() {
    if (await removeNames([...selected])) clear()
  }

  /** Delete the one in the viewer, and move on to the next. */
  async function removeOpen(item: MediaItem) {
    const after = items?.[openIndex + 1] ?? items?.[openIndex - 1] ?? null
    if (await removeNames([item.id])) {
      setSelected((previous) => {
        if (!previous.has(item.id)) return previous
        const next = new Set(previous)
        next.delete(item.id)
        return next
      })
      setOpenId(after?.id ?? null)
    }
  }

  async function downloadSelected() {
    const chosen = (items ?? []).filter((item) => selected.has(item.id))
    if (chosen.length === 0 || busy) return
    setBusy('download')
    try {
      const names = uniqueNames(chosen.map((item) => item.path))
      const blobs = await pool(chosen, DOWNLOAD_CONCURRENCY, (item) => fetchBlob(item.url))
      const entries: ZipEntry[] = []
      blobs.forEach((blob, i) => {
        if (blob) entries.push({ name: names[i], data: blob })
      })
      if (entries.length === 0) {
        toast('None of those files could be read')
        return
      }
      await saveEntries(entries, 'ember-uploads')
      toast(
        entries.length === chosen.length
          ? `Saved ${entries.length} file${entries.length === 1 ? '' : 's'}`
          : `Saved ${entries.length} of ${chosen.length} files (the rest could not be read)`,
      )
    } catch (error) {
      toast(error instanceof Error ? error.message : 'The files could not be saved')
    } finally {
      setBusy(null)
    }
  }

  return (
    <>
      <div className={s.bar}>
        <div className={s.barLeft}>
          {selecting ? (
            <div className={s.selectBar}>
              <span className={s.count}>{selected.size} selected</span>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => setSelected(new Set((items ?? []).map((item) => item.id)))}
                disabled={!items || selected.size === items.length}
              >
                Select all
              </Button>
              <Button size="sm" variant="ghost" onClick={clear}>
                Clear
              </Button>
              <Button
                size="sm"
                variant="ghost"
                loading={busy === 'download'}
                disabled={busy !== null && busy !== 'download'}
                onClick={() => void downloadSelected()}
              >
                <DownloadIcon /> Download
              </Button>
              <Button
                size="sm"
                variant="danger"
                loading={busy === 'delete'}
                disabled={busy !== null && busy !== 'delete'}
                onClick={() => void removeSelected()}
              >
                <TrashIcon /> Delete
              </Button>
            </div>
          ) : (
            <span className={s.count}>
              {uploads ? `${uploads.length} upload${uploads.length === 1 ? '' : 's'}` : ' '}
            </span>
          )}
        </div>
        <div className={s.barRight}>{densityControl}</div>
      </div>

      {error && <Alert tone="error">{(error as Error).message}</Alert>}

      {isLoading ? (
        <div className={s.skeletonGrid}>
          {Array.from({ length: 8 }, (_, index) => (
            <Skeleton key={index} style={{ aspectRatio: '3 / 4' }} radius="var(--r-md)" />
          ))}
        </div>
      ) : items && items.length > 0 ? (
        <div className={s.grid} ref={setGridEl}>
          {columns.map((column, at) => (
            <div key={at} className={s.column}>
              {column.map((index) => {
                const item = items[index]
                const upload = byName.get(item.id)
                const uses = upload?.uses ?? 0
                return (
                  <Tile
                    key={item.id}
                    item={item}
                    selected={selected.has(item.id)}
                    anySelected={selecting}
                    onSelect={(range) => toggle(index, range)}
                    onOpen={() => setOpenId(item.id)}
                    meta={[
                      relativeTime(item.createdAt),
                      upload ? sizeText(upload.bytes) : '',
                      uses > 0 ? `used by ${uses}` : 'unused',
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  />
                )
              })}
            </div>
          ))}
        </div>
      ) : (
        <EmptyState icon="📤" title="No uploads">
          Pictures you give a run from your own disk or clipboard are kept here, so you can reuse or
          delete them.
        </EmptyState>
      )}

      {openIndex >= 0 && items && (
        <Lightbox
          items={items}
          index={openIndex}
          onIndex={(next) => setOpenId(items[next]?.id ?? null)}
          onClose={() => setOpenId(null)}
          onDelete={(item) => void removeOpen(item)}
          noRecipes
        />
      )}
    </>
  )
}
