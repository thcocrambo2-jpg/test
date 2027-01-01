import type {
  ApiClient,
  AppCatalog,
  AutoPromptConfig,
  AutoPromptTask,
  Catalogue,
  DisplayResult,
  FaceLoraOptions,
  FaceLoraPublish,
  FaceLoraRecover,
  FaceLoraState,
  PicdropStatus,
  StudioExport,
  StudioPiece,
  StudioProject,
  StudioProjectSummary,
  StudioSource,
  GalleryPage,
  GuestLinkStatus,
  PresetList,
  PromptPage,
  PromptQuery,
  RandomRequest,
  RandomResult,
  RandomTab,
  QueueSnapshot,
  RecentUploads,
  UploadItem,
  Session,
  Showcase,
  StoredRecipe,
  StreamEvent,
  SubmitResult,
  SubmitValues,
  TabSchema,
} from './types'
import { isOwn } from '@/lib/ownFiles'

/*
 * The real client. This is the whole of what the app knows about the server.
 *
 * Everything below is the endpoint names, plus three things about talking to
 * this server that are worth knowing before changing any of it.
 *
 *   * **Uploads are their own round trip.** An image goes up once, to
 *     `POST /uploads`, and the submission references it by id. A batch of
 *     four runs against the same source should not re-send it four times.
 *
 *   * **Progress is one stream for the whole app, not one per job.** The
 *     server's queue is process-wide because there is one GPU behind it, so a
 *     connection per job would be several sockets watching the same object.
 *
 *   * **The positional call happens on the server.** The form sends a flat
 *     value bag and `tabschema.call_args` turns it into the handler's
 *     arguments, checked at import against `inspect.signature`. The browser
 *     no longer builds an argument array, which is one fewer place for a
 *     31-argument signature to be got wrong.
 */

const BASE = import.meta.env.VITE_API_BASE || '/api/v1'

/** How long to wait before rebuilding an EventSource that closed for good,
 *  and the ceiling that doubling walks up to. See `subscribe`. */
const RECONNECT_MIN_MS = 2_000
const RECONNECT_MAX_MS = 30_000

/** The access token, taken out of the URL fragment and traded for a cookie.
 *
 *  It arrives as `https://….trycloudflare.com/#k=<token>`. The fragment is
 *  the point: fragments are never sent to servers, so the token stays out of
 *  Cloudflare's logs, out of every proxy in between and out of `Referer`
 *  headers. A query parameter would be in all three.
 *
 *  Stripped from the address bar immediately afterwards so a screenshot or a
 *  shared URL does not carry it. */
export async function exchangeToken(): Promise<void> {
  const match = /[#&]k=([^&]+)/.exec(window.location.hash)
  if (!match) return
  const token = decodeURIComponent(match[1])
  history.replaceState(null, '', window.location.pathname + window.location.search)
  try {
    await fetch(`${BASE}/auth`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token }),
    })
  } catch {
    // A failed exchange is not fatal here: every route answers 401 and the
    // shell renders that as one sentence, which is more useful than a blank
    // page thrown from a bootstrap step.
  }
}

async function get<T>(path: string): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    headers: { Accept: 'application/json' },
  })
  if (!response.ok) throw new Error(await errorText(response))
  return (await response.json()) as T
}

async function send<T>(path: string, body?: unknown, method = 'POST'): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    method,
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!response.ok) throw new Error(await errorText(response))
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

async function errorText(response: Response): Promise<string> {
  try {
    const body = await response.json()
    if (body && typeof body.detail === 'string') return body.detail
  } catch {
    /* not JSON — fall through to the status line */
  }
  if (response.status === 401) return 'This link is missing its access key.'
  return `${response.status} ${response.statusText}`
}

/** Send one blob and get the id the submission references it by.
 *
 *  `origin=own` on the user's own files, so the server puts them on the
 *  Recent uploads list — see lib/ownFiles.ts. */
async function upload(blob: Blob, name: string): Promise<string> {
  const form = new FormData()
  form.append('file', blob, name)
  if (isOwn(blob)) form.append('origin', 'own')
  const response = await fetch(`${BASE}/uploads`, { method: 'POST', body: form })
  if (!response.ok) throw new Error(await errorText(response))
  const body = (await response.json()) as { id: string }
  return body.id
}

/** Replace every blob in a submission with the id of its upload.
 *
 *  Driven off the schema rather than off the shape of each value: `field.type`
 *  already says which controls are files. */
async function resolveUploads(
  schema: TabSchema,
  values: SubmitValues,
): Promise<Record<string, unknown>> {
  const out: Record<string, unknown> = { ...values }
  for (const field of schema.fields) {
    const value = values[field.name]
    if (field.type === 'image' || field.type === 'video') {
      out[field.name] = value instanceof Blob ? await upload(value, field.name) : null
    } else if (field.type === 'images') {
      // One upload each, in order: the list of ids is the order the handler
      // numbers them in. Sequential rather than all at once, so a slow
      // tunnel is not asked for ten large bodies together.
      const ids: string[] = []
      const files = Array.isArray(value) ? value : []
      for (const [index, file] of files.entries()) {
        if (file instanceof Blob) ids.push(await upload(file, `${field.name}_${index + 1}`))
      }
      out[field.name] = ids
    }
  }
  return out
}

export const httpClient: ApiClient = {
  getSession: () => get<Session>('/session'),
  getSchemas: () => get<TabSchema[]>('/schemas'),
  getCatalogue: () => get<Catalogue>('/plans'),
  getAppCatalog: () => get<AppCatalog>('/catalog'),
  getShowcase: () => get<Showcase | null>('/showcase'),
  getQueue: () => get<QueueSnapshot>('/queue'),

  getDisplay: (tab, job) =>
    get<{ job: string | null; revision: number; result: DisplayResult }>(
      `/tabs/${encodeURIComponent(tab)}/display${
        job ? `?job=${encodeURIComponent(job)}` : ''
      }`,
    ),
  getPresets: (tab) => get<PresetList>(`/presets/${encodeURIComponent(tab)}`),

  getGallery: (cursor, kind, liked, extra) => {
    const params = new URLSearchParams()
    if (cursor) params.set('cursor', cursor)
    if (kind) params.set('kind', kind)
    if (liked) params.set('liked', '1')
    if (extra?.q?.trim()) params.set('q', extra.q.trim())
    if (extra?.order && extra.order !== 'newest') params.set('order', extra.order)
    const suffix = params.toString()
    return get<GalleryPage>(`/gallery${suffix ? `?${suffix}` : ''}`)
  },

  getRecentUploads: () => get<RecentUploads>('/sources'),

  getAllUploads: () => get<{ items: UploadItem[] }>('/sources/all'),

  deleteUploads(names: string[]) {
    return send<{ deleted: number; failed: string[] }>('/sources/delete', { names })
  },

  async deleteMedia(id: string) {
    await send<void>(`/gallery/${encodePathId(id)}`, undefined, 'DELETE')
  },

  /* One request for a whole selection, and a POST rather than a DELETE
   * carrying a body: bodies on DELETE are permitted by the letter of the
   * spec and dropped in practice by enough proxies — there is a Cloudflare
   * tunnel in front of this app — that it is not worth the elegance. */
  deleteMediaMany(ids: string[]) {
    return send<{ deleted: number; failed: string[] }>('/gallery/delete', { ids })
  },

  likeMedia(ids: string[], liked: boolean) {
    return send<{ changed: number; failed: string[] }>('/gallery/like', { ids, liked })
  },

  async submit(
    schema: TabSchema,
    values: SubmitValues,
    preset = '',
    next = false,
  ): Promise<SubmitResult> {
    const resolved = await resolveUploads(schema, values)
    return send<SubmitResult>(`/tabs/${encodeURIComponent(schema.key)}/generate`, {
      values: resolved,
      preset,
      next,
    })
  },

  getAutoPromptConfig: (tabKey) =>
    get<AutoPromptConfig>(`/tabs/${encodeURIComponent(tabKey)}/autoprompt`),

  /* The image goes up the way Generate sends it, as an upload id, so the
   * server reads it with the same code and sizes the canvas the same way. */
  async startAutoPrompt(schema, values, request) {
    const resolved = await resolveUploads(schema, values)
    return send<AutoPromptTask>(`/tabs/${encodeURIComponent(schema.key)}/autoprompt`, {
      values: resolved,
      ...request,
    })
  },

  async getAutoPromptText(schema, values, idea) {
    const resolved = await resolveUploads(schema, values)
    const body = await send<{ text: string }>(
      `/tabs/${encodeURIComponent(schema.key)}/autoprompt/text`,
      { values: resolved, idea },
    )
    return body.text
  },

  getAutoPrompt: (tabKey, taskId) =>
    get<AutoPromptTask>(
      `/tabs/${encodeURIComponent(tabKey)}/autoprompt/${encodeURIComponent(taskId)}`,
    ),

  cancelAutoPrompt: (tabKey, taskId) =>
    send<AutoPromptTask>(
      `/tabs/${encodeURIComponent(tabKey)}/autoprompt/${encodeURIComponent(taskId)}/cancel`,
    ),

  async cancel(jobId: string) {
    await send<unknown>(`/jobs/${encodeURIComponent(jobId)}/cancel`)
  },

  moveJob: (jobId, target) =>
    send<{ message: string; queue: QueueSnapshot }>(
      `/jobs/${encodeURIComponent(jobId)}/move`,
      target,
    ),

  async clearFinished() {
    await send<unknown>('/jobs/clear')
  },

  freezeQueue: () => send<{ message: string; queue: QueueSnapshot }>('/queue/freeze'),

  unfreezeQueue: () => send<{ message: string; queue: QueueSnapshot }>('/queue/unfreeze'),

  async applyPreset(tabKey: string, preset: string) {
    const body = await send<{ values: Record<string, unknown> }>(
      `/schema/${encodeURIComponent(tabKey)}/apply`,
      { preset },
    )
    return body.values
  },

  async applyToken(tabKey: string, token: Record<string, unknown>) {
    const body = await send<{ values: Record<string, unknown>; notes?: string[] }>(
      `/schema/${encodeURIComponent(tabKey)}/apply`,
      { token },
    )
    return { values: body.values, notes: body.notes ?? [] }
  },

  async getPromptToken(id: string) {
    return (await get<{ token: string }>(`/prompts/${encodeURIComponent(id)}/token`)).token
  },

  getRandomTabs() {
    return get<{ tabs: RandomTab[]; max: number }>('/prompts/random')
  },

  randomGenerate(request: RandomRequest) {
    return send<RandomResult>('/prompts/random', request)
  },

  getPrompts(query: PromptQuery) {
    const params = new URLSearchParams()
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== '') params.set(key, String(value))
    }
    const suffix = params.toString()
    return get<PromptPage>(`/prompts${suffix ? `?${suffix}` : ''}`)
  },

  getRecipe(pathId: string) {
    return get<{ recipe: StoredRecipe | null; canLoad?: boolean }>(
      `/recipe/${encodePathId(pathId)}`,
    )
  },

  async applyRecipe(tabKey: string, pathId: string) {
    const body = await send<{
      values: Record<string, unknown>
      preset?: string | null
      presetValues?: Record<string, unknown> | null
    }>(`/schema/${encodeURIComponent(tabKey)}/apply`, { recipe: pathId })
    const preset =
      body.preset && body.presetValues ? { name: body.preset, values: body.presetValues } : null
    return { values: body.values, preset }
  },

  /** Ember Lite's form, ready to refine one Gallery picture — the refine
   *  tick's run, after the fact (pipelines/zimage/refine.py). */
  async applyRefine(tabKey: string, pathId: string) {
    const body = await send<{ values: Record<string, unknown> }>(
      `/schema/${encodeURIComponent(tabKey)}/apply`,
      { refine: pathId },
    )
    return { values: body.values, preset: null }
  },

  /* One EventSource for the whole application.
   *
   * SSE and not websockets, and the reason is the server rather than taste:
   * the server queue is thread-based and pull-oriented with a `revision()`
   * counter,
   * so something polls it either way and a socket would be a second protocol
   * around the same loop. What EventSource brings is reconnection, which is
   * the part a hand-written client always gets wrong, on a tunnel that drops
   * idle connections.
   *
   * Named events rather than one `onmessage`, so a stream that gains a fourth
   * kind does not break the three that exist.
   *
   * EventSource's own retry covers a connection that *drops*. It does not
   * cover one that never opened — a non-2xx first response is terminal by
   * spec, `readyState` goes CLOSED and nothing tries again — which is a
   * frozen page with no way back. So a terminal close schedules its own
   * reconnect, with backoff so a server that is genuinely down is not being
   * hammered by every open tab.
   *
   * What this deliberately does NOT try to solve is a connection that opens
   * and then delivers nothing, which is what a buffering proxy produces. The
   * socket is healthy; reconnecting to it changes nothing. That case belongs
   * to the watchdog in `store/queue.ts`, which watches for *events* rather
   * than for a socket. */
  subscribe(onEvent: (event: StreamEvent) => void) {
    let source: EventSource | null = null
    let timer: ReturnType<typeof setTimeout> | undefined
    let backoff = RECONNECT_MIN_MS
    let stopped = false

    function open() {
      if (stopped) return
      const stream = new EventSource(`${BASE}/stream`)
      source = stream

      function on<T>(name: string, build: (data: T) => StreamEvent) {
        stream.addEventListener(name, (message) => {
          // A frame that arrives is proof the path works, whatever the
          // last error said, so the next outage starts from the bottom of
          // the backoff again rather than from wherever this one ended.
          backoff = RECONNECT_MIN_MS
          try {
            onEvent(build(JSON.parse((message as MessageEvent).data) as T))
          } catch {
            /* A frame this build cannot read is not a reason to tear the
             * connection down — the next one is probably fine. */
          }
        })
      }

      on<QueueSnapshot>('queue', (data) => ({ type: 'queue', queue: data }))
      on<{ tab: string; job?: string | null; revision: number; result: DisplayResult }>(
        'display',
        (data) => ({
          type: 'display',
          tab: data.tab,
          job: data.job ?? null,
          revision: data.revision,
          result: data.result,
        }),
      )
      on<{ tab: string; revision: number }>('presets', (data) => ({
        type: 'presets',
        tab: data.tab,
        revision: data.revision,
      }))

      stream.onerror = () => {
        // CONNECTING means EventSource is already retrying this one itself,
        // which it does better than this code would. Only a terminal close
        // is ours to answer.
        if (stream.readyState !== EventSource.CLOSED) return
        stream.close()
        if (source === stream) source = null
        if (stopped) return
        timer = setTimeout(open, backoff)
        backoff = Math.min(backoff * 2, RECONNECT_MAX_MS)
      }
    }

    open()
    return () => {
      stopped = true
      if (timer !== undefined) clearTimeout(timer)
      source?.close()
      source = null
    }
  },

  // ── 🎭 Face LoRA ──
  getFaceLora() {
    return get<FaceLoraState>('/face-lora/state')
  },
  async getFaceLoraPhotos(run: string) {
    const body = await get<{ photos: string[] }>(`/face-lora/photos/${encodeURIComponent(run)}`)
    return body.photos
  },
  /** The photo as the raw body: it lands in the run's own folder, not in the
   *  generic upload store, so it does not need an id round trip. */
  async addFaceLoraPhoto(run: string, file: Blob, name: string) {
    const response = await fetch(
      `${BASE}/face-lora/photos/${encodeURIComponent(run)}/${encodeURIComponent(name)}`,
      { method: 'POST', body: file },
    )
    if (!response.ok) throw new Error(await errorText(response))
  },
  async removeFaceLoraPhoto(run: string, name: string) {
    await send<unknown>(
      `/face-lora/photos/${encodeURIComponent(run)}/${encodeURIComponent(name)}`,
      undefined,
      'DELETE',
    )
  },
  trainFaceLora(name: string, options: FaceLoraOptions, consent: boolean) {
    return send<{ jobId: string; place: number }>('/face-lora/train', { name, options, consent })
  },
  async publishFaceLora(request: FaceLoraPublish) {
    await send<unknown>('/face-lora/publish', request)
  },
  async recoverFaceLora(request: FaceLoraRecover) {
    await send<unknown>('/face-lora/recover', request)
  },

  // ── 📤 Pic drop ──
  // ── 🎬 Studio ──
  async listStudioProjects() {
    return (await get<{ projects: StudioProjectSummary[] }>('/studio/projects')).projects
  },
  createStudioProject(body: { name?: string; clips?: StudioPiece[] }) {
    return send<StudioProject>('/studio/projects', body)
  },
  getStudioProject(id: string) {
    return get<{ project: StudioProject; sources: Record<string, StudioSource> }>(
      `/studio/projects/${encodeURIComponent(id)}`,
    )
  },
  saveStudioProject(id: string, body: { name?: string; clips?: StudioPiece[] }) {
    return send<StudioProject>(`/studio/projects/${encodeURIComponent(id)}`, body, 'PUT')
  },
  async deleteStudioProject(id: string) {
    await send<unknown>(`/studio/projects/${encodeURIComponent(id)}`, undefined, 'DELETE')
  },
  getStudioSources(ids: string[]) {
    return send<Record<string, StudioSource>>('/studio/sources', { ids })
  },
  exportStudioProject(id: string) {
    return send<StudioExport>(`/studio/projects/${encodeURIComponent(id)}/export`)
  },
  getStudioExport() {
    return get<StudioExport>('/studio/export')
  },
  cancelStudioExport() {
    return send<StudioExport>('/studio/export/cancel')
  },

  // ── 📤 Pic drop ──
  getPicdrop() {
    return get<PicdropStatus>('/picdrop')
  },
  startPicdrop() {
    return send<PicdropStatus>('/picdrop/start')
  },
  stopPicdrop() {
    return send<PicdropStatus>('/picdrop/stop')
  },

  // ── 👥 Guest link ──
  getGuestLink() {
    return get<GuestLinkStatus>('/guest')
  },
  startGuestLink() {
    return send<GuestLinkStatus>('/guest/start')
  },
  stopGuestLink() {
    return send<GuestLinkStatus>('/guest/stop')
  },
}

/** A path_id is an OUTPUT_DIR-relative posix path, so it can contain `/`.
 *  `encodeURIComponent` would escape those into %2F, which the server's
 *  `{path_id:path}` converter then hands back as one segment — correct, but
 *  it also means a proxy that normalises %2F breaks it. Encoding each segment
 *  keeps the slashes as slashes. */
function encodePathId(id: string): string {
  return id.split('/').map(encodeURIComponent).join('/')
}
