import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_display_configuration_error_when_opening_invalid_draft', async () => {
  const { ModelForm } = await load('features/models/ModelForm.tsx')
  const { newModel } = await load('features/models/model-defaults.ts')
  const props = {
    data: { modelGuides: [], comfyuiInstances: [], videoModels: [] },
    navigation: {},
    initialModel: newModel([]),
    initialError: 'Invalid draft',
  }
  assert.match(render(h(ModelForm, props)), /Invalid draft/)
})
