import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_disable_selection_when_field_locked', async () => {
  const { AdminSelect } = await load('components/ui/admin-select.tsx')
  const html = render(h(AdminSelect, { value: 'a', disabled: true }, h('option', { value: 'a' }, 'Item A')))
  assert.match(html, /role="combobox"[^>]*disabled=""/)
})
