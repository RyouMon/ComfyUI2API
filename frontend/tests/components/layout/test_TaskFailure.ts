import assert from 'node:assert/strict'
import { test } from 'node:test'
import { h, load, render } from '../../support/view.ts'

test('test_should_preserve_details_when_collapsing_verbose_comfyui_errors', async () => {
  const { TaskFailure } = await load('components/layout/TaskFailure.tsx')
  const display = (message: string) => render(h(TaskFailure, { message }))
  assert.match(display('ComfyUI 工作流执行失败：' + '123456,'.repeat(100)), /查看原始错误/)
  assert.match(display('hostbuf_file_reader_read failed'), /读取模型权重失败/)
  assert.doesNotMatch(display('无法连接 ComfyUI'), /<details/)
})

test('test_should_show_actionable_memory_errors_when_video_upscaling_fails', async () => {
  const { TaskFailure } = await load('components/layout/TaskFailure.tsx')
  const html = render(h(TaskFailure, { message: 'Tela 系统内存不足，请释放内存或缩短视频后重试', upscale: true }))
  assert.match(html, /系统内存不足/)
  assert.doesNotMatch(html, /<details/)
})
