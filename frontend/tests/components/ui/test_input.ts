import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_hide_value_when_password_field_requested', async () => {
  const { Input } = await load('components/ui/input.tsx')
  const html = render(h(Input, { type: 'password', autoComplete: 'current-password' }))
  assert.match(html, /type="password"/)
})
