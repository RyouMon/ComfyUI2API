import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, probe, stub } from '../support/view.ts'

test('test_should_guard_unsaved_edit_when_attempting_to_leave', async (t) => {
  const { useSettingsNavigation } = await load('app/use-settings-navigation.ts')
  stub(t, 'location', { hash: '#models/edit/m1' })
  stub(t, 'history', { state: null })
  stub(t, 'window', new EventTarget())
  const { route, navigation, canLeave } = probe(() => useSettingsNavigation(async () => false))
  assert.equal(route.editor.id, 'm1')
  assert.equal(await canLeave(), true)
  navigation.onDirtyChange(true)
  assert.equal(await canLeave(), false)
})
