import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load } from '../../support/view.ts'

test('test_should_preserve_query_when_building_download_link', async () => {
  const { outputDownloadUrl } = await load('features/logs/OutputDialog.tsx')
  assert.equal(outputDownloadUrl('/files/a?token=abc'), '/files/a?token=abc&download=true')
  assert.equal(outputDownloadUrl('/files/b'), '/files/b?download=true')
})
