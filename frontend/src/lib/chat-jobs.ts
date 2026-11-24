import { api, terminal, type GenerationModel } from './api'
import { chatStore, type ChatMessage } from './chat-store'
import { generationBody, legacySubmission } from './chat-generation'

// This coordinator belongs to the application, not to a route or a selected chat.
// Component unmount, history navigation and polling errors NEVER call cancellation.
class ChatJobs {
  private started = false
  private inFlight = new Set<string>()
  private models: GenerationModel[] = []
  private maxBytes = 100 * 1024 * 1024
  configure(models: GenerationModel[], maxBytes: number) { this.models = models; this.maxBytes = maxBytes }
  start() {
    if (this.started) return
    this.started = true
    void this.tick()
    window.setInterval(() => { void this.tick() }, 2000)
    window.addEventListener('online', () => { void this.tick() })
    window.addEventListener('focus', () => { void this.tick() })
  }
  async tick() {
    const state = chatStore.getSnapshot()
    if (!state.loaded) return
    for (const message of Object.values(state.messages).flat()) {
      const meta = message.metadata.custom
      if (message.role !== 'assistant') continue
      if (!meta.taskId && (!meta.requestConfig || terminal(meta.status))) continue
      if (meta.taskId && terminal(meta.status) && !meta.recoveryParentId && !meta.legacy) continue
      const key = `${message.threadId}:${message.id}`
      if (this.inFlight.has(key)) continue
      this.inFlight.add(key)
      void this.process(message).catch(async error => {
        await chatStore.patchMessage(message.threadId, message.id, current => ({ ...current, metadata: { ...current.metadata, custom: { ...current.metadata.custom, syncError: `状态同步暂时失败，将自动重试：${error instanceof Error ? error.message : String(error)}` } } })).catch(console.error)
      }).finally(() => { this.inFlight.delete(key) })
    }
  }
  private async process(message: ChatMessage) {
    let meta = message.metadata.custom
    if (meta.taskId && (meta.recoveryParentId || meta.legacy && !meta.requestConfig)) {
      try {
        const restored = await legacySubmission(meta.taskId, this.models)
        if (meta.recoveryParentId) await chatStore.patchMessage(message.threadId, meta.recoveryParentId, user => ({ ...user, content: [{ type: 'text', text: restored.prompt }], attachments: restored.attachments, metadata: { custom: {} } }))
        await chatStore.patchMessage(message.threadId, message.id, current => ({ ...current, metadata: { ...current.metadata, custom: { ...current.metadata.custom, requestConfig: restored.config, recoveryParentId: undefined } } }))
      } catch (error) {
        console.warn('旧版任务输入恢复失败，将保留原记录', meta.taskId, error)
      }
    }
    if (!meta.taskId) {
      if (meta.cancelRequested) {
        await this.fail(message, '任务已停止，未提交生成。', 'cancelled')
        return
      }
      const user = chatStore.getMessage(message.threadId, meta.userMessageId || '')
      let body: unknown
      try {
        if (!user || !meta.requestConfig) throw new Error('找不到原始请求，未提交生成。')
        body = generationBody(user, meta.requestConfig, this.models, this.maxBytes)
      } catch (error) {
        await this.fail(message, `任务创建失败：${error instanceof Error ? error.message : String(error)}`)
        return
      }
      let response: Response
      try {
        response = await fetch(this.models.find(m => m.id === meta.requestConfig?.modelId)?.config_json?.media_type === 'image' ? '/v1/images/generations' : '/v1/videos/generations', { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `${message.threadId}:${message.id}` }, body: JSON.stringify(body) })
      } catch {
        throw new Error('任务创建响应未收到，正在用原请求标识确认；不会重复创建任务')
      }
      const task = await response.json()
      if (!response.ok) {
        if (response.status >= 500) throw new Error(`服务暂时不可用（HTTP ${response.status}）`)
        const detail = task.error || task.detail
        const error = typeof detail === 'string' ? detail : Array.isArray(detail) ? detail.map((item: any) => item.msg).join('；') : detail?.message || '提交失败'
        await this.fail(message, `任务创建失败：${error}`)
        return
      }
      if (!task.id) throw new Error('服务暂未返回任务 ID')
      await chatStore.updateTask(message.threadId, message.id, task)
      meta = chatStore.getMessage(message.threadId, message.id)!.metadata.custom
    }
    // Read the latest stop flag after asynchronous submission/recovery.
    meta = chatStore.getMessage(message.threadId, message.id)?.metadata.custom || meta
    if (meta.cancelRequested && !terminal(meta.status)) {
      const task = await api(`/v1/tasks/${encodeURIComponent(meta.taskId!)}/cancel`, { method: 'POST' })
      await chatStore.updateTask(message.threadId, message.id, task)
    } else {
      const task = await api(`/v1/tasks/${encodeURIComponent(meta.taskId!)}`)
      await chatStore.updateTask(message.threadId, message.id, task)
    }
    await chatStore.patchMessage(message.threadId, message.id, current => current.metadata.custom.legacy ? { ...current, metadata: { ...current.metadata, custom: { ...current.metadata.custom, legacy: false } } } : undefined)
  }
  private async fail(message: ChatMessage, error: string, status = 'failed') {
    await chatStore.patchMessage(message.threadId, message.id, current => { const finishedAt = new Date().toISOString(); return { ...current, status: { type: 'complete', reason: 'stop' }, content: [{ type: 'text', text: error }], metadata: { ...current.metadata, custom: { ...current.metadata.custom, status, stage: status, finishedAt, updatedAt: finishedAt, error: status === 'failed' ? error : undefined, syncError: undefined } } } })
  }
  async stop(threadId: string, messageId: string) {
    await chatStore.patchMessage(threadId, messageId, current => terminal(current.metadata.custom.status) ? undefined : ({ ...current, metadata: { ...current.metadata, custom: { ...current.metadata.custom, cancelRequested: true, syncError: undefined } } }))
    void this.tick()
  }
}
export const chatJobs = new ChatJobs()
