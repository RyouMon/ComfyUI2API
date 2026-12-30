const draftPrefix = 'comfyui2api:model-draft:'

export const newDraftId = '__new__'

export type DraftRecord = { savedAt: string; model: any; sourceId?: string | null; rawConfigText?: string }

export type DraftEntry = DraftRecord & { id: string }

export function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function draftKey(id: string) {
  return draftPrefix + encodeURIComponent(id || newDraftId)
}

export function serializeConfig(value: any) {
  return JSON.stringify(value || {}, null, 2)
}

export function readDraft(id: string): DraftRecord | null {
  if (typeof window === 'undefined') return null
  try {
    const raw = window.localStorage.getItem(draftKey(id))
    if (!raw) return null
    const value = JSON.parse(raw) as DraftRecord
    return value?.model ? value : null
  } catch {
    return null
  }
}

export function listDrafts(): DraftEntry[] {
  if (typeof window === 'undefined') return []
  const drafts: DraftEntry[] = []
  try {
    for (let index = 0; index < window.localStorage.length; index += 1) {
      const key = window.localStorage.key(index)
      if (!key?.startsWith(draftPrefix)) continue
      let id = ''
      try {
        id = decodeURIComponent(key.slice(draftPrefix.length))
      } catch {
        continue
      }
      const record = readDraft(id)
      if (record) drafts.push({ id, ...record })
    }
  } catch {
    return []
  }
  return drafts.sort((a, b) => b.savedAt.localeCompare(a.savedAt))
}

function sanitizeDraft(model: any) {
  const copy = clone(model)
  delete copy.comfyui_token
  copy.workflows = (copy.workflows || copy.workflows_json || []).map((workflow: any) => {
    const next = { ...workflow }
    delete next.comfyui_token
    return next
  })
  copy.workflows_json = copy.workflows
  return copy
}

export function saveDraft(id: string, model: any, sourceId?: string | null, rawConfigText?: string): { savedAt?: string; error?: string } {
  if (typeof window === 'undefined') return {}
  const savedAt = new Date().toISOString()
  try {
    window.localStorage.setItem(
      draftKey(id),
      JSON.stringify({
        savedAt,
        sourceId: sourceId || null,
        rawConfigText: rawConfigText ?? serializeConfig(model.config_json),
        model: sanitizeDraft(model),
      }),
    )
    return { savedAt }
  } catch {
    return { error: '本地草稿保存失败，可能是浏览器存储空间不足。' }
  }
}

export function removeDraft(id: string) {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.removeItem(draftKey(id))
  } catch {
    /* local storage can be unavailable */
  }
}

export function formatDraftTime(value?: string) {
  if (!value) return ''
  const timestamp = Date.parse(value)
  if (!Number.isFinite(timestamp)) return ''
  return new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }).format(timestamp)
}
