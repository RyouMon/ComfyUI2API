import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_show_list_controls_when_task_is_unselected', async () => {
  const { RequestLogs } = await load('features/logs/RequestLogs.tsx')
  const html = render(h(RequestLogs, {}))
  assert.match(html, /刷新记录/)
})
