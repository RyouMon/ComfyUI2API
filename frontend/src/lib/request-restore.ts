import type { CompleteAttachment } from '@assistant-ui/react'
import type { ChatConfig } from './chat-store'
import { api, type Capabilities, type GenerationModel } from './api.ts'
import { defaultGenerationRatio } from './generation-input.ts'
import { standaloneConfig, telaVideoPlan } from './tela-upscale.ts'
import { createId } from './ids.ts'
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
  const rawPrompt = restorePrompt(input, fields, normalized)
  const media: any[] = orderRequestMedia(detail, fields, normalized, input)

  const { model, publicId, resolvedModelId } = restoreModel(input, fields, normalized, detail, models)
  const caps = model?.capabilities
  const isImage = model?.config_json?.media_type === 'image' || normalized.media_type === 'image'

  const { matchedMode, aliasedMode } = restoreMode(input, fields, media, normalized, caps)

  const { irProviderId, contextIR } = restoreProvider(input, detail, model, fields, normalized, publicId)

  const rawParams = requestParameters(input, fields, normalized)
  const parameters: Record<string, unknown> = restoreParameters(model, rawParams)

  const { rawRatio, rawResolution } = restoreRatio(input, fields, normalized, caps, isImage)
  const config: ChatConfig = {
    modelId: resolvedModelId,
    irProviderId,
    apiModelId: undefined,
    contextIR,
    refreshMediaUnderstanding: Boolean(
      input.refresh_media_understanding ?? fields.refresh_media_understanding ?? normalized.refresh_media_understanding,
    ),
    modeId: matchedMode?.id || aliasedMode || '',
    ratio: rawRatio,
    resolution: rawResolution,
    duration: restoreDuration(input, fields, normalized, caps),
    ...restoreDimensions(input, fields, normalized),
    ...restoredImageConfig(input, fields, normalized),
    ...(Object.keys(parameters).length ? { parameters } : {}),
  }

  const prompt = restoreComposerPrompt(input, normalized, model, rawPrompt)

  const { attachments, missingMediaCount }: { attachments: CompleteAttachment[]; missingMediaCount: number } = restoreAttachments(media)
  const session = restoredSession(input, normalized, model, caps, publicId, resolvedModelId)
  const result = { ...session, config, prompt, attachments, missingMediaCount }
  if (parameters.tela_upscale === 'standalone') return restoreUpscaler(result, model)
  return result
}

function restoreUpscaler(result: RestoredSubmission, model?: GenerationModel): RestoredSubmission {
  if (!model || !telaVideoPlan(model)?.upscaler) return { ...result, prompt: '', modelAvailable: false }
  return { ...result, prompt: '', config: standaloneConfig(model) }
}

function restoredSession(
  input: any,
  normalized: any,
  model: GenerationModel | undefined,
  caps: Capabilities | undefined,
  publicId: string,
  resolvedModelId: string,
) {
  const rawSessionId = input.metadata?.session_id || normalized.metadata?.session_id
  return {
    sessionId: typeof rawSessionId === 'string' && rawSessionId.trim() ? rawSessionId.trim() : undefined,
    modelAvailable: Boolean(model && model.enabled && caps?.modes?.length),
    requestedModelId: resolvedModelId || publicId,
  }
}

function restoreAttachments(media: any[]) {
  const missingMediaCount = media.filter((item) => !item.url).length
  const attachments: CompleteAttachment[] = media
    .filter((item) => item.url)
    .map((item) => ({
      id: createId(),
      type: item.kind === 'image' ? 'image' : 'file',
      name: item.name || `${item.kind}-${item.index}`,
      contentType: item.mime_type || `${item.kind}/${item.kind === 'image' ? 'png' : item.kind === 'video' ? 'mp4' : 'mpeg'}`,
      status: { type: 'complete' },
      content: [
        item.kind === 'image'
          ? { type: 'image', image: item.url, filename: item.name }
          : { type: 'file', data: item.url, mimeType: item.mime_type, filename: item.name },
      ],
    }))
  return { attachments, missingMediaCount }
}

function restoreComposerPrompt(input: any, normalized: any, model: GenerationModel | undefined, rawPrompt: string) {
  const action = input.metadata?.action || normalized.metadata?.action
  const defaultPrompt = typeof model?.config_json?.default_prompt === 'string' ? model.config_json.default_prompt.trim() : ''
  const prompt = action === 'upscale_2k' && defaultPrompt && rawPrompt.trim() === defaultPrompt ? '' : rawPrompt
  return prompt
}

function restoreDuration(input: any, fields: any, normalized: any, caps: Capabilities | undefined): number {
  return Number(input.duration ?? fields.seconds ?? fields.duration ?? normalized.seconds ?? caps?.defaults.duration ?? 1)
}

function restoreImageOptions(input: any, fields: any, normalized: any) {
  const rawN = input.n ?? fields.n ?? normalized.n
  const rawOutputFormat = input.output_format ?? fields.output_format ?? normalized.output_format
  const rawNegativePrompt = input.negative_prompt ?? fields.negative_prompt ?? normalized.negative_prompt
  return { rawN, rawOutputFormat, rawNegativePrompt }
}

function restoreRatio(input: any, fields: any, normalized: any, caps: Capabilities | undefined, isImage: boolean) {
  const rawResolution = String(
    input.resolution || fields.resolution || normalized.resolution || caps?.defaults.resolution || (isImage ? '1MP' : '480P'),
  )
  const rawRatio = String(
    input.ratio || normalized.requested_ratio || fields.ratio || normalized.ratio || defaultGenerationRatio(caps) || (isImage ? '1:1' : '16:9'),
  )
  return { rawRatio, rawResolution }
}

function restoreParameters(model: GenerationModel | undefined, rawParams: any) {
  const allowedParamKeys = new Set(Object.keys(model?.config_json?.parameters_schema?.properties || {}))
  const parameters: Record<string, unknown> = {}
  if (rawParams) {
    for (const [key, value] of Object.entries(rawParams)) {
      if (value !== undefined && (!allowedParamKeys.size || allowedParamKeys.has(key))) {
        parameters[key] = value
      }
    }
  }
  return parameters
}

function requestParameters(input: any, fields: any, normalized: any) {
  return input.parameters && typeof input.parameters === 'object'
    ? input.parameters
    : fields.parameters && typeof fields.parameters === 'object'
      ? fields.parameters
      : normalized.parameters && typeof normalized.parameters === 'object'
        ? normalized.parameters
        : undefined
}

function restoreProvider(input: any, detail: any, model: GenerationModel | undefined, fields: any, normalized: any, publicId: string) {
  const contextIR =
    typeof input.context_ir === 'boolean'
      ? input.context_ir
      : detail?.mode === 'direct'
        ? false
        : detail?.mode === 'context-ir'
          ? true
          : model?.config_json?.default_context_ir !== undefined
            ? Boolean(model.config_json.default_context_ir)
            : true

  const irProviderId =
    fields.ir_provider_id || normalized.ir_provider_id || model?.ir_llms?.find((p) => p.api_model_id === publicId)?.id || model?.ir_llms?.[0]?.id
  return { irProviderId, contextIR }
}

function restoreMode(input: any, fields: any, media: any[], normalized: any, caps: Capabilities | undefined) {
  const first = Boolean(input.firstFrame || fields.firstFrame || media.some((item) => item.role === 'first_frame'))
  const last = Boolean(input.lastFrame || fields.lastFrame || media.some((item) => item.role === 'last_frame'))
  const rawModeKey = String(fields.generation_mode || normalized.generation_mode || input.mode || fields.mode || '')
  const aliasedMode = PUBLIC_MODE_ALIASES[rawModeKey] || rawModeKey
  const matchedMode =
    caps?.modes.find((item) => item.id === aliasedMode) ||
    caps?.modes.find((item) =>
      first || last
        ? Boolean(item.first_frame) === first && Boolean(item.last_frame) === last
        : item.request_mode === (input.mode || fields.mode) && !item.first_frame && !item.last_frame,
    ) ||
    (media.length > 0 ? caps?.modes.find((item) => item.id === 'reference') : caps?.modes.find((item) => item.id === 'text')) ||
    caps?.modes[0]
  return { matchedMode, aliasedMode }
}

function restoreModel(input: any, fields: any, normalized: any, detail: any, models: GenerationModel[]) {
  const publicId = String(input.model || fields.model || normalized.model || detail?.model_id || '')
  const resolvedModelId = String(
    fields.base_model_id ||
      normalized.base_model_id ||
      models.find((m) => m.ir_llms?.some((p) => p.api_model_id === publicId))?.id ||
      (publicId.includes(':ir:') ? publicId.split(':ir:')[0] : publicId),
  )
  const model = models.find((item) => item.id === resolvedModelId)
  return { model, publicId, resolvedModelId }
}

function orderRequestMedia(detail: any, fields: any, normalized: any, input: any) {
  const media: any[] = Array.isArray(detail?.media) ? [...detail.media] : []
  const referenceOrder: any[] = fields.referenceOrder || normalized.referenceOrder || input.referenceOrder || []
  const order = new Map(referenceOrder.map((item, index) => [`${item.type}:${item.index}`, index]))
  media.sort(
    (a, b) =>
      (order.get(`${a.kind}:${a.index}`) ?? 10000 + (Number(a.index) || 0)) - (order.get(`${b.kind}:${b.index}`) ?? 10000 + (Number(b.index) || 0)),
  )
  return media
}

function restorePrompt(input: any, fields: any, normalized: any) {
  const contentPrompt = Array.isArray(input.content)
    ? input.content
        .filter((part: any) => part && part.type === 'text' && typeof part.text === 'string')
        .map((part: any) => part.text)
        .join('\n')
        .trim()
    : ''
  const rawPrompt = String(
    input.other?.composer_prompt ??
      fields.other?.composer_prompt ??
      (typeof input.prompt === 'string' && input.prompt.trim() ? input.prompt : undefined) ??
      (contentPrompt || undefined) ??
      (typeof normalized.original_prompt === 'string' && normalized.original_prompt.trim() ? normalized.original_prompt : undefined) ??
      fields.prompt ??
      normalized.prompt ??
      '',
  )
  return rawPrompt
}

export async function legacySubmission(taskId: string, models: GenerationModel[]) {
  const detail = await api(`/admin/tasks/${encodeURIComponent(taskId)}/detail`)
  return submissionFromRequestDetail(detail, models)
}

function restoredImageConfig(input: any, fields: any, normalized: any) {
  const { rawN, rawOutputFormat, rawNegativePrompt } = restoreImageOptions(input, fields, normalized)

  return {
    ...(rawN !== undefined ? { n: Number(rawN) } : {}),
    ...(typeof rawOutputFormat === 'string' && rawOutputFormat ? { outputFormat: rawOutputFormat } : {}),
    ...(typeof rawNegativePrompt === 'string' && rawNegativePrompt ? { negativePrompt: rawNegativePrompt } : {}),
  }
}

function restoreDimensions(input: any, fields: any, normalized: any) {
  return {
    width: Number(input.width ?? fields.width ?? normalized.width ?? 864),
    height: Number(input.height ?? fields.height ?? normalized.height ?? 480),
  }
}
