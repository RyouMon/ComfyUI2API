import assert from 'node:assert/strict'
import { test } from 'node:test'
import { h, load, render } from '../../support/view.ts'

test('test_should_keep_the_label_before_its_controls_when_rendering_a_model_field', async () => {
  const { Field } = await load('features/models/ModelField.tsx')
  const markup = render(h(Field, { label: '默认输出分辨率' }, h('select', { 'aria-label': '默认输出分辨率' })))
  assert.match(markup, /默认输出分辨率<\/span><select/)
})
