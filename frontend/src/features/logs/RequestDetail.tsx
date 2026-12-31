import { useEffect, useState } from 'react'
import { AlertCircle, ArrowUpRight, Check, ChevronDown, Download, Loader2, Minus, RefreshCw, RotateCcw, Sparkles } from 'lucide-react'
import { api, terminal, stateLabel, type GenerationModel } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import { toast } from 'sonner'
import {
  type ResultOutput,
  type StageArtifactKind,
  type TimelineItem,
  type UpscalePresetMode,
  buildEventTimeline,
  computeTaskTotalDuration,
  formatDateTime,
  isAlreadyUpscaled,
} from './records'
import { RequestStatus } from './RequestStatus'
import { Fields, StageArtifactBody, type StageArtifactContext, hasStageArtifact, json, stageSummaryHint } from './RequestStageArtifacts'

function GeneratedOutput({
  output,
  index,
  count,
  canUpscale,
  upscaling,
  onUpscale,
}: {
  output: ResultOutput
  index: number
  count: number
  canUpscale?: boolean
  upscaling?: boolean
  onUpscale?: (output: ResultOutput) => void
}) {
  const label = ({ image: '图片', video: '视频', audio: '音频' } as Record<string, string>)[output.type] || '文件'
  const title = `生成${label}${count > 1 ? ` ${index + 1}` : ''}`
  const downloadUrl = `${output.url}${output.url.includes('?') ? '&' : '?'}download=true`
  return (
    <Card className="min-w-0">
      <CardContent className="space-y-3">
        {output.type === 'image' && (
          <a href={output.url} target="_blank" rel="noreferrer" aria-label={`查看${title}`}>
            <img loading="lazy" src={output.url} alt={title} className="max-h-[560px] w-full rounded-lg bg-muted/20 object-contain" />
          </a>
        )}
        {output.type === 'video' && (
          <video controls preload="metadata" src={output.url} aria-label={title} className="max-h-[560px] w-full rounded-lg bg-black" />
        )}
        {output.type === 'audio' && <audio controls preload="metadata" src={output.url} aria-label={title} className="w-full" />}
        <div className="flex flex-wrap gap-2">
          <Button asChild>
            <a href={downloadUrl} download={output.filename || true}>
              <Download className="size-4" />
              下载{title}
            </a>
          </Button>
          {canUpscale && output.type === 'video' && onUpscale && (
            <Button type="button" variant="outline" disabled={upscaling} onClick={() => onUpscale(output)}>
              {upscaling ? <Loader2 className="size-4 animate-spin" /> : <Sparkles className="size-4" />}
              {upscaling ? '正在提交…' : '超分 2K'}
            </Button>
          )}
        </div>
      </CardContent>
    </Card>
  )
}

function useLiveNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    setNow(Date.now())
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [active])
  return now
}

export function RequestDetail({
  detail,
  upscaleModel,
  upscaling,
  upscalePreset,
  onUpscalePresetChange,
  onUpscale,
  onOpenTask,
  onEditRegenerate,
  onRetried,
}: {
  detail: any
  upscaleModel?: GenerationModel
  upscaling?: boolean
  upscalePreset: UpscalePresetMode
  onUpscalePresetChange: (mode: UpscalePresetMode) => void
  onUpscale?: (output: ResultOutput, sourceTaskId?: string) => void
  onOpenTask?: (taskId: string) => void
  onEditRegenerate?: (detail: any) => void
  onRetried?: () => void
}) {
  const [retrying, setRetrying] = useState(false)
  const task = detail.task || {},
    ir = detail.context_ir,
    report = detail.understanding || ir?.media_understanding
  const taskStatus = task.status || detail.status
  const now = useLiveNow(!terminal(taskStatus))
  const taskProgress =
    task.progress === 0 && !terminal(task.status) ? '进度待同步' : typeof task.progress === 'number' ? `${task.progress}%` : '进度待同步'
  const { prompt, ...fields } = detail.final_fields || {}
  const { isUpscaleRecord, canUpscale, primaryVideo, supportsPresetSwitch, sourceTaskId, outputs } = requestOptions(
    task,
    detail,
    upscaleModel,
    taskStatus,
  )
  const { retryTask, saveReport } = reportActions(detail, retrying, setRetrying, onRetried)
  const timelineOptions = {
    taskStatus,
    completedAt: task.completed_at,
    updatedAt: task.updated_at,
    createdAt: detail.created_at,
    startedAt: task.started_at,
    now,
  }
  const totalDuration = computeTaskTotalDuration(detail.events, timelineOptions)
  const timeline = resolveTimelineItems(detail, taskStatus, timelineOptions)
  const artifactCtx: StageArtifactContext = {
    detail,
    task,
    ir,
    report,
    cacheSummary: cacheMessage(report),
    inputText: inputPrompt(detail),
    prompt,
    fields,
    outputs,
    hasIrStage: timeline.some((item) => item.artifactKind === 'ir'),
    artifactUrl: (path: string) => `/admin/tasks/${detail.task_id}/files/${path.split('/').map(encodeURIComponent).join('/')}`,
  }

  return (
    <div className="min-w-0 space-y-6 [overflow-wrap:anywhere]">
      {renderRequestHeader({
        detail,
        isUpscaleRecord,
        taskStatus,
        task,
        taskProgress,
        totalDuration,
        canUpscale,
        primaryVideo,
        onUpscale,
        upscaling,
        upscaleModel,
        supportsPresetSwitch,
        upscalePreset,
        onUpscalePresetChange,
        sourceTaskId,
        onOpenTask,
        retrying,
        retryTask,
        onEditRegenerate,
        saveReport,
      })}
      {renderDetailSections({ detail, task, outputs, canUpscale, upscaling, onUpscale, timeline, artifactCtx, totalDuration })}
    </div>
  )
}

type RenderDetailSectionsOptions = {
  detail: any
  task: any
  outputs: ResultOutput[]
  canUpscale: boolean
  upscaling: boolean | undefined
  onUpscale: ((output: ResultOutput, sourceTaskId?: string) => void) | undefined
  timeline: TimelineItem[]
  artifactCtx: StageArtifactContext
  totalDuration: string
}

function renderDetailSections({
  detail,
  task,
  outputs,
  canUpscale,
  upscaling,
  onUpscale,
  timeline,
  artifactCtx,
  totalDuration,
}: RenderDetailSectionsOptions) {
  return (
    <>
      {outputs.length > 0 && (
        <section className="space-y-3">
          <h3 className="text-sm font-semibold">生成结果</h3>
          <div className={cn('grid min-w-0 gap-4', outputs.length > 1 && 'sm:grid-cols-2')}>
            {outputs.map((output, index) => (
              <GeneratedOutput
                key={output.id}
                output={output}
                index={index}
                count={outputs.length}
                canUpscale={canUpscale}
                upscaling={upscaling}
                onUpscale={(item) => onUpscale?.(item, detail.task_id || undefined)}
              />
            ))}
          </div>
        </section>
      )}
      <section className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-sm font-semibold">执行流程与阶段产物</h3>
          <span className="text-xs text-muted-foreground">点击阶段展开查看输入、提示词、工作流或输出记录</span>
        </div>
        <div className="divide-y divide-border/70 rounded-xl border bg-card">
          {timeline.map((item, index) => renderTimelineRow(item, index, timeline.length, artifactCtx))}
        </div>
      </section>
      <section className="space-y-3">
        <h3 className="text-sm font-semibold">任务时间与文件概览</h3>
        <Fields
          value={{
            创建时间: formatDateTime(detail.created_at),
            开始时间: formatDateTime(task.started_at),
            完成时间: formatDateTime(task.completed_at),
            总耗时: totalDuration,
            最后更新: formatDateTime(task.updated_at || detail.updated_at),
            输出文件: outputs.map((output) => output.filename || output.id).join('\n') || task.video_path || '—',
          }}
        />
      </section>
    </>
  )
}

function hasWorkflowFallback(detail: any): boolean {
  if (detail.tela) return false
  const comfy = detail.comfyui
  return Boolean(comfy?.workflow_id || comfy?.bindings?.length || comfy?.workflow || detail.mode !== 'context-ir')
}

function resolveTimelineItems(detail: any, taskStatus: string | undefined, options: Parameters<typeof buildEventTimeline>[1]): TimelineItem[] {
  if (detail.events?.length) {
    const items = buildEventTimeline(detail.events, options)
    if (detail.tela) return items.map((item) => ({ ...item, title: item.title.replace('ComfyUI', 'Tela') }))
    return items
  }
  const ended = terminal(taskStatus)
  const candidates: Array<{ show: boolean; title: string; kind: StageArtifactKind; at?: string; terminal?: boolean; failed?: boolean }> = [
    { show: true, title: '原始输入', kind: 'input', at: detail.created_at },
    { show: Boolean(detail.understanding || detail.context_ir?.media_understanding), title: '理解素材', kind: 'understanding' },
    { show: Boolean(detail.mode === 'context-ir' || detail.context_ir || detail.ir_trace), title: '编写提示词', kind: 'ir' },
    { show: hasWorkflowFallback(detail), title: '构建工作流', kind: 'workflow' },
    { show: Boolean(detail.tela || detail.comfyui?.prompt_id || detail.comfyui?.submission), title: detail.tela ? '提交 Tela' : '提交 ComfyUI', kind: 'submit' },
    {
      show: Boolean(detail.task_id || detail.output || detail.error_message),
      title: ended ? stateLabel(taskStatus) : '执行状态',
      kind: 'result',
      at: detail.task?.completed_at || detail.task?.updated_at,
      terminal: ended,
      failed: taskStatus === 'failed' || Boolean(detail.error_message),
    },
  ]
  return candidates
    .filter((entry) => entry.show)
    .map((entry) => ({
      event: { at: entry.at || '', status: taskStatus },
      stageKey: entry.kind,
      title: entry.title,
      active: false,
      failed: Boolean(entry.failed),
      terminal: Boolean(entry.terminal),
      artifactKind: entry.kind,
    }))
}

function renderTimelineNodeIcon(item: TimelineItem) {
  if (item.active) {
    return (
      <span className="relative z-10 flex size-6 items-center justify-center rounded-full bg-primary/12 text-primary ring-1 ring-primary/35">
        <Loader2 aria-hidden="true" className="size-3.5 motion-safe:animate-spin" />
      </span>
    )
  }
  if (item.failed) {
    return (
      <span className="relative z-10 flex size-6 items-center justify-center rounded-full bg-destructive-surface text-destructive-soft ring-1 ring-destructive-border">
        <AlertCircle aria-hidden="true" className="size-3.5" />
      </span>
    )
  }
  if (item.event.status === 'cancelled') {
    return (
      <span className="relative z-10 flex size-6 items-center justify-center rounded-full bg-muted text-muted-foreground ring-1 ring-border">
        <Minus aria-hidden="true" className="size-3.5" />
      </span>
    )
  }
  return (
    <span
      className={cn(
        'relative z-10 flex size-6 items-center justify-center rounded-full ring-1',
        item.terminal ? 'bg-success-surface text-success ring-success-border' : 'bg-muted/60 text-foreground/80 ring-border',
      )}
    >
      <Check aria-hidden="true" className="size-3.5" />
    </span>
  )
}

function renderTimelineSpine(item: TimelineItem, index: number, total: number) {
  const lineRange = index === 0 ? 'before:top-6 before:bottom-0' : index === total - 1 ? 'before:top-0 before:h-6' : 'before:inset-y-0'
  return (
    <div
      aria-hidden="true"
      className={cn(
        'relative flex w-10 shrink-0 justify-center pt-3.5',
        total > 1 && 'before:absolute before:left-1/2 before:w-px before:-translate-x-1/2 before:bg-border/80 group-open/stage:before:hidden',
        total > 1 && lineRange,
      )}
    >
      {renderTimelineNodeIcon(item)}
    </div>
  )
}

function durationBadgeStyle(item: TimelineItem): string {
  if (item.active) return 'bg-primary/10 text-primary'
  if (item.terminal) return 'border border-border/80 bg-muted/40 text-foreground'
  return 'bg-muted/60 text-muted-foreground'
}

export function collapseStagePreservingTop(
  details: { open: boolean },
  summary: { getBoundingClientRect: () => { top: number } },
  scrollPane: { scrollTop: number; style: { overflowAnchor: string } },
): void {
  const targetTop = summary.getBoundingClientRect().top
  const previousAnchor = scrollPane.style.overflowAnchor
  scrollPane.style.overflowAnchor = 'none'
  details.open = false
  const adjustment = summary.getBoundingClientRect().top - targetTop
  if (Math.abs(adjustment) > 0.5) {
    scrollPane.scrollTop += adjustment
  }
  const restore = () => {
    scrollPane.style.overflowAnchor = previousAnchor
  }
  if (typeof window !== 'undefined' && typeof window.requestAnimationFrame === 'function') {
    window.requestAnimationFrame(restore)
  } else {
    restore()
  }
}

function handleStageSummaryClick(event: React.MouseEvent<HTMLElement>) {
  const summary = event.currentTarget
  const details = summary.parentElement as HTMLDetailsElement | null
  if (!details?.open) return
  const scrollPane = summary.closest<HTMLElement>('[data-settings-scroll]')
  if (!scrollPane) return
  event.preventDefault()
  collapseStagePreservingTop(details, summary, scrollPane)
}

function renderTimelineRow(item: TimelineItem, index: number, total: number, ctx: StageArtifactContext) {
  const expandable = Boolean(item.artifactKind && hasStageArtifact(item.artifactKind, ctx))
  const hint = stageSummaryHint(item.artifactKind, ctx)
  const timeText = item.event.at ? formatDateTime(item.event.at) : ''
  const spine = renderTimelineSpine(item, index, total)

  const headerContent = (
    <div className="flex min-w-0 flex-1 flex-col gap-1 py-3.5 pr-3.5 sm:pr-4">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <div className="flex min-w-0 items-baseline gap-2.5">
          <span className={cn('text-sm font-medium', item.failed && 'text-destructive-soft')}>{item.title}</span>
          {hint && <span className="truncate text-xs text-muted-foreground">{hint}</span>}
        </div>
        <div className="ml-auto flex shrink-0 items-center gap-2.5 tabular-nums">
          {timeText && <span className="hidden text-xs text-muted-foreground md:inline">{timeText}</span>}
          {item.durationLabel && <span className={cn('rounded-md px-2 py-0.5 text-xs font-medium', durationBadgeStyle(item))}>{item.durationLabel}</span>}
          {expandable ? (
            <ChevronDown
              aria-hidden="true"
              className="size-4 shrink-0 text-muted-foreground transition-transform duration-150 group-open/stage:rotate-180"
            />
          ) : (
            <span aria-hidden="true" className="size-4 shrink-0" />
          )}
        </div>
      </div>
      {timeText && <span className="text-xs tabular-nums text-muted-foreground md:hidden">{timeText}</span>}
      {item.event.detail && <p className="mt-0.5 text-xs leading-5 text-destructive-soft">{item.event.detail}</p>}
    </div>
  )

  if (!expandable || !item.artifactKind) {
    return (
      <div key={index} className="flex items-stretch pl-1.5 first:rounded-t-[11px] last:rounded-b-[11px] sm:pl-2">
        {spine}
        {headerContent}
      </div>
    )
  }

  return (
    <details key={index} className="group/stage">
      <summary
        onClick={handleStageSummaryClick}
        className="flex cursor-pointer list-none items-stretch bg-card pl-1.5 transition-colors group-first/stage:rounded-t-[11px] group-last/stage:group-[:not([open])]/stage:rounded-b-[11px] group-open/stage:sticky group-open/stage:top-[var(--detail-sticky-top,0px)] group-open/stage:z-10 group-open/stage:border-b group-open/stage:border-border/70 group-open/stage:bg-[color-mix(in_oklab,var(--muted)_18%,var(--card))] group-open/stage:shadow-xs hover:bg-[color-mix(in_oklab,var(--muted)_38%,var(--card))] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring sm:pl-2 [&::-webkit-details-marker]:hidden"
      >
        {spine}
        {headerContent}
      </summary>
      <div className="bg-muted/15 px-3.5 py-4 group-last/stage:rounded-b-[11px] sm:pl-12 sm:pr-5">
        <StageArtifactBody kind={item.artifactKind} ctx={ctx} />
      </div>
    </details>
  )
}

function reportActions(
  detail: any,
  retrying: boolean,
  setRetrying: React.Dispatch<React.SetStateAction<boolean>>,
  onRetried: (() => void) | undefined,
) {
  const saveReport = () => {
    const url = URL.createObjectURL(new Blob([json(detail)], { type: 'application/json' }))
    const a = document.createElement('a')
    a.href = url
    a.download = `${detail.id}.json`
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  const retryTask = async () => {
    if (!detail.task_id || retrying) return
    setRetrying(true)
    try {
      await api(`/v1/tasks/${encodeURIComponent(detail.task_id)}/retry`, { method: 'POST', body: JSON.stringify({}) })
      toast.success('已从失败断点重试生成', { description: '已复用之前的素材理解与提示词结果' })
      onRetried?.()
    } catch (error) {
      toast.error('重试生成失败', { description: error instanceof Error ? error.message : String(error) })
    } finally {
      setRetrying(false)
    }
  }
  return { retryTask, saveReport }
}

type RenderRequestHeaderOptions = {
  detail: any
  isUpscaleRecord: boolean
  taskStatus: any
  task: any
  taskProgress: string
  totalDuration: string
  canUpscale: boolean
  primaryVideo: ResultOutput | undefined
  onUpscale: ((output: ResultOutput, sourceTaskId?: string) => void) | undefined
  upscaling: boolean | undefined
  upscaleModel: GenerationModel | undefined
  supportsPresetSwitch: boolean
  upscalePreset: UpscalePresetMode
  onUpscalePresetChange: (mode: UpscalePresetMode) => void
  sourceTaskId: any
  onOpenTask: ((taskId: string) => void) | undefined
  retrying: boolean
  retryTask: () => Promise<void>
  onEditRegenerate: ((detail: any) => void) | undefined
  saveReport: () => void
}

function renderRequestHeader({
  detail,
  isUpscaleRecord,
  taskStatus,
  task,
  taskProgress,
  totalDuration,
  canUpscale,
  primaryVideo,
  onUpscale,
  upscaling,
  upscaleModel,
  supportsPresetSwitch,
  upscalePreset,
  onUpscalePresetChange,
  sourceTaskId,
  onOpenTask,
  retrying,
  retryTask,
  onEditRegenerate,
  saveReport,
}: RenderRequestHeaderOptions) {
  return (
    <header className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-2xl font-semibold">{detail.model_id || '请求详情'}</h2>
        {isUpscaleRecord && <Badge variant="secondary">2K 超分</Badge>}
        <RequestStatus status={taskStatus} />
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
        <time dateTime={detail.created_at} className="tabular-nums">
          {formatDateTime(detail.created_at)}
        </time>
        <span>{detail.mode === 'context-ir' ? 'Context IR' : '直连'}</span>
        {!terminal(taskStatus) && task.stage && <span>{stateLabel(task.stage)}</span>}
        {detail.task_id && !terminal(taskStatus) && <span className="tabular-nums">{taskProgress}</span>}
        {totalDuration !== '—' && (
          <span className="tabular-nums">{totalDuration.startsWith('已耗时') ? totalDuration : `总耗时 ${totalDuration}`}</span>
        )}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        <span>
          请求 ID <code>{detail.id}</code>
        </span>
        <span>
          {detail.task_id ? (
            <>
              任务 ID <code>{detail.task_id}</code>
            </>
          ) : (
            '未创建任务'
          )}
        </span>
      </div>
      {(task.error?.message || detail.error_message) && (
        <p role="alert" className="rounded-lg bg-destructive-surface p-3 text-sm text-destructive-soft">
          {task.error?.message || detail.error_message}
        </p>
      )}
      {renderRequestActions({
        canUpscale,
        primaryVideo,
        onUpscale,
        upscaling,
        upscaleModel,
        detail,
        supportsPresetSwitch,
        upscalePreset,
        onUpscalePresetChange,
        sourceTaskId,
        onOpenTask,
        taskStatus,
        retrying,
        retryTask,
        onEditRegenerate,
        saveReport,
      })}
    </header>
  )
}

type RenderRequestActionsOptions = {
  canUpscale: boolean
  primaryVideo: ResultOutput | undefined
  onUpscale: ((output: ResultOutput, sourceTaskId?: string) => void) | undefined
  upscaling: boolean | undefined
  upscaleModel: GenerationModel | undefined
  detail: any
  supportsPresetSwitch: boolean
  upscalePreset: UpscalePresetMode
  onUpscalePresetChange: (mode: UpscalePresetMode) => void
  sourceTaskId: any
  onOpenTask: ((taskId: string) => void) | undefined
  taskStatus: any
  retrying: boolean
  retryTask: () => Promise<void>
  onEditRegenerate: ((detail: any) => void) | undefined
  saveReport: () => void
}

function canRetry(detail: any, status?: string) {
  return detail.task_id && status === 'failed' && !['unknown', 'sending'].includes(detail.tela?.state)
}

function renderRequestActions({
  canUpscale,
  primaryVideo,
  onUpscale,
  upscaling,
  upscaleModel,
  detail,
  supportsPresetSwitch,
  upscalePreset,
  onUpscalePresetChange,
  sourceTaskId,
  onOpenTask,
  taskStatus,
  retrying,
  retryTask,
  onEditRegenerate,
  saveReport,
}: RenderRequestActionsOptions) {
  return (
    <div className="flex flex-wrap items-center gap-2 pt-1">
      {canUpscale && primaryVideo && onUpscale && (
        <>
          <Button
            type="button"
            variant="default"
            size="sm"
            disabled={upscaling}
            title={`使用 ${upscaleModel?.name || '2K 超分模型'} 将当前视频超分至 2K`}
            onClick={() => onUpscale(primaryVideo, detail.task_id || undefined)}
          >
            {upscaling ? <Loader2 className="size-4 animate-spin" /> : <Sparkles className="size-4" />}
            {upscaling ? '正在提交超分…' : '超分 2K'}
          </Button>
          {supportsPresetSwitch && (
            <select
              aria-label="超分策略"
              value={upscalePreset}
              disabled={upscaling}
              onChange={(event) => onUpscalePresetChange(event.target.value as UpscalePresetMode)}
              className="h-9 rounded-md border bg-background px-2.5 text-xs text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <option value="fidelity">2 步 · 原画保真（推荐）</option>
              <option value="realistic">3 步 · 写实精修</option>
            </select>
          )}
        </>
      )}
      {sourceTaskId && onOpenTask && (
        <Button type="button" variant="outline" size="sm" onClick={() => onOpenTask(String(sourceTaskId))}>
          <ArrowUpRight className="size-4" />
          查看源任务
        </Button>
      )}
      {canRetry(detail, taskStatus) && (
        <Button variant="default" size="sm" disabled={retrying} onClick={() => void retryTask()}>
          <RefreshCw className={cn('size-4', retrying && 'animate-spin')} />
          {retrying ? '正在重试…' : '断点重试生成'}
        </Button>
      )}
      {onEditRegenerate && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          title="跳转到对话工作台并恢复原始提示词、参数与参考素材，修改后再生成"
          onClick={() => onEditRegenerate(detail)}
        >
          <RotateCcw className="size-4" />
          编辑并重新生成
        </Button>
      )}
      <Button variant="outline" size="sm" onClick={saveReport}>
        <Download className="size-4" />
        导出完整记录 JSON
      </Button>
    </div>
  )
}

function cacheMessage(report: any) {
  return report?.cache
    ? [report.cache.hits > 0 ? `缓存命中 ${report.cache.hits} 份` : '', report.cache.refresh_requested ? '本次已强制重新理解' : '']
        .filter(Boolean)
        .join(' · ')
    : ''
}

function inputPrompt(detail: any) {
  return (
    detail.input?.other?.composer_prompt ||
    detail.input?.prompt ||
    detail.input?.content
      ?.filter((part: any) => part.type === 'text')
      .map((part: any) => part.text)
      .join('\n')
  )
}

function requestOptions(task: any, detail: any, upscaleModel: GenerationModel | undefined, taskStatus: any) {
  const outputs: ResultOutput[] = task.outputs || task.output?.assets || []
  const primaryVideo = outputs.find((output) => output.type === 'video' && output.url)
  const isUpscaleRecord = detail.input?.metadata?.action === 'upscale_2k' || detail.normalized?.metadata?.action === 'upscale_2k'
  const sourceTaskId = detail.input?.metadata?.source_task_id || detail.normalized?.metadata?.source_task_id
  const canUpscale = Boolean(upscaleModel && taskStatus === 'completed' && primaryVideo && !isAlreadyUpscaled(detail))
  const supportsPresetSwitch = Boolean(
    upscaleModel?.config_json?.parameters_schema?.properties?.steps && upscaleModel?.config_json?.parameters_schema?.properties?.sharp_curve,
  )
  return { isUpscaleRecord, canUpscale, primaryVideo, supportsPresetSwitch, sourceTaskId, outputs }
}
