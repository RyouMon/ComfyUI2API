import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_translate_failure_when_task_failed', async () => {
  const { RequestStatus } = await load('features/logs/RequestStatus.tsx')
  const html = render(h(RequestStatus, { status: 'failed' }))
  assert.match(html, /已失败|失败/)
})
