import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_report_mixed_when_selection_is_partial', async () => {
  const { Checkbox } = await load('components/ui/checkbox.tsx')
  const html = render(h(Checkbox, { checked: 'indeterminate' }))
  assert.match(html, /aria-checked="mixed"/)
})
