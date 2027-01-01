import { useEffect } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { useSchemas } from '@/api/queries'
import { useQueue } from '@/store/queue'
import { Header } from '@/features/shell/Header'
import { Footer } from '@/features/shell/Footer'
import { Nav } from '@/features/shell/Nav'
import { QueuePanel } from '@/features/queue/QueuePanel'
import { GenerateTab } from '@/features/tabs/GenerateTab'
import { Gallery } from '@/features/gallery/Gallery'
import { Studio } from '@/features/studio/Studio'
import { PromptLibrary } from '@/features/library/PromptLibrary'
import { FaceLora } from '@/features/facelora/FaceLora'
import { Pricing } from '@/features/pricing/Pricing'
import { EmptyState, Skeleton } from '@/components/ui'
import type { TabSchema } from '@/api/types'
import s from '@/features/shell/shell.module.css'
import { labelText } from '@/lib/util'

/*
 * Routing.
 *
 * A route per tab, so "the edit tab with your settings" is a link somebody
 * can send, a bookmark survives a reload, and the Back button walks between
 * tabs. Routes are `/{category}/{tab}` so the address bar says which group
 * you are in as well as which tab.
 */
export function App() {
  const { data: schemas, isLoading, error } = useSchemas()
  const connect = useQueue((state) => state.connect)

  /* One SSE connection for the whole application, opened once and closed on
   * unmount. Not one per job and not one per tab: the queue is process-wide
   * on the server because there is one GPU behind it, so two connections
   * would be two sockets watching the same object. */
  useEffect(() => connect(), [connect])

  return (
    <div className={s.app}>
      <Header />
      <Nav />
      <main className={s.main}>
        {error ? (
          <EmptyState icon="🔑" title="This app is not answering">
            {error instanceof Error ? error.message : String(error)}
          </EmptyState>
        ) : isLoading || !schemas ? (
          <PageSkeleton />
        ) : schemas.length === 0 ? (
          <EmptyState icon="🎫" title="This licence grants no tabs">
            The features array on this licence is empty, so there is nothing to
            build. Nothing is wrong with the app.
          </EmptyState>
        ) : (
          <Routes>
            <Route path="/" element={<Navigate to={schemas[0].route} replace />} />

            {schemas.map((schema) => (
              <Route
                key={schema.key}
                path={schema.route}
                element={<TabPage schema={schema} />}
              />
            ))}

            <Route
              path="/library/gallery"
              element={
                <Page title="Gallery" icon="🖼️" blurb="Everything you have made, newest first.">
                  <Gallery />
                </Page>
              }
            />
            <Route
              path="/library/studio"
              element={
                <Page
                  title="Studio"
                  icon="🎬"
                  blurb="Cut your videos together: trim, split, reorder, export one video."
                >
                  <Studio />
                </Page>
              }
            />
            <Route
              path="/library/prompts"
              element={
                <Page title="Prompt Library" icon="🌟" blurb="Prompts that already work.">
                  <PromptLibrary />
                </Page>
              }
            />
            <Route
              path="/library/face-lora"
              element={
                <Page title="Face LoRA" icon="🎭" blurb="Train a face, try it, publish it to chosen licences.">
                  <FaceLora />
                </Page>
              }
            />
            <Route
              path="/pricing"
              element={
                // Wrapped like every other route's content, because the
                // scroll region is `.pageBody` and Pricing does not go
                // through `Page` to get one — it brings its own heading.
                <div className={s.pageBody}>
                  <Pricing />
                </div>
              }
            />
            <Route path="*" element={<NotFound />} />
          </Routes>
        )}
      </main>
      <Footer />
      <QueuePanel />
    </div>
  )
}

function TabPage({ schema }: { schema: TabSchema }) {
  return (
    <Page title={labelText(schema.label)} icon={schema.icon} blurb={schema.blurb}>
      <GenerateTab schema={schema} />
    </Page>
  )
}

function Page({
  title,
  icon,
  blurb,
  children,
}: {
  title: string
  icon: string
  blurb: string
  children: React.ReactNode
}) {
  return (
    <>
      <div className={s.pageHead}>
        <div>
          <h1 className={s.pageTitle}>
            <span className={s.pageIcon} aria-hidden>
              {icon}
            </span>
            {title}
          </h1>
          <p className={s.pageBlurb}>{blurb}</p>
        </div>
      </div>
      {/* One element around the content, so the stylesheet has something to
       *  name. Above 1101px this is the scrolling region under a fixed page
       *  head; below it, an ordinary block. Without it the rule has to guess
       *  which child is the content, and a page that renders a fragment —
       *  Gallery does — hands it the wrong one. */}
      <div className={s.pageBody}>{children}</div>
    </>
  )
}

function NotFound() {
  const location = useLocation()
  return (
    <EmptyState icon="🧭" title="No such page">
      Nothing is routed at <code>{location.pathname}</code>.
    </EmptyState>
  )
}

function PageSkeleton() {
  return (
    <>
      <div className={s.pageHead}>
        <div>
          <Skeleton width={220} height={28} />
          <Skeleton width={320} height={14} style={{ marginTop: 8 }} />
        </div>
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(320px, 380px) 1fr', gap: 20 }}>
        <Skeleton height={520} radius="var(--r-lg)" />
        <Skeleton height={520} radius="var(--r-lg)" />
      </div>
    </>
  )
}
