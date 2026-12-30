import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load } from '../../support/view.ts'

test('test_should_recognize_video_when_browser_omits_mime_type', async () => {
  const { mimeOf, mediaKindOf } = await load('features/generation/Attachments.tsx')
  assert.equal(mediaKindOf(mimeOf(new File(['test'], 'clip.MP4'))), 'video')
  assert.equal(mediaKindOf('text/plain'), null)
})
