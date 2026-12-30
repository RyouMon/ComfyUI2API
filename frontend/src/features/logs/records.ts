export type ResultOutput = { id: string; type: string; url: string; filename?: string }

export type UpscalePresetMode = 'fidelity' | 'realistic'

export const UPSCALE_PRESET_PARAMS: Record<UpscalePresetMode, Record<string, unknown>> = {
  fidelity: { steps: '2', sharp_curve: false },
  realistic: { steps: '3', sharp_curve: true },
}

export function isAlreadyUpscaled(detail: any): boolean {
  const action = detail?.input?.metadata?.action || detail?.normalized?.metadata?.action
  const resolution = detail?.final_fields?.resolution || detail?.input?.resolution || detail?.normalized?.resolution
  return action === 'upscale_2k' || String(resolution || '').toUpperCase() === '2K'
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
