import type { ThreadMessageLike } from '@assistant-ui/react'
import { chatRequest } from './chat-remote.ts'

export type ChatConfig = {
  modelId: string
  irProviderId?: string
  apiModelId?: string
  contextIR?: boolean
  refreshMediaUnderstanding?: boolean
  modeId: string
  ratio: string
  resolution: string
  duration: number
  width: number
  height: number
  n?: number
  outputFormat?: string
  negativePrompt?: string
  parameters?: Record<string, unknown>
  promptOverride?: string
  extraMetadata?: Record<string, string>
}
export type TaskMeta = {
  version?: number
  outputs?: { id: string; type: string; url: string; filename: string; width?: number | null; height?: number | null }[]
  taskId?: string
  status?: string
  stage?: string
  progress?: number | null
  videoUrl?: string
  error?: string
  createdAt?: string
  updatedAt?: string
  startedAt?: string
  finishedAt?: string
  modelName?: string
  userMessageId?: string
  requestConfig?: ChatConfig
  cancelRequested?: boolean
  submissionStartedAt?: number
  cancelRequestedVersion?: number
  syncError?: string
  recoveryParentId?: string
  legacy?: boolean
}
export type ChatMessage = Omit<ThreadMessageLike, 'id' | 'createdAt' | 'content'> & {
  id: string
  threadId: string
  createdAt: string
  content: any[]
  metadata: { custom: TaskMeta; [key: string]: any }
}
export type ChatThread = {
  id: string
  title: string
  status: 'regular' | 'archived'
  createdAt: string
  updatedAt: string
  messageIds: string[]
  deleted?: boolean
}
type StoredMessage = ChatMessage & { key: string }
export type ChatState = { loaded: boolean; threads: ChatThread[]; messages: Record<string, ChatMessage[]>; error?: string }
const PREFIX = 'media-gateway:assistant-threads:'
const messageKey = (threadId: string, id: string) => `${threadId}:${id}`
const finished = (value?: string) => ['completed', 'failed', 'cancelled'].includes(value || '')
const request = <T>(req: IDBRequest<T>) =>
  new Promise<T>((resolve, reject) => {
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
const committed = (tx: IDBTransaction) =>
  new Promise<void>((resolve, reject) => {
    tx.oncomplete = () => resolve()
    tx.onabort = () => reject(tx.error || new Error('会话保存事务已中止'))
    tx.onerror = () => reject(tx.error)
  })

// Each user/response pair is committed in ONE IndexedDB transaction before any API call.
// Task updates read and patch one (threadId, messageId), never a visible-thread snapshot.
export class ChatStore {
  private db?: IDBDatabase
  private opening?: Promise<void>
  private listeners = new Set<() => void>()
  private state: ChatState = { loaded: false, threads: [], messages: {} }
  private readonly remoteMode: boolean
  private remoteQueue: Promise<void> = Promise.resolve()
  private remoteWrites = 0
  private syncTimer?: ReturnType<typeof setInterval>
  private visibilityHandler?: () => void
  private lastRemoteSignature = ''
  private nextRead = 0
  private lastAppliedRead = 0
  constructor(
    private readonly databaseName = 'media-gateway-chat-v2',
    options: { remote?: boolean } = {},
  ) {
    this.remoteMode = Boolean(options.remote)
  }
  getSnapshot = () => this.state
  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }
  private publish(threads: ChatThread[], messages: Record<string, ChatMessage[]>) {
    this.state = { loaded: true, threads: threads.filter((t) => !t.deleted).sort((a, b) => b.updatedAt.localeCompare(a.updatedAt)), messages }
    this.listeners.forEach((listener) => listener())
  }
  async open(legacy?: Pick<Storage, 'length' | 'key' | 'getItem'>) {
    if (this.remoteMode) {
      if (!this.opening)
        this.opening = this.initializeRemote().catch((error) => {
          this.state = { ...this.state, error: `共享会话无法加载：${error instanceof Error ? error.message : String(error)}` }
          this.listeners.forEach((listener) => listener())
          this.opening = undefined
          throw error
        })
      return this.opening
    }
    if (!this.opening)
      this.opening = this.initialize(legacy).catch((error) => {
        this.state = { ...this.state, error: `会话数据库无法打开：${error instanceof Error ? error.message : String(error)}` }
        this.listeners.forEach((listener) => listener())
        this.opening = undefined
        throw error
      })
    return this.opening
  }
  private async initializeRemote() {
    await this.reload(true)
  }
  private async initialize(legacy?: Pick<Storage, 'length' | 'key' | 'getItem'>) {
    const opening = indexedDB.open(this.databaseName, 1)
    opening.onupgradeneeded = () => {
      const db = opening.result
      db.createObjectStore('threads', { keyPath: 'id' })
      const messages = db.createObjectStore('messages', { keyPath: 'key' })
      messages.createIndex('threadId', 'threadId')
      db.createObjectStore('meta')
    }
    this.db = await request(opening)
    if (legacy) await this.migrate(legacy)
    await this.repairLegacyStatuses()
    await this.reload()
  }
  private async migrate(legacy: Pick<Storage, 'length' | 'key' | 'getItem'>) {
    const check = this.db!.transaction('meta', 'readonly')
    if (await request(check.objectStore('meta').get('legacy-migrated'))) return
    const raw: Record<string, string> = {}
    for (let index = 0; index < legacy.length; index++) {
      const key = legacy.key(index)
      if (key?.startsWith(PREFIX)) raw[key] = legacy.getItem(key) || ''
    }
    const parsed = importLegacy(raw)
    const tx = this.db!.transaction(['threads', 'messages', 'meta'], 'readwrite')
    const done = committed(tx)
    for (const thread of parsed.threads) tx.objectStore('threads').put(thread)
    for (const message of parsed.messages) tx.objectStore('messages').put({ ...message, key: messageKey(message.threadId, message.id) })
    // Keep the unmodified legacy repository as a backup, including original branches.
    tx.objectStore('meta').put(raw, 'legacy-backup')
    tx.objectStore('meta').put(new Date().toISOString(), 'legacy-migrated')
    await done
  }
  private async repairLegacyStatuses() {
    const read = this.db!.transaction('meta', 'readonly')
    const [fixed, backup] = await Promise.all([
      request(read.objectStore('meta').get('legacy-status-v2')),
      request(read.objectStore('meta').get('legacy-backup')),
    ])
    if (fixed || !backup) return
    const originals = importLegacy(backup).messages.filter((message) => message.role === 'assistant' && !message.metadata.custom.taskId)
    const tx = this.db!.transaction(['messages', 'meta'], 'readwrite')
    const done = committed(tx)
    for (const original of originals) {
      const key = messageKey(original.threadId, original.id)
      const get = tx.objectStore('messages').get(key)
      get.onsuccess = () => {
        const current = get.result as StoredMessage | undefined
        if (!current?.metadata.custom.legacy || current.metadata.custom.taskId) return
        tx.objectStore('messages').put({
          ...current,
          content: original.content,
          status: original.status,
          metadata: {
            ...current.metadata,
            custom: { ...current.metadata.custom, status: original.metadata.custom.status, error: original.metadata.custom.error },
          },
        })
      }
    }
    tx.objectStore('meta').put(true, 'legacy-status-v2')
    await done
  }
  private applyRemoteState(payload: any, rawSignature?: string) {
    const signature = rawSignature ?? JSON.stringify(payload ?? {})
    if (this.state.loaded && !this.state.error && signature === this.lastRemoteSignature) return
    this.lastRemoteSignature = signature
    const threads = Array.isArray(payload?.threads) ? (payload.threads as ChatThread[]) : []
    const allMessages = Array.isArray(payload?.messages) ? (payload.messages as ChatMessage[]) : []
    const grouped: Record<string, ChatMessage[]> = {}
    for (const thread of threads) grouped[thread.id] = []
    const byKey = new Map(allMessages.map((message) => [messageKey(message.threadId, message.id), message]))
    for (const thread of threads)
      grouped[thread.id] = thread.messageIds.map((id) => byKey.get(messageKey(thread.id, id))).filter((message): message is ChatMessage => !!message)
    this.publish(threads, grouped)
  }
  private queueRemote<T>(operation: () => Promise<T>): Promise<T> {
    const run = this.remoteQueue.then(async () => {
      this.remoteWrites += 1
      try {
        return await operation()
      } finally {
        this.remoteWrites -= 1
      }
    })
    this.remoteQueue = run.then(
      () => undefined,
      () => undefined,
    )
    return run
  }
  startSync(intervalMs = 3000) {
    if (!this.remoteMode || this.syncTimer) return
    this.syncTimer = setInterval(() => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return
      if (this.remoteWrites === 0) void this.reload().catch(() => undefined)
    }, intervalMs)
    if (typeof document !== 'undefined' && !this.visibilityHandler) {
      this.visibilityHandler = () => {
        if (document.visibilityState === 'visible' && this.remoteWrites === 0) void this.reload().catch(() => undefined)
      }
      document.addEventListener('visibilitychange', this.visibilityHandler)
    }
  }
  private async reloadRemote(force: boolean) {
    if (this.remoteWrites > 0 && !force) return
    // A background GET can finish after a write and its forced refresh.
    // Compare completed reads so slow connections still publish progress.
    const read = ++this.nextRead
    try {
      const { payload, text } = await chatRequest('/admin/chat/state')
      if (read <= this.lastAppliedRead) return
      this.lastAppliedRead = read
      this.applyRemoteState(payload, text)
    } catch (error) {
      if (read < this.lastAppliedRead) return
      this.lastAppliedRead = read
      this.state = { ...this.state, loaded: true, error: `共享会话同步失败：${error instanceof Error ? error.message : String(error)}` }
      this.listeners.forEach((listener) => listener())
      throw error
    }
  }
  async reload(force = false) {
    if (this.remoteMode) return this.reloadRemote(force)
    const tx = this.db!.transaction(['threads', 'messages'], 'readonly')
    const [threads, rows] = await Promise.all([
      request(tx.objectStore('threads').getAll()) as Promise<ChatThread[]>,
      request(tx.objectStore('messages').getAll()) as Promise<StoredMessage[]>,
    ])
    const byKey = new Map(rows.map(({ key, ...message }) => [key, message]))
    const messages: Record<string, ChatMessage[]> = {}
    for (const thread of threads)
      messages[thread.id] = thread.messageIds.map((id) => byKey.get(messageKey(thread.id, id))).filter((m): m is ChatMessage => !!m)
    this.publish(threads, messages)
  }
  private async readThread(threadId: string) {
    const tx = this.db!.transaction(['threads', 'messages'], 'readonly')
    const [thread, rows] = await Promise.all([
      request(tx.objectStore('threads').get(threadId)) as Promise<ChatThread | undefined>,
      request(tx.objectStore('messages').index('threadId').getAll(threadId)) as Promise<StoredMessage[]>,
    ])
    if (!thread) return
    const byId = new Map(rows.map(({ key: _key, ...message }) => [message.id, message]))
    this.publish([...this.state.threads.filter((t) => t.id !== threadId), thread], {
      ...this.state.messages,
      [threadId]: thread.messageIds.map((id) => byId.get(id)).filter((m): m is ChatMessage => !!m),
    })
  }
  getMessage(threadId: string, id: string) {
    return this.state.messages[threadId]?.find((message) => message.id === id)
  }
  async appendPair(threadId: string, user: ChatMessage, assistant: ChatMessage) {
    if (this.remoteMode) {
      await this.queueRemote(async () => {
        await chatRequest(`/admin/chat/sessions/${encodeURIComponent(threadId)}/messages/pair`, {
          method: 'POST',
          body: JSON.stringify({ user, assistant }),
        })
        await this.reload(true)
      })
      return
    }
    const pair = structuredClone([user, assistant])
    const tx = this.db!.transaction(['threads', 'messages'], 'readwrite')
    const done = committed(tx)
    const existing = (await request(tx.objectStore('threads').get(threadId))) as ChatThread | undefined
    if (existing?.deleted) {
      tx.abort()
      await done
      return
    }
    if (user.threadId !== threadId || assistant.threadId !== threadId) {
      tx.abort()
      await done
      return
    }
    const title =
      user.content
        .filter((part) => part.type === 'text')
        .map((part) => part.text)
        .join(' ')
        .trim()
        .slice(0, 60) || '素材生成'
    const thread: ChatThread = existing || {
      id: threadId,
      title,
      status: 'regular',
      createdAt: user.createdAt,
      updatedAt: user.createdAt,
      messageIds: [],
    }
    if (thread.messageIds.includes(user.id) || thread.messageIds.includes(assistant.id)) {
      tx.abort()
      await done
      return
    }
    thread.messageIds = [...thread.messageIds, user.id, assistant.id]
    thread.updatedAt = new Date().toISOString()
    try {
      tx.objectStore('threads').put(thread)
      tx.objectStore('messages').add({ ...pair[0], key: messageKey(threadId, user.id) })
      tx.objectStore('messages').add({ ...pair[1], key: messageKey(threadId, assistant.id) })
      await done
    } catch (error) {
      try {
        tx.abort()
      } catch {
        /* Already aborted. */
      }
      await done.catch(() => {})
      throw error
    }
    await this.readThread(threadId)
  }
  async patchMessage(threadId: string, id: string, patch: (message: ChatMessage) => ChatMessage | undefined) {
    if (this.remoteMode) {
      await this.queueRemote(async () => {
        await this.reload(true)
        const current = this.getMessage(threadId, id)
        if (!current) return
        const next = patch(structuredClone(current))
        if (!next || next.id !== id || next.threadId !== threadId) return
        await chatRequest(`/admin/chat/sessions/${encodeURIComponent(threadId)}/messages/${encodeURIComponent(id)}`, {
          method: 'PATCH',
          body: JSON.stringify({ message: next }),
        })
        await this.reload(true)
      })
      return
    }
    const tx = this.db!.transaction('messages', 'readwrite')
    const done = committed(tx)
    const row = (await request(tx.objectStore('messages').get(messageKey(threadId, id)))) as StoredMessage | undefined
    if (row) {
      const next = patch(row)
      if (next && next.id === id && next.threadId === threadId) tx.objectStore('messages').put({ ...next, key: row.key })
    }
    await done
    await this.readThread(threadId)
  }
  async updateTask(threadId: string, messageId: string, task: any) {
    return this.patchMessage(threadId, messageId, function applyTaskSnapshot(message) {
      const meta = message.metadata.custom
      if (meta.taskId && meta.taskId !== task.id) return
      // A late polling response must never roll back a terminal result/cancellation.
      // Explicit breakpoint retry of a failed task advances the server version.
      const retriedFromFailure = restartsFailedJob(meta, task)
      if (staleSnapshot(meta, task, retriedFromFailure)) return
      const { progress, error } = taskProgress(task, retriedFromFailure, meta)
      const next: TaskMeta = {
        ...meta,
        taskId: task.id,
        status: task.status,
        stage: task.stage,
        progress: typeof progress === 'number' ? progress : null,
        ...snapshotFields(message, meta, task),
        submissionStartedAt: undefined,
        cancelRequestedVersion: retriedFromFailure ? undefined : meta.cancelRequestedVersion,
        cancelRequested: retriedFromFailure ? undefined : meta.cancelRequested,
        error,
        syncError: undefined,
      }
      if (JSON.stringify(next) === JSON.stringify(meta)) return
      const text = taskStatusText(task, error)
      return {
        ...message,
        content: [{ type: 'text', text }],
        status: { type: 'complete', reason: 'stop' },
        metadata: { ...message.metadata, custom: next },
      }
    })
  }
  async updateThread(id: string, patch: Partial<Pick<ChatThread, 'title' | 'status' | 'deleted'>>) {
    if (this.remoteMode) {
      await this.queueRemote(async () => {
        await chatRequest(`/admin/chat/sessions/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(patch) })
        await this.reload(true)
      })
      return
    }
    const tx = this.db!.transaction('threads', 'readwrite')
    const done = committed(tx)
    const thread = (await request(tx.objectStore('threads').get(id))) as ChatThread | undefined
    if (thread) tx.objectStore('threads').put({ ...thread, ...patch })
    await done
    await this.readThread(id)
  }
  close() {
    if (this.syncTimer) {
      clearInterval(this.syncTimer)
      this.syncTimer = undefined
    }
    if (this.visibilityHandler && typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', this.visibilityHandler)
      this.visibilityHandler = undefined
    }
    this.lastRemoteSignature = ''
    this.lastAppliedRead = ++this.nextRead
    this.db?.close()
    this.db = undefined
    this.opening = undefined
  }
}

function taskStatusText(task: any, error: any) {
  return task.status === 'completed'
    ? '生成完成，可以直接预览或下载。'
    : task.status === 'failed'
      ? `生成任务失败：${error || '未返回具体错误。'}`
      : task.status === 'cancelled'
        ? '任务已停止。'
        : '任务已提交，正在处理。'
}

function taskProgress(task: any, retriedFromFailure: boolean, meta: Record<string, unknown> & TaskMeta) {
  const error = task.status === 'failed' ? (typeof task.error === 'string' ? task.error : task.error?.message) : undefined
  const rawProgress = task.progress === undefined ? (retriedFromFailure ? null : meta.progress) : task.progress
  const progress = rawProgress === 0 && !finished(task.status) ? null : rawProgress
  return { progress, error }
}

function restartsFailedJob(meta: Record<string, unknown> & TaskMeta, task: any) {
  return meta.status === 'failed' && typeof task.version === 'number' && (meta.version === undefined || task.version > meta.version)
}

export function importLegacy(raw: Record<string, string>) {
  const metadata = JSON.parse(raw[`${PREFIX}threads`] || '[]') as any[]
  const threads: ChatThread[] = []
  const messages: ChatMessage[] = []
  for (const [key, value] of Object.entries(raw)) {
    if (!key.startsWith(`${PREFIX}messages:`)) continue
    const id = key.slice(`${PREFIX}messages:`.length)
    const repository = JSON.parse(value)
    const items = repository.messages || []
    const oldThread = metadata.find((item) => (item.remoteId || item.id) === id)
    const ordered: ChatMessage[] = []
    const seen = new Set<string>()
    const existingIds = new Set(items.map((item: any) => item.message.id))
    for (const item of items) {
      const { old, custom, content }: { old: any; custom: TaskMeta; content: any } = legacyMessageContent(item)
      linkLegacyParent(old, items, item, custom, existingIds, seen, ordered, id)
      if (seen.has(old.id)) continue
      ordered.push({
        ...old,
        content,
        id: old.id,
        threadId: id,
        createdAt: old.createdAt || new Date().toISOString(),
        status: old.role === 'assistant' ? { type: 'complete', reason: 'stop' } : undefined,
        metadata: { ...old.metadata, custom },
      })
      seen.add(old.id)
    }
    appendLegacyThread(ordered, threads, id, oldThread, messages)
  }
  return { threads, messages }
}

// The application uses the gateway-backed store. The local IndexedDB mode is
// retained only for isolated tests and old code paths; no browser history is
// migrated into the shared store.
export const chatStore = new ChatStore('media-gateway-shared-chat', { remote: true })

function appendLegacyThread(ordered: ChatMessage[], threads: ChatThread[], id: string, oldThread: any, messages: ChatMessage[]) {
  const first = ordered[0]?.createdAt || new Date().toISOString()
  threads.push({
    id,
    title: oldThread?.title || '历史会话',
    status: oldThread?.status === 'archived' ? 'archived' : 'regular',
    createdAt: first,
    updatedAt: ordered.at(-1)?.createdAt || first,
    messageIds: ordered.map((message) => message.id),
  })
  messages.push(...ordered)
}

function linkLegacyParent(
  old: any,
  items: any,
  item: any,
  custom: TaskMeta,
  existingIds: Set<unknown>,
  seen: Set<string>,
  ordered: ChatMessage[],
  id: string,
) {
  if (old.role === 'assistant') {
    const parent = items.find((entry: any) => entry.message.id === item.parentId)?.message
    if (parent?.role === 'user') custom.userMessageId = parent.id
    if (item.parentId && !existingIds.has(item.parentId)) {
      custom.recoveryParentId = item.parentId
      custom.userMessageId = item.parentId
      // Retain the result immediately; recover its missing input separately from the server.
      if (!seen.has(item.parentId)) {
        ordered.push({
          id: item.parentId,
          threadId: id,
          role: 'user',
          createdAt: old.createdAt || new Date().toISOString(),
          content: [{ type: 'text', text: '原输入因旧版存储失败未保存，正在尝试从任务记录恢复。' }],
          metadata: { custom: { recoveryParentId: item.parentId } },
        })
        seen.add(item.parentId)
      }
    }
  }
}

function legacyMessageContent(item: any) {
  const old = item.message
  const custom: TaskMeta = { ...old.metadata?.custom, legacy: true }
  let content = old.content || []
  if (old.role === 'assistant' && !custom.status) {
    custom.status = legacyTaskStatus(old.status?.reason, custom)
    if (custom.status === 'failed') {
      const detail = old.status?.error
      custom.error = typeof detail === 'string' ? detail : detail?.message || '旧版任务创建失败，未返回任务 ID。'
      if (!content.length) content = [{ type: 'text', text: `任务创建失败：${custom.error}` }]
    }
  }
  return { old, custom, content }
}

function snapshotFields(message: ChatMessage, meta: TaskMeta, task: any) {
  return {
    createdAt: task.created_at || meta.createdAt || message.createdAt,
    updatedAt: task.updated_at || meta.updatedAt || message.createdAt,
    startedAt: task.started_at || meta.startedAt,
    finishedAt: task.finished_at || (finished(task.status) ? meta.finishedAt : undefined),
    videoUrl: task.outputs?.find((o: any) => o.type === 'video')?.url || task.video_url || meta.videoUrl,
    outputs: task.outputs || meta.outputs,
    version: task.version ?? meta.version,
  }
}

function staleSnapshot(meta: TaskMeta, task: any, retried: boolean) {
  if (!meta.legacy && !retried && finished(meta.status) && meta.status !== task.status) return true
  return Boolean(task.version && meta.version && task.version < meta.version)
}

function legacyTaskStatus(reason: string | undefined, custom: TaskMeta) {
  if (reason === 'error') return 'failed'
  if (reason === 'cancelled') return 'cancelled'
  return custom.taskId ? 'in_progress' : 'unknown'
}
