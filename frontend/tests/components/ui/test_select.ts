import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_expose_placeholder_when_value_is_missing', async () => {
  const { Select, SelectTrigger, SelectValue } = await load('components/ui/select.tsx')
  const html = render(h(Select, {}, h(SelectTrigger, {}, h(SelectValue, { placeholder: 'Pick one' }))))
  assert.match(html, />Pick one</)
})
