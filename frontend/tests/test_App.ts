import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render, stub } from './support/view.ts'

test('test_should_withhold_workspace_when_session_is_unverified', async (t) => {
  const { default: App } = await load('App.tsx')
  stub(t, 'location', { hash: '#models' })
  stub(t, 'history', { state: null })
  const html = render(h(App))
  assert.match(html, /正在检查登录状态/)
  assert.doesNotMatch(html, /退出登录/)
})
