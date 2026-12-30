import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildEventTimeline, computeTaskTotalDuration, formatStepDuration, isAlreadyUpscaled } from '../../../src/features/logs/records.ts'

test('test_should_prevent_duplicate_upscale_when_inferred_from_output', () => {
  assert.equal(isAlreadyUpscaled({ final_fields: { resolution: '2k' } }), true)
  assert.equal(isAlreadyUpscaled({ input: { metadata: { action: 'upscale_2k' } } }), true)
  assert.equal(isAlreadyUpscaled({ final_fields: { resolution: '720P' } }), false)
})

test('test_should_merge_duplicate_queued_events_and_strip_trailing_statuses_when_building_timeline', () => {
  assert.equal(formatStepDuration(0.2), '< 1ms')
  assert.equal(formatStepDuration(42), '42ms')
  assert.equal(formatStepDuration(19_240), '19.2秒')
  assert.equal(formatStepDuration(73_000), '1分 13秒')
  const events = [
    { at: '2026-12-30T10:00:00.000Z', stage: 'queued', status: 'queued' },
    { at: '2026-12-30T10:00:00.048Z', stage: 'queued', status: 'running' },
    { at: '2026-12-30T10:00:00.073Z', stage: 'preparing_inputs', status: 'running' },
    { at: '2026-12-30T10:00:09.773Z', stage: 'writing_prompt', status: 'running' },
    { at: '2026-12-30T10:00:28.973Z', stage: 'preparing_inputs', status: 'running' },
    { at: '2026-12-30T10:00:29.010Z', stage: 'generating', status: 'running' },
    { at: '2026-12-30T10:01:42.010Z', stage: 'finished', status: 'completed' },
  ]
  const timeline = buildEventTimeline(events, { taskStatus: 'completed' })
  assert.deepEqual(
    timeline.map((item) => ({ title: item.title, label: item.durationLabel, kind: item.artifactKind })),
    [
      { title: '排队中', label: '耗时 73ms', kind: undefined },
      { title: '准备素材', label: '耗时 9.7秒', kind: 'input' },
      { title: '编写提示词', label: '耗时 19.2秒', kind: 'ir' },
      { title: '上传素材', label: '耗时 37ms', kind: undefined },
      { title: 'ComfyUI 生成中', label: '耗时 1分 13秒', kind: 'generating' },
      { title: '已完成', label: '总耗时 1分 42秒', kind: 'result' },
    ],
  )
  assert.equal(computeTaskTotalDuration(events, { taskStatus: 'completed' }), '1分 42秒')
})

test('test_should_reset_run_origin_when_failed_task_is_retried', () => {
  const events = [
    { at: '2026-12-30T10:00:00.000Z', stage: 'queued', status: 'queued' },
    { at: '2026-12-30T10:00:10.000Z', stage: 'finished', status: 'failed' },
    { at: '2026-12-30T12:00:00.000Z', stage: 'queued', status: 'queued' },
    { at: '2026-12-30T12:00:02.000Z', stage: 'generating', status: 'in_progress' },
  ]
  const now = Date.parse('2026-12-30T12:00:14.900Z')
  const timeline = buildEventTimeline(events, { taskStatus: 'in_progress', now })
  assert.equal(timeline[1].title, '失败')
  assert.equal(timeline[1].durationLabel, '总耗时 10秒')
  assert.equal(timeline[3].durationLabel, '已耗时 12秒')
  assert.equal(computeTaskTotalDuration(events, { taskStatus: 'in_progress', now }), '已耗时 14秒')
})
