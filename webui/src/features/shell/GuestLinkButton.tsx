import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/api/client'
import type { GuestLinkStatus } from '@/api/types'
import { Alert, Button, Modal, Pill, useToast } from '@/components/ui'
import s from './shell.module.css'

/*
 * 👥 The guest link, from the header. Header renders this when the session
 * says `guestLink`: the app was started with EMBER_GUEST_LINK, and this is
 * the owner's side of it. The guest link itself does not serve the three
 * /guest routes (ember/web/guestlink.py).
 */
export function GuestLinkButton() {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState<'start' | 'stop' | null>(null)
  const toast = useToast()
  const client = useQueryClient()

  const { data } = useQuery({
    queryKey: ['guest-link'],
    queryFn: () => api.getGuestLink(),
    refetchInterval: open ? 5000 : false,
    staleTime: 2000,
  })
  const running = data?.running ?? false

  async function run(what: 'start' | 'stop') {
    setBusy(what)
    try {
      const next: GuestLinkStatus = what === 'start' ? await api.startGuestLink() : await api.stopGuestLink()
      client.setQueryData(['guest-link'], next)
      if (what === 'start' && next.running) toast('The guest link is open')
      if (what === 'stop') toast('Guest link closed — it no longer works')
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
        title={running ? 'The guest link is open' : 'Guest link'}
      >
        👥 Guest link{running && <span className={s.picdropDot} aria-label="open" />}
      </Button>

      <Modal open={open} onClose={() => setOpen(false)} title="👥 Guest link" width={520}>
        <div className={s.picdrop}>
          <p className={s.picdropText}>
            This app for one other person. They see only what they upload and generate. Their jobs run before your waiting
            ones, and your jobs show to them as “Another job”.
          </p>

          <div className={s.picdropRow}>
            <Pill tone={running ? 'success' : 'default'}>{running ? 'Open' : 'Closed'}</Pill>
            {running ? (
              <Button variant="danger" size="sm" loading={busy === 'stop'} disabled={busy !== null} onClick={() => run('stop')}>
                Close
              </Button>
            ) : (
              <Button variant="primary" size="sm" loading={busy === 'start'} disabled={busy !== null} onClick={() => run('start')}>
                {busy === 'start' ? 'Opening…' : 'Open a link'}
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
              </div>
            </div>
          )}

          {data?.error && <Alert tone="warning">{data.error}</Alert>}

          <p className={s.picdropNote}>
            Send the whole link: the part after # is its key. Everybody who uses it shares one guest gallery, and you see
            everything they make. Closing it leaves their files and queued jobs alone; opening it again makes a new link.
          </p>
        </div>
      </Modal>
    </>
  )
}
