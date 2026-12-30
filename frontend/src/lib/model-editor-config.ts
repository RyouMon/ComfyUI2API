import type { ModelConfigJson } from './api'

type ProviderSelection = {
  context_ir_enabled?: boolean
  ir_provider_id?: string | null
  ir_provider_ids?: string[]
}

type Workflow = {
  id: string
  comfyui_token?: string
  [field: string]: unknown
}

type ModelDraft = ProviderSelection & {
  id: string
  name: string
  updated_at?: string
  comfyui_instance_id?: string
  config_json?: ModelConfigJson
  workflows?: Workflow[]
  workflows_json?: Workflow[]
  [field: string]: unknown
}

function validateModelIdentity(current: ModelDraft, savedId: string | undefined, models: { id: string }[]) {
  if (!current.id?.trim() || !current.name?.trim()) throw new Error('请填写模型 ID 和显示名称')
  if (savedId !== undefined && current.id !== savedId) throw new Error('已保存模型的 ID 不能直接修改，请复制模型创建新的 ID')
  if (savedId === undefined && models.some(model => model.id === current.id.trim())) {
    throw new Error('模型 ID 已存在，请修改 ID 后再保存')
  }
}

function workflowForSave(workflow: Workflow): Workflow {
  const copy = { ...workflow }
  if (!copy.comfyui_token) delete copy.comfyui_token
  return copy
}

export function buildModelSavePayload(
  current: ModelDraft,
  saved?: ProviderSelection & { id: string; updated_at?: string },
  models: { id: string }[] = [],
) {
  validateModelIdentity(current, saved?.id, models)
  if (!current.comfyui_instance_id) throw new Error('请选择 ComfyUI 实例')
  // The editor has no IR or provider controls. A restored draft may predate the saved selection.
  const selection = saved ?? current
  const enabled = selection.context_ir_enabled ?? true
  if (enabled && !current.config_json?.guide_id) throw new Error('请选择模型指南')
  const providers = selection.ir_provider_ids ?? (selection.ir_provider_id ? [selection.ir_provider_id] : [])
  const workflows = current.workflows ?? current.workflows_json ?? []
  if (saved) {
    // Only send editable fields. A restored draft may contain stale IR settings.
    return {
      name: current.name,
      description: current.description,
      enabled: current.enabled,
      comfyui_instance_id: current.comfyui_instance_id,
      config_json: current.config_json,
      workflows_json: workflows.map(workflowForSave),
      if_updated_at: current.updated_at ?? saved.updated_at,
    }
  }
  return {
    ...current,
    context_ir_enabled: enabled,
    ir_provider_ids: providers,
    ir_provider_id: providers[0] ?? null,
    ir_use_all: enabled && providers.length === 0,
    workflows_json: workflows.map(workflowForSave),
  }
}
