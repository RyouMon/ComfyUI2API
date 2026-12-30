import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'
import { regularVideo } from '../../support/models.ts'

test('test_should_offer_settings_when_all_models_are_disabled', async () => {
  const { AssistantGenerationChat } = await load('features/generation/AssistantGenerationChat.tsx')
  const html = render(h(AssistantGenerationChat, { models: [{ ...regularVideo, enabled: false }], maxMediaBytes: 1024 }))
  assert.match(html, /还没有可用的生成模型/)
  assert.match(html, /打开设置/)
})

test('test_should_render_user_menu_and_clean_composer_container_when_chat_is_ready', async () => {
  const { AssistantGenerationChat } = await load('features/generation/AssistantGenerationChat.tsx')
  const html = render(
    h(AssistantGenerationChat, {
      models: [regularVideo],
      maxMediaBytes: 1024,
      onOpenTask: () => {},
      onOpenSettings: () => {},
      onLogout: () => {},
    }),
  )
  assert.match(html, /aria-label="打开用户菜单"/)
  assert.doesNotMatch(html, /bg-background\/95/)
})
