import assert from 'node:assert/strict'
import { test } from 'node:test'
import { infer } from '../../../src/features/models/bindings.ts'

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
