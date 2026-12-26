import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/api/client'
import type { PicdropStatus } from '@/api/types'
import { Alert, Button, Modal, Pill, useToast } from '@/components/ui'
import s from './shell.module.css'

/*
 * 📤 Pic drop, from the header. Admin licences only: Header renders this
 * when the session says isAdmin, and the three /picdrop routes refuse
 * anyone else regardless (ember/web/routes/picdrop.py).
 *
 * Pic drop is a second page on its own link, for uploading pictures and
 * seeing only what was made from them or liked. Started here it runs until
 * Stop or the app's next restart; each start is a new link.
 */
export function PicdropButton() {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState<'start' | 'stop' | null>(null)
  const toast = useToast()
  const client = useQueryClient()

  // Polled only while the panel is open: the status changes when somebody
  // presses a button, and the header pill is refreshed by the presses.
  const { data } = useQuery({
    queryKey: ['picdrop'],
    queryFn: () => api.getPicdrop(),
    refetchInterval: open ? 5000 : false,
    staleTime: 2000,
  })
  const running = data?.running ?? false

  async function run(what: 'start' | 'stop') {
    setBusy(what)
    try {
      const next: PicdropStatus = what === 'start' ? await api.startPicdrop() : await api.stopPicdrop()
      client.setQueryData(['picdrop'], next)
      if (what === 'start' && next.running) toast('Pic drop is running')
      if (what === 'stop') toast('Pic drop stopped — its link no longer works')
    } catch (error) {
      toast(error instanceof Error ? error.message : String(error))
    } finally {
      setBusy(null)
    }
  }

  async function copy(link: string) {
    try {
      await navigator.clipboard.writeText(link)
      toast('Link copied')
    } catch {
      toast('This browser will not let the page copy. Select the link and copy it.')
    }
  }

  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        onClick={() => setOpen(true)}
        title={running ? 'Pic drop is running' : 'Pic drop'}
      >
        📤 Pic drop{running && <span className={s.picdropDot} aria-label="running" />}
      </Button>

      <Modal open={open} onClose={() => setOpen(false)} title="📤 Pic drop" width={520}>
        <div className={s.picdrop}>
          <p className={s.picdropText}>
            A second link for uploading pictures. It shows only those pictures, what was made from them, and what you
            ❤️ in the Gallery. Uploads also land on the Recent uploads strip.
          </p>

          <div className={s.picdropRow}>
            <Pill tone={running ? 'success' : 'default'}>{running ? 'Running' : 'Stopped'}</Pill>
            {running ? (
              <Button variant="danger" size="sm" loading={busy === 'stop'} disabled={busy !== null} onClick={() => run('stop')}>
                Stop
              </Button>
            ) : (
              <Button variant="primary" size="sm" loading={busy === 'start'} disabled={busy !== null} onClick={() => run('start')}>
                {busy === 'start' ? 'Starting…' : 'Start'}
              </Button>
            )}
          </div>

          {running && data?.link && (
            <div className={s.picdropLink}>
              <code className={s.picdropUrl}>{data.link}</code>
              <div className={s.picdropRow}>
                <Button size="sm" onClick={() => copy(data.link!)}>
                  Copy link
                </Button>
                <Button size="sm" variant="ghost" onClick={() => window.open(data.link!, '_blank', 'noopener,noreferrer')}>
                  Open
                </Button>
              </div>
            </div>
          )}

          {data?.error && <Alert tone="warning">{data.error}</Alert>}

          <p className={s.picdropNote}>
            Anyone with the link can upload and see what it shows. Each start makes a new link, and Pic drop is off again
            after the app restarts.
          </p>
        </div>
      </Modal>
    </>
  )
}
