export async function api(path: string, init?: RequestInit): Promise<any> {
  const response = await fetch(path, { ...init, headers: { Accept: 'application/json', 'Content-Type': 'application/json', ...init?.headers } })
  const text = await response.text()
  let payload: any = {}
  if (text) { try { payload = JSON.parse(text) } catch { payload = { message: text } } }
  if (!response.ok) {
    const detail = payload?.error || payload?.detail
    throw new Error(Array.isArray(detail) ? detail.map((x: any) => x.msg).join('；') : typeof detail === 'object' ? detail.message || JSON.stringify(detail) : detail || payload.message || `HTTP ${response.status}`)
  }
  return payload
}
export const terminal = (status?: string) => ['completed', 'failed', 'cancelled'].includes(status || '')
export const stateLabels: Record<string, string> = { running: '处理中', cancelling: '正在停止', preparing_inputs: '准备素材', preparing_workflow: '构建工作流', waiting_for_backend: '提交到生成后端', submission_unknown: '核对上游接收结果', generating: '生成中', saving_outputs: '保存产物', finished: '已结束', unknown: '状态未记录', creating: '创建任务', accepted: '已接收', queued: '排队中', in_progress: '处理中', understanding_media: '理解素材', writing_prompt: '编写提示词', uploading: '上传素材', building_workflow: '构建工作流', submitting: '提交到生成后端', polling: '生成中', downloading: '保存结果', completed: '已完成', failed: '失败', cancelled: '已停止' }
export const stateLabel = (value?: string) => stateLabels[value || ''] || value || '等待处理'
export type Mode = { id: string; label: string; request_mode: string; images: number; videos: number; audios: number; first_frame?: boolean; last_frame?: boolean; requires_visual?: boolean }
export type Capabilities = { modes: Mode[]; ratios: string[]; resolutions: string[]; duration: { min: number; max: number; step: number }; n?: { min: number; max: number; default: number }; negative_prompt?: boolean; output_formats?: string[]; defaults: { mode: string; ratio: string; resolution: string; duration: number }; custom_dimensions?: { min: number; max: number; step: number } }
export type ModelConfigJson = {
  media_type?: string
  role?: 'video_generation' | 'video_upscale' | string
  default_context_ir?: boolean
  default_prompt?: string
  auto_chunk?: boolean
  chunk_duration?: number
  chunk_overlap?: number
  max_input_duration?: number
  ensure_audio_track?: boolean
  parameters_schema?: { type?: string; properties?: Record<string, { type?: string; enum?: unknown[]; default?: unknown; description?: string; minimum?: number; maximum?: number }> }
  [key: string]: unknown
}
export type GenerationModel = {
  plans?: { kind?: string; backend_id: string; upscaler?: string; latent_upscaler?: string; default_upscale?: string }[]
  comfyui_instance_id?: string | null
  id: string; name: string; config_json?: ModelConfigJson; enabled: boolean; context_ir_enabled: boolean; ir_llms?: { id: string; name: string; model: string; api_model_id: string }[]; capabilities?: Capabilities; workflows?: { id: string; name: string; enabled: boolean; input_bindings?: { key: string }[] }[] }
