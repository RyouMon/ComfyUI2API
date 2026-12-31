export type ResultOutput = { id: string; type: string; url: string; filename?: string }

export type RenderUpscale = (output: ResultOutput, sourceTaskId?: string, sourceModelId?: string) => import('react').ReactNode

export function isAlreadyUpscaled(detail: any): boolean {
  const action = detail?.input?.metadata?.action || detail?.normalized?.metadata?.action
  const resolution = detail?.final_fields?.resolution || detail?.input?.resolution || detail?.normalized?.resolution
  const native = detail?.normalized?.parameters?.tela_upscale ?? detail?.input?.parameters?.tela_upscale
  if (native) return native !== 'off'
  return action === 'upscale_2k' || action === 'tela_upscale' || String(resolution || '').toUpperCase() === '2K'
}

export type LogPreview = { type: 'image' | 'video' | 'audio'; url: string | null; count: number }

export type LogRow = {
  id: string
  task_id: string | null
  model_id: string
  mode: string
  status: string
  created_at: string
  error_message: string | null
  task: { status: string; error?: { message: string } } | null
  preview: LogPreview | null
}

// A rejected request may have no task. Route by log ID while retaining task links from chat.
export const requestPrefix = 'request:'

export const pageSize = 50

export const batchLimit = 500

export type TaskEvent = {
  at: string
  status?: string
  stage?: string
  progress?: number
  detail?: string | null
}

export type StageArtifactKind = 'input' | 'understanding' | 'ir' | 'workflow' | 'submit' | 'generating' | 'saving' | 'result'

export type TimelineItem = {
  event: TaskEvent
  stageKey: string
  title: string
  durationLabel?: string
  active: boolean
  failed: boolean
  terminal: boolean
  artifactKind?: StageArtifactKind
}

export type BuildTimelineOptions = {
  taskStatus?: string
  completedAt?: string
  updatedAt?: string
  createdAt?: string
  startedAt?: string
  now?: number
}

const TERMINAL_STATUSES = new Set(['completed', 'failed', 'cancelled'])

const STAGE_NAMES: Record<string, string> = {
  creating: '创建任务',
  accepted: '已接收',
  queued: '排队中',
  preparing_inputs: '准备素材',
  understanding_media: '理解素材',
  writing_prompt: '编写提示词',
  uploading: '上传素材',
  preparing_workflow: '构建工作流',
  building_workflow: '构建工作流',
  waiting_for_backend: '提交 ComfyUI',
  submitting: '提交 ComfyUI',
  submission_unknown: '核对上游接收结果',
  generating: 'ComfyUI 生成中',
  polling: 'ComfyUI 生成中',
  saving_outputs: '保存产物',
  downloading: '保存结果',
  cancelling: '正在停止',
  completed: '已完成',
  failed: '失败',
  cancelled: '已停止',
}

export function parseTimeMs(value?: string): number | undefined {
  if (!value) return undefined
  const ms = Date.parse(value)
  return Number.isFinite(ms) ? ms : undefined
}

export function formatDateTime(value?: string): string {
  const ms = parseTimeMs(value)
  return ms === undefined ? '—' : new Date(ms).toLocaleString()
}

export function formatStepDuration(milliseconds: number, live = false): string {
  const safe = Math.max(0, milliseconds)
  if (!live && safe < 1000) return safe < 0.5 ? '< 1ms' : `${Math.round(safe)}ms`
  if (safe < 60_000) {
    if (live) return `${Math.floor(safe / 1000)}秒`
    const tenths = Math.round(safe / 100) / 10
    if (tenths < 60) return `${tenths.toFixed(1).replace(/\.0$/, '')}秒`
  }
  const totalSeconds = live ? Math.floor(safe / 1000) : Math.round(safe / 1000)
  const hours = Math.floor(totalSeconds / 3600)
  const minutes = Math.floor((totalSeconds % 3600) / 60)
  const seconds = totalSeconds % 60
  if (hours > 0) return `${hours}小时 ${minutes.toString().padStart(2, '0')}分 ${seconds.toString().padStart(2, '0')}秒`
  return `${minutes}分 ${seconds.toString().padStart(2, '0')}秒`
}

function normalizeStageKey(event: TaskEvent): string {
  if (TERMINAL_STATUSES.has(event.status || '')) return `terminal:${event.status}`
  return event.stage || 'queued'
}

function mergeConsecutiveStages(events: TaskEvent[]): TaskEvent[] {
  const merged: TaskEvent[] = []
  for (const event of events) {
    const key = normalizeStageKey(event)
    const prev = merged[merged.length - 1]
    if (prev && !key.startsWith('terminal:') && normalizeStageKey(prev) === key) {
      merged[merged.length - 1] = {
        ...prev,
        status: event.status ?? prev.status,
        progress: event.progress ?? prev.progress,
        detail: event.detail || prev.detail,
      }
    } else {
      merged.push(event)
    }
  }
  return merged
}

function resolveStageTitle(event: TaskEvent, seenPreparingInputs: boolean): string {
  const status = event.status || ''
  if (TERMINAL_STATUSES.has(status)) {
    const base = STAGE_NAMES[status] || status
    if (status === 'failed' && event.stage && event.stage !== 'finished' && event.stage !== 'queued') {
      const where = STAGE_NAMES[event.stage] || event.stage
      return `${base}（${where}）`
    }
    return base
  }
  const stage = event.stage || 'queued'
  if (stage === 'preparing_inputs' && seenPreparingInputs) return '上传素材'
  return STAGE_NAMES[stage] || stage
}

function artifactForStage(stage: string, isTerminal: boolean, seenPreparingInputs: boolean): StageArtifactKind | undefined {
  if (isTerminal) return 'result'
  if (stage === 'preparing_inputs') return seenPreparingInputs ? undefined : 'input'
  const map: Record<string, StageArtifactKind> = {
    understanding_media: 'understanding',
    writing_prompt: 'ir',
    preparing_workflow: 'workflow',
    building_workflow: 'workflow',
    waiting_for_backend: 'submit',
    submitting: 'submit',
    submission_unknown: 'submit',
    generating: 'generating',
    polling: 'generating',
    saving_outputs: 'saving',
    downloading: 'saving',
  }
  return map[stage]
}

function assignLatestRunArtifacts(items: TimelineItem[]): void {
  let latestRunStart = 0
  for (let i = 0; i < items.length - 1; i++) {
    if (items[i].terminal) latestRunStart = i + 1
  }
  for (let i = 0; i < latestRunStart; i++) items[i].artifactKind = undefined
  const latestSlice = items.slice(latestRunStart)
  // A restored job can start at submission or generation. Preserve that stage's own details.
  if (latestSlice.length > 0 && !latestSlice[0].artifactKind && !latestSlice.some((item) => item.artifactKind === 'input')) {
    latestSlice[0].artifactKind = 'input'
  }
}

export function buildEventTimeline(events: TaskEvent[], options: BuildTimelineOptions = {}): TimelineItem[] {
  const merged = mergeConsecutiveStages(events)
  const taskEnded = TERMINAL_STATUSES.has(options.taskStatus || '')
  let runStartMs: number | undefined
  let seenPreparingInputs = false

  const items = merged.map((event, index) => {
    const atMs = parseTimeMs(event.at)
    if (runStartMs === undefined && atMs !== undefined) runStartMs = atMs
    const isTerminal = TERMINAL_STATUSES.has(event.status || '')
    const stage = event.stage || 'queued'
    const title = resolveStageTitle(event, seenPreparingInputs)
    const artifactKind = artifactForStage(stage, isTerminal, seenPreparingInputs)
    if (!isTerminal && stage === 'preparing_inputs') seenPreparingInputs = true

    if (isTerminal) {
      const durationLabel = atMs !== undefined && runStartMs !== undefined ? `总耗时 ${formatStepDuration(atMs - runStartMs)}` : undefined
      runStartMs = undefined
      seenPreparingInputs = false
      return {
        event,
        stageKey: stage,
        title,
        durationLabel,
        active: false,
        failed: event.status === 'failed' || Boolean(event.detail),
        terminal: true,
        artifactKind,
      }
    }
    const nextMs = index + 1 < merged.length ? parseTimeMs(merged[index + 1].at) : undefined
    return buildNonTerminalItem({ event, stage, title, artifactKind, atMs, nextMs, taskEnded, options })
  })

  assignLatestRunArtifacts(items)
  return items
}

type NonTerminalBuildArgs = {
  event: TaskEvent
  stage: string
  title: string
  artifactKind: StageArtifactKind | undefined
  atMs: number | undefined
  nextMs: number | undefined
  taskEnded: boolean
  options: BuildTimelineOptions
}

function buildNonTerminalItem({ event, stage, title, artifactKind, atMs, nextMs, taskEnded, options }: NonTerminalBuildArgs): TimelineItem {
  const failed = event.status === 'failed' || Boolean(event.detail)
  if (atMs !== undefined && nextMs !== undefined) {
    return {
      event,
      stageKey: stage,
      title,
      durationLabel: `耗时 ${formatStepDuration(nextMs - atMs)}`,
      active: false,
      failed,
      terminal: false,
      artifactKind,
    }
  }
  if (!taskEnded) {
    const durationLabel = atMs !== undefined && options.now !== undefined ? `已耗时 ${formatStepDuration(options.now - atMs, true)}` : undefined
    return { event, stageKey: stage, title, durationLabel, active: true, failed, terminal: false, artifactKind }
  }
  const endMs = parseTimeMs(options.completedAt || options.updatedAt)
  const durationLabel = atMs !== undefined && endMs !== undefined ? `耗时 ${formatStepDuration(endMs - atMs)}` : undefined
  return { event, stageKey: stage, title, durationLabel, active: false, failed, terminal: false, artifactKind }
}

function latestRunBounds(events: TaskEvent[] | undefined): { startMs?: number; endMs?: number } {
  if (!events?.length) return {}
  let startIndex = 0
  for (let i = 0; i < events.length - 1; i++) {
    if (TERMINAL_STATUSES.has(events[i].status || '')) startIndex = i + 1
  }
  const first = events[startIndex]
  const last = events[events.length - 1]
  return {
    startMs: parseTimeMs(first?.at),
    endMs: TERMINAL_STATUSES.has(last?.status || '') ? parseTimeMs(last.at) : undefined,
  }
}

export function computeTaskTotalDuration(events: TaskEvent[] | undefined, options: BuildTimelineOptions = {}): string {
  const { startMs, endMs } = latestRunBounds(events)
  const resolvedStart = startMs ?? parseTimeMs(options.startedAt || options.createdAt)
  if (resolvedStart === undefined) return '—'
  if (TERMINAL_STATUSES.has(options.taskStatus || '')) {
    const resolvedEnd = endMs ?? parseTimeMs(options.completedAt || options.updatedAt)
    return resolvedEnd === undefined ? '—' : formatStepDuration(resolvedEnd - resolvedStart)
  }
  return options.now === undefined ? '—' : `已耗时 ${formatStepDuration(options.now - resolvedStart, true)}`
}
