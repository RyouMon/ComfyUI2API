import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_require_confirmation_when_changing_password', async () => {
  const { SecurityPanel } = await load('features/security/SecurityPanel.tsx')
  const html = render(h(SecurityPanel, {}))
  assert.match(html, /确认新密码/)
})
