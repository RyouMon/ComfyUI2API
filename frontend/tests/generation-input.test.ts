import { test } from 'node:test'
import assert from 'node:assert/strict'
import type { GenerationModel, Mode } from '../src/lib/api.ts'
import type { ChatConfig, ChatMessage } from '../src/lib/chat-store.ts'
import { generationBody } from '../src/lib/chat-generation.ts'
import { compatibleMediaMode, configDefaults, defaultGenerationRatio, modelMediaAccept, reconcileGenerationConfig, validateGenerationMedia } from '../src/lib/generation-input.ts'

const text: Mode = { id: 'text', label: '文本生成', request_mode: 'text', images: 0, videos: 0, audios: 0 }
const reference: Mode = { id: 'reference', label: '全能参考', request_mode: 'reference', images: 9, videos: 3, audios: 3, requires_visual: true }
const video: GenerationModel = {
  id: 'video', name: '视频模型', enabled: true, context_ir_enabled: true,
  ir_llms: [{ id: 'local', name: '本地', model: 'llm', api_model_id: 'video:ir:local' }],
  capabilities: { modes: [text, { ...text, id: 'first', label: '首帧生成', images: 1, first_frame: true }, reference], ratios: ['16:9', '3:4'], resolutions: ['360P', 'custom'], duration: { min: 1, max: 15, step: 1 }, audio: { toggle: false, default: true, description: '' }, defaults: { mode: 'text', ratio: '16:9', resolution: '360P', duration: 1 }, custom_dimensions: { min: 32, max: 4096, step: 32 } },
}
const image: GenerationModel = {
  ...video, id: 'image', name: '图像模型', config_json: { media_type: 'image' },
  ir_llms: [{ id: 'local', name: '本地', model: 'llm', api_model_id: 'image:ir:local' }],
  capabilities: { ...video.capabilities!, modes: [text, { ...reference, label: '参考图生成', images: 16, videos: 0, audios: 0 }], resolutions: ['4MP', 'custom'], duration: { min: 1, max: 1, step: 1 }, audio: { toggle: false, default: false, description: '' }, defaults: { mode: 'text', ratio: '3:4', resolution: '4MP', duration: 1 }, n: { min: 1, max: 4, default: 1 }, output_formats: ['png', 'webp'], custom_dimensions: { min: 512, max: 8192, step: 32 } },
}
const config: ChatConfig = { modelId: 'video', apiModelId: 'video:ir:local', irProviderId: 'local', modeId: 'reference', ratio: '3:4', resolution: '360P', duration: 15, width: 320, height: 240, audio: true }
const clip = { kind: 'video' as const, name: 'reference.mp4', size: 3000 }
const picture = { kind: 'image' as const, name: 'reference.png', size: 1000 }

test('switching from video to image detects the retained video before submission and preserves the source', () => {
  const media = [clip]
  assert.equal(validateGenerationMedia(video, 'reference', media), undefined)
  const selected = reconcileGenerationConfig({ ...config, modelId: image.id }, image, video)
  assert.match(validateGenerationMedia(image, selected.modeId, media)!, /图像模型.*不支持视频素材.*reference.mp4/)
  assert.equal(selected.apiModelId, undefined)
  assert.deepEqual(media, [clip])
  assert.equal(validateGenerationMedia(video, 'reference', media), undefined)
})

test('model switch synchronously preserves compatible choices and replaces unsupported video parameters', () => {
  const selected = reconcileGenerationConfig({ ...config, n: 9, outputFormat: 'tiff' }, image, video)
  assert.equal(selected.modelId, 'image')
  assert.equal(selected.modeId, 'reference')
  assert.equal(selected.ratio, '3:4')
  assert.equal(selected.resolution, '4MP')
  assert.equal(selected.duration, 1)
  assert.equal(selected.audio, false)
  assert.equal(selected.irProviderId, 'local')
  assert.equal(selected.n, 1)
  assert.equal(selected.outputFormat, 'png')
  assert.equal(selected.width, 512)
  assert.equal(selected.height, 512)
  assert.equal(validateGenerationMedia(image, selected.modeId, [picture]), undefined)
})

test('first frame mode maps to image reference mode rather than silently becoming text-only', () => {
  const selected = reconcileGenerationConfig({ ...config, modeId: 'first' }, image, video)
  assert.equal(selected.modeId, 'reference')
  assert.equal(validateGenerationMedia(image, selected.modeId, [picture]), undefined)
})

test('compatible image settings survive subsequent model reconciliation', () => {
  const selected = reconcileGenerationConfig({ ...config, modelId: 'image', apiModelId: 'image:ir:local', resolution: 'custom', width: 1024, height: 768, n: 3, outputFormat: 'webp' }, image, image)
  assert.equal(selected.apiModelId, 'image:ir:local')
  assert.equal(selected.resolution, 'custom')
  assert.equal(selected.width, 1024)
  assert.equal(selected.height, 768)
  assert.equal(selected.n, 3)
  assert.equal(selected.outputFormat, 'webp')
  assert.deepEqual(reconcileGenerationConfig(selected, image), selected)
})

test('file chooser types follow model capabilities instead of the previous video model', () => {
  assert.equal(modelMediaAccept(video), 'image/*,video/*,audio/*')
  assert.equal(modelMediaAccept(image), 'image/*')
  assert.equal(modelMediaAccept({ ...image, capabilities: { ...image.capabilities!, modes: [text] } }), '')
})

test('preflight suggests only a mode compatible with all current references', () => {
  assert.equal(compatibleMediaMode(image, 'text', [picture])?.id, 'reference')
  assert.equal(compatibleMediaMode(image, 'text', [clip]), undefined)
  assert.equal(compatibleMediaMode(video, 'first', [clip])?.id, 'reference')
  assert.equal(compatibleMediaMode(image, 'reference', [])?.id, 'text')
})

test('reference requirements, count limits and size limits stay enforced', () => {
  assert.match(validateGenerationMedia(image, 'reference', [])!, /至少一张参考图片/)
  assert.match(validateGenerationMedia(image, 'reference', Array(17).fill(picture))!, /最多支持 16 个图片/)
  assert.match(validateGenerationMedia(image, 'reference', [picture], 10)!, /素材总大小超过限制/)
  assert.equal(validateGenerationMedia(image, 'text', []), undefined)
  const audioOnlyRef = { kind: 'audio' as const, name: 'voice.wav', size: 1200 }
  assert.match(validateGenerationMedia(video, 'reference', [audioOnlyRef])!, /至少一张参考图片或一个参考视频/)
  const magiVideo: GenerationModel = {
    ...video,
    capabilities: { ...video.capabilities!, modes: [text, { ...reference, requires_visual: false }] },
  }
  assert.equal(validateGenerationMedia(magiVideo, 'reference', [audioOnlyRef]), undefined)
  assert.match(validateGenerationMedia(magiVideo, 'reference', [])!, /至少一个参考素材/)
})

test('unavailable mode/model and provider selections cannot silently inherit old API identities', () => {
  assert.match(validateGenerationMedia(image, 'first', [picture])!, /选择可用/)
  assert.match(validateGenerationMedia({ ...image, enabled: false }, 'reference', [picture])!, /选择可用/)
  const selected = reconcileGenerationConfig({ ...config, irProviderId: 'removed-provider' }, image, video)
  assert.equal(selected.irProviderId, 'local')
  assert.equal(selected.apiModelId, undefined)
})

test('auto ratio and refresh media understanding toggle survive reconciliation and serialize cleanly', () => {
  const autoVideo: GenerationModel = { ...video, capabilities: { ...video.capabilities!, ratios: ['auto', '16:9', '3:4'] } }
  const autoImage: GenerationModel = { ...image, capabilities: { ...image.capabilities!, ratios: ['auto', '1:1', '3:4'] } }
  const reconciled = reconcileGenerationConfig({ ...config, ratio: 'auto', refreshMediaUnderstanding: true }, autoImage, autoVideo)
  assert.equal(reconciled.ratio, 'auto')
  assert.equal(reconciled.refreshMediaUnderstanding, true)

  const message: ChatMessage = {
    id: 'msg-1',
    threadId: 'thread-1',
    role: 'user',
    createdAt: '2026-12-05T10:00:00Z',
    content: [{ type: 'text', text: '保持原图构图，换成夜景' }, { type: 'image', image: 'data:image/png;base64,AAAA', filename: 'source.png' }],
    metadata: { custom: {} },
  }

  const withRefresh = generationBody(message, { ...reconciled, modeId: 'reference', contextIR: true, refreshMediaUnderstanding: true }, [autoImage], 10_000_000) as any
  assert.equal(withRefresh.ratio, 'auto')
  assert.equal(withRefresh.refresh_media_understanding, true)

  const defaultCache = generationBody(message, { ...reconciled, modeId: 'reference', contextIR: true, refreshMediaUnderstanding: false }, [autoImage], 10_000_000) as any
  assert.equal(defaultCache.ratio, 'auto')
  assert.equal('refresh_media_understanding' in defaultCache, false)

  const directMode = generationBody(message, { ...reconciled, modeId: 'reference', contextIR: false, refreshMediaUnderstanding: true }, [autoImage], 10_000_000) as any
  assert.equal(directMode.context_ir, false)
  assert.equal('refresh_media_understanding' in directMode, false)
})

test('frontend defaults both image and video ratio to auto even when backend capability default is concrete', () => {
  const autoVideo: GenerationModel = {
    ...video,
    capabilities: { ...video.capabilities!, ratios: ['auto', '16:9', '9:16', '3:4'], defaults: { ...video.capabilities!.defaults, ratio: '16:9' } },
  }
  const autoImage: GenerationModel = {
    ...image,
    capabilities: { ...image.capabilities!, ratios: ['auto', '1:1', '16:9', '3:4'], defaults: { ...image.capabilities!.defaults, ratio: '1:1' } },
  }

  assert.equal(defaultGenerationRatio(autoVideo.capabilities), 'auto')
  assert.equal(defaultGenerationRatio(autoImage.capabilities), 'auto')
  assert.equal(configDefaults(autoVideo).ratio, 'auto')
  assert.equal(configDefaults(autoImage).ratio, 'auto')
  assert.equal(configDefaults(undefined).ratio, 'auto')

  // Initial mount before models arrive -> reconcile onto video or image keeps auto
  const fromEmptyToVideo = reconcileGenerationConfig(configDefaults(undefined), autoVideo)
  assert.equal(fromEmptyToVideo.ratio, 'auto')
  const fromVideoToImage = reconcileGenerationConfig({ ...fromEmptyToVideo, modelId: autoImage.id }, autoImage, autoVideo)
  assert.equal(fromVideoToImage.ratio, 'auto')

  // Switching from an unsupported concrete ratio falls back to auto rather than 1:1
  const fallbackToAuto = reconcileGenerationConfig({ ...fromEmptyToVideo, ratio: '21:9', modelId: autoImage.id }, autoImage, autoVideo)
  assert.equal(fallbackToAuto.ratio, 'auto')
})
