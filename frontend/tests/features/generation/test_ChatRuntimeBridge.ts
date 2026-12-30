import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load } from '../../support/view.ts'

test('test_should_combine_warnings_when_draft_loses_model_and_files', async () => {
  const { draftNotice } = await load('features/generation/ChatRuntimeBridge.ts')
  const notes: string[] = []
  draftNotice({ modelAvailable: false, requestedModelId: 'removed', missingMediaCount: 2 }, 1, (text: string) => notes.push(text))
  assert.equal(notes.length, 1)
  assert.match(notes[0], /removed.*3 份历史素材/)
})
