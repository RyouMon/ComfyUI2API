import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, probe } from '../support/view.ts'

test('test_should_default_to_desktop_when_viewport_is_unknown', async () => {
  const { useIsMobile } = await load('hooks/use-mobile.tsx')
  assert.equal(probe(useIsMobile), false)
})
