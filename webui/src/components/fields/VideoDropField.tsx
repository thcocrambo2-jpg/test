import { useEffect, useRef, useState, type ReactNode } from 'react'
import { cx } from '@/lib/util'
import { Button, useToast } from '@/components/ui'
import s from './fields.module.css'

/** The server's cap on one upload (routes/uploads.py), checked here too so a
 *  large file is refused before it is sent. */
const MAX_BYTES = 64 * 1024 * 1024

/** Some systems give a file no type (.mkv on Windows), so the name counts
 *  too. The server checks what is actually in it. */
function isVideo(file: File): boolean {
  return file.type.startsWith('video/') || /\.(mp4|m4v|mov|webm|mkv|avi)$/i.test(file.name)
}

/** One optional video: drop it or choose it, play it, take it off again. */
export function VideoDropField({
  label,
  hint,
  wide,
  value,
  onChange,
}: {
  label: string
  hint?: ReactNode
  wide?: boolean
  value: File | null
  onChange: (next: File | null) => void
}) {
  const [url, setUrl] = useState<string | null>(null)
  const [seconds, setSeconds] = useState<number | null>(null)
  const [dragging, setDragging] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)
  const toast = useToast()

  useEffect(() => {
    setSeconds(null)
    if (!value) {
      setUrl(null)
      return
    }
    const objectUrl = URL.createObjectURL(value)
    setUrl(objectUrl)
    return () => URL.revokeObjectURL(objectUrl)
  }, [value])

  function accept(files: FileList | null) {
    const file = files?.[0]
    if (!file) return
    if (!isVideo(file)) {
      toast('That file is not a video.')
      return
    }
    if (file.size > MAX_BYTES) {
      toast('That video is larger than 64 MB. Trim it or make it smaller first.')
      return
    }
    onChange(file)
  }

  return (
    <div className={cx(s.field, wide && s.fieldWide)}>
      <div className={s.labelRow}>
        <span className={s.label}>{label}</span>
        {value && (
          <Button variant="ghost" size="sm" onClick={() => onChange(null)}>
            Remove
          </Button>
        )}
      </div>

      {value && url ? (
        <div className={s.dropPreview}>
          <video
            src={url}
            controls
            muted
            playsInline
            preload="metadata"
            onLoadedMetadata={(event) => {
              const length = event.currentTarget.duration
              setSeconds(Number.isFinite(length) ? length : null)
            }}
          />
          <div className={s.videoBar}>
            <span className={s.videoMeta}>
              {seconds !== null && `${seconds.toFixed(1)} s · `}
              {(value.size / (1024 * 1024)).toFixed(1)} MB
            </span>
            <Button size="sm" onClick={() => inputRef.current?.click()}>
              Replace
            </Button>
          </div>
        </div>
      ) : (
        <div
          className={cx(s.drop, s.dropSmall, dragging && s.dropActive)}
          role="button"
          tabIndex={0}
          aria-label={label}
          onClick={() => inputRef.current?.click()}
          onKeyDown={(event) => {
            if (event.key !== 'Enter' && event.key !== ' ') return
            event.preventDefault()
            inputRef.current?.click()
          }}
          onDragOver={(event) => {
            event.preventDefault()
            setDragging(true)
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault()
            setDragging(false)
            accept(event.dataTransfer.files)
          }}
        >
          <div>
            Drop a video, or click to choose
            <div className={s.dropHint}>MP4, MOV, WebM, MKV or AVI, up to 64 MB</div>
          </div>
        </div>
      )}

      <input
        ref={inputRef}
        type="file"
        accept="video/*,.mkv,.avi"
        hidden
        onChange={(event) => {
          accept(event.target.files)
          // Cleared so the same file can be chosen again after Remove.
          event.target.value = ''
        }}
      />

      {hint && <div className={s.hint}>{hint}</div>}
    </div>
  )
}
