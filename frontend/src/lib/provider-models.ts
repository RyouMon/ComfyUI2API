export type ProviderModel = {
  model: string
  name: string
  max_tokens?: number
  context_length?: number
}

function stringValue(value: unknown): string {
  return value === null || value === undefined ? '' : String(value)
}

export function normalizeProviderModels(value: unknown): ProviderModel[] {
  if (!Array.isArray(value)) return []
  return value.map((raw) => {
    if (typeof raw === 'string') return { model: raw, name: raw }
    if (raw && typeof raw === 'object') {
      const item = raw as { model?: unknown; name?: unknown; max_tokens?: unknown; context_length?: unknown }
      const normalized: ProviderModel = { model: stringValue(item.model), name: stringValue(item.name) }
      if (typeof item.max_tokens === 'number' && Number.isInteger(item.max_tokens) && item.max_tokens > 0) normalized.max_tokens = item.max_tokens
      if (typeof item.context_length === 'number' && Number.isInteger(item.context_length) && item.context_length > 0) normalized.context_length = item.context_length
      return normalized
    }
    return { model: '', name: '' }
  })
}

// Compare only the editable values, including incomplete model rows. The API omits
// unchanged secrets and may omit defaults or mirror the model list in config_json.
export function providerEditorFields(value: Record<string, unknown>) {
  const config = value.config_json as Record<string, unknown> | undefined
  const models = Array.isArray(value.models) && value.models.length ? value.models : [value.model]
  return {
    id: stringValue(value.id),
    name: stringValue(value.name),
    base_url: stringValue(value.base_url),
    chat_path: stringValue(value.chat_path),
    api_key: stringValue(value.api_key),
    enabled: value.enabled !== false,
    proxy_url: stringValue(config?.proxy_url),
    tls_verify: config?.tls_verify !== false,
    models: normalizeProviderModels(models),
  }
}

export function validateProviderModels(models: ProviderModel[]): { index: number; message: string } | null {
  const seen = new Map<string, number>()
  for (const [index, item] of models.entries()) {
    const id = item.model.trim()
    if (!id) {
      if (item.name.trim() || item.max_tokens != null || item.context_length != null) {
        return { index, message: `请填写第 ${index + 1} 行的模型 ID，或移除此行。` }
      }
      continue
    }
    const first = seen.get(id)
    if (first !== undefined) return { index, message: `模型 ID 与第 ${first + 1} 行重复，请修改或移除此行。` }
    seen.set(id, index)
  }
  return seen.size ? null : { index: 0, message: '请至少填写一个模型 ID。' }
}

export function providerModelsForSave(value: unknown): ProviderModel[] {
  return normalizeProviderModels(value)
    .map((item) => ({
      model: item.model.trim(),
      name: item.name.trim(),
      ...(item.max_tokens ? { max_tokens: item.max_tokens } : {}),
      ...(item.context_length ? { context_length: item.context_length } : {}),
    }))
    .filter((item) => item.model)
    .map((item) => ({ ...item, name: item.name || item.model }))
}

export function buildProviderSaveRequest(
  current: Record<string, unknown>,
  models: ProviderModel[],
): { method: 'POST' | 'PATCH'; targetId?: string; payload: Record<string, unknown> } {
  const savedId = typeof current._savedId === 'string' ? current._savedId.trim() : ''
  const { _savedId: _, ...rest } = current
  const providerConfig =
    rest.config_json && typeof rest.config_json === 'object' && !Array.isArray(rest.config_json)
      ? (rest.config_json as Record<string, unknown>)
      : {}
  const nextId = stringValue(rest.id).trim()
  const payload: Record<string, unknown> = {
    ...rest,
    id: nextId,
    models,
    model: models[0]?.model ?? '',
    config_json: { ...providerConfig, models },
  }
  if (!payload.api_key && payload.api_key_configured) delete payload.api_key
  return savedId
    ? { method: 'PATCH', targetId: savedId, payload }
    : { method: 'POST', payload }
}

export function buildProviderTestPayload(
  current: Record<string, unknown>,
  models: ProviderModel[],
): Record<string, unknown> {
  const savedId = typeof current._savedId === 'string' ? current._savedId.trim() : ''
  const { _savedId: _, ...rest } = current
  const providerConfig =
    rest.config_json && typeof rest.config_json === 'object' && !Array.isArray(rest.config_json)
      ? (rest.config_json as Record<string, unknown>)
      : {}
  return {
    ...rest,
    id: savedId || stringValue(rest.id).trim(),
    models,
    model: models[0]?.model ?? '',
    config_json: { ...providerConfig, models },
  }
}
