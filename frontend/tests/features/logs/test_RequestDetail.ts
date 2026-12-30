import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_show_progress_when_running_task_has_percentage', async () => {
  const { RequestDetail } = await load('features/logs/RequestDetail.tsx')
  const html = render(h(RequestDetail, { detail: { task_id: 'job', task: { status: 'in_progress', progress: 45 } } }))
  assert.match(html, /45%/)
})
