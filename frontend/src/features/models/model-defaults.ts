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
