import type { ThreadMessageLike } from '@assistant-ui/react'

export type ChatConfig = { modelId: string; irProviderId?: string; apiModelId?: string; modeId: string; ratio: string; resolution: string; duration: number; width: number; height: number; audio: boolean; n?: number; outputFormat?: string; negativePrompt?: string }
export type TaskMeta = {
  version?: number; outputs?: {id:string;type:string;url:string;filename:string}[]; taskId?: string; status?: string; stage?: string; progress?: number; videoUrl?: string; error?: string;
  modelName?: string; userMessageId?: string; requestConfig?: ChatConfig; cancelRequested?: boolean;
  syncError?: string; recoveryParentId?: string; legacy?: boolean
}
export type ChatMessage = Omit<ThreadMessageLike, 'id' | 'createdAt' | 'content'> & {
  id: string; threadId: string; createdAt: string; content: any[];
  metadata: { custom: TaskMeta; [key: string]: any }
}
export type ChatThread = { id: string; title: string; status: 'regular' | 'archived'; createdAt: string; updatedAt: string; messageIds: string[]; deleted?: boolean }
type StoredMessage = ChatMessage & { key: string }
export type ChatState = { loaded: boolean; threads: ChatThread[]; messages: Record<string, ChatMessage[]>; error?: string }
const PREFIX = 'media-gateway:assistant-threads:'
const messageKey = (threadId: string, id: string) => `${threadId}:${id}`
const finished = (value?: string) => ['completed', 'failed', 'cancelled'].includes(value || '')
const request = <T,>(req: IDBRequest<T>) => new Promise<T>((resolve, reject) => { req.onsuccess = () => resolve(req.result); req.onerror = () => reject(req.error) })
const committed = (tx: IDBTransaction) => new Promise<void>((resolve, reject) => { tx.oncomplete = () => resolve(); tx.onabort = () => reject(tx.error || new Error('会话保存事务已中止')); tx.onerror = () => reject(tx.error) })

// Each user/response pair is committed in ONE IndexedDB transaction before any API call.
// Task updates read and patch one (threadId, messageId), never a visible-thread snapshot.
export class ChatStore {
  private db?: IDBDatabase
  private opening?: Promise<void>
  private listeners = new Set<() => void>()
  private state: ChatState = { loaded: false, threads: [], messages: {} }
  constructor(private readonly databaseName = 'media-gateway-chat-v2') {}
  getSnapshot = () => this.state
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  private publish(threads: ChatThread[], messages: Record<string, ChatMessage[]>) {
    this.state = { loaded: true, threads: threads.filter(t => !t.deleted).sort((a, b) => b.updatedAt.localeCompare(a.updatedAt)), messages }
    this.listeners.forEach(listener => listener())
  }
  async open(legacy?: Pick<Storage, 'length' | 'key' | 'getItem'>) {
    if (!this.opening) this.opening = this.initialize(legacy).catch(error => {
      this.state = { ...this.state, error: `会话数据库无法打开：${error instanceof Error ? error.message : String(error)}` }
      this.listeners.forEach(listener => listener())
      this.opening = undefined
      throw error
    })
    return this.opening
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
    const [fixed, backup] = await Promise.all([request(read.objectStore('meta').get('legacy-status-v2')), request(read.objectStore('meta').get('legacy-backup'))])
    if (fixed || !backup) return
    const originals = importLegacy(backup).messages.filter(message => message.role === 'assistant' && !message.metadata.custom.taskId)
    const tx = this.db!.transaction(['messages', 'meta'], 'readwrite')
    const done = committed(tx)
    for (const original of originals) {
      const key = messageKey(original.threadId, original.id)
      const get = tx.objectStore('messages').get(key)
      get.onsuccess = () => {
        const current = get.result as StoredMessage | undefined
        if (!current?.metadata.custom.legacy || current.metadata.custom.taskId) return
        tx.objectStore('messages').put({ ...current, content: original.content, status: original.status, metadata: { ...current.metadata, custom: { ...current.metadata.custom, status: original.metadata.custom.status, error: original.metadata.custom.error } } })
      }
    }
    tx.objectStore('meta').put(true, 'legacy-status-v2')
    await done
  }
  async reload() {
    const tx = this.db!.transaction(['threads', 'messages'], 'readonly')
    const [threads, rows] = await Promise.all([
      request(tx.objectStore('threads').getAll()) as Promise<ChatThread[]>,
      request(tx.objectStore('messages').getAll()) as Promise<StoredMessage[]>,
    ])
    const byKey = new Map(rows.map(({ key, ...message }) => [key, message]))
    const messages: Record<string, ChatMessage[]> = {}
    for (const thread of threads) messages[thread.id] = thread.messageIds.map(id => byKey.get(messageKey(thread.id, id))).filter((m): m is ChatMessage => !!m)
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
    this.publish([...this.state.threads.filter(t => t.id !== threadId), thread], {
      ...this.state.messages, [threadId]: thread.messageIds.map(id => byId.get(id)).filter((m): m is ChatMessage => !!m),
    })
  }
  getMessage(threadId: string, id: string) { return this.state.messages[threadId]?.find(message => message.id === id) }
  async appendPair(threadId: string, user: ChatMessage, assistant: ChatMessage) {
    const pair = structuredClone([user, assistant])
    const tx = this.db!.transaction(['threads', 'messages'], 'readwrite')
    const done = committed(tx)
    const existing = await request(tx.objectStore('threads').get(threadId)) as ChatThread | undefined
    if (existing?.deleted) { tx.abort(); await done; return }
    if (user.threadId !== threadId || assistant.threadId !== threadId) { tx.abort(); await done; return }
    const title = user.content.filter(part => part.type === 'text').map(part => part.text).join(' ').trim().slice(0, 60) || '素材生成'
    const thread: ChatThread = existing || { id: threadId, title, status: 'regular', createdAt: user.createdAt, updatedAt: user.createdAt, messageIds: [] }
    if (thread.messageIds.includes(user.id) || thread.messageIds.includes(assistant.id)) { tx.abort(); await done; return }
    thread.messageIds = [...thread.messageIds, user.id, assistant.id]
    thread.updatedAt = new Date().toISOString()
    try {
      tx.objectStore('threads').put(thread)
      tx.objectStore('messages').add({ ...pair[0], key: messageKey(threadId, user.id) })
      tx.objectStore('messages').add({ ...pair[1], key: messageKey(threadId, assistant.id) })
      await done
    } catch (error) {
      try { tx.abort() } catch { /* Already aborted. */ }
      await done.catch(() => {})
      throw error
    }
    await this.readThread(threadId)
  }
  async patchMessage(threadId: string, id: string, patch: (message: ChatMessage) => ChatMessage | undefined) {
    const tx = this.db!.transaction('messages', 'readwrite')
    const done = committed(tx)
    const row = await request(tx.objectStore('messages').get(messageKey(threadId, id))) as StoredMessage | undefined
    if (row) {
      const next = patch(row)
      if (next && next.id === id && next.threadId === threadId) tx.objectStore('messages').put({ ...next, key: row.key })
    }
    await done
    await this.readThread(threadId)
  }
  async updateTask(threadId: string, messageId: string, task: any) {
    return this.patchMessage(threadId, messageId, message => {
      const meta = message.metadata.custom
      if (meta.taskId && meta.taskId !== task.id) return
      // A late polling response must never roll back a terminal result/cancellation.
      if (!meta.legacy && finished(meta.status) && !finished(task.status)) return
      if (!meta.legacy && finished(meta.status) && meta.status !== task.status) return
      if (task.version && meta.version && task.version < meta.version) return
      const error = typeof task.error === 'string' ? task.error : task.error?.message
      const next: TaskMeta = { ...meta, taskId: task.id, status: task.status, stage: task.stage, progress: task.progress || 0, videoUrl: task.outputs?.find((o: any) => o.type === 'video')?.url || task.video_url || meta.videoUrl, outputs: task.outputs || meta.outputs, version: task.version || meta.version, error, syncError: undefined }
      if (JSON.stringify(next) === JSON.stringify(meta)) return
      const text = task.status === 'completed' ? '生成完成，可以直接预览或下载。' : task.status === 'failed' ? '生成任务失败，请打开任务详情查看完整日志。' : task.status === 'cancelled' ? '任务已停止。' : '任务已提交，正在处理。'
      return { ...message, content: [{ type: 'text', text }], status: { type: 'complete', reason: 'stop' }, metadata: { ...message.metadata, custom: next } }
    })
  }
  async updateThread(id: string, patch: Partial<Pick<ChatThread, 'title' | 'status' | 'deleted'>>) {
    const tx = this.db!.transaction('threads', 'readwrite')
    const done = committed(tx)
    const thread = await request(tx.objectStore('threads').get(id)) as ChatThread | undefined
    if (thread) tx.objectStore('threads').put({ ...thread, ...patch })
    await done
    await this.readThread(id)
  }
  close() { this.db?.close(); this.db = undefined; this.opening = undefined }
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
    const oldThread = metadata.find(item => (item.remoteId || item.id) === id)
    const ordered: ChatMessage[] = []
    const seen = new Set<string>()
    const existingIds = new Set(items.map((item: any) => item.message.id))
    for (const item of items) {
      const old = item.message
      const custom: TaskMeta = { ...old.metadata?.custom, legacy: true }
      let content = old.content || []
      if (old.role === 'assistant' && !custom.status) {
        custom.status = old.status?.reason === 'error' ? 'failed' : old.status?.reason === 'cancelled' ? 'cancelled' : custom.taskId ? 'in_progress' : 'unknown'
        if (custom.status === 'failed') {
          const detail = old.status?.error
          custom.error = typeof detail === 'string' ? detail : detail?.message || '旧版任务创建失败，未返回任务 ID。'
          if (!content.length) content = [{ type: 'text', text: `任务创建失败：${custom.error}` }]
        }
      }
      if (old.role === 'assistant') {
        const parent = items.find((entry: any) => entry.message.id === item.parentId)?.message
        if (parent?.role === 'user') custom.userMessageId = parent.id
        if (item.parentId && !existingIds.has(item.parentId)) {
          custom.recoveryParentId = item.parentId
          custom.userMessageId = item.parentId
          // Retain the result immediately; recover its missing input separately from the server.
          if (!seen.has(item.parentId)) {
            ordered.push({ id: item.parentId, threadId: id, role: 'user', createdAt: old.createdAt || new Date().toISOString(), content: [{ type: 'text', text: '原输入因旧版存储失败未保存，正在尝试从任务记录恢复。' }], metadata: { custom: { recoveryParentId: item.parentId } } })
            seen.add(item.parentId)
          }
        }
      }
      if (seen.has(old.id)) continue
      ordered.push({ ...old, content, id: old.id, threadId: id, createdAt: old.createdAt || new Date().toISOString(), status: old.role === 'assistant' ? { type: 'complete', reason: 'stop' } : undefined, metadata: { ...old.metadata, custom } })
      seen.add(old.id)
    }
    const first = ordered[0]?.createdAt || new Date().toISOString()
    threads.push({ id, title: oldThread?.title || '历史会话', status: oldThread?.status === 'archived' ? 'archived' : 'regular', createdAt: first, updatedAt: ordered.at(-1)?.createdAt || first, messageIds: ordered.map(message => message.id) })
    messages.push(...ordered)
  }
  return { threads, messages }
}

export const chatStore = new ChatStore()
