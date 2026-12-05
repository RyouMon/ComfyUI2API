import type { CompleteAttachment } from '@assistant-ui/react'
import type { ChatConfig, ChatMessage } from './chat-store'
import { api, type GenerationModel } from './api.ts'
import { validateGenerationMedia } from './generation-input.ts'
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
  const common = {model: apiModelId(current, model), context_ir: current.contextIR !== false, ...(current.contextIR !== false && current.refreshMediaUnderstanding ? {refresh_media_understanding: true} : {}), ...(current.resolution === 'custom' ? {resolution:'custom',width:current.width,height:current.height} : {ratio:current.ratio,resolution:current.resolution}), metadata:{client_id:'comfyui2api-chat',session_id:user.threadId,message_id:user.id}}
  if(model.config_json?.media_type === 'image') return {...common,prompt:resolved || '根据参考素材生成图片。',images:assets.filter(asset => asset.kind === 'image').map(source),n:current.n||1,output_format:current.outputFormat||'png',...(caps.negative_prompt && current.negativePrompt ? {negative_prompt:current.negativePrompt}: {})}
  const content:any[]=[{type:'text',text:resolved || '根据参考素材生成视频，保持主体、动作与镜头连贯。'}]
  let imageIndex=0
  for(const asset of assets){
    const role=asset.kind==='image' ? mode.first_frame && imageIndex++===0 ? 'first_frame' : mode.last_frame ? 'last_frame' : 'reference_image' : 'reference_'+asset.kind
    content.push({type:asset.kind+'_url',[asset.kind+'_url']:source(asset),role})
  }
  return {...common,content,duration:current.duration,generate_audio:current.audio}

}
export async function legacySubmission(taskId: string, models: GenerationModel[]) {
  const detail = await api(`/admin/tasks/${encodeURIComponent(taskId)}/detail`)
  const fields = detail.final_fields || {}, input = detail.input || {}
  const prompt = fields.other?.composer_prompt ?? input.other?.composer_prompt ?? input.prompt ?? fields.prompt ?? ''
  const media: any[] = detail.media || []
  const referenceOrder: any[] = fields.referenceOrder || input.referenceOrder || []
  const order = new Map(referenceOrder.map((item, index) => [`${item.type}:${item.index}`, index]))
  media.sort((a, b) => (order.get(`${a.kind}:${a.index}`) ?? 10000 + a.index) - (order.get(`${b.kind}:${b.index}`) ?? 10000 + b.index))
  const publicId = String(input.model || fields.model || detail.model_id || '')
  const modelId = String(fields.base_model_id || models.find(m=>m.ir_llms?.some(p=>p.api_model_id===publicId))?.id || publicId)
  const model = models.find(item => item.id === modelId)
  const first = Boolean(input.firstFrame || fields.firstFrame || media.some(item => item.role === 'first_frame'))
  const last = Boolean(input.lastFrame || fields.lastFrame || media.some(item => item.role === 'last_frame'))
  const mode = model?.capabilities?.modes.find(item => first || last ? Boolean(item.first_frame) === first && Boolean(item.last_frame) === last : item.request_mode === (input.mode || fields.mode) && !item.first_frame && !item.last_frame)
  const config: ChatConfig = { modelId, irProviderId: fields.ir_provider_id || model?.ir_llms?.find(p=>p.api_model_id===publicId)?.id, apiModelId: publicId, refreshMediaUnderstanding: Boolean(input.refresh_media_understanding ?? fields.refresh_media_understanding), modeId: fields.generation_mode || mode?.id || input.mode || fields.mode || '', ratio: input.ratio || fields.ratio || '16:9', resolution: input.resolution || fields.resolution || '360P', duration: Number(input.duration ?? fields.seconds ?? fields.duration ?? 1), width: Number(input.width ?? fields.width ?? 864), height: Number(input.height ?? fields.height ?? 480), audio: input.generateAudio ?? fields.generate_audio ?? fields.generateAudio ?? true }
  const attachments: CompleteAttachment[] = media.filter(item => item.url).map(item => ({
    id: createId(), type: item.kind === 'image' ? 'image' : 'file', name: item.name || `${item.kind}-${item.index}`,
    contentType: item.mime_type || `${item.kind}/${item.kind === 'image' ? 'png' : item.kind === 'video' ? 'mp4' : 'mpeg'}`, status: { type: 'complete' },
    content: [item.kind === 'image' ? { type: 'image', image: item.url, filename: item.name } : { type: 'file', data: item.url, mimeType: item.mime_type, filename: item.name }],
  }))
  return { config, prompt: String(prompt), attachments }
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
