import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_offer_chat_when_in_settings', async () => {
  const { WorkspaceHeader } = await load('components/layout/WorkspaceHeader.tsx')
  const html = render(h(WorkspaceHeader, { title: 'Settings', isChat: false }))
  assert.match(html, /返回对话/)
})
