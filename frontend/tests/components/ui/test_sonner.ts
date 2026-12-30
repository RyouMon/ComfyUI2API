import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, probe } from '../../support/view.ts'

test('test_should_shorten_notifications_when_in_settings', async () => {
  const { Toaster } = await load('components/ui/sonner.tsx')
  const settings = probe(() => Toaster({ settings: true })).props
  const chat = probe(() => Toaster({})).props
  assert.equal(settings.position, 'bottom-center')
  assert.ok(settings.duration < chat.duration)
})
