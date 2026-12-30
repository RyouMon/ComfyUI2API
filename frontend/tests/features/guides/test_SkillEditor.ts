import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_keep_original_name_when_loading_skill', async () => {
  const { SkillEditor } = await load('features/guides/SkillEditor.tsx')
  const html = render(h(SkillEditor, { skill: { name: 'My guide', files: [] } }))
  assert.match(html, /My guide/)
})
