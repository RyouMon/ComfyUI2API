import type { EditorNavigation, Page, RemoveFunction, SaveFunction } from '@/lib/settings-route'

export const imageGeneration = {
  modes: ['text'],
  ratios: ['auto', '1:1', '16:9', '9:16', '4:3', '3:4'],
  resolutions: ['1MP', 'custom'],
  max_images: 0,
  max_outputs: 4,
  negative_prompt: true,
  output_formats: ['png', 'jpeg', 'webp'],
  custom_dimensions: { min: 512, max: 4096, step: 16 },
  defaults: { mode: 'text', ratio: '1:1', resolution: '1MP', output_format: 'png' },
}

export function emptyWorkflow() {
  return { id: 'default', name: '默认工作流', api_json: '', input_bindings: [], comfyui_instance_id: null, output_node_id: '', enabled: true }
}

export function newUpscaleWorkflow(instances: { id: string; kind?: string; enabled: boolean }[]) {
  const available = instances.filter((item) => item.kind !== 'tela' && item.enabled)
  return {
    id: 'video-upscale', name: '自定义视频超分', description: '', enabled: true,
    comfyui_instance_id: available.length === 1 ? available[0].id : '',
    context_ir_enabled: false, ir_provider_ids: [],
    config_json: {
      media_type: 'video', role: 'video_upscale', default_context_ir: false, auto_chunk: false,
      ensure_audio_track: false, max_input_duration: 6,
      generation: {
        modes: ['reference'], max_images: 0, max_videos: 1, max_audios: 0,
        resolutions: ['1080P', '2K', 'custom'], defaults: { mode: 'reference', ratio: 'auto', resolution: '2K' },
      },
    },
    workflows: [{ ...emptyWorkflow(), name: '视频超分' }],
  }
}

export function telaDefaults(backend_id: string, image: boolean) {
  return {
    comfyui_instance_id: '',
    context_ir_enabled: false,
    workflows: [],
    plans: [{
      kind: 'tela', backend_id, upstream_model: '', mode_models: {},
      default_sampling_profile: 'tela-default', sampling_profiles: { 'tela-default': {} },
    }],
    config_json: image
      ? { media_type: 'image', generation: { ...imageGeneration, negative_prompt: false, custom_dimensions: { ...imageGeneration.custom_dimensions, step: 32 } } }
      : { media_type: 'video', generation: { modes: ['text'] } },
  }
}

export function selectBackend(current: any, backend: { id: string; kind?: string }) {
  const plan = current.plans?.[0]
  const image = current.config_json.media_type === 'image'
  if (backend.kind === 'tela') {
    return plan ? { plans: [{ ...plan, backend_id: backend.id }] } : telaDefaults(backend.id, image)
  }
  if (!plan) return { comfyui_instance_id: backend.id }
  return {
    plans: undefined, workflows: [emptyWorkflow()], comfyui_instance_id: backend.id, context_ir_enabled: true,
    config_json: { media_type: image ? 'image' : 'video', generation: image ? imageGeneration : undefined },
  }
}

export function newModel(instances: any[]) {
  const enabledInstances = instances.filter((item: any) => item.enabled)
  return {
    id: '',
    name: '',
    description: '',
    enabled: true,
    context_ir_enabled: true,
    ir_provider_ids: [],
    comfyui_instance_id: enabledInstances.length === 1 ? enabledInstances[0].id : '',
    config_json: { media_type: 'image', generation: imageGeneration },
    workflows: [emptyWorkflow()],
    ...(enabledInstances.length === 1 && enabledInstances[0].kind === 'tela' ? telaDefaults(enabledInstances[0].id, false) : {}),
  }
}

export type ModelProps = {
  data: { videoModels: any[]; modelPresets?: any[]; modelGuides: any[]; comfyuiInstances: any[] }
  navigation: EditorNavigation
  onNavigate: (page: Page) => void
  onRefresh: () => Promise<void>
  save: SaveFunction
  remove: RemoveFunction
}
