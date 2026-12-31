import assert from 'node:assert/strict'
import { test } from 'node:test'
import { infer, videoBindingIssue } from '../../../src/features/models/bindings.ts'

test('test_should_map_keyframe_controls_when_loading_h3_workflow', () => {
  const graph = { '3': { inputs: { keyframe_role: 'start', aspect_ratio: '16:9' } }, '60': { inputs: { noise_seed: 0 } } }
  assert.deepEqual(
    infer(graph).map((b) => [b.key, b.node_id, b.field]),
    [
      ['seed', '60', 'noise_seed'],
      ['ratio', '3', 'aspect_ratio'],
      ['keyframe_role', '3', 'keyframe_role'],
    ],
  )
})

test('test_should_detect_single_video_inputs_when_importing_upscale_workflows', () => {
  for (const [class_type, field] of [['LoadVideo', 'file'], ['VHS_LoadVideo', 'video']]) {
    const binding = infer({ load: { class_type, inputs: { [field]: 'clip.mp4' } } })
    assert.deepEqual(binding.map((item) => [item.key, item.node_id, item.field]), [['video_1', 'load', field]])
  }
})

test('test_should_detect_missing_video_or_output_bindings_when_saving_an_upscale_workflow', () => {
  const workflow = { api_json: '{}', input_bindings: [{ key: 'video_1' }], output_node_id: '7' }
  assert.equal(videoBindingIssue(workflow), undefined)
  assert.match(videoBindingIssue({ ...workflow, input_bindings: [] })!, /video_1/)
  assert.match(videoBindingIssue({ ...workflow, output_node_id: '' })!, /输出节点/)
  assert.equal(videoBindingIssue({ path: 'on-server' }), undefined)
})
