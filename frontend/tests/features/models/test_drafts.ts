import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, stub } from '../../support/view.ts'

test('test_should_keep_raw_config_when_draft_is_incomplete', async (t) => {
  const store = new Map()
  stub(t, 'window', {
    localStorage: {
      setItem: (k: string, v: string) => store.set(k, v),
      getItem: (k: string) => store.get(k),
      removeItem: (k: string) => store.delete(k),
    },
  })
  const { saveDraft, readDraft, removeDraft } = await load('features/models/drafts.ts')
  saveDraft('a/b', { id: 'b' }, 'a', '{"draft":')
  assert.equal(readDraft('a/b')?.rawConfigText, '{"draft":')
  removeDraft('a/b')
  assert.equal(readDraft('a/b'), null)
})
