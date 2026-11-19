export type ProviderModel = {
  model: string
  name: string
}

function stringValue(value: unknown): string {
  return value === null || value === undefined ? '' : String(value)
}

export function normalizeProviderModels(value: unknown): ProviderModel[] {
  if (!Array.isArray(value)) return []
  return value.map((raw) => {
    if (typeof raw === 'string') return { model: raw, name: raw }
    if (raw && typeof raw === 'object') {
      const item = raw as { model?: unknown; name?: unknown }
      return { model: stringValue(item.model), name: stringValue(item.name) }
    }
    return { model: '', name: '' }
  })
}

export function providerModelsForSave(value: unknown): ProviderModel[] {
  return normalizeProviderModels(value)
    .map((item) => ({ model: item.model.trim(), name: item.name.trim() }))
    .filter((item) => item.model)
    .map((item) => ({ ...item, name: item.name || item.model }))
}
