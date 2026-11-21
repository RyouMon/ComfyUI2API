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
