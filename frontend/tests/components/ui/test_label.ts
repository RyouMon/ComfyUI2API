import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_link_field_when_provided_an_identifier', async () => {
  const { Label } = await load('components/ui/label.tsx')
  const html = render(h(Label, { htmlFor: 'secret' }, 'Token'))
  assert.match(html, /for="secret"/)
})
