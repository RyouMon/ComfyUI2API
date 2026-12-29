import type { CompleteAttachment } from '@assistant-ui/react'
import type { ChatConfig, ChatMessage } from './chat-store'
import { api, type GenerationModel } from './api.ts'
import { defaultGenerationRatio, validateGenerationMedia } from './generation-input.ts'
import { createId } from './ids.ts'

export function apiModelId(config: ChatConfig, model: GenerationModel): string {
  if (config.apiModelId) return config.apiModelId
  if (config.contextIR === false) return model.id
  if (!model.context_ir_enabled) return model.id
  const option = model.ir_llms?.find(p => p.id === config.irProviderId) || (!config.irProviderId ? model.ir_llms?.[0] : undefined)
  if (!option && model.ir_llms) throw new Error('所选 IR LLM 已不可用，请重新选择。')
  return option?.api_model_id || model.id
}

export type MediaKind = 'image' | 'video' | 'audio'
export type GatewayAsset =
  | { type: 'base64'; data: string; mimeType: string; name: string }
  | { type: 'url'; url: string; mimeType: string; name: string }
export const promptText = (message: ChatMessage) => message.content.filter(part => part.type === 'text').map(part => part.text).join('\n').trim()
export function extractAssets(message: ChatMessage) {
  const assets: Array<{ kind: MediaKind; name: string; payload: GatewayAsset }> = []
  const seen = new Set<string>()
  const addPart = (part: any, fallbackName?: string, fallbackMime?: string) => {
    const value = part.type === 'image' ? part.image : part.type === 'file' ? part.data : undefined
    if (typeof value !== 'string') return
    const match = value.match(/^data:([^;,]+)(?:;[^,]*)?;base64,(.*)$/s)
    const mimeType = match?.[1] || part.mimeType || fallbackMime || (part.type === 'image' ? 'image/png' : 'application/octet-stream')
    const kind = mimeType.split('/')[0] as MediaKind
    if (!['image', 'video', 'audio'].includes(kind)) return
    const name = part.filename || fallbackName || `${kind}-reference`
    const isUrl = !match && (/^https?:\/\//i.test(value) || value.startsWith('/'))
    if (!match && !isUrl) throw new Error('参考素材尚未完整读取，请重新添加后生成。')
    const key = `${kind}:${name}:${value}`
    if (seen.has(key)) return
    seen.add(key)
    assets.push({ kind, name, payload: match
      ? { type: 'base64', mimeType, data: match[2], name }
      : { type: 'url', mimeType, url: value, name } })
  }
  message.content.forEach(part => addPart(part))
  message.attachments?.forEach(attachment => attachment.content.forEach(part => addPart(part, attachment.name, attachment.contentType)))
  return assets
}
export function generationBody(user: ChatMessage, current: ChatConfig, models: GenerationModel[], maxBytes: number) {
  const model = models.find(item => item.id === current.modelId && item.enabled)
  const caps = model?.capabilities
  const mode = caps?.modes.find(item => item.id === current.modeId)
  if (!model || !caps || !mode) throw new Error('请先选择可用的生成模型和生成模式')
  const prompt = promptText(user)
  const assets = extractAssets(user)
  const issue = validateGenerationMedia(model, current.modeId, assets.map(asset => ({
    kind: asset.kind,
    name: asset.name,
    size: asset.payload.type === 'base64' ? Math.ceil(asset.payload.data.length * 3 / 4) : 0,
  })), maxBytes)
  if (issue) throw new Error(issue)
  if (!prompt && !assets.length) throw new Error('请输入生成描述，或先添加参考素材')
  const counters = { image: 0, video: 0, audio: 0 }
  const referenceOrder = assets.map(asset => ({ type: asset.kind, index: ++counters[asset.kind] }))
  let resolved = prompt
  assets.forEach((asset, index) => {
    const type = { image: 'Picture', video: 'Video', audio: 'Audio' }[asset.kind]
    resolved = resolved.replaceAll(`@${asset.name}`, `<${type} ${referenceOrder[index].index}>`)
  })
  const source = (asset: typeof assets[number]) => {
    if (asset.payload.type === 'url') {
      const url = /^https?:\/\//i.test(asset.payload.url) || typeof window === 'undefined'
        ? asset.payload.url
        : new URL(asset.payload.url, window.location.origin).toString()
      return {url, name: asset.name}
    }
    return {url: 'data:' + asset.payload.mimeType + ';base64,' + asset.payload.data, name: asset.name}
  }
  const allowedParamKeys = new Set(Object.keys(model.config_json?.parameters_schema?.properties || {}))
  const filteredParams: Record<string, unknown> = {}
  if (current.parameters && allowedParamKeys.size > 0) {
    for (const [key, value] of Object.entries(current.parameters)) {
      if (allowedParamKeys.has(key) && value !== undefined) filteredParams[key] = value
    }
  }
  const metadata: Record<string, string> = {
    client_id: 'comfyui2api-chat',
    session_id: user.threadId,
    message_id: user.id,
    ...(current.extraMetadata || {}),
  }
  const common = {
    model: apiModelId(current, model),
    context_ir: current.contextIR !== false,
    ...(current.contextIR !== false && current.refreshMediaUnderstanding ? { refresh_media_understanding: true } : {}),
    ...(current.resolution === 'custom' ? { resolution: 'custom', width: current.width, height: current.height } : { ratio: current.ratio, resolution: current.resolution }),
    ...(Object.keys(filteredParams).length ? { parameters: filteredParams } : {}),
    metadata,
  }
  if(model.config_json?.media_type === 'image') return {...common,prompt:resolved || '根据参考素材生成图片。',images:assets.filter(asset => asset.kind === 'image').map(source),n:current.n||1,output_format:current.outputFormat||'png',...(caps.negative_prompt && current.negativePrompt ? {negative_prompt:current.negativePrompt}: {})}
  const defaultVideoPrompt = typeof model.config_json?.default_prompt === 'string' && model.config_json.default_prompt.trim()
    ? model.config_json.default_prompt.trim()
    : '根据参考素材生成视频，保持主体、动作与镜头连贯。'
  const effectivePrompt = current.promptOverride?.trim() || resolved || defaultVideoPrompt
  const content:any[]=[{type:'text',text:effectivePrompt}]
  let imageIndex=0
  for(const asset of assets){
    const role=asset.kind==='image' ? mode.first_frame && imageIndex++===0 ? 'first_frame' : mode.last_frame ? 'last_frame' : 'reference_image' : 'reference_'+asset.kind
    content.push({type:asset.kind+'_url',[asset.kind+'_url']:source(asset),role})
  }
  return {...common,content,duration:current.duration,generate_audio:current.audio}

}

export function buildUpscaleSubmission(options: {
  threadId: string
  sourceVideoUrl: string
  sourceVideoName: string
  sourceTaskId?: string
  model: GenerationModel
  resolution?: string
  parameters?: Record<string, unknown>
}): { user: ChatMessage; assistant: ChatMessage; config: ChatConfig } {
  const { threadId, sourceVideoUrl, sourceVideoName, sourceTaskId, model } = options
  const caps = model.capabilities
  if (!model.enabled || !caps?.modes?.length) throw new Error('当前没有可用的 2K 视频超分模型')
  const mode = caps.modes.find(item => item.id === 'reference') || caps.modes[0]
  const resolution = options.resolution && caps.resolutions.includes(options.resolution)
    ? options.resolution
    : caps.resolutions.includes('2K')
      ? '2K'
      : caps.defaults.resolution || caps.resolutions[0] || '2K'
  const ratio = defaultGenerationRatio(caps) || 'auto'
  const contextIR = model.config_json?.default_context_ir !== undefined ? Boolean(model.config_json.default_context_ir) : false
  const config: ChatConfig = {
    modelId: model.id,
    irProviderId: model.ir_llms?.[0]?.id,
    contextIR,
    modeId: mode.id,
    ratio,
    resolution,
    duration: caps.defaults.duration || caps.duration.min || 5,
    width: 2560,
    height: 1440,
    audio: caps.audio.default ?? true,
    ...(options.parameters ? { parameters: { ...options.parameters } } : {}),
    ...(typeof model.config_json?.default_prompt === 'string' && model.config_json.default_prompt.trim()
      ? { promptOverride: model.config_json.default_prompt.trim() }
      : {}),
    extraMetadata: {
      action: 'upscale_2k',
      ...(sourceTaskId ? { source_task_id: sourceTaskId } : {}),
    },
  }
  config.apiModelId = apiModelId(config, model)
  const now = new Date().toISOString()
  const userId = createId()
  const responseId = createId()
  const filename = sourceVideoName || `${sourceTaskId || 'video'}.mp4`
  const user: ChatMessage = {
    id: userId,
    threadId,
    role: 'user',
    createdAt: now,
    content: [{ type: 'text', text: `超分至 ${resolution}（原画保真）` }],
    attachments: [{
      id: createId(),
      type: 'file',
      name: filename,
      contentType: 'video/mp4',
      status: { type: 'complete' },
      content: [{ type: 'file', data: sourceVideoUrl, mimeType: 'video/mp4', filename }],
    }],
    metadata: { custom: {} },
  }
  const assistant: ChatMessage = {
    id: responseId,
    threadId,
    role: 'assistant',
    createdAt: now,
    content: [{ type: 'text', text: `正在提交 ${resolution} 超分任务…` }],
    status: { type: 'complete', reason: 'stop' },
    metadata: {
      custom: {
        status: 'creating',
        stage: 'creating',
        createdAt: now,
        userMessageId: userId,
        requestConfig: config,
        modelName: model.name,
      },
    },
  }
  return { user, assistant, config }
}

export function buildDirectUpscaleRequest(options: {
  sourceVideoUrl: string
  sourceVideoName: string
  sourceTaskId?: string
  model: GenerationModel
  resolution?: string
  parameters?: Record<string, unknown>
  clientId?: string
  origin?: string
}): { body: Record<string, unknown>; idempotencyKey: string; resolution: string } {
  const { sourceVideoUrl, sourceVideoName, sourceTaskId, model } = options
  const caps = model.capabilities
  if (!model.enabled || !caps?.modes?.length) throw new Error('当前没有可用的 2K 视频超分模型')
  const resolution = options.resolution && caps.resolutions.includes(options.resolution)
    ? options.resolution
    : caps.resolutions.includes('2K')
      ? '2K'
      : caps.defaults.resolution || caps.resolutions[0] || '2K'
  const ratio = defaultGenerationRatio(caps) || 'auto'
  const contextIR = model.config_json?.default_context_ir !== undefined ? Boolean(model.config_json.default_context_ir) : false
  const resolvedUrl = /^https?:\/\//i.test(sourceVideoUrl)
    ? sourceVideoUrl
    : (options.origin || (typeof window !== 'undefined' ? window.location.origin : ''))
      ? new URL(sourceVideoUrl, options.origin || window.location.origin).toString()
      : sourceVideoUrl
  const allowedParamKeys = new Set(Object.keys(model.config_json?.parameters_schema?.properties || {}))
  const filteredParams: Record<string, unknown> = {}
  if (options.parameters && allowedParamKeys.size > 0) {
    for (const [key, value] of Object.entries(options.parameters)) {
      if (allowedParamKeys.has(key) && value !== undefined) filteredParams[key] = value
    }
  }
  const prompt = typeof model.config_json?.default_prompt === 'string' && model.config_json.default_prompt.trim()
    ? model.config_json.default_prompt.trim()
    : '<Video 1> is the exact reference video. Faithfully upscale and refine <Video 1> to ultra-crisp 2K resolution while preserving original art style, characters, framing, motion, colors, and text.'
  const metadata: Record<string, string> = {
    client_id: options.clientId || 'comfyui2api-logs',
    action: 'upscale_2k',
    ...(sourceTaskId ? { source_task_id: sourceTaskId } : {}),
  }
  const body: Record<string, unknown> = {
    model: model.id,
    context_ir: contextIR,
    ratio,
    resolution,
    duration: caps.defaults.duration || caps.duration.min || 5,
    generate_audio: caps.audio.default ?? true,
    ...(Object.keys(filteredParams).length ? { parameters: filteredParams } : {}),
    metadata,
    content: [
      { type: 'text', text: prompt },
      { type: 'video_url', video_url: { url: resolvedUrl, name: sourceVideoName || `${sourceTaskId || 'video'}.mp4` }, role: 'reference_video' },
    ],
  }
  return { body, idempotencyKey: `upscale_${createId()}`, resolution }
}
export type RestoredSubmission = {
  config: ChatConfig
  prompt: string
  attachments: CompleteAttachment[]
  sessionId?: string
  missingMediaCount: number
  modelAvailable: boolean
  requestedModelId: string
}

const PUBLIC_MODE_ALIASES: Record<string, string> = {
  first_frame: 'first',
  last_frame: 'last',
  first_last_frame: 'first_last',
}

export function submissionFromRequestDetail(detail: any, models: GenerationModel[]): RestoredSubmission {
  const fields = detail?.final_fields || {}
  const input = detail?.input || {}
  const normalized = detail?.normalized || {}
  const contentPrompt = Array.isArray(input.content)
    ? input.content
      .filter((part: any) => part && part.type === 'text' && typeof part.text === 'string')
      .map((part: any) => part.text)
      .join('\n')
      .trim()
    : ''
  const rawPrompt = String(
    input.other?.composer_prompt
      ?? fields.other?.composer_prompt
      ?? (typeof input.prompt === 'string' && input.prompt.trim() ? input.prompt : undefined)
      ?? (contentPrompt || undefined)
      ?? (typeof normalized.original_prompt === 'string' && normalized.original_prompt.trim() ? normalized.original_prompt : undefined)
      ?? fields.prompt
      ?? normalized.prompt
      ?? '',
  )
  const media: any[] = Array.isArray(detail?.media) ? [...detail.media] : []
  const referenceOrder: any[] = fields.referenceOrder || normalized.referenceOrder || input.referenceOrder || []
  const order = new Map(referenceOrder.map((item, index) => [`${item.type}:${item.index}`, index]))
  media.sort((a, b) => (order.get(`${a.kind}:${a.index}`) ?? 10000 + (Number(a.index) || 0)) - (order.get(`${b.kind}:${b.index}`) ?? 10000 + (Number(b.index) || 0)))

  const publicId = String(input.model || fields.model || normalized.model || detail?.model_id || '')
  const resolvedModelId = String(
    fields.base_model_id
      || normalized.base_model_id
      || models.find(m => m.ir_llms?.some(p => p.api_model_id === publicId))?.id
      || (publicId.includes(':ir:') ? publicId.split(':ir:')[0] : publicId),
  )
  const model = models.find(item => item.id === resolvedModelId)
  const caps = model?.capabilities
  const isImage = model?.config_json?.media_type === 'image' || normalized.media_type === 'image'

  const first = Boolean(input.firstFrame || fields.firstFrame || media.some(item => item.role === 'first_frame'))
  const last = Boolean(input.lastFrame || fields.lastFrame || media.some(item => item.role === 'last_frame'))
  const rawModeKey = String(fields.generation_mode || normalized.generation_mode || input.mode || fields.mode || '')
  const aliasedMode = PUBLIC_MODE_ALIASES[rawModeKey] || rawModeKey
  const matchedMode = caps?.modes.find(item => item.id === aliasedMode)
    || caps?.modes.find(item => (first || last)
      ? Boolean(item.first_frame) === first && Boolean(item.last_frame) === last
      : item.request_mode === (input.mode || fields.mode) && !item.first_frame && !item.last_frame)
    || (media.length > 0 ? caps?.modes.find(item => item.id === 'reference') : caps?.modes.find(item => item.id === 'text'))
    || caps?.modes[0]

  const contextIR = typeof input.context_ir === 'boolean'
    ? input.context_ir
    : detail?.mode === 'direct'
      ? false
      : detail?.mode === 'context-ir'
        ? true
        : (model?.config_json?.default_context_ir !== undefined ? Boolean(model.config_json.default_context_ir) : true)

  const irProviderId = fields.ir_provider_id
    || normalized.ir_provider_id
    || model?.ir_llms?.find(p => p.api_model_id === publicId)?.id
    || model?.ir_llms?.[0]?.id

  const rawParams = input.parameters && typeof input.parameters === 'object'
    ? input.parameters
    : fields.parameters && typeof fields.parameters === 'object'
      ? fields.parameters
      : normalized.parameters && typeof normalized.parameters === 'object'
        ? normalized.parameters
        : undefined
  const allowedParamKeys = new Set(Object.keys(model?.config_json?.parameters_schema?.properties || {}))
  const parameters: Record<string, unknown> = {}
  if (rawParams) {
    for (const [key, value] of Object.entries(rawParams)) {
      if (value !== undefined && (!allowedParamKeys.size || allowedParamKeys.has(key))) {
        parameters[key] = value
      }
    }
  }

  const rawResolution = String(input.resolution || fields.resolution || normalized.resolution || caps?.defaults.resolution || (isImage ? '1MP' : '480P'))
  const rawRatio = String(
    input.ratio
      || normalized.requested_ratio
      || fields.ratio
      || normalized.ratio
      || defaultGenerationRatio(caps)
      || (isImage ? '1:1' : '16:9'),
  )
  const rawN = input.n ?? fields.n ?? normalized.n
  const rawOutputFormat = input.output_format ?? fields.output_format ?? normalized.output_format
  const rawNegativePrompt = input.negative_prompt ?? fields.negative_prompt ?? normalized.negative_prompt

  const config: ChatConfig = {
    modelId: resolvedModelId,
    irProviderId,
    apiModelId: undefined,
    contextIR,
    refreshMediaUnderstanding: Boolean(input.refresh_media_understanding ?? fields.refresh_media_understanding ?? normalized.refresh_media_understanding),
    modeId: matchedMode?.id || aliasedMode || '',
    ratio: rawRatio,
    resolution: rawResolution,
    duration: Number(input.duration ?? fields.seconds ?? fields.duration ?? normalized.seconds ?? caps?.defaults.duration ?? 1),
    width: Number(input.width ?? fields.width ?? normalized.width ?? 864),
    height: Number(input.height ?? fields.height ?? normalized.height ?? 480),
    audio: Boolean(input.generate_audio ?? input.generateAudio ?? fields.generate_audio ?? fields.generateAudio ?? normalized.generate_audio ?? caps?.audio.default ?? true),
    ...(rawN !== undefined ? { n: Number(rawN) } : {}),
    ...(typeof rawOutputFormat === 'string' && rawOutputFormat ? { outputFormat: rawOutputFormat } : {}),
    ...(typeof rawNegativePrompt === 'string' && rawNegativePrompt ? { negativePrompt: rawNegativePrompt } : {}),
    ...(Object.keys(parameters).length ? { parameters } : {}),
  }

  const action = input.metadata?.action || normalized.metadata?.action
  const defaultPrompt = typeof model?.config_json?.default_prompt === 'string' ? model.config_json.default_prompt.trim() : ''
  const prompt = action === 'upscale_2k' && defaultPrompt && rawPrompt.trim() === defaultPrompt ? '' : rawPrompt

  const missingMediaCount = media.filter(item => !item.url).length
  const attachments: CompleteAttachment[] = media.filter(item => item.url).map(item => ({
    id: createId(),
    type: item.kind === 'image' ? 'image' : 'file',
    name: item.name || `${item.kind}-${item.index}`,
    contentType: item.mime_type || `${item.kind}/${item.kind === 'image' ? 'png' : item.kind === 'video' ? 'mp4' : 'mpeg'}`,
    status: { type: 'complete' },
    content: [item.kind === 'image' ? { type: 'image', image: item.url, filename: item.name } : { type: 'file', data: item.url, mimeType: item.mime_type, filename: item.name }],
  }))
  const rawSessionId = input.metadata?.session_id || normalized.metadata?.session_id
  return {
    config,
    prompt,
    attachments,
    sessionId: typeof rawSessionId === 'string' && rawSessionId.trim() ? rawSessionId.trim() : undefined,
    missingMediaCount,
    modelAvailable: Boolean(model && model.enabled && caps?.modes?.length),
    requestedModelId: resolvedModelId || publicId,
  }
}

export async function legacySubmission(taskId: string, models: GenerationModel[]) {
  const detail = await api(`/admin/tasks/${encodeURIComponent(taskId)}/detail`)
  return submissionFromRequestDetail(detail, models)
}
export async function attachmentFile(attachment: CompleteAttachment) {
  const part = attachment.content.find((item: any) => item.type === 'image' || item.type === 'file') as any
  const url = part?.image || part?.data
  if (!url) throw new Error(`无法恢复素材：${attachment.name}`)
  const response = await fetch(url)
  if (!response.ok) throw new Error(`无法恢复素材：${attachment.name}（HTTP ${response.status}）`)
  const blob = await response.blob()
  return new File([blob], attachment.name, { type: attachment.contentType || blob.type })
}
