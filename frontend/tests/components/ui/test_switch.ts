import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_expose_checked_state_when_enabled', async () => {
  const { Switch } = await load('components/ui/switch.tsx')
  const html = render(h(Switch, { defaultChecked: true }))
  assert.match(html, /aria-checked="true"/)
})
