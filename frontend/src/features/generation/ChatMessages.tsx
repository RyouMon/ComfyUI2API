import { createContext, useContext, useEffect, useState } from 'react'
import { MessagePrimitive, useAui, useAuiState, type ImageMessagePartProps } from '@assistant-ui/react'
import { MarkdownTextPrimitive } from '@assistant-ui/react-markdown'
import { UpscaleAction } from '@/components/layout/UpscaleAction'
import { TaskFailure } from '@/components/layout/TaskFailure'
import { isUpscaleTask, isStandalone, nativeAction, nativeGenerationLabel, sourceModel } from '@/lib/tela-upscale'
import { currentStrategy, upscaleSizeLabel, upscaleTargets } from '@/lib/upscale'
import { submitVideoUpscale } from './ChatRuntimeBridge'
import { ChatMedia } from './ChatMedia'
import { CircleStop, FolderCog, RefreshCw, RotateCcw, Sparkles } from 'lucide-react'
import { toast } from 'sonner'
import { stateLabel, terminal, type GenerationModel } from '@/lib/api'
import { type TaskMeta } from '@/lib/chat-store'
import { chatJobs } from '@/lib/chat-jobs'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { AttachmentPreview } from './Attachments'

export const ChatCapabilitiesContext = createContext<{ models: GenerationModel[]; maxMediaBytes: number }>({ models: [], maxMediaBytes: 0 })

const MarkdownText = () => <MarkdownTextPrimitive />

function InlineImage({ image, filename, mediaSha256 }: ImageMessagePartProps & { mediaSha256?: string }) {
  const user = useAuiState((state) => state.message.role === 'user')
  const hasAttachment = useAuiState((state) =>
    state.message.attachments?.some((attachment) => attachment.content?.some((part) => part.type === 'image' && part.image === image)),
  )
  if (hasAttachment) return null
  return <ChatMedia source={{ kind: 'image', name: filename || '图片', url: image, mediaSha256 }} variant={user ? 'attachment' : 'result'} />
}

export function AssistantMessage() {
  const messageId = useAuiState((state) => state.message.id)
  const aui = useAui()
  const meta = useAuiState((state) => state.message.metadata.custom as TaskMeta | undefined)
  const status = useAuiState((state) => state.message.status)
  const upscale = isUpscaleTask(meta?.requestConfig)
  const native = nativeGenerationLabel(meta?.requestConfig)
  const hasText = useAuiState((state) => state.message.content.some((part) => part.type === 'text' && part.text.trim().length > 0))
  const persistedError = !hasText && status?.type === 'incomplete' && status.reason === 'error' ? formatMessageError(status.error) : ''
  return (
    <MessagePrimitive.Root className="flex w-full justify-start py-4">
      <div className="w-full min-w-0 max-w-[min(100%,860px)] space-y-3">
        <div className="flex min-w-0 flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <div className="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary">
            <Sparkles className="size-4" />
          </div>
          <span className="shrink-0">{upscale ? '视频超分' : 'ComfyUI2API'}</span>
          {native && <Badge variant="secondary">{native}</Badge>}
          {!upscale && meta?.modelName && (
            <Badge
              variant="outline"
              data-model-label
              className="min-w-0 max-w-full justify-start whitespace-normal text-left leading-5 [overflow-wrap:anywhere]"
            >
              {meta.modelName}
            </Badge>
          )}
          {upscale && meta?.requestConfig && <UpscaleBadge config={meta.requestConfig} />}
        </div>
        {!upscale && !(meta?.status === 'failed' && meta.error) && <MessagePrimitive.Parts components={{ Text: MarkdownText, Image: InlineImage }} />}
        {persistedError && <p className="break-words text-sm text-destructive">任务创建失败：{persistedError}</p>}
        {meta && <TaskResult meta={meta} messageId={messageId} threadId={aui.threads.getState().mainThreadId} />}
      </div>
    </MessagePrimitive.Root>
  )
}

function UpscaleBadge({ config }: { config: NonNullable<TaskMeta['requestConfig']> }) {
  const { models } = useContext(ChatCapabilitiesContext)
  const model = models.find((item) => item.id === config.modelId)
  if (isStandalone(config)) return <Badge variant="secondary">Tela · Upscaler {config.resolution}</Badge>
  const strategy = config.parameters && currentStrategy(model?.config_json, config.parameters)
  const size = config.resolution === 'custom' ? config.width + ' × ' + config.height : config.resolution
  return <Badge variant="secondary">{strategy && strategy.label + ' · '}{upscaleSizeLabel(model, size)}</Badge>
}

function formatMessageError(value: unknown): string {
  if (typeof value === 'string' && value.trim()) return value
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>
    if (typeof record.message === 'string' && record.message.trim()) return record.message
    if (typeof record.error === 'string' && record.error.trim()) return record.error
  }
  return '提交生成请求失败，请打开请求日志查看详情。'
}

export function UserMessage() {
  return (
    <MessagePrimitive.Root className="flex w-full justify-end py-3">
      <div className="max-w-[min(92%,780px)] rounded-2xl rounded-br-md bg-primary px-4 py-3 text-primary-foreground shadow-sm dark:bg-secondary dark:text-secondary-foreground sm:px-5">
        <div className="mb-3 flex flex-wrap justify-end gap-2">
          <MessagePrimitive.Attachments>
            {({ attachment }) => <AttachmentPreview attachment={attachment} variant="message" />}
          </MessagePrimitive.Attachments>
        </div>
        <MessagePrimitive.Parts components={{ Image: InlineImage }} />
      </div>
    </MessagePrimitive.Root>
  )
}

function TaskResult({ meta, messageId, threadId }: { meta: TaskMeta; messageId: string; threadId: string }) {
  const { active, done, failed, cancelled, canUpscale } = resultState(meta)
  const [retrying, setRetrying] = useState(false)
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [active])
  const handleRetry = async () => {
    if (retrying || !meta.taskId) return
    setRetrying(true)
    try {
      await chatJobs.retry(threadId, messageId)
      toast.success('已从失败断点重试生成', { description: '已复用之前的素材理解与提示词结果' })
    } catch (error) {
      toast.error('重试生成失败', { description: error instanceof Error ? error.message : String(error) })
    } finally {
      setRetrying(false)
    }
  }
  const { elapsedLabel, elapsedMs } = resultTime(meta, active, now)
  const hasProgress = typeof meta.progress === 'number'
  return (
    <div className="space-y-3 pt-1">
      {renderStatus(done, failed, cancelled, meta)}
      {renderProgress({ active, meta, hasProgress, elapsedLabel, elapsedMs, failed })}
      {renderAssets(meta, messageId, active)}
      {renderActions({ canUpscale, meta, messageId, threadId, failed, retrying, handleRetry })}
    </div>
  )
}

type RenderActionsOptions = {
  canUpscale: boolean
  meta: TaskMeta
  messageId: string
  threadId: string
  failed: boolean
  retrying: boolean
  handleRetry: () => Promise<void>
}

function renderActions({
  canUpscale,
  meta,
  messageId,
  threadId,
  failed,
  retrying,
  handleRetry,
}: RenderActionsOptions) {
  return (
    <div className="flex flex-wrap gap-2">
      {canUpscale && <ChatUpscale meta={meta} threadId={threadId} messageId={messageId} />}
      {failed && meta.taskId && (
        <Button
          variant="outline"
          size="sm"
          disabled={retrying}
          title="从失败断点继续生成，复用已理解的素材与提示词"
          onClick={() => void handleRetry()}
        >
          <RefreshCw className={cn('size-3.5', retrying && 'animate-spin')} />
          {retrying ? '正在重试…' : isUpscaleTask(meta.requestConfig) ? '重试超分' : '重试生成'}
        </Button>
      )}
      {meta.taskId && (
        <Button variant="ghost" size="sm" onClick={() => window.dispatchEvent(new CustomEvent('media-gateway:open-task', { detail: meta.taskId }))}>
          <FolderCog className="size-3.5" />
          查看任务详情
        </Button>
      )}
      {!terminal(meta.status) && Boolean(meta.taskId || meta.requestConfig) && (
        <Button variant="ghost" size="sm" disabled={meta.cancelRequested} onClick={() => void chatJobs.stop(threadId, messageId)}>
          <CircleStop className="size-3.5" />
          停止
        </Button>
      )}
      <Button
        variant="ghost"
        size="sm"
        onClick={() => window.dispatchEvent(new CustomEvent('media-gateway:regenerate', { detail: { threadId, messageId } }))}
      >
        <RotateCcw className="size-3.5" />
        {isUpscaleTask(meta.requestConfig) ? '调整超分参数' : '重新生成'}
      </Button>
    </div>
  )
}

function ChatUpscale({ meta, threadId, messageId }: { meta: TaskMeta; threadId: string; messageId: string }) {
  const { models, maxMediaBytes } = useContext(ChatCapabilitiesContext)
  const aui = useAui()
  const source = sourceModel(models, meta.requestConfig?.modelId)
  if (!source || source.config_json?.media_type === 'image') return null
  const video = meta.outputs?.find((item) => item.type === 'video' && item.url === meta.videoUrl)
  const name = video?.filename || `${meta.taskId || messageId}.mp4`
  return (
    <UpscaleAction targets={upscaleTargets(models)} source={name} tela={nativeAction(source)}
      onSubmit={(id, resolution, parameters) => {
        const model = models.find((item) => item.id === id)
        if (!model || !meta.videoUrl || aui.threads.getState().mainThreadId !== threadId) {
          throw new Error('当前视频或超分配置已变更，请重新选择。')
        }
        return submitVideoUpscale({
          threadId, model, resolution, parameters, sourceTaskId: meta.taskId,
          sourceVideoUrl: meta.videoUrl, sourceVideoName: name,
        }, maxMediaBytes)
      }} />
  )
}

function renderAssets(meta: TaskMeta, messageId: string, active: boolean) {
  const video = meta.outputs?.find((output) => output.type === 'video' && output.url === meta.videoUrl)
  return (
    <>
      {meta.outputs?.some((o) => o.type === 'image') && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {meta.outputs
            .filter((o) => o.type === 'image')
            .map((output) => (
              <ChatMedia
                key={output.id}
                source={{ kind: 'image', name: output.filename, url: output.url, width: output.width, height: output.height }}
              />
            ))}
        </div>
      )}
      {meta.videoUrl && (
        <ChatMedia
          source={{
            kind: 'video',
            name: video?.filename || `${meta.taskId || messageId}.mp4`,
            url: meta.videoUrl,
            width: video?.width,
            height: video?.height,
          }}
        />
      )}
      {meta.outputs
        ?.filter((output) => output.type === 'audio')
        .map((output) => (
          <ChatMedia key={output.id} source={{ kind: 'audio', name: output.filename, url: output.url }} />
        ))}
      {!active && meta.syncError && <p className="break-words text-sm text-warning">{meta.syncError}</p>}
      {meta.cancelRequested && !terminal(meta.status) && <p className="text-xs text-muted-foreground">正在停止此任务…</p>}
    </>
  )
}

type RenderProgressOptions = {
  active: boolean
  meta: TaskMeta
  hasProgress: boolean
  elapsedLabel: string
  elapsedMs: number | undefined
  failed: boolean
}

function renderProgress({ active, meta, hasProgress, elapsedLabel, elapsedMs, failed }: RenderProgressOptions) {
  return (
    <>
      {active && (
        <div className="space-y-2">
          <div className="flex flex-wrap justify-between gap-x-3 gap-y-1 text-xs text-muted-foreground">
            <span>{stateLabel(meta.stage)}</span>
            <span className="tabular-nums">
              {hasProgress ? `${Math.round(meta.progress!)}%` : '进度待同步'} · 已等待 {elapsedLabel}
            </span>
          </div>
          {hasProgress ? (
            <progress aria-label="生成进度" className="h-1.5 w-full accent-primary" max={100} value={meta.progress!} />
          ) : (
            <div
              role="progressbar"
              aria-label="生成进度"
              aria-valuetext={`${stateLabel(meta.stage)}，进度待同步`}
              className="h-1.5 w-full overflow-hidden rounded-full bg-muted"
            >
              <span className="block h-full w-2/5 rounded-full bg-primary/70 motion-safe:animate-[progress-indeterminate_1.8s_ease-in-out_infinite]" />
            </div>
          )}
          <div className="flex flex-wrap gap-x-3 text-xs text-muted-foreground tabular-nums">
            <span>{meta.updatedAt ? `最近更新 ${formatClock(meta.updatedAt)}` : '最近更新时间待同步'}</span>
            {meta.syncError && (
              <span role="status" className="text-destructive">
                {meta.syncError}
              </span>
            )}
          </div>
        </div>
      )}
      {!active && (
        <p className="text-xs text-muted-foreground tabular-nums">
          总耗时 {elapsedMs === undefined ? '待同步' : elapsedLabel}
          {meta.updatedAt ? ` · 最近更新 ${formatClock(meta.updatedAt)}` : ''}
        </p>
      )}
      {failed && <TaskFailure upscale={isUpscaleTask(meta.requestConfig)} message={meta.error || '任务失败，未返回具体错误。'} />}
    </>
  )
}

function renderStatus(done: boolean, failed: boolean, cancelled: boolean, meta: TaskMeta) {
  const action = isUpscaleTask(meta.requestConfig) ? '超分' : '生成'
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
      <h3 className="font-medium text-foreground">
        {done ? action + '结果' : failed ? action + '失败' : cancelled ? '任务已停止' : meta.status === 'unknown' ? '历史状态未记录' : '正在' + action}
      </h3>
      <Badge variant={failed ? 'destructive' : done ? 'default' : 'secondary'}>{stateLabel(meta.status || meta.stage)}</Badge>
    </div>
  )
}

function resultTime(meta: TaskMeta, active: boolean, now: number) {
  const startedAt = parseTimestamp(meta.startedAt || meta.createdAt)
  const finishedAt = parseTimestamp(meta.finishedAt)
  const elapsedMs = startedAt && (active ? Math.max(0, now - startedAt) : finishedAt === undefined ? undefined : Math.max(0, finishedAt - startedAt))
  const elapsedLabel = elapsedMs === undefined ? '时间待同步' : formatElapsed(elapsedMs)
  return { elapsedLabel, elapsedMs }
}

function resultState(meta: TaskMeta) {
  const done = meta.status === 'completed'
  const failed = meta.status === 'failed'
  const cancelled = meta.status === 'cancelled'
  const active = !terminal(meta.status) && meta.status !== 'unknown'
  const isUpscaleResult = isUpscaleTask(meta.requestConfig) || nativeGenerationLabel(meta.requestConfig) ||
    (meta.requestConfig?.resolution === '2K' && !meta.requestConfig.parameters?.tela_upscale)
  const canUpscale = done && Boolean(meta.videoUrl) && !isUpscaleResult
  return { active, done, failed, cancelled, canUpscale }
}

function parseTimestamp(value?: string): number | undefined {
  if (!value) return undefined
  const timestamp = Date.parse(value)
  return Number.isFinite(timestamp) ? timestamp : undefined
}

export function formatElapsed(milliseconds: number): string {
  const totalSeconds = Math.floor(milliseconds / 1000)
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  return minutes > 0 ? `${minutes}分 ${seconds.toString().padStart(2, '0')}秒` : `${seconds}秒`
}

function formatClock(value: string): string {
  const timestamp = parseTimestamp(value)
  return timestamp === undefined
    ? '时间待同步'
    : new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(timestamp)
}
