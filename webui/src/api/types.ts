/*
 * The wire contract.
 *
 * Everything the UI knows about the server is in this file. `api/client.ts`
 * re-exports the one implementation of `ApiClient`, and no component knows
 * anything about the server beyond these types.
 */

// --------------------------------------------------------------- schema

export type FieldType =
  | 'text'
  | 'textarea'
  | 'number'
  | 'slider'
  | 'select'
  | 'radio'
  | 'bool'
  | 'image'
  /** A numbered list of pictures, at most `max`, in the order the handler
   *  receives them. The value is a `File[]`. */
  | 'images'
  /** One video file, or null. */
  | 'video'

/** Which column a field lands in.
 *
 *  This is a property of the *schema*, not of the layout code — which is the
 *  fix for the defect where V2 and V2 Edit put Steps/CFG/Sampler in the output
 *  column and the other five tabs did not. The layout renders what the schema
 *  says; moving a control is a one-word edit in `tabMeta.ts`. */
export type FieldColumn = 'left' | 'right'

/** Show this field only when another field holds a given value. Declarative,
 *  and living with the field it governs, so a control's visibility rule is
 *  read in the same place as the control. */
export interface FieldCondition {
  field: string
  /** A list means any of them: Wan's Mode shows for every 14B model. */
  equals: unknown
}

export interface Field {
  /** Stable key. Taken from the Python handler's parameter name, so the
   *  submission array and the handler signature cannot disagree. */
  name: string
  type: FieldType
  label: string
  default: unknown
  column: FieldColumn
  /** Group id — see `GROUP_RENDERERS` in SchemaForm. Ungrouped fields render
   *  in order in the column's main body. */
  group?: string
  min?: number
  max?: number
  step?: number
  /** The values a select or radio submits, in display order. */
  choices?: string[]
  /** What to *show* for each value, when that is not the value itself.
   *
   *  The Model dropdown submits a model id (`krea2-turbo-mxfp8`) because
   *  presets, prompts and recipes all store ids — a display name can be
   *  renamed in the DB and a file can be shared by two model records, so
   *  neither is a key. Nobody wants to pick from a list of slugs, though, so
   *  the pod sends the name alongside. Absent on every field whose values
   *  are already readable, and a value with no entry shows as itself. */
  choiceLabels?: Record<string, string>
  lines?: number
  placeholder?: string
  /** Sub-label shown under the control. Not from the baseline — ours. */
  hint?: string
  /** An images field that can also pick from a shared picture library —
   *  `poses` today. Absent on every other field. */
  library?: string
  showIf?: FieldCondition
  /** Full-width inside a two-up group row. */
  wide?: boolean
  /** Folds away entirely rather than showing its first rows. The negative
   *  prompt wears this: two of the tabs default it to ~1,300 characters of
   *  boilerplate, and a couple of rows of that is a couple of rows of noise
   *  above the box anybody actually came for. */
  collapsed?: boolean
  /** An images field with a `min`: what the submit bar says, under a
   *  disabled button, while the field holds fewer pictures than that. */
  emptyNote?: string
  /** `false` for a control that is not a setting — the save-preset
   *  tickbox and its name. Absent means true. Recipes and settings tokens
   *  both leave these out, so loading one cannot re-arm a save. */
  record?: boolean
}

/** How a tab's LoRA tail is shaped.
 *
 *  Every stack submits triples (enabled, name, weight), because each row
 *  carries a per-row on/off checkbox — see "Submission order is
 *  load-bearing" in `docs/architecture/web-ui.md`. Getting the order wrong
 *  shifts every argument after it. The `name` part is a LoRA *id*
 *  from the licence server's catalogue, not a file name, or `"None"` for
 *  an empty slot. */
export interface LoraSpec {
  shape: 'triple'
  count: number
  /** The prefix values are sent under: `lora.0.weight`. */
  key: string
  /** The stack's heading, verbatim from the schema parity baseline (it
   *  names the folder). */
  title: string
  /** Submission order *within* one slot. `call_args` on the Python side
   *  flattens slots x parts, so this is the thing that must not be
   *  reordered — see "Submission order is load-bearing" in
   *  `docs/architecture/web-ui.md`. */
  parts: string[]
  /** LoRA ids this tab's feature offers, in the catalogue's order, with
   *  `"None"` first. Not a listing of the pod's disk: a LoRA the catalogue
   *  lists is offered whether or not its file has arrived yet. */
  choices: string[]
  /** The LoRA names to show for those ids — same meaning as
   *  `Field.choiceLabels`. `"None"` is labelled `"None"`. */
  choiceLabels?: Record<string, string>
  slotLabel: string
  weightLabel: string
  weightMin: number
  weightMax: number
  weightStep: number
  weightDefault: number
  enabledLabel: string
  enabledDefault: boolean
  /** Per-slot defaults. Krea2 and Krea2 Edit have eight blank rows. The V2
   *  tabs have one row per LoRA in their feature's list, in list order,
   *  switched off, at that LoRA's default strength — so `count` is however
   *  many LoRAs the feature lists, and the tab's Default preset is what
   *  switches the usual ones on. */
  slots: Record<string, unknown>[]
  /** `{lora id: trigger}` for the LoRAs whose record sets `auto_trigger`:
   *  switching one on writes its trigger at the start of the prompt, off
   *  takes it out, and typing it switches the LoRA on. Every other LoRA is
   *  left alone. */
  triggers?: Record<string, string>
}

export type TabCategory = 'generate' | 'edit' | 'video' | 'library'

/** How a tab's fields are grouped for the eye.
 *
 *  Part of the schema, not of the layout code: `SchemaForm` renders what it is
 *  given, and moving a control between groups (or columns) is a schema edit.
 *  `ember/web/schema/model.py` serves them. */
export interface GroupSpec {
  id: string
  title: string
  /** Which component renders the group's body. */
  renderer?: 'default' | 'seed' | 'sampler' | 'variance'
  collapsible?: boolean
  defaultOpen?: boolean
  /** Two-up where the fields fit. */
  dense?: boolean
  /** Moved to the top of the form, under the preset bar, when the two
   *  columns stack. For right-column inputs the left column's controls
   *  refer to, which would otherwise land below all of them. */
  stackFirst?: boolean
}

export interface TabSchema {
  /** Feature key — the same string `features.enabled()` gates on. */
  key: string
  /** Tab id, spelled as the schema parity baseline that
   *  `scripts/check_schema.py` compares against spells it. */
  tabId: string
  /** Python handler this tab submits to. */
  handler: string
  label: string
  icon: string
  blurb: string
  category: TabCategory
  route: string
  output: 'image' | 'video'
  /** The queue lane its jobs wait in. Only jobs of one lane run one after
   *  another, so "Generate next" only jumps this lane's line. */
  lane: string
  /** Submission order. Never reorder: index i is positional arg i. */
  fields: Field[]
  groups: GroupSpec[]
  lora: LoraSpec | null
  submitLabel: string
  /** Which field names the job in the queue. */
  promptField: string
  /** What this tab's handler yields, position by position. */
  resultKeys: string[]
  /** The presets tab this tab's dropdown reads, or null. A preset is
   *  saved from a generation tab and belongs to it, but is applied
   *  wherever those dials exist — which includes the matching Edit tab. */
  presetTab: string | null
  presetNote: string
  /** Which list in `AppCatalog.models` this tab's Model dropdown offers —
   *  the tab's own feature key, since each feature's models are a list in
   *  the licence server's `feature_assets` — or null for a tab with no
   *  model control. It is what lets the browser reproduce
   *  krea_model_changed and its three siblings locally. */
  modelRegistry: string | null
  /** Whether the tab carries the Auto prompt panel, which writes the prompt
   *  field from a short idea. The MiniMax tabs only. */
  autoprompt: boolean
}

// ------------------------------------------------------------ auto prompt

/** One model the Auto prompt panel offers. */
export interface AutoPromptModel {
  id: string
  label: string
  free: boolean
}

/** What the panel needs before it writes anything. */
export interface AutoPromptConfig {
  models: AutoPromptModel[]
  defaultModel: string
  /** `OPENROUTER_API_KEY` from the machine the app runs on, or '' when it
   *  is not set. What the key box arrives filled in with. */
  podKey: string
}

/** One prompt being written, as the server reports it.
 *
 *  `waiting` is the free model refusing as busy: `retryIn` counts down to
 *  the next call, of `maxCalls` in all. */
export interface AutoPromptTask {
  id: string
  state: 'writing' | 'waiting' | 'done' | 'error' | 'cancelled'
  model: string
  modelLabel: string
  call: number
  maxCalls: number
  retryIn: number | null
  elapsed: number
  prompt: string
  error: string
}

/** What starts one: the form bag for the canvas and the image, and the rest
 *  from the panel. An empty `key` means the machine's own. */
export interface AutoPromptRequest {
  idea: string
  model: string
  key: string
}

/** One model a tab offers, flattened for the browser.
 *
 *  `id` is what the Model dropdown submits and what every stored blob
 *  names; `name` is only its label. Rows are matched by id and never by
 *  name or file: two records may share one file (the same weights at
 *  different steps and CFG), and a name is free text somebody can edit.
 *
 *  `defaults` is per-family: (steps, cfg) for Krea2 and Krea2 Edit,
 *  (steps, cfg, turbo_lora) for the V2 tabs, and the whole Sampling group
 *  for MiniMax (steps, sampler, scheduler, shift_video, shift_audio,
 *  turbo_strength). The families genuinely differ and pretending otherwise
 *  would mean guessing which of them a row means. */
export interface ModelRow {
  id: string
  name: string
  file: string | null
  variant: string
  trigger: string
  defaults: Record<string, number | string | boolean | null>
  /** Whether the weights are on this pod's disk. Only the server knows. */
  available: boolean
  /** The markdown line shown under the Model dropdown. */
  info: string
  /** The negative prompt picking this model switches the tab to — the
   *  model's own, or the tab's default when it names none. Absent on a tab
   *  with no Negative prompt box. */
  negative?: string
}

/** Everything the forms need that is not a field: each feature's models, keyed
 *  by feature key, and the per-variant defaults a model change applies. Served
 *  whole so the browser applies them with no round trip. */
export interface AppCatalog {
  tabs: TabSchema[]
  models: Record<string, ModelRow[]>
  wan: {
    modes: Record<string, Record<string, number | boolean>>
    fiveB: Record<string, number>
    fps: number
    maxSeconds: number
    /** The model ids Mode does not apply to — the 5Bs have no Lightning
     *  distillation, so they have no turbo/raw split. */
    modeless: string[]
    resolutions: Record<string, number>
  }
  resolutions: Record<string, number[]>
  samplers: string[]
  /** Output sizes that take their shape from a picture on the form, by tab
   *  key: when `field` holds `choice`, the size is the first picture in
   *  `images` at about `pixels` in all, each side a multiple of `multiple`.
   *  The same rule the handler applies, so the hint names the size the pod
   *  renders. Optional so a server one release behind still parses. */
  sizeFromImage?: Record<string, SizeFromImage>
}

export interface SizeFromImage {
  field: string
  choice: string
  images: string
  pixels: number
  multiple: number
}

/** A field this app renders but the schema declares with `allowCustom`.
 *  RES4LYF builds its sampler and scheduler lists at load time, so a name
 *  this build does not list is still one the node may accept. */
export interface PresetRow {
  id: string
  name: string
  description: string | null
  isDefault: boolean
}

export interface PresetList {
  presets: PresetRow[]
  default: string | null
  error: string | null
  revision: number
}

// --------------------------------------------------------------- session

export interface Session {
  brand: string
  tagline: string
  planName: string | null
  expiresAt: string | null
  modelCount: number
  gpuCount: number
  /** One of our own licences rather than a customer's — the licence server's
   *  word. Shows admin-only controls (Pic drop); the API refuses them anyway. */
  isAdmin: boolean
  /** Opened on the guest link: this browser sees only what it made, and the
   *  server refuses what the UI leaves out. Optional for an older server. */
  guest?: boolean
  /** The owner's side of an app that has a guest link to manage. */
  guestLink?: boolean
  /** Feature keys this licence grants. The nav renders from this. */
  features: string[]
}

/** 🎬 Studio: one piece on the timeline — the part of a Gallery video to
 *  keep, in seconds into it. The same video may be used by many pieces. */
export interface StudioPiece {
  /** The browser's own handle for the piece. */
  id: string
  /** The video's gallery id. */
  source: string
  start: number
  end: number
}

/** 🎬 What the timeline needs to know about one video
 *  (ember/web/studio.py `sources`). Only `id`, `missing` and `error` are
 *  set for a video that has gone. */
export interface StudioSource {
  id: string
  missing: boolean
  error?: string
  url?: string
  thumbUrl?: string | null
  /** `frames` frames side by side, each 72px high. */
  stripUrl?: string
  prompt?: string | null
  duration?: number
  width?: number
  height?: number
  fps?: number
  audio?: boolean
  frames?: number
}

export interface StudioProject {
  id: string
  name: string
  createdAt: number
  updatedAt: number
  clips: StudioPiece[]
  /** The last video exported from it, as a gallery id. */
  lastExport: string | null
}

export interface StudioProjectSummary {
  id: string
  name: string
  createdAt: number
  updatedAt: number
  clipCount: number
  /** Seconds, all pieces together. */
  duration: number
  /** The first piece's video, and its thumbnail when it has one. */
  cover: string | null
  coverUrl: string | null
  lastExport: string | null
}

/** 🎬 The current or last export (ember/web/stitch.py, one at a time). */
export interface StudioExport {
  status: 'idle' | 'running' | 'done' | 'failed' | 'cancelled'
  id?: string
  /** `copy` joins without re-encoding; `encode` when the pieces differ. */
  mode?: 'copy' | 'encode' | null
  /** 0–1. */
  progress?: number
  clips?: number
  /** The project being exported. */
  project?: string | null
  /** The new video's gallery id, once done. */
  output?: string | null
  error?: string | null
  startedAt?: number
  finishedAt?: number | null
}

/** 📤 Pic drop, the second page an admin can start beside the app. */
export interface PicdropStatus {
  running: boolean
  /** The whole link, key included — only while running. */
  link: string | null
  /** Epoch seconds. */
  startedAt: number | null
  /** Why the last start failed, or why it has no public link. */
  error: string | null
}

/** 👥 The guest link (ember/web/guestlink.py). */
export interface GuestLinkStatus {
  running: boolean
  /** The whole link, key included — only while open. */
  link: string | null
  error: string | null
}

// --------------------------------------------------------------- jobs

export type MediaKind = 'image' | 'video'

export interface MediaItem {
  id: string
  url: string
  thumbUrl?: string
  /** Path on the machine that produced it — the thing people scp. */
  path: string
  width: number
  height: number
  kind: MediaKind
  createdAt: string
  seed?: number
  prompt?: string
  tab?: string
  /** Hearted in the Gallery. Kept on the pod, so every device sees it. */
  liked?: boolean
  /** Exported from Studio: the project it came from. */
  studio?: string
}

export interface QueueJob {
  id: string
  lane: string
  tab: string
  tabLabel: string
  title: string
  status: 'queued' | 'running' | 'done' | 'failed' | 'cancelled'
  /** The handler's own status line. */
  progress: string
  /** Parsed out of that line by the server, so the bar can be
   *  determinate. See api._progress_pair for why it is a bridge. */
  step: { step: number; total: number } | null
  /** Set when the line is a refusal or the handler raised. A handler that
   *  refuses yields a cross-prefixed line and returns normally, so the job
   *  is DONE and still a failure — see api._failure. */
  error: string | null
  submitted: number
  place: number
  /** The server queue's own counter, stamped on this job's last change. The same
   *  one `display` carries, so a reader can tell whether the output it
   *  holds for the job is the output the job has now. */
  revision: number
  /** Seconds until a running job expects to finish, as of this snapshot;
   *  null while there is no estimate. Worked out by the server (eta.py),
   *  because ComfyUI does not send one. Optional so a server one release
   *  behind this build still parses. */
  eta?: number | null
  /** Frozen: waiting, but no worker takes it until it is released. Its
   *  place is 0. Optional so an older server still parses. */
  held?: boolean
  /** Queued on the guest link. */
  guest?: boolean
  /** Whether this browser may stop it, or reorder it. Absent from an older
   *  server means yes. False on the owner's jobs as a guest sees them, which
   *  also come with no tab and no prompt. */
  canCancel?: boolean
  canMove?: boolean
}

export interface QueueSnapshot {
  revision: number
  /** Every waiting job, held ones included. */
  waiting: number
  running: number
  /** How many waiting jobs are frozen; the queue is frozen while any is. */
  held?: number
  frozen?: boolean
  jobs: QueueJob[]
}

/** Where a waiting job should go: a step, an end, or in front of another
 *  waiting job of the same lane — which is what a drag drops on. */
export type JobMove = { to: 'top' | 'up' | 'down' | 'bottom' } | { before: string }

/** One tab's latest yield, keyed by that tab's `resultKeys`. */
export interface DisplayResult {
  images?: MediaItem[]
  videos?: MediaItem[]
  latest?: MediaItem
  status?: string
  seed?: number
}

/** What GET /api/v1/stream sends. One connection for the whole app. */
export type StreamEvent =
  | { type: 'queue'; queue: QueueSnapshot }
  | {
      type: 'display'
      tab: string
      /** The run this output belongs to. Carried so output is attached to
       *  the job that made it rather than guessed from the tab — see the
       *  note on DISPLAY_SEEN in store/queue.ts. Null only from a server
       *  that predates it, or when the tab has produced nothing. */
      job: string | null
      revision: number
      result: DisplayResult
    }
  | { type: 'presets'; tab: string; revision: number }

export type JobEvent =
  | { type: 'queued'; position: number }
  | { type: 'status'; text: string }
  /** Mirrors `ember/comfy/client.py`'s {"type":"progress","step","total"}
   *  exactly. `preview` is the decoded latent frame — nothing sends one
   *  today, and it is wired here so turning it on is a backend-only change. */
  | { type: 'progress'; step: number; total: number; preview?: string }
  | { type: 'done'; images: MediaItem[]; seed?: number }
  | { type: 'error'; message: string }

export interface SubmitResult {
  jobId: string
}

/** What the form hands the client. Blobs are the image payloads. */
export type SubmitValues = Record<string, unknown>

// --------------------------------------------------------------- pricing

export interface Cycle {
  id: string
  label: string
  months: number
  discount_percent: number
}

export interface CyclePrice {
  cycle: string
  months: number
  total: number
  per_month: number
  discount_percent: number
  saving: number
}

export interface Plan {
  id: string
  name: string
  description: string | null
  price_monthly: number | null
  currency: string
  features: string[]
  sort_order: number
  prices: Record<string, CyclePrice>
  is_popular: boolean
}

export interface FeatureInfo {
  key: string
  name: string
  description: string
  category: string
}

export interface Catalogue {
  plans: Plan[]
  features: Record<string, FeatureInfo>
  cycles: Cycle[]
  error: string | null
  contact_url: string | null
  /** Keys the running licence already grants — the page badges these. */
  owned: string[]
}

// --------------------------------------------------------------- showcase

export interface ShowcaseMedia {
  path: string
  url: string | null
  label: string | null
  caption: string | null
  ratio: string | null
  is_video: boolean
  accent: boolean
  hue: number
}

export interface ShowcaseBlock {
  type: string
  items: ShowcaseMedia[]
  source: ShowcaseMedia | null
  blocks: ShowcaseBlock[]
  title: string | null
  body: string | null
  note: string | null
  caption: string | null
  reverse: boolean
  flat: boolean
}

export interface ShowcaseSection {
  key: string
  label: string
  headline: string
  body: string[]
  highlights: string[]
  blocks: ShowcaseBlock[]
  locked: boolean
}

export interface ShowcaseStat {
  value: string
  label: string
}

export interface Showcase {
  eyebrow: string
  title: string
  title_accent: string
  body: string[]
  stats: ShowcaseStat[]
  sections: ShowcaseSection[]
  cta_title: string | null
  cta_body: string | null
}

// --------------------------------------------------------------- prompts

/** One card in the prompt library, as prompts.Prompt sends it: a picture
 *  and the settings token that made it. */
export interface PromptCard {
  id: string
  /** The feature key of the tab that made it. */
  tab: string
  title: string | null
  /** One category key, and any number of tag keys. */
  category: string | null
  tags: string[]
  width: number | null
  height: number | null
  /** Signed R2 links, good for at least five hours. */
  thumb: string
  full: string
  /** Whether this licence has the card's tab, so Use and Copy can fetch
   *  its token (getPromptToken). A page never carries tokens. */
  usable: boolean
}

export interface PromptPage {
  prompts: PromptCard[]
  total: number
  skip: number
  limit: number
  /** Entries per tab across the whole library, for the filter. */
  tabs: Record<string, number>
  /** The filters' rows, each counted under the other filters chosen. Only
   *  rows with something behind them, plus whichever are chosen. */
  categories: PromptFacet[]
  tags: PromptFacet[]
  error: string | null
}

export interface PromptFacet {
  key: string
  label: string
  count: number
}

export interface PromptQuery {
  tab?: string
  category?: string
  /** Comma-separated; a card must carry every one. */
  tags?: string
  skip?: number
  limit?: number
  /** The page's order seed: the same number is the same order, so paging
   *  stays put. Absent is the curated order. */
  shuffle?: number
}

/** A tab Random generate can queue for, and its Batch count's ceiling. */
export interface RandomTab {
  key: string
  label: string
  icon: string
  batchMax: number
}

export interface RandomRequest {
  tab: string
  /** How many library entries to pick, each queued as one job. */
  count: number
  /** Batch count on every one of them. */
  batch: number
  /** The page's filters, so the pick follows the chips that are on. */
  category?: string
  tags?: string[]
}

export interface RandomResult {
  jobIds: string[]
  skipped: number
  notes: number
  /** How many entries matched the filters. */
  available: number
  message: string
}

// --------------------------------------------------------------- gallery

export interface GalleryPage {
  items: MediaItem[]
  nextCursor: string | null
  total: number
}

/** The user's own pictures that runs were given, newest first — what the
 *  Recent uploads strip under every image input lists. `url` is the kept
 *  file at full size, `thumbUrl` its 512px WebP. */
export interface RecentUploads {
  items: { name: string; url: string; thumbUrl: string; usedAt: string }[]
}

/** One of the user's own uploads, as the Gallery's Uploads section lists it. */
export interface UploadItem {
  name: string
  url: string
  thumbUrl: string
  usedAt: string
  width: number
  height: number
  bytes: number
  /** How many generated files' recipes name it, so how many lose their
   *  start image under "Load these settings" if it is deleted. */
  uses: number
}

/** The Gallery's sort order. */
export type GalleryOrder = 'newest' | 'oldest'

/** A recipe as recipes.py stores it: the tab it came from, the seed the
 *  picture actually ran on, and `[[label, value], ...]` in that tab's own
 *  control order. Positional, and it has to be — a LoRA stack is eight
 *  controls all labelled "Weight". */
export interface StoredRecipe {
  tab: string
  tab_label: string
  tab_id: string
  seed: number | null
  fields: [string, unknown][]
  at?: number
}

// --------------------------------------------------------------- client

export interface ApiClient {
  getSession(): Promise<Session>
  getSchemas(): Promise<TabSchema[]>
  getCatalogue(): Promise<Catalogue>
  getAppCatalog(): Promise<AppCatalog>
  getShowcase(): Promise<Showcase | null>
  /** One page of the listing. `kind` narrows it: 'image' lists stills
   *  only, which is what the reuse strip under an upload field wants — a
   *  page of the whole listing taken on a video tab is mostly clips, and
   *  an image input cannot take one. Both kinds are the gallery's filter. */
  getGallery(
    cursor: string | null,
    kind?: MediaKind,
    liked?: boolean,
    /** `q` keeps files whose prompt or path holds it; `order` turns the
     *  listing round. Both apply to the whole listing, before paging. */
    extra?: { q?: string; order?: GalleryOrder },
  ): Promise<GalleryPage>
  /** The Recent uploads strip's list. Not gated on the Gallery feature. */
  getRecentUploads(): Promise<RecentUploads>
  /** Every upload still kept, for the Gallery's Uploads section. */
  getAllUploads(): Promise<{ items: UploadItem[] }>
  /** Delete uploads for good, off the strip and off the disk. */
  deleteUploads(names: string[]): Promise<{ deleted: number; failed: string[] }>
  deleteMedia(id: string): Promise<void>
  /** `preset`: the preset dropdown's name at the click, filed with the
   *  run's recipe so loading it later names that preset again. `next`
   *  puts the job ahead of everything waiting in its lane. */
  submit(
    schema: TabSchema,
    values: SubmitValues,
    preset?: string,
    next?: boolean,
  ): Promise<SubmitResult>
  cancel(jobId: string): Promise<void>
  /** Reorder a waiting job within its lane's line. `message` is empty when
   *  the job was already there, and starts with ⚠️ when it was refused. */
  moveJob(jobId: string, target: JobMove): Promise<{ message: string; queue: QueueSnapshot }>
  clearFinished(): Promise<void>
  /** Hold every waiting job; jobs queued after it still run. */
  freezeQueue(): Promise<{ message: string; queue: QueueSnapshot }>
  /** Release every held job, behind the ones still waiting. */
  unfreezeQueue(): Promise<{ message: string; queue: QueueSnapshot }>
  getQueue(): Promise<QueueSnapshot>
  /** Delete a selection in one request. Partial success is normal — the
   *  ids that would not go come back in `failed`. */
  deleteMediaMany(ids: string[]): Promise<{ deleted: number; failed: string[] }>
  /** Heart or un-heart files. `failed` names the ids that are not files. */
  likeMedia(ids: string[], liked: boolean): Promise<{ changed: number; failed: string[] }>
  /** One run's latest yield, over plain HTTP. The `display` stream event's
   *  twin, and the half of the polling fallback that carries images —
   *  `getQueue` carries statuses and no media at all.
   *
   *  Naming a `job` asks for that run in particular. Without one the answer
   *  is about whichever run the tab should be showing, which is the wrong
   *  run for collecting the last picture of the one before it. */
  getDisplay(
    tab: string,
    job?: string,
  ): Promise<{ job: string | null; revision: number; result: DisplayResult }>
  getPresets(tab: string): Promise<PresetList>
  /** A preset name or a stored recipe -> the values it is safe to write
   *  into this tab. Server-side, because guarding a value means knowing
   *  which model and LoRA ids this tab's feature offers, and turning the
   *  stored blob into form values is tabschema's job. */
  applyPreset(tabKey: string, preset: string): Promise<Record<string, unknown>>
  /** `preset` is the preset that run started from and its values now, or
   *  null for a run on none — or one since taken off offer. */
  applyRecipe(tabKey: string, pathId: string): Promise<{
    values: Record<string, unknown>
    preset: { name: string; values: Record<string, unknown> } | null
  }>
  /** Ember Lite's form, ready to refine one Gallery picture: the picture
   *  as the start image, with the refine tick's prompt, seed and denoise.
   *  `preset` is always null — the refine runs on none. */
  applyRefine(tabKey: string, pathId: string): Promise<{
    values: Record<string, unknown>
    preset: null
  }>
  /** A decoded settings token, guarded by the pod. `notes` names every
   *  value that could not go in and every number that was clamped. */
  applyToken(
    tabKey: string,
    token: Record<string, unknown>,
  ): Promise<{ values: Record<string, unknown>; notes: string[] }>
  getPrompts(query: PromptQuery): Promise<PromptPage>
  /** One library card's settings token, fetched when Use or Copy is pressed. */
  getPromptToken(id: string): Promise<string>
  /** The tabs Random generate is offered for, and its Prompts ceiling. */
  getRandomTabs(): Promise<{ tabs: RandomTab[]; max: number }>
  /** 🎲 Random generate: picks entries from the whole library (under the
   *  filters) on the server and queues each as a job. */
  randomGenerate(request: RandomRequest): Promise<RandomResult>
  getRecipe(pathId: string): Promise<{ recipe: StoredRecipe | null; canLoad?: boolean }>
  getAutoPromptConfig(tabKey: string): Promise<AutoPromptConfig>
  /** Begin writing a prompt for this tab. Answers at once; the writing
   *  happens on the server and is followed with `getAutoPrompt`. */
  startAutoPrompt(
    schema: TabSchema,
    values: SubmitValues,
    request: AutoPromptRequest,
  ): Promise<AutoPromptTask>
  /** Everything the model would be sent, as one text to copy into some other
   *  chat LLM. Nothing is called. */
  getAutoPromptText(schema: TabSchema, values: SubmitValues, idea: string): Promise<string>
  getAutoPrompt(tabKey: string, taskId: string): Promise<AutoPromptTask>
  cancelAutoPrompt(tabKey: string, taskId: string): Promise<AutoPromptTask>
  /** One SSE connection for the whole app. Returns an unsubscribe. */
  subscribe(onEvent: (event: StreamEvent) => void): () => void
  // ── 🎭 Face LoRA (licences granting `face_lora` only) ──
  getFaceLora(): Promise<FaceLoraState>
  getFaceLoraPhotos(run: string): Promise<string[]>
  addFaceLoraPhoto(run: string, file: Blob, name: string): Promise<void>
  removeFaceLoraPhoto(run: string, name: string): Promise<void>
  /** `consent`: back up each checkpoint and publish the finished LoRA, unattended. */
  trainFaceLora(name: string, options: FaceLoraOptions, consent: boolean): Promise<{ jobId: string; place: number }>
  /** Publish to this pod's own licence, in the background — follow it in
   *  `getFaceLora().publish`. */
  publishFaceLora(request: FaceLoraPublish): Promise<void>
  /** Fetch a backed-up checkpoint, install it as its run's LoRA and publish
   *  it, in the publish slot — follow it in `getFaceLora().publish`. */
  recoverFaceLora(request: FaceLoraRecover): Promise<void>
  // ── 🎬 Studio ──
  listStudioProjects(): Promise<StudioProjectSummary[]>
  createStudioProject(body: { name?: string; clips?: StudioPiece[] }): Promise<StudioProject>
  /** The project, with what the timeline needs about each of its videos. */
  getStudioProject(
    id: string,
  ): Promise<{ project: StudioProject; sources: Record<string, StudioSource> }>
  saveStudioProject(
    id: string,
    body: { name?: string; clips?: StudioPiece[] },
  ): Promise<StudioProject>
  deleteStudioProject(id: string): Promise<void>
  getStudioSources(ids: string[]): Promise<Record<string, StudioSource>>
  /** Returns at once; follow it with `getStudioExport`. */
  exportStudioProject(id: string): Promise<StudioExport>
  getStudioExport(): Promise<StudioExport>
  cancelStudioExport(): Promise<StudioExport>
  // ── 📤 Pic drop (admin licences only) ──
  getPicdrop(): Promise<PicdropStatus>
  /** Resolves once its server and tunnel are up — a few seconds. */
  startPicdrop(): Promise<PicdropStatus>
  stopPicdrop(): Promise<PicdropStatus>
  // ── 👥 Guest link (the owner's side only) ──
  getGuestLink(): Promise<GuestLinkStatus>
  /** Resolves once its server and tunnel are up — a few seconds. */
  startGuestLink(): Promise<GuestLinkStatus>
  stopGuestLink(): Promise<GuestLinkStatus>
}

/** The trainer's settings, as ember/trainer/run.py DEFAULTS has them. */
export interface FaceLoraOptions {
  trigger: string
  caption: string
  steps: number
  rank: number
  learning_rate: number
  resolution: number
  save_every: number
  blocks_to_swap: number
}

export interface FaceLoraProgress {
  done: number
  total: number
  elapsed: number | null
  eta: number | null
  seconds_per_it: number | null
}

/** One run's state.json. */
export interface FaceLoraRun {
  name: string
  options: FaceLoraOptions
  phase: string
  status: 'running' | 'done' | 'failed' | 'stopped'
  error: string | null
  started_at: number
  finished_at: number | null
  progress: FaceLoraProgress | null
  loss: number | null
  phases: Record<string, number>
  checkpoints: string[]
  lora_file: string | null
  log_tail: string[]
  images?: number
  /** Trained with the consent tick: checkpoints backed up, LoRA auto-published. */
  auto_publish?: boolean
  backups?: Record<string, FaceLoraBackup>
}

/** One checkpoint's backup to the licence (ember/trainer/backup.py). */
export interface FaceLoraBackup {
  status: 'queued' | 'sending' | 'retrying' | 'done' | 'failed'
  sent: number
  total: number
  note: string | null
}

/** One run's checkpoints backed up on the licence server. */
export interface FaceLoraBackedUpRun {
  name: string
  trigger: string
  published: boolean
  checkpoints: { file: string; step: number; size: number; uploaded_at: string }[]
}

export interface FaceLoraRecover {
  name: string
  checkpoint: string
  trigger: string
  consent: boolean
}

export interface FaceLoraPublishState {
  status: 'idle' | 'running' | 'done' | 'failed'
  step: string | null
  sent: number
  total: number
  done: string[]
  error: string | null
  lora: string | null
}

/** One Face LoRA this licence has, as the licence server has it. */
export interface FaceLoraPublished {
  id: string
  name: string
  file: string
  trigger: string
  size: number | null
  created_at: string | null
}

export interface FaceLoraState {
  active: FaceLoraRun | null
  busy: boolean
  job: string | null
  runs: FaceLoraRun[]
  /** Trained files on this pod, and the run each one came from. */
  loras: { file: string; name: string }[]
  publish: FaceLoraPublishState
  published: {
    loras: FaceLoraPublished[]
    error: string | null
    loaded: boolean
  }
  backedUp: {
    runs: FaceLoraBackedUpRun[]
    error: string | null
    loaded: boolean
  }
  consentText: string
  /** Free bytes on the volume, and what a run needs of it now. */
  space: { free: number | null; need: number }
  defaults: FaceLoraOptions
  phases: string[]
  now: number
}

export interface FaceLoraPublish {
  lora: string
  trigger: string
  consent: boolean
}
