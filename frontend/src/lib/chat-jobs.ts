import { api, terminal, type GenerationModel } from './api.ts'
import { chatStore, type ChatMessage, type ChatStore } from './chat-store.ts'
import { legacySubmission } from './request-restore.ts'
import { generationBody } from './chat-generation.ts'

const DEFAULT_REMOTE_TAKEOVER_MS = 10_000
const DEFAULT_POLL_INTERVAL_MS = 2_000
const LOCAL_CLAIM_TTL_MS = 5 * 60_000

export type ChatJobsOptions = {
  store?: ChatStore
  now?: () => number
  remoteTakeoverMs?: number
  pollIntervalMs?: number
}

// This coordinator belongs to the application, not to a route or a selected chat.
// Component unmount, history navigation and polling errors NEVER call cancellation.
export class ChatJobs {
  private started = false
  private inFlight = new Map<string, Promise<void>>()
  private localSubmissions = new Map<string, number>()
  private remoteUnsubmittedSeenAt = new Map<string, number>()
  private models: GenerationModel[] = []
  private maxBytes = 100 * 1024 * 1024
  private timer?: ReturnType<typeof setTimeout>
  private unsubscribeStore?: () => void
  private wakeHandler?: () => void
  private visibilityHandler?: () => void
  private readonly store: ChatStore
  private readonly now: () => number
  private readonly remoteTakeoverMs: number
  private readonly pollIntervalMs: number

  constructor(options: ChatJobsOptions = {}) {
    this.store = options.store ?? chatStore
    this.now = options.now ?? Date.now
    this.remoteTakeoverMs = options.remoteTakeoverMs ?? DEFAULT_REMOTE_TAKEOVER_MS
    this.pollIntervalMs = options.pollIntervalMs ?? DEFAULT_POLL_INTERVAL_MS
  }

  configure(models: GenerationModel[], maxBytes: number) {
    this.models = models
    this.maxBytes = maxBytes
  }

  claimLocalSubmission(threadId: string, messageId: string) {
    const key = `${threadId}:${messageId}`
    this.localSubmissions.set(key, this.now())
    this.remoteUnsubmittedSeenAt.delete(key)
  }

  releaseLocalSubmission(threadId: string, messageId: string) {
    const key = `${threadId}:${messageId}`
    this.localSubmissions.delete(key)
  }

  private pendingMessages(): ChatMessage[] {
    const state = this.store.getSnapshot()
    if (!state.loaded) return []
    const items: ChatMessage[] = []
    for (const message of Object.values(state.messages).flat()) {
      if (message.role !== 'assistant') continue
      const meta = message.metadata.custom
      if (!meta.taskId && (!meta.requestConfig || terminal(meta.status))) continue
      if (meta.taskId && terminal(meta.status) && !meta.recoveryParentId && !meta.legacy) continue
      items.push(message)
    }
    return items
  }

  private pruneSubmissionTracking(pending: ChatMessage[]) {
    const activeUnsubmitted = new Set<string>()
    for (const message of pending) {
      if (!message.metadata.custom.taskId) activeUnsubmitted.add(`${message.threadId}:${message.id}`)
    }
    const now = this.now()
    for (const [key, claimedAt] of this.localSubmissions) {
      if (this.inFlight.has(key) || activeUnsubmitted.has(key)) continue
      this.expireClaim(key, now, claimedAt)
    }
    for (const key of this.remoteUnsubmittedSeenAt.keys()) {
      if (!activeUnsubmitted.has(key) && !this.inFlight.has(key)) {
        this.remoteUnsubmittedSeenAt.delete(key)
      }
    }
  }

  private expireClaim(key: string, now: number, claimedAt: number) {
    const separator = key.indexOf(':')
    const threadId = separator >= 0 ? key.slice(0, separator) : ''
    const messageId = separator >= 0 ? key.slice(separator + 1) : ''
    const current = threadId && messageId ? this.store.getMessage(threadId, messageId) : undefined
    if (current && (current.metadata.custom.taskId || terminal(current.metadata.custom.status))) {
      this.localSubmissions.delete(key)
    } else if (!current && now - claimedAt > LOCAL_CLAIM_TTL_MS) {
      this.localSubmissions.delete(key)
    }
  }

  private schedule() {
    if (this.timer) {
      clearTimeout(this.timer)
      this.timer = undefined
    }
    if (!this.started) return
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return
    if (this.pendingMessages().length === 0 && this.inFlight.size === 0) return
    this.timer = setTimeout(() => {
      this.timer = undefined
      void this.tick()
    }, this.pollIntervalMs)
  }

  start() {
    if (this.started) {
      void this.tick()
      return
    }
    this.started = true
    this.wakeHandler = () => {
      void this.tick()
    }
    this.visibilityHandler = () => {
      if (document.visibilityState === 'visible') void this.tick()
      else if (this.timer) {
        clearTimeout(this.timer)
        this.timer = undefined
      }
    }
    this.unsubscribeStore = this.store.subscribe(() => {
      if (this.pendingMessages().length > 0 && !this.timer) this.schedule()
    })
    if (typeof window !== 'undefined') {
      window.addEventListener('online', this.wakeHandler)
      window.addEventListener('focus', this.wakeHandler)
    }
    if (typeof document !== 'undefined') document.addEventListener('visibilitychange', this.visibilityHandler)
    void this.tick()
  }

  stopAll() {
    this.started = false
    if (this.timer) {
      clearTimeout(this.timer)
      this.timer = undefined
    }
    this.unsubscribeStore?.()
    this.unsubscribeStore = undefined
    if (this.wakeHandler && typeof window !== 'undefined') {
      window.removeEventListener('online', this.wakeHandler)
      window.removeEventListener('focus', this.wakeHandler)
      this.wakeHandler = undefined
    }
    if (this.visibilityHandler && typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', this.visibilityHandler)
      this.visibilityHandler = undefined
    }
    this.inFlight.clear()
    this.localSubmissions.clear()
    this.remoteUnsubmittedSeenAt.clear()
  }

  private canProcess(message: ChatMessage, key: string) {
    const meta = message.metadata.custom
    if (meta.taskId) return true
    if (this.localSubmissions.has(key)) return this.models.length > 0
    // Wait for the owner to bind its accepted task before taking over.
    const seenAt = this.remoteUnsubmittedSeenAt.get(key) ?? this.now()
    this.remoteUnsubmittedSeenAt.set(key, seenAt)
    return this.now() - seenAt >= this.remoteTakeoverMs && this.models.some((m) => m.id === meta.requestConfig?.modelId && m.enabled)
  }

  async tick() {
    if (!this.started) return
    const pending = this.pendingMessages()
    this.pruneSubmissionTracking(pending)
    for (const message of pending) {
      const key = `${message.threadId}:${message.id}`
      if (this.inFlight.has(key)) continue
      if (!this.canProcess(message, key)) continue
      const job = this.process(message)
        .catch(async (error) => {
          if (!this.started) return
          await this.store
            .patchMessage(message.threadId, message.id, (current) => {
              if (terminal(current.metadata.custom.status)) return undefined
              return {
                ...current,
                metadata: {
                  ...current.metadata,
                  custom: {
                    ...current.metadata.custom,
                    syncError: `状态同步暂时失败，将自动重试：${error instanceof Error ? error.message : String(error)}`,
                  },
                },
              }
            })
            .catch(console.error)
        })
        .finally(() => {
          this.inFlight.delete(key)
          this.schedule()
        })
      this.inFlight.set(key, job)
    }
    this.schedule()
    if (this.inFlight.size) await Promise.all(Array.from(this.inFlight.values()))
  }

  private async restoreLegacy(message: ChatMessage) {
    const meta = message.metadata.custom
    if (meta.taskId && (meta.recoveryParentId || (meta.legacy && !meta.requestConfig))) {
      try {
        const restored = await legacySubmission(meta.taskId, this.models)
        if (meta.recoveryParentId)
          await this.store.patchMessage(message.threadId, meta.recoveryParentId, (user) => ({
            ...user,
            content: [{ type: 'text', text: restored.prompt }],
            attachments: restored.attachments,
            metadata: { custom: {} },
          }))
        await this.store.patchMessage(message.threadId, message.id, (current) => ({
          ...current,
          metadata: { ...current.metadata, custom: { ...current.metadata.custom, requestConfig: restored.config, recoveryParentId: undefined } },
        }))
      } catch (error) {
        console.warn('旧版任务输入恢复失败，将保留原记录', meta.taskId, error)
      }
    }
  }

  private forgetSubmission(key: string) {
    this.localSubmissions.delete(key)
    this.remoteUnsubmittedSeenAt.delete(key)
  }

  private async process(message: ChatMessage) {
    const key = `${message.threadId}:${message.id}`
    const isOwner = this.localSubmissions.has(key)
    await this.restoreLegacy(message)
    if (!message.metadata.custom.taskId && !isOwner) {
      await this.store.reload(true)
    }
    const latest = this.store.getMessage(message.threadId, message.id)
    if (!latest) return
    const meta = latest.metadata.custom
    if (terminal(meta.status) && !meta.legacy) return
    if (!meta.taskId && !(await this.submit(latest, key, isOwner))) return
    await this.syncTask(latest)
  }

  private async markSubmitting(message: ChatMessage) {
    await this.store.patchMessage(message.threadId, message.id, (current) => {
      const meta = current.metadata.custom
      if (meta.taskId || terminal(meta.status) || meta.cancelRequested || meta.submissionStartedAt !== undefined) return
      return { ...current, metadata: { ...current.metadata, custom: { ...meta, submissionStartedAt: this.now() } } }
    })
    return this.store.getMessage(message.threadId, message.id)?.metadata.custom
  }

  private async submit(message: ChatMessage, key: string, isOwner: boolean): Promise<boolean> {
    const meta = message.metadata.custom
    if (meta.cancelRequested && meta.submissionStartedAt === undefined) {
      await this.fail(message, '任务已停止，未提交生成。', 'cancelled')
      this.forgetSubmission(key)
      return false
    }
    // Let an outstanding request bind its ID. A crashed owner is recovered with the same key.
    if (!isOwner && meta.submissionStartedAt !== undefined && this.now() - meta.submissionStartedAt < 30_000) return false
    const user = this.store.getMessage(message.threadId, meta.userMessageId || '')
    let body: unknown
    try {
      if (!user || !meta.requestConfig) throw new Error('找不到原始请求，未提交生成。')
      body = generationBody(user, meta.requestConfig, this.models, this.maxBytes)
    } catch (error) {
      if (!isOwner) return false
      await this.fail(message, `任务创建失败：${error instanceof Error ? error.message : String(error)}`)
      this.localSubmissions.delete(key)
      return false
    }
    return this.submitPrepared(message, key, body)
  }

  private async submitPrepared(message: ChatMessage, key: string, body: unknown) {
    const meta = message.metadata.custom
    const latest = await this.markSubmitting(message)
    if (!latest || terminal(latest.status)) return false
    if (latest.taskId) return true
    if (latest.submissionStartedAt === undefined) return false
    const response = await this.sendGeneration(key, meta.requestConfig?.modelId, body)
    const accepted = await this.bindResponse(message, response)
    this.forgetSubmission(key)
    return accepted
  }

  private async sendGeneration(key: string, modelId: string | undefined, body: unknown) {
    let response: Response
    try {
      const endpoint =
        this.models.find((m) => m.id === modelId)?.config_json?.media_type === 'image' ? '/v1/images/generations' : '/v1/videos/generations'
      response = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key },
        body: JSON.stringify(body),
      })
    } catch {
      throw new Error('任务创建响应未收到，正在用原请求标识确认；不会重复创建任务')
    }
    if (response.status >= 500) throw new Error(`服务暂时不可用（HTTP ${response.status}）`)
    return response
  }

  private async bindResponse(message: ChatMessage, response: Response) {
    const task = await response.json().catch(() => ({}))
    if (response.ok) {
      if (!task.id) throw new Error('服务暂未返回任务 ID')
      await this.store.updateTask(message.threadId, message.id, task)
      return true
    }
    if (response.status === 409) {
      await this.store.reload(true).catch(() => undefined)
      const synced = this.store.getMessage(message.threadId, message.id)?.metadata.custom
      if (synced?.taskId) return true
      if (terminal(synced?.status)) return false
    }
    const detail = task.error || task.detail
    const error =
      typeof detail === 'string' ? detail : Array.isArray(detail) ? detail.map((item: any) => item.msg).join('；') : detail?.message || '提交失败'
    await this.fail(message, '任务创建失败：' + error)
    return false
  }

  private async syncTask(message: ChatMessage) {
    // Read the latest stop flag after asynchronous submission/recovery.
    const meta = this.store.getMessage(message.threadId, message.id)?.metadata.custom || message.metadata.custom
    if (!meta.taskId || (terminal(meta.status) && !meta.legacy)) return
    if (meta.cancelRequested && meta.status !== 'cancelling' && !terminal(meta.status)) {
      const task = await api(`/v1/tasks/${encodeURIComponent(meta.taskId)}/cancel`, { method: 'POST' })
      await this.store.updateTask(message.threadId, message.id, task)
    } else {
      const task = await api(`/v1/tasks/${encodeURIComponent(meta.taskId)}`)
      await this.store.updateTask(message.threadId, message.id, task)
    }
    await this.store.patchMessage(message.threadId, message.id, (current) =>
      current.metadata.custom.legacy
        ? { ...current, metadata: { ...current.metadata, custom: { ...current.metadata.custom, legacy: false } } }
        : undefined,
    )
  }

  private async fail(message: ChatMessage, error: string, status = 'failed') {
    await this.store.patchMessage(message.threadId, message.id, (current) => {
      const currentMeta = current.metadata.custom
      // Never clobber a message whose task was already accepted (e.g. by another tab) or already finished.
      if (currentMeta.taskId || terminal(currentMeta.status)) return undefined
      const finishedAt = new Date(this.now()).toISOString()
      return {
        ...current,
        status: { type: 'complete', reason: 'stop' },
        content: [{ type: 'text', text: error }],
        metadata: {
          ...current.metadata,
          custom: {
            ...currentMeta,
            status,
            stage: status,
            finishedAt,
            updatedAt: finishedAt,
            error: status === 'failed' ? error : undefined,
            syncError: undefined,
          },
        },
      }
    })
  }

  async stop(threadId: string, messageId: string) {
    const cancelRequestedVersion = this.store.getMessage(threadId, messageId)?.metadata.custom.version
    await this.store.patchMessage(threadId, messageId, (current) =>
      terminal(current.metadata.custom.status)
        ? undefined
        : {
            ...current,
            metadata: {
              ...current.metadata,
              custom: { ...current.metadata.custom, cancelRequested: true, cancelRequestedVersion, syncError: undefined },
            },
          },
    )
    void this.tick()
  }

  async retry(threadId: string, messageId: string, options?: { refreshMediaUnderstanding?: boolean }) {
    const message = this.store.getMessage(threadId, messageId)
    const taskId = message?.metadata.custom.taskId
    if (!taskId) throw new Error('此消息没有可断点重试的任务 ID')
    const body = options?.refreshMediaUnderstanding ? { refresh_media_understanding: true } : {}
    const task = await api(`/v1/tasks/${encodeURIComponent(taskId)}/retry`, {
      method: 'POST',
      body: JSON.stringify(body),
    })
    await this.store.updateTask(threadId, messageId, task)
    void this.tick()
    return task
  }
}

export const chatJobs = new ChatJobs()
