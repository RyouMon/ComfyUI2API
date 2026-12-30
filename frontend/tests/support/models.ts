import type { GenerationModel, Mode } from '../../src/lib/api.ts'
const textMode: Mode = { id: 'text', label: '文本生成', request_mode: 'text', images: 0, videos: 0, audios: 0 }
const refMode: Mode = {
  id: 'reference',
  label: '全能参考',
  request_mode: 'reference',
  images: 9,
  videos: 3,
  audios: 3,
  requires_visual: true,
}
const upscaleMode: Mode = {
  id: 'reference',
  label: '视频超分',
  request_mode: 'reference',
  images: 0,
  videos: 1,
  audios: 0,
  requires_visual: true,
}

export const regularVideo: GenerationModel = {
  id: 'minimaxh3',
  name: 'MiniMax H3',
  enabled: true,
  context_ir_enabled: true,
  ir_llms: [{ id: 'local', name: '本地', model: 'llm', api_model_id: 'minimaxh3:ir:local' }],
  capabilities: {
    modes: [textMode, refMode],
    ratios: ['auto', '16:9', '9:16', '3:4'],
    resolutions: ['480P', '720P', '1080P', 'custom'],
    duration: { min: 1, max: 15, step: 1 },
    audio: { toggle: false, default: true, description: '' },
    defaults: { mode: 'text', ratio: '16:9', resolution: '480P', duration: 5 },
    custom_dimensions: { min: 32, max: 4096, step: 32 },
  },
}

export const upscaleModel: GenerationModel = {
  id: 'minimax-h3-upscale-2k',
  name: 'MiniMax H3 · 超分 2K',
  enabled: true,
  context_ir_enabled: true,
  ir_llms: [{ id: 'local', name: '本地', model: 'llm', api_model_id: 'minimax-h3-upscale-2k:ir:local' }],
  config_json: {
    media_type: 'video',
    role: 'video_upscale',
    default_context_ir: false,
    max_input_duration: 6,
    ensure_audio_track: true,
    default_prompt: '<Video 1> is the exact reference video. Faithfully upscale to 2K.',
    parameters_schema: {
      type: 'object',
      properties: {
        steps: { type: 'string', enum: ['2', '3'], default: '2' },
        sharp_curve: { type: 'boolean', default: false },
        strength: { type: 'number', default: 1.0 },
      },
    },
  },
  capabilities: {
    modes: [upscaleMode],
    ratios: ['auto', '16:9', '9:16', '3:4'],
    resolutions: ['1080P', '2K', 'custom'],
    duration: { min: 1, max: 6, step: 1 },
    audio: { toggle: false, default: true, description: '默认保留输入视频原始音轨' },
    defaults: { mode: 'reference', ratio: 'auto', resolution: '2K', duration: 5 },
    custom_dimensions: { min: 32, max: 4096, step: 32 },
  },
}
