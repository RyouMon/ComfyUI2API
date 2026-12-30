import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_offer_chat_when_in_settings', async () => {
  const { WorkspaceHeader } = await load('components/layout/WorkspaceHeader.tsx')
  const html = render(h(WorkspaceHeader, { title: 'Settings', isChat: false, onSwitchWorkspace: () => {} }))
  assert.match(html, /返回对话/)
  assert.match(html, /Settings/)
  assert.doesNotMatch(html, /退出登录/)
})

test('test_should_omit_subtitle_when_in_chat', async () => {
  const { WorkspaceHeader } = await load('components/layout/WorkspaceHeader.tsx')
  const html = render(h(WorkspaceHeader, { title: '', isChat: true, onSwitchWorkspace: () => {} }))
  assert.match(html, /<h1 id="workspace-title"[^>]*>ComfyUI2API<\/h1>/)
  assert.doesNotMatch(html, /对话式媒体创作/)
  assert.doesNotMatch(html, /退出登录/)
})
