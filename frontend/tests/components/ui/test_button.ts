import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_disable_submission_when_busy', async () => {
  const { Button } = await load('components/ui/button.tsx')
  const html = render(h(Button, { disabled: true, type: 'submit' }, 'Save'))
  assert.match(html, /<button[^>]*disabled=""/)
})
