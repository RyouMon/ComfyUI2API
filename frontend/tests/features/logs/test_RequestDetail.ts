import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_show_actual_weights_and_job_when_displaying_tela_events', async () => {
  const { RequestDetail } = await load('features/logs/RequestDetail.tsx')
  const detail = {
    task_id: 'job', task: { status: 'completed', object: 'video' },
    tela: { instance_name: 'GPU', model: 'ref2va.safetensors', job_id: 'vid_1234', state: 'published', options: { steps: 4 } },
    events: [
      { at: '2026-12-30T10:32:36.000Z', stage: 'waiting_for_backend', status: 'running' },
      { at: '2026-12-30T10:32:37.000Z', stage: 'generating', status: 'running' },
      { at: '2026-12-30T10:32:38.000Z', stage: 'finished', status: 'completed' },
    ],
  }
  const html = render(h(RequestDetail, { detail }))
  assert.match(html, /提交 Tela/)
  assert.match(html, /ref2va.safetensors/)
  assert.match(html, /vid_1234/)
  assert.doesNotMatch(html, /提交 ComfyUI|ComfyUI 生成中/)
})

test('test_should_show_progress_when_running_task_has_percentage', async () => {
  const { RequestDetail } = await load('features/logs/RequestDetail.tsx')
  const html = render(
    h(RequestDetail, {
      detail: { task_id: 'job', task: { status: 'in_progress', progress: 45 } },
    }),
  )
  assert.match(html, /45%/)
  assert.doesNotMatch(html, /role="tablist"/)
})

test('test_should_render_collapsible_timeline_and_total_duration_without_redundant_statuses_when_completed', async () => {
  const { RequestDetail } = await load('features/logs/RequestDetail.tsx')
  const html = render(
    h(RequestDetail, {
      detail: {
        id: 'req-1',
        task_id: 'job-1',
        created_at: '2026-12-30T10:32:36.000Z',
        input: { prompt: '雨夜霓虹街道' },
        final_fields: { prompt: 'neon rainy street', ratio: '16:9' },
        task: {
          status: 'completed',
          started_at: '2026-12-30T10:32:37.000Z',
          completed_at: '2026-12-30T10:34:10.300Z',
          updated_at: '2026-12-30T10:34:10.300Z',
        },
        events: [
          { at: '2026-12-30T10:32:36.000Z', stage: 'queued', status: 'queued' },
          { at: '2026-12-30T10:32:36.500Z', stage: 'queued', status: 'running' },
          { at: '2026-12-30T10:32:37.000Z', stage: 'preparing_inputs', status: 'running' },
          { at: '2026-12-30T10:32:56.200Z', stage: 'generating', status: 'running' },
          { at: '2026-12-30T10:34:10.300Z', stage: 'finished', status: 'completed' },
        ],
      },
    }),
  )
  assert.doesNotMatch(html, /role="tablist"/)
  assert.doesNotMatch(html, /排队中 · /)
  assert.doesNotMatch(html, /已结束 · /)
  assert.doesNotMatch(html, / · 处理中/)
  assert.match(html, /耗时 1秒/)
  assert.match(html, /耗时 19\.2秒/)
  assert.match(html, /总耗时 1分 34秒/)
  assert.match(html, /<dt[^>]*>总耗时<\/dt><dd[^>]*>1分 34秒<\/dd>/)
  assert.match(html, /group-open\/stage:sticky/)
  assert.doesNotMatch(html, /divide-y divide-border\/70 overflow-hidden/)
  assert.match(html, /雨夜霓虹街道/)
})

test('test_should_keep_pinned_stage_header_at_top_when_collapsing_scrolled_stage', async () => {
  const { collapseStagePreservingTop } = await load('features/logs/RequestDetail.tsx')
  const paneTop = 64
  const stickyTop = 125
  const stageOffset = 1100
  let maxScroll = 3200
  let currentScroll = 2600
  const details = {
    open: true,
  }
  const scrollPane = {
    style: { overflowAnchor: '' },
    get scrollTop() {
      return currentScroll
    },
    set scrollTop(next: number) {
      currentScroll = Math.max(0, Math.min(maxScroll, next))
    },
  }
  let collapsedOnce = false
  const summary = {
    getBoundingClientRect() {
      if (details.open) {
        return { top: Math.max(stickyTop, paneTop + stageOffset - currentScroll) }
      }
      if (!collapsedOnce) {
        // Simulate browser overflow-anchor pre-adjusting scrollTop once when details.open becomes false.
        collapsedOnce = true
        maxScroll = 1600
        currentScroll = 448
      }
      return { top: paneTop + stageOffset - currentScroll }
    },
  }
  collapseStagePreservingTop(details, summary, scrollPane)
  assert.equal(details.open, false)
  assert.equal(summary.getBoundingClientRect().top, stickyTop)
  assert.equal(scrollPane.scrollTop, 1039)
  assert.equal(scrollPane.style.overflowAnchor, '')

  // When remaining content below is shorter than viewport, clamp cleanly to maxScroll instead of jumping to 0.
  details.open = true
  maxScroll = 3200
  currentScroll = 2600
  let shortCollapsedOnce = false
  const shortSummary = {
    getBoundingClientRect() {
      if (details.open) return { top: stickyTop }
      if (!shortCollapsedOnce) {
        shortCollapsedOnce = true
        maxScroll = 750
        currentScroll = 0
      }
      return { top: paneTop + stageOffset - currentScroll }
    },
  }
  collapseStagePreservingTop(details, shortSummary, scrollPane)
  assert.equal(scrollPane.scrollTop, 750)
})

test('test_should_offer_upscale_only_beside_each_finished_source_video_when_viewing_details', async () => {
  const { RequestDetail } = await load('features/logs/RequestDetail.tsx')
  const view = (status: string, resolution: string) => render(h(RequestDetail, {
    detail: {
      task_id: 'source', input: { resolution }, task: { status, outputs: [
        { type: 'image', id: 'photo', url: '/photo' }, { type: 'video', id: 'clip', url: '/clip' },
      ] },
    },
    renderUpscale: (output: any, source: string) => h('button', {}, 'upscale-' + source + '-' + output.id),
  }))
  const complete = view('completed', '480P')
  assert.equal(complete.match(/upscale-source-clip/g)?.length, 1)
  assert.doesNotMatch(complete, /upscale-source-photo/)
  assert.doesNotMatch(view('in_progress', '480P'), /upscale-source/)
  assert.doesNotMatch(view('completed', '2K'), /upscale-source/)
})
