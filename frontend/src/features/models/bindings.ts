export function infer(graph: any) {
  const result: any[] = annotatedBindings(graph)
  if (result.length) return result
  const add = (key: string, node: string, field: string) => {
    if (graph[node]?.inputs && field in graph[node].inputs && !result.some((binding) => binding.key === key))
      result.push({ key, label: key, node_id: node, field })
  }
  if (graph['3']?.inputs?.keyframe_role !== undefined) {
    for (const [key, node, field] of [
      ['prompt', '8', 'value'],
      ['seed', '60', 'noise_seed'],
      ['media_state', '2', 'media_state'],
      ['mode', '3', 'mode'],
      ['resolution', '3', 'resolution'],
      ['ratio', '3', 'aspect_ratio'],
      ['width', '3', 'width'],
      ['height', '3', 'height'],
      ['seconds', '3', 'seconds'],
      ['keyframe_role', '3', 'keyframe_role'],
      ['ref_image_size', '3', 'ref_image_size'],
      ['filename_prefix', '7', 'filename_prefix'],
    ])
      add(key, node, field)
    return result
  }
  for (const [id, node] of Object.entries<any>(graph)) {
    inferStandardBindings(node, add, id)
    inferImageBindings(node, add, id)
  }
  return result
}

function inferImageBindings(node: any, add: (key: string, node: string, field: string) => void, id: string) {
  if (node.class_type === 'AILab_OpenH3_Regenerate_2K') {
    for (const field of ['steps', 'sharp_curve', 'strength']) add('parameters.' + field, id, field)
  }
  if (/MiniMaxH3ImageConditioning|TextEncodeQwenImage21/.test(node.class_type)) {
    for (const field of ['prompt', 'width', 'height', 'negative_prompt']) add(field, id, field)
    add('images', id, 'images.image_1')
  }
}

function inferStandardBindings(node: any, add: (key: string, node: string, field: string) => void, id: string) {
  if (node.class_type === 'SaveImage' || node.class_type === 'SaveVideo') add('filename_prefix', id, 'filename_prefix')
  if (node.class_type === 'LoadVideo') add('video_1', id, 'file')
  if (node.class_type === 'VHS_LoadVideo') add('video_1', id, 'video')
  if (node.class_type === 'KSampler') add('seed', id, 'seed')
  if (node.class_type === 'RandomNoise') add('seed', id, 'noise_seed')
  inferLatentSize(node, add, id)
  if (node.class_type === 'CLIPTextEncode') add(/negative|反向|负面/i.test(node._meta?.title || '') ? 'negative_prompt' : 'prompt', id, 'text')
  if (node.class_type === 'MiniMaxH3ReferenceToVideo') add('prompt', id, 'prompt')
}

function inferLatentSize(node: any, add: (key: string, node: string, field: string) => void, id: string) {
  if (/Empty.*LatentImage/.test(node.class_type)) {
    for (const field of ['width', 'height', 'batch_size']) add(field === 'batch_size' ? 'n' : field, id, field)
  }
}

function annotatedBindings(graph: any) {
  const result: any[] = []
  for (const [id, node] of Object.entries<any>(graph)) {
    for (const [field, key] of Object.entries<any>(node._meta?.comfyui2api || {})) {
      if (field in node.inputs) result.push({ key, label: key, node_id: id, field })
    }
  }
  return result
}

export function videoBindingIssue(workflow: any) {
  if (!workflow.api_json || workflow.enabled === false) return
  const inputs = workflow.input_bindings || []
  if (!inputs.some((binding: any) => ['video_1', 'input_video', 'media_state'].includes(binding.key))) {
    return '请将视频加载节点的输入绑定到 video_1。'
  }
  if (!workflow.output_node_id) return '请选择保存超分视频的输出节点。'
}
