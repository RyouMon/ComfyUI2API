import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore, type DragEvent as ReactDragEvent, type RefObject } from 'react'
import {
  AuiIf,
  AssistantRuntimeProvider,
  AttachmentPrimitive,
  ComposerPrimitive,
  MessagePrimitive,
  ThreadListItemPrimitive,
  ThreadListPrimitive,
  ThreadPrimitive,
  useAui,
  useAuiState,
  useExternalStoreRuntime,
  type Attachment,
  type AttachmentAdapter,
  type ThreadMessageLike,
  type CompleteAttachment,
  type PendingAttachment,
} from '@assistant-ui/react'
import { MarkdownTextPrimitive } from '@assistant-ui/react-markdown'
import { GenerationControls } from '@/components/GenerationControls'
import { ChatMedia } from '@/components/ChatMedia'
import { AlertCircle, AudioLines, CircleStop, Film, FolderCog, ImageIcon, Loader2, MessageSquare, Paperclip, Plus, RefreshCw, RotateCcw, Send, Settings2, Sparkles, Trash2, X } from 'lucide-react'
import { toast } from 'sonner'
import { stateLabel, terminal, type GenerationModel } from '@/lib/api'
import { chatStore, type ChatConfig, type TaskMeta, type ChatMessage } from '@/lib/chat-store'
import { chatJobs } from '@/lib/chat-jobs'
import { apiModelId, attachmentFile, buildUpscaleSubmission, generationBody, legacySubmission, promptText, submissionFromRequestDetail } from '@/lib/chat-generation'
import { compatibleMediaMode, configDefaults, findVideoUpscaleModel, isVideoUpscaleModel, mediaLimit, modelMediaAccept, reconcileGenerationConfig, validateGenerationMedia } from '@/lib/generation-input'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import { createId } from '@/lib/ids'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { Sidebar, SidebarContent, SidebarGroup, SidebarGroupLabel, SidebarHeader, SidebarMenu, SidebarMenuAction, SidebarMenuButton, SidebarMenuItem, SidebarProvider, SidebarTrigger, useSidebar } from '@/components/ui/sidebar'

type MediaKind = 'image' | 'video' | 'audio'
type PendingDraft = { id: string; detail: any }
type AssistantGenerationChatProps = {
  models: GenerationModel[]
  maxMediaBytes: number
  pendingDraft?: PendingDraft | null
  onConsumePendingDraft?: (id: string) => void
  onOpenTask: (id: string) => void
  onOpenSettings: () => void
}
const ACTIVE_THREAD_STORAGE_KEY = 'media-gateway:chat-active-thread-v2'
function newThreadId() { return `chat_${createId()}` }
function readActiveThreadId() {
  try { return window.sessionStorage.getItem(ACTIVE_THREAD_STORAGE_KEY) || '' }
  catch { return '' }
}

const knownMime: Record<string, string> = {
  png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp', gif: 'image/gif',
  mp4: 'video/mp4', mov: 'video/quicktime', webm: 'video/webm', m4v: 'video/x-m4v',
  wav: 'audio/wav', mp3: 'audio/mpeg', ogg: 'audio/ogg', m4a: 'audio/mp4', flac: 'audio/flac',
}
const mimeOf = (file: File) => file.type || knownMime[file.name.split('.').pop()?.toLowerCase() || ''] || 'application/octet-stream'
const mediaKindOf = (mime: string): MediaKind | null => {
  const kind = mime.split('/')[0]
  return kind === 'image' || kind === 'video' || kind === 'audio' ? kind : null
}
const labelForKind = (kind: MediaKind) => ({ image: '图片', video: '视频', audio: '音频' })[kind]
class MediaAttachmentAdapter implements AttachmentAdapter {
  constructor(private getModel: () => GenerationModel | undefined) {}
  get accept() { return modelMediaAccept(this.getModel()) }

  async add({ file }: { file: File }): Promise<PendingAttachment> {
    const kind = mediaKindOf(mimeOf(file))
    if (!kind) throw new Error(`${file.name} 不是支持的图片、视频或音频文件`)
    return {
      id: createId(),
      type: kind === 'image' ? 'image' : 'file',
      name: file.name,
      contentType: mimeOf(file),
      file,
      status: { type: 'requires-action', reason: 'composer-send' },
    }
  }

  async send(attachment: PendingAttachment, options?: { signal?: AbortSignal }): Promise<CompleteAttachment> {
    const dataUrl = await readDataUrl(attachment.file, options?.signal)
    const kind = mediaKindOf(attachment.contentType || mimeOf(attachment.file)) || 'file'
    const part = kind === 'image'
      ? { type: 'image' as const, image: dataUrl, filename: attachment.name }
      : { type: 'file' as const, data: dataUrl, mimeType: attachment.contentType || mimeOf(attachment.file), filename: attachment.name }
    return { ...attachment, status: { type: 'complete' }, content: [part] }
  }

  async remove(_attachment: Attachment) {
    // Local files are held by the browser and need no remote cleanup.
  }
}

function readDataUrl(file: File, signal?: AbortSignal) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    const abort = () => {
      reader.abort()
      reject(new DOMException('文件读取已取消', 'AbortError'))
    }
    reader.onload = () => {
      signal?.removeEventListener('abort', abort)
      resolve(String(reader.result))
    }
    reader.onerror = () => {
      signal?.removeEventListener('abort', abort)
      reject(new Error(`无法读取 ${file.name}`))
    }
    signal?.addEventListener('abort', abort, { once: true })
    if (signal?.aborted) abort()
    else reader.readAsDataURL(file)
  })
}

const ChatCapabilitiesContext = createContext<{ upscaleModel?: GenerationModel }>({})

const MarkdownText = () => <MarkdownTextPrimitive />

function useAttachmentPreviewUrl(attachment: Attachment, kind: MediaKind | null) {
  const [url, setUrl] = useState<string>()

  useEffect(() => {
    if (!kind) {
      setUrl(undefined)
      return
    }
    if (attachment.file instanceof Blob) {
      const objectUrl = URL.createObjectURL(attachment.file)
      setUrl(objectUrl)
      return () => {
        URL.revokeObjectURL(objectUrl)
        setUrl(undefined)
      }
    }
    const part = attachment.content?.find((item: any) => item.type === 'image' || item.type === 'file') as any
    const data = part?.image || part?.data
    setUrl(typeof data === 'string' ? data : undefined)
  }, [attachment.content, attachment.file, kind])

  return url
}

type AttachmentPreviewProps = {
  attachment: Attachment
  removable?: boolean
  variant?: 'composer' | 'message'
  incompatible?: boolean
  incompatibleReason?: string
}

function AttachmentPreview({ attachment, removable = false, variant = 'composer', incompatible = false, incompatibleReason }: AttachmentPreviewProps) {
  const kind = mediaKindOf(attachment.contentType || '') || (attachment.type === 'image' ? 'image' : null)
  const url = useAttachmentPreviewUrl(attachment, kind)
  const Icon = kind === 'image' ? ImageIcon : kind === 'video' ? Film : kind === 'audio' ? AudioLines : Paperclip
  const detail = `${attachment.name} · ${kind ? labelForKind(kind) : '素材'}`

  if (variant === 'message') {
    return (
      <AttachmentPrimitive.Root className="relative w-44 shrink-0" aria-label={detail}>
        {url && kind ? <ChatMedia source={{ kind, name: attachment.name, url }} variant="attachment" /> : <div className="flex aspect-[4/3] items-center justify-center rounded-xl bg-muted/20"><Icon className="size-8" /></div>}
        {attachment.status.type === 'running' && <div className="absolute inset-0 flex items-center justify-center bg-primary/40"><Loader2 className="size-5 animate-spin" /></div>}
      </AttachmentPrimitive.Root>
    )
  }

  const card = (
    <AttachmentPrimitive.Root className={cn("group relative flex min-w-0 items-center gap-2 rounded-2xl border border-border/80 bg-muted/30 p-1.5 pr-2.5 transition-colors hover:bg-muted/60", incompatible && "border-destructive-border bg-destructive-surface ring-1 ring-destructive/15")} aria-label={incompatible ? `${attachment.name} · 当前模式不支持` : detail}>
      <div className="relative flex size-12 shrink-0 items-center justify-center overflow-hidden rounded-xl bg-muted text-muted-foreground">
        {url && kind === 'image' ? <img src={url} alt="" loading="lazy" decoding="async" className="size-full object-cover" /> : url && kind === 'video' ? <video src={url} muted preload="metadata" className="size-full object-cover" /> : <Icon className="size-5" />}
        {attachment.status.type === 'running' && <div className="absolute inset-0 flex items-center justify-center bg-background/70"><Loader2 className="size-4 animate-spin text-primary" /></div>}
      </div>
      <div className="min-w-0 max-w-40 leading-tight">
        <p className="truncate text-xs font-medium">{attachment.name}</p>
        <p className="mt-1 text-[11px] text-muted-foreground">{kind ? labelForKind(kind) : '素材'}</p>
      </div>
      {removable && <AttachmentPrimitive.Remove asChild><button type="button" aria-label={`移除 ${attachment.name}`} title={`移除 ${attachment.name}`} className="relative -right-1 -top-1 ml-0.5 flex size-6 shrink-0 items-center justify-center rounded-full border bg-background text-muted-foreground shadow-sm transition-colors after:absolute after:-inset-2 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><X className="size-3.5" aria-hidden="true" /></button></AttachmentPrimitive.Remove>}
    </AttachmentPrimitive.Root>
  )

  if (!incompatible || !incompatibleReason) return card
  return <TooltipProvider delayDuration={250}><Tooltip><TooltipTrigger asChild>{card}</TooltipTrigger><TooltipContent side="top" align="start" className="max-w-72 leading-5">{incompatibleReason}</TooltipContent></Tooltip></TooltipProvider>
}

function AssistantMessage() {
  const messageId = useAuiState(state => state.message.id)
  const aui = useAui()
  const meta = useAuiState((state) => state.message.metadata.custom as TaskMeta | undefined)
  const status = useAuiState((state) => state.message.status)
  const hasText = useAuiState((state) => state.message.content.some((part) => part.type === 'text' && part.text.trim().length > 0))
  const persistedError = !hasText && status?.type === 'incomplete' && status.reason === 'error' ? formatMessageError(status.error) : ''
  return (
    <MessagePrimitive.Root className="flex w-full justify-start py-4">
      <div className="w-full min-w-0 max-w-[min(100%,860px)] space-y-3">
        <div className="flex min-w-0 flex-wrap items-center gap-2 text-xs text-muted-foreground"><div className="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary"><Sparkles className="size-4" /></div><span className="shrink-0">ComfyUI2API</span>{meta?.modelName && <Badge variant="outline" data-model-label className="min-w-0 max-w-full justify-start whitespace-normal text-left leading-5 [overflow-wrap:anywhere]">{meta.modelName}</Badge>}{meta?.requestConfig?.extraMetadata?.action === 'upscale_2k' && <Badge variant="secondary">2K 超分</Badge>}</div>
        <MessagePrimitive.Parts components={{ Text: MarkdownText }} />
        {persistedError && <p className="break-words text-sm text-destructive">任务创建失败：{persistedError}</p>}
        {meta && <TaskResult meta={meta} messageId={messageId} threadId={aui.threads.getState().mainThreadId} />}
      </div>
    </MessagePrimitive.Root>
  )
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

function UserMessage() {
  return (
    <MessagePrimitive.Root className="flex w-full justify-end py-3">
      <div className="max-w-[min(92%,780px)] rounded-2xl rounded-br-md bg-primary px-4 py-3 text-primary-foreground shadow-sm dark:bg-secondary dark:text-secondary-foreground sm:px-5">
        <div className="mb-3 flex flex-wrap justify-end gap-2"><MessagePrimitive.Attachments>{({ attachment }) => <AttachmentPreview attachment={attachment} variant="message" />}</MessagePrimitive.Attachments></div>
        <MessagePrimitive.Parts />
      </div>
    </MessagePrimitive.Root>
  )
}

function TaskResult({ meta, messageId, threadId }: { meta: TaskMeta; messageId: string; threadId: string }) {
  const { upscaleModel } = useContext(ChatCapabilitiesContext)
  const done = meta.status === 'completed'
  const failed = meta.status === 'failed'
  const cancelled = meta.status === 'cancelled'
  const active = !terminal(meta.status) && meta.status !== 'unknown'
  const isUpscaleResult = meta.requestConfig?.extraMetadata?.action === 'upscale_2k' || meta.requestConfig?.resolution === '2K'
  const canUpscale = done && Boolean(meta.videoUrl) && Boolean(upscaleModel) && !isUpscaleResult
  const [retrying, setRetrying] = useState(false)
  const [upscaling, setUpscaling] = useState(false)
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
  const startedAt = parseTimestamp(meta.startedAt || meta.createdAt)
  const finishedAt = parseTimestamp(meta.finishedAt)
  const elapsedMs = startedAt && (active ? Math.max(0, now - startedAt) : finishedAt === undefined ? undefined : Math.max(0, finishedAt - startedAt))
  const elapsedLabel = elapsedMs === undefined ? '时间待同步' : formatElapsed(elapsedMs)
  const hasProgress = typeof meta.progress === 'number'
  return (
    <div className="space-y-3 pt-1">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
        <h3 className="font-medium text-foreground">{done ? '生成结果' : failed ? '生成失败' : cancelled ? '任务已停止' : meta.status === 'unknown' ? '历史状态未记录' : '正在生成'}</h3>
        <Badge variant={failed ? 'destructive' : done ? 'default' : 'secondary'}>{stateLabel(meta.status || meta.stage)}</Badge>
      </div>
      {active && <div className="space-y-2"><div className="flex flex-wrap justify-between gap-x-3 gap-y-1 text-xs text-muted-foreground"><span>{stateLabel(meta.stage)}</span><span className="tabular-nums">{hasProgress ? `${Math.round(meta.progress!)}%` : '进度待同步'} · 已等待 {elapsedLabel}</span></div>{hasProgress ? <progress aria-label="生成进度" className="h-1.5 w-full accent-primary" max={100} value={meta.progress!} /> : <div role="progressbar" aria-label="生成进度" aria-valuetext={`${stateLabel(meta.stage)}，进度待同步`} className="h-1.5 w-full overflow-hidden rounded-full bg-muted"><span className="block h-full w-2/5 rounded-full bg-primary/70 motion-safe:animate-[progress-indeterminate_1.8s_ease-in-out_infinite]" /></div>}<div className="flex flex-wrap gap-x-3 text-xs text-muted-foreground tabular-nums"><span>{meta.updatedAt ? `最近更新 ${formatClock(meta.updatedAt)}` : '最近更新时间待同步'}</span>{meta.syncError && <span role="status" className="text-destructive">{meta.syncError}</span>}</div></div>}
      {!active && <p className="text-xs text-muted-foreground tabular-nums">总耗时 {elapsedMs === undefined ? '待同步' : elapsedLabel}{meta.updatedAt ? ` · 最近更新 ${formatClock(meta.updatedAt)}` : ''}</p>}
      {failed && <p role="alert" className="break-words rounded-lg bg-destructive/5 p-3 text-sm text-destructive">{meta.error || '生成任务失败，未返回具体错误。'}</p>}
      {meta.outputs?.some(o => o.type === 'image') && <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">{meta.outputs.filter(o => o.type === 'image').map(output => <ChatMedia key={output.id} source={{ kind: 'image', name: output.filename, url: output.url }} />)}</div>}
      {meta.videoUrl && <ChatMedia source={{ kind: 'video', name: meta.outputs?.find(output => output.type === 'video' && output.url === meta.videoUrl)?.filename || `${meta.taskId || messageId}.mp4`, url: meta.videoUrl }} />}
      {meta.outputs?.filter(output => output.type === 'audio').map(output => <ChatMedia key={output.id} source={{ kind: 'audio', name: output.filename, url: output.url }} />)}
      {!active && meta.syncError && <p className="break-words text-sm text-warning">{meta.syncError}</p>}
      {meta.cancelRequested && !terminal(meta.status) && <p className="text-xs text-muted-foreground">正在停止此任务…</p>}
      <div className="flex flex-wrap gap-2">
        {canUpscale && <Button variant="outline" size="sm" disabled={upscaling} title={`使用 ${upscaleModel?.name || '2K 超分模型'} 对当前视频进行保真 2K 超分`} onClick={() => {
          setUpscaling(true)
          const videoName = meta.outputs?.find(output => output.type === 'video' && output.url === meta.videoUrl)?.filename || `${meta.taskId || messageId}.mp4`
          window.dispatchEvent(new CustomEvent('media-gateway:upscale-video', { detail: { threadId, sourceTaskId: meta.taskId, videoUrl: meta.videoUrl, videoName } }))
          window.setTimeout(() => setUpscaling(false), 600)
        }}><Sparkles className="size-3.5" />{upscaling ? '正在提交…' : '超分 2K'}</Button>}
        {failed && meta.taskId && <Button variant="outline" size="sm" disabled={retrying} title="从失败断点继续生成，复用已理解的素材与提示词" onClick={() => void handleRetry()}><RefreshCw className={cn('size-3.5', retrying && 'animate-spin')} />{retrying ? '正在重试…' : '重试生成'}</Button>}
        {meta.taskId && <Button variant="ghost" size="sm" onClick={() => window.dispatchEvent(new CustomEvent('media-gateway:open-task', { detail: meta.taskId }))}><FolderCog className="size-3.5" />查看任务详情</Button>}
        {!terminal(meta.status) && Boolean(meta.taskId || meta.requestConfig) && <Button variant="ghost" size="sm" disabled={meta.cancelRequested} onClick={() => void chatJobs.stop(threadId, messageId)}><CircleStop className="size-3.5" />停止</Button>}
        <Button variant="ghost" size="sm" onClick={() => window.dispatchEvent(new CustomEvent('media-gateway:regenerate', { detail: { threadId, messageId } }))}><RotateCcw className="size-3.5" />重新生成</Button>
      </div>
    </div>
  )
}

function parseTimestamp(value?: string): number | undefined {
  if (!value) return undefined
  const timestamp = Date.parse(value)
  return Number.isFinite(timestamp) ? timestamp : undefined
}

function formatElapsed(milliseconds: number): string {
  const totalSeconds = Math.floor(milliseconds / 1000)
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  return minutes > 0 ? `${minutes}分 ${seconds.toString().padStart(2, '0')}秒` : `${seconds}秒`
}

function formatClock(value: string): string {
  const timestamp = parseTimestamp(value)
  return timestamp === undefined ? '时间待同步' : new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(timestamp)
}

function ChatEmptyState({ onSelect }: { onSelect: () => void }) {
  return (
    <ThreadPrimitive.Empty>
      <div className="mx-auto flex max-w-3xl flex-col items-center px-4 pb-8 pt-[clamp(4.5rem,17vh,10.5rem)] text-center sm:pb-12">
        <h2 className="text-balance text-3xl font-semibold tracking-[-0.03em] text-foreground sm:text-5xl">你想创作什么？</h2>
        <div className="mt-7 flex flex-wrap justify-center gap-2"><Suggestion text="雨夜街角的固定镜头" onSelect={onSelect} /><Suggestion text="橘猫回头看向镜头" onSelect={onSelect} /><Suggestion text="柔和光线下的产品展示" onSelect={onSelect} /></div>
      </div>
    </ThreadPrimitive.Empty>
  )
}

function Suggestion({ text, onSelect }: { text: string; onSelect: () => void }) {
  return <ThreadPrimitive.Suggestion prompt={text} send={false} onClick={onSelect} className="min-h-9 cursor-pointer rounded-full border border-border bg-card px-4 py-2 text-xs font-medium text-foreground/85 shadow-2xs transition-colors hover:border-ring/60 hover:bg-muted/70 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50">{text}</ThreadPrimitive.Suggestion>
}

function ConversationSidebar() {
  const hasThreads = useAuiState(state => state.threads.threadIds.length > 0)
  const { setOpenMobile } = useSidebar()
  return <Sidebar className="absolute inset-y-0 h-full" collapsible="offcanvas">
    <ThreadListPrimitive.Root className="flex h-full min-h-0 flex-col">
      <SidebarHeader className="gap-3 p-3">
        <div className="flex items-center justify-between px-2 pt-1"><span className="text-sm font-semibold tracking-tight">创作空间</span><Button variant="ghost" size="icon" className="size-9 lg:hidden" aria-label="关闭会话列表" onClick={() => setOpenMobile(false)}><X className="size-4" /></Button></div>
        <SidebarMenu><SidebarMenuItem><ThreadListPrimitive.New asChild><SidebarMenuButton onClick={() => setOpenMobile(false)} className="h-10 border bg-background shadow-sm" tooltip="新会话"><Plus className="size-4" /><span>新会话</span></SidebarMenuButton></ThreadListPrimitive.New></SidebarMenuItem></SidebarMenu>
      </SidebarHeader>
      <SidebarContent><SidebarGroup><SidebarGroupLabel>最近会话</SidebarGroupLabel><SidebarMenu>
        {hasThreads ? <ThreadListPrimitive.Items>{() => <SidebarMenuItem>
          <ThreadListItemPrimitive.Root className="group/thread relative rounded-md data-[active=true]:bg-sidebar-accent">
            <ThreadListItemPrimitive.Trigger asChild><SidebarMenuButton onClick={() => setOpenMobile(false)} className="h-10 pr-10"><MessageSquare className="size-4 opacity-70" /><span className="truncate"><ThreadListItemPrimitive.Title fallback="新会话" /></span></SidebarMenuButton></ThreadListItemPrimitive.Trigger>
            <ThreadListItemPrimitive.Delete asChild><SidebarMenuAction showOnHover aria-label="删除会话" title="删除会话" className="top-1.5 hover:bg-destructive/15 hover:text-destructive"><Trash2 className="size-3.5" /></SidebarMenuAction></ThreadListItemPrimitive.Delete>
          </ThreadListItemPrimitive.Root>
        </SidebarMenuItem>}</ThreadListPrimitive.Items> : <p className="px-2 py-6 text-xs text-muted-foreground">新创作会保存在这里</p>}
      </SidebarMenu></SidebarGroup></SidebarContent>
    </ThreadListPrimitive.Root>
  </Sidebar>
}

function ChatComposer({ models, config, setConfig, inputRef, maxMediaBytes }: { models: GenerationModel[]; config: ChatConfig; setConfig: (patch: Partial<ChatConfig>) => void; inputRef: RefObject<HTMLTextAreaElement | null>; maxMediaBytes: number }) {
  const aui = useAui()
  const [isDragging, setIsDragging] = useState(false)
  const [dropError, setDropError] = useState('')
  const dragDepth = useRef(0)
  const attachments = useAuiState(state => state.composer.attachments)
  const hasDraft = useAuiState(state => !state.composer.isEmpty)
  const model = models.find(model => model.id === config.modelId)
  const mode = model?.capabilities?.modes.find(mode => mode.id === config.modeId)
  const media = attachments.flatMap(attachment => {
    const kind = mediaKindOf(attachment.contentType || (attachment.file ? mimeOf(attachment.file) : ''))
    return kind ? [{ kind, name: attachment.name, size: attachment.file?.size }] : []
  })
  const issue = validateGenerationMedia(model, config.modeId, media, maxMediaBytes)
  const attachmentIssue = (attachment: Attachment) => {
    const kind = mediaKindOf(attachment.contentType || (attachment.file ? mimeOf(attachment.file) : ''))
    if (!kind || !mode || mediaLimit(mode, kind) !== 0) return undefined
    return `${model?.name || '当前模型'} 的“${mode.label}”不支持${labelForKind(kind)}素材`
  }
  const unsupported = attachments.filter(attachment => Boolean(attachmentIssue(attachment)))
  const alternative = issue ? compatibleMediaMode(model, config.modeId, media) : undefined
  const removeUnsupported = () => { for (const attachment of unsupported) aui.composer.attachment({ id: attachment.id }).remove() }

  const isFileDrag = (event: ReactDragEvent<HTMLFormElement>) => Array.from(event.dataTransfer.types).includes('Files')
  const resetDrag = () => {
    dragDepth.current = 0
    setIsDragging(false)
  }
  const addDroppedFiles = async (files: File[]) => {
    if (!files.length) return
    if (!modelMediaAccept(model)) {
      setDropError('当前模型不支持参考素材。')
      return
    }
    setDropError('')
    const errors: string[] = []
    for (const file of files) {
      try {
        await aui.composer.addAttachment(file)
      } catch (error) {
        errors.push(error instanceof Error ? error.message : `${file.name} 无法添加`)
      }
    }
    if (errors.length) setDropError(errors.join('；'))
  }
  const handleDragEnter = (event: ReactDragEvent<HTMLFormElement>) => {
    if (!isFileDrag(event)) return
    event.preventDefault()
    event.stopPropagation()
    dragDepth.current += 1
    setIsDragging(true)
  }
  const handleDragOver = (event: ReactDragEvent<HTMLFormElement>) => {
    if (!isFileDrag(event)) return
    event.preventDefault()
    event.stopPropagation()
    event.dataTransfer.dropEffect = 'copy'
  }
  const handleDragLeave = (event: ReactDragEvent<HTMLFormElement>) => {
    if (!isFileDrag(event)) return
    event.preventDefault()
    event.stopPropagation()
    dragDepth.current = Math.max(0, dragDepth.current - 1)
    if (dragDepth.current === 0) setIsDragging(false)
  }
  const handleDrop = (event: ReactDragEvent<HTMLFormElement>) => {
    if (!isFileDrag(event)) return
    event.preventDefault()
    event.stopPropagation()
    const files = Array.from(event.dataTransfer.files)
    resetDrag()
    void addDroppedFiles(files)
  }
  return (
    <ComposerPrimitive.Root
      onSubmit={event => { if (issue) event.preventDefault() }}
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className={cn("relative mx-auto flex w-full max-w-4xl flex-col overflow-hidden rounded-[28px] border border-border/80 bg-background shadow-[0_24px_70px_-38px_rgb(15_23_42_/_0.35)] transition-shadow focus-within:shadow-[0_26px_80px_-38px_rgb(15_23_42_/_0.48)]", isDragging && "border-primary/70 ring-2 ring-primary/20")}
    >
      <h2 className="sr-only">生成输入</h2>
      {isDragging && <div className="pointer-events-none absolute inset-0 z-20 flex items-center justify-center rounded-[28px] border-2 border-dashed border-primary/70 bg-primary/[0.06] text-sm font-medium text-primary"><span className="rounded-full bg-background/90 px-4 py-2 shadow-sm">释放以上传素材</span></div>}
      <div className="flex min-h-16 items-center gap-2 px-3 pt-3 sm:px-4">
        <ComposerPrimitive.AddAttachment disabled={!modelMediaAccept(model)} asChild><button type="button" aria-label="添加素材" title={modelMediaAccept(model) ? "添加素材" : "当前模型不支持参考素材"} className="flex size-10 shrink-0 items-center justify-center rounded-2xl border border-transparent text-muted-foreground transition-colors hover:border-border hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 disabled:pointer-events-none disabled:opacity-45"><Plus className="size-5" /></button></ComposerPrimitive.AddAttachment>
        <div className="flex min-w-0 flex-1 items-center gap-2 overflow-x-auto pb-1"><ComposerPrimitive.Attachments>{({ attachment }) => <AttachmentPreview attachment={attachment} removable incompatible={unsupported.some(item => item.id === attachment.id)} incompatibleReason={attachmentIssue(attachment)} />}</ComposerPrimitive.Attachments></div>
      </div>
      <ComposerPrimitive.Input ref={inputRef} autoFocus submitMode={issue ? "none" : "ctrlEnter"} aria-describedby={issue && hasDraft ? "composer-media-error" : undefined} placeholder={isVideoUpscaleModel(model) ? "可选：补充超分保真要求（留空按默认 2K 保真策略处理），直接拖入或添加待超分视频…" : "输入想法、剧本或上传参考素材…"} className="min-h-28 max-h-64 w-full resize-none bg-transparent px-5 py-3 text-base leading-7 outline-none placeholder:text-muted-foreground/80 sm:px-6 sm:text-[15px]" />
      {dropError && <div role="alert" className="mx-4 mb-3 rounded-2xl border border-destructive-border bg-destructive-surface px-3 py-2 text-xs leading-5 text-destructive-soft">{dropError}</div>}
      {issue && hasDraft && <div id="composer-media-error" role="alert" className="mx-4 mb-3 flex min-w-0 items-start gap-3 rounded-2xl border border-destructive-border bg-destructive-surface px-3 py-2.5 text-xs">
        <span className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-destructive/10 text-destructive-soft"><AlertCircle className="size-3.5" /></span>
        <div className="min-w-0 flex-1"><p className="break-words leading-5 text-foreground/90">{issue}</p><div className="mt-2 flex flex-wrap gap-1.5">
          {alternative && <button type="button" className="inline-flex h-8 items-center rounded-lg border border-border/80 bg-background px-2.5 font-medium text-foreground shadow-sm transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" onClick={() => setConfig({ modeId: alternative.id })}>切换到{alternative.label}</button>}
          {unsupported.length > 0 && <button type="button" className="inline-flex h-8 items-center rounded-lg border border-destructive-border bg-background px-2.5 font-medium text-destructive-soft shadow-sm transition-colors hover:bg-destructive-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-destructive/40" onClick={removeUnsupported}>移除不支持的素材</button>}
        </div></div>
      </div>}
      <div className="composer-toolbar-shell px-3 pb-3 sm:px-4">
        <div className="composer-toolbar flex min-w-0 flex-nowrap items-center gap-1 border-t border-border/70 pt-2.5">
          <GenerationControls models={models} config={config} setConfig={setConfig} />
          <div className="ml-auto flex shrink-0 items-center gap-1.5">
            <ComposerPrimitive.Send disabled={Boolean(issue)} asChild><button type="button" aria-label="生成" title="生成（Ctrl/⌘ + Enter）" className="composer-send flex h-9 shrink-0 items-center justify-center gap-2 rounded-full bg-primary px-3.5 text-xs font-medium text-primary-foreground shadow-sm transition-colors hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-40"><Send className="size-3.5" aria-hidden="true" /><span className="composer-send-label">生成</span></button></ComposerPrimitive.Send>
          </div>
        </div>
      </div>
    </ComposerPrimitive.Root>
  )
}

function ChatRuntimeBridge({
  models,
  maxMediaBytes,
  chatLoaded,
  pendingDraft,
  onConsumePendingDraft,
  selectThreadForDraft,
  restoreConfig,
  focusComposer,
  onNotice,
}: {
  models: GenerationModel[]
  maxMediaBytes: number
  chatLoaded: boolean
  pendingDraft?: PendingDraft | null
  onConsumePendingDraft?: (id: string) => void
  selectThreadForDraft: (preferredSessionId?: string) => string
  restoreConfig: (config: ChatConfig) => void
  focusComposer: () => void
  onNotice: (message: string) => void
}) {
  const aui = useAui()
  const busyRef = useRef(false)
  const upscaleBusyRef = useRef(false)
  const handledDraftIdRef = useRef('')
  const aliveRef = useRef(true)

  useEffect(() => {
    aliveRef.current = true
    return () => { aliveRef.current = false }
  }, [])

  useEffect(function restorePendingDraft() {
    if (!chatLoaded || !pendingDraft || handledDraftIdRef.current === pendingDraft.id) return
    const draft = pendingDraft
    handledDraftIdRef.current = draft.id
    onConsumePendingDraft?.(draft.id)
    void (async function loadDraftIntoComposer() {
      const saved = submissionFromRequestDetail(draft.detail, models)
      selectThreadForDraft(saved.sessionId)
      if (saved.modelAvailable) {
        const { promptOverride: _override, extraMetadata: _extra, ...restConfig } = saved.config
        restoreConfig(restConfig)
      }
      onNotice('正在从请求记录恢复提示词、参数和素材…')
      const loadedFiles: File[] = []
      let failedMediaCount = 0
      for (const attachment of saved.attachments) {
        try {
          loadedFiles.push(await attachmentFile(attachment))
        } catch {
          failedMediaCount += 1
        }
      }
      if (!aliveRef.current || handledDraftIdRef.current !== draft.id) return
      await aui.composer.clearAttachments()
      for (const file of loadedFiles) {
        if (!aliveRef.current || handledDraftIdRef.current !== draft.id) return
        try {
          await aui.composer.addAttachment(file)
        } catch {
          failedMediaCount += 1
        }
      }
      if (!aliveRef.current || handledDraftIdRef.current !== draft.id) return
      aui.composer.setText(saved.prompt)
      const warnings: string[] = []
      if (!saved.modelAvailable) warnings.push(`原模型（${saved.requestedModelId || '未知'}）已停用或删除，请重新选择模型`)
      const totalMissing = saved.missingMediaCount + failedMediaCount
      if (totalMissing > 0) warnings.push(`${totalMissing} 份历史素材未保存或无法读取，请按需重新添加`)
      const notice = warnings.length
        ? `已恢复提示词与可用参数；${warnings.join('；')}。调整后点击“生成”。`
        : '已从请求记录恢复提示词、参数和素材。可以调整参数后点击“生成”。'
      onNotice(notice)
      toast.success('已填入对话输入框', { description: warnings.length ? warnings.join('；') : '可调整参数后点击「生成」' })
      window.setTimeout(() => focusComposer(), 60)
    })()
  }, [aui, chatLoaded, focusComposer, models, onConsumePendingDraft, onNotice, pendingDraft, restoreConfig, selectThreadForDraft])

  useEffect(function subscribeToTaskActions() {
    let disposed = false
    const handleRegenerate = async (event: Event) => {
      if (busyRef.current) return
      const { threadId, messageId } = (event as CustomEvent<{ threadId: string; messageId: string }>).detail
      if (aui.threads.getState().mainThreadId !== threadId) return
      const response = chatStore.getMessage(threadId, messageId)
      if (!response) return
      const meta = response.metadata.custom
      const user = chatStore.getMessage(threadId, meta.userMessageId || '')
      busyRef.current = true
      onNotice('正在恢复原始输入和参数…')
      try {
        const saved = meta.requestConfig && user && !user.metadata.custom.recoveryParentId
          ? { config: meta.requestConfig, prompt: promptText(user), attachments: user.attachments || [] }
          : meta.taskId ? await legacySubmission(meta.taskId, models)
            : user ? { config: undefined, prompt: promptText(user), attachments: user.attachments || [] } : undefined
        if (!saved) throw new Error('这条旧消息未保存原始输入。')
        const files = await Promise.all(saved.attachments.map(attachment => attachmentFile(attachment as CompleteAttachment)))
        // Never fill another conversation if the user navigated while attachments were loading.
        if (disposed || aui.threads.getState().mainThreadId !== threadId) return
        if (saved.config) {
          const { promptOverride: _override, extraMetadata: _extra, ...restConfig } = saved.config
          restoreConfig(restConfig)
        }
        await aui.composer.clearAttachments()
        for (const file of files) {
          if (disposed || aui.threads.getState().mainThreadId !== threadId) return
          await aui.composer.addAttachment(file)
        }
        aui.composer.setText(saved.config?.extraMetadata?.action === 'upscale_2k' ? '' : saved.prompt)
        onNotice(saved.config ? '已恢复原始提示词、参数和素材。可以修改后点击“生成”。' : '已恢复原始提示词和素材；这条旧记录未保存模型参数，请核对后生成。')
      } catch (error) {
        if (!disposed) onNotice(`恢复输入失败：${error instanceof Error ? error.message : String(error)}`)
      } finally { busyRef.current = false }
    }
    const handleUpscale = async (event: Event) => {
      if (upscaleBusyRef.current) return
      const { threadId, sourceTaskId, videoUrl, videoName } = (event as CustomEvent<{ threadId: string; sourceTaskId?: string; videoUrl?: string; videoName?: string }>).detail || {}
      if (!threadId || !videoUrl || aui.threads.getState().mainThreadId !== threadId) return
      const upscaleModel = findVideoUpscaleModel(models)
      if (!upscaleModel) {
        toast.error('尚未启用 2K 视频超分模型', { description: '请先在设置 → 生成模型中添加并启用 2K 超分模型。' })
        return
      }
      upscaleBusyRef.current = true
      let responseId = ''
      try {
        const submission = buildUpscaleSubmission({
          threadId,
          sourceVideoUrl: videoUrl,
          sourceVideoName: videoName || `${sourceTaskId || 'video'}.mp4`,
          sourceTaskId,
          model: upscaleModel,
        })
        generationBody(submission.user, submission.config, models, maxMediaBytes)
        responseId = submission.assistant.id
        chatJobs.claimLocalSubmission(threadId, responseId)
        onNotice('')
        await chatStore.appendPair(threadId, submission.user, submission.assistant)
        try { window.sessionStorage.setItem(ACTIVE_THREAD_STORAGE_KEY, threadId) } catch { /* Selection stays in memory. */ }
        void chatJobs.tick()
        toast.success(`已提交 ${submission.config.resolution} 超分任务`, { description: `使用 ${upscaleModel.name} 保真处理原视频` })
      } catch (error) {
        if (responseId) chatJobs.releaseLocalSubmission(threadId, responseId)
        const message = error instanceof Error ? error.message : String(error)
        onNotice(`未提交超分：${message}`)
        toast.error('提交 2K 超分失败', { description: message })
      } finally {
        upscaleBusyRef.current = false
      }
    }
    window.addEventListener('media-gateway:regenerate', handleRegenerate)
    window.addEventListener('media-gateway:upscale-video', handleUpscale)
    return () => {
      disposed = true
      window.removeEventListener('media-gateway:regenerate', handleRegenerate)
      window.removeEventListener('media-gateway:upscale-video', handleUpscale)
    }
  }, [aui, maxMediaBytes, models, onNotice, restoreConfig])
  return null
}

export function AssistantGenerationChat({ models: allModels, maxMediaBytes, pendingDraft, onConsumePendingDraft, onOpenTask, onOpenSettings }: AssistantGenerationChatProps) {
  const models = useMemo(() => allModels.filter((model) => model.enabled && model.capabilities?.modes?.length), [allModels])
  const upscaleModel = useMemo(() => findVideoUpscaleModel(models), [models])
  const [config, setConfigState] = useState<ChatConfig>(() => configDefaults(models.find((model) => model.id === 'minimaxh3-context-ir') || models[0]))
  const composerInputRef = useRef<HTMLTextAreaElement>(null)
  const focusComposer = useCallback(() => composerInputRef.current?.focus({ preventScroll: true }), [])
  useEffect(() => {
    window.addEventListener('media-gateway:focus-composer', focusComposer)
    return () => window.removeEventListener('media-gateway:focus-composer', focusComposer)
  }, [focusComposer])
  const configRef = useRef(config)
  const openTaskRef = useRef(onOpenTask)
  configRef.current = config
  openTaskRef.current = onOpenTask

  const setConfig = useCallback((patch: Partial<ChatConfig>) => setConfigState(current => {
    const next = { ...current, ...((patch.modelId || patch.irProviderId) ? { apiModelId: undefined } : {}), ...patch }
    return patch.modelId ? reconcileGenerationConfig(next, models.find(model => model.id === patch.modelId), models.find(model => model.id === current.modelId)) : next
  }), [models])
  const restoreConfig = useCallback((nextConfig: ChatConfig) => setConfigState(current => {
    const targetModel = models.find(model => model.id === nextConfig.modelId)
    if (!targetModel) return current
    return reconcileGenerationConfig({ ...current, ...nextConfig, modelId: targetModel.id, apiModelId: undefined }, targetModel)
  }), [models])
  const selectedModel = models.find((model) => model.id === config.modelId) || models[0]
  useEffect(() => {
    if (selectedModel) setConfigState(current => reconcileGenerationConfig(current, selectedModel))
  }, [selectedModel])

  const selectedModelRef = useRef(selectedModel)
  selectedModelRef.current = selectedModel
  const attachmentAdapter = useMemo<AttachmentAdapter>(() => new MediaAttachmentAdapter(() => selectedModelRef.current), [])
  const state = useSyncExternalStore(chatStore.subscribe, chatStore.getSnapshot)
  const [threadId, setThreadId] = useState(readActiveThreadId)
  const initializedThread = useRef(false)
  const draftThreadIds = useRef(new Set<string>())
  const [regenerateNotice, setRegenerateNotice] = useState('')
  const switchThread = useCallback((id: string) => {
    setThreadId(id)
    setRegenerateNotice('')
    try { window.sessionStorage.setItem(ACTIVE_THREAD_STORAGE_KEY, id) } catch { /* Selection still lives in memory. */ }
  }, [])
  const makeDraftThread = useCallback(() => {
    const id = newThreadId()
    draftThreadIds.current.add(id)
    return id
  }, [])
  const selectThreadForDraft = useCallback((preferredSessionId?: string) => {
    const snapshot = chatStore.getSnapshot()
    let chosen = ''
    if (preferredSessionId && snapshot.threads.some(thread => thread.id === preferredSessionId && !thread.deleted)) {
      chosen = preferredSessionId
    } else if (threadId && !(snapshot.messages[threadId]?.length)) {
      chosen = threadId
    } else {
      chosen = makeDraftThread()
    }
    initializedThread.current = true
    setThreadId(chosen)
    try { window.sessionStorage.setItem(ACTIVE_THREAD_STORAGE_KEY, chosen) } catch { /* Selection stays in memory. */ }
    return chosen
  }, [makeDraftThread, threadId])
  useEffect(() => {
    chatJobs.configure(models, maxMediaBytes)
    void chatStore.open().then(() => { chatStore.startSync(); chatJobs.start() }).catch(error => setRegenerateNotice(String(error)))
  }, [models, maxMediaBytes])
  useEffect(() => {
    if (!state.loaded || initializedThread.current) return
    const saved = readActiveThreadId()
    const chosen = saved && state.threads.some(thread => thread.id === saved)
      ? saved
      : state.threads[0]?.id || makeDraftThread()
    initializedThread.current = true
    setThreadId(chosen)
    try { window.sessionStorage.setItem(ACTIVE_THREAD_STORAGE_KEY, chosen) } catch { /* Selection is still in memory. */ }
  }, [makeDraftThread, state.loaded, state.threads])
  useEffect(() => {
    if (!state.loaded || !initializedThread.current || !threadId) return
    if (state.threads.some(thread => thread.id === threadId)) {
      draftThreadIds.current.delete(threadId)
      return
    }
    if (draftThreadIds.current.has(threadId)) return
    switchThread(makeDraftThread())
  }, [makeDraftThread, state.loaded, state.threads, switchThread, threadId])
  const messages = useMemo<ThreadMessageLike[]>(() => (state.messages[threadId] || []).map(message => ({ ...message, createdAt: new Date(message.createdAt) })), [state.messages, threadId])
  const runtime = useExternalStoreRuntime({
    messages, convertMessage: message => message, isRunning: false, isLoading: !state.loaded, isDisabled: !state.loaded,
    unstable_persistsHistory: true,
    adapters: {
      attachments: attachmentAdapter,
      threadList: {
        threadId, isLoading: !state.loaded,
        threads: state.threads.filter(thread => thread.status === 'regular').map(thread => ({ id: thread.id, remoteId: thread.id, title: thread.title, status: 'regular' as const })),
        onSwitchToNewThread: () => switchThread(makeDraftThread()),
        onSwitchToThread: switchThread,
        onRename: (id, title) => chatStore.updateThread(id, { title }),
        onDelete: async id => { await chatStore.updateThread(id, { deleted: true }); if (threadId === id) switchThread(makeDraftThread()) },
      },
    },
    onNew: async message => {
      const currentConfig = { ...configRef.current, apiModelId: undefined as string | undefined }
      const currentModel = models.find(model => model.id === currentConfig.modelId)
      if (currentModel) currentConfig.apiModelId = apiModelId(currentConfig, currentModel)
      const now = new Date().toISOString()
      const userId = createId(), responseId = createId()
      const user: ChatMessage = { id: userId, threadId, role: 'user', createdAt: now, content: [...message.content], attachments: message.role === 'user' ? (message.attachments || []).map(({ file: _file, ...attachment }) => attachment) : [], metadata: { custom: {} } }
      try {
        // Validate before saving a user/reply pair or scheduling any network request.
        generationBody(user, currentConfig, models, maxMediaBytes)
      } catch (error) {
        setRegenerateNotice(`未提交生成：${error instanceof Error ? error.message : String(error)}`)
        throw error
      }
      const assistant: ChatMessage = { id: responseId, threadId, role: 'assistant', createdAt: now, content: [{ type: 'text', text: '正在提交生成请求…' }], status: { type: 'complete', reason: 'stop' }, metadata: { custom: { status: 'creating', stage: 'creating', createdAt: now, userMessageId: userId, requestConfig: currentConfig, modelName: [currentModel?.name, currentModel?.ir_llms?.find(p => p.id === currentConfig.irProviderId)?.name].filter(Boolean).join(' · ') } } }
      chatJobs.claimLocalSubmission(threadId, responseId)
      try {
        setRegenerateNotice('')
        await chatStore.appendPair(threadId, user, assistant)
        try { window.sessionStorage.setItem(ACTIVE_THREAD_STORAGE_KEY, threadId) } catch { /* No impact on persisted messages. */ }
        void chatJobs.tick()
      } catch (error) {
        chatJobs.releaseLocalSubmission(threadId, responseId)
        setRegenerateNotice(`会话保存失败，未提交生成：${error instanceof Error ? error.message : String(error)}`)
        throw error
      }
    },
  })

  useEffect(() => {
    const open = (event: Event) => {
      const taskId = (event as CustomEvent<string>).detail
      if (taskId) openTaskRef.current(taskId)
    }
    const settings = () => onOpenSettings()
    window.addEventListener('media-gateway:open-task', open)
    window.addEventListener('media-gateway:open-settings', settings)
    return () => { window.removeEventListener('media-gateway:open-task', open); window.removeEventListener('media-gateway:open-settings', settings) }
  }, [onOpenSettings])

  if (!models.length) return <div className="mx-auto w-full max-w-3xl py-8"><Card><CardHeader><CardTitle>还没有可用的生成模型</CardTitle><CardDescription>进入设置，配置至少一个生成模型和 ComfyUI 工作流后才能开始生成。</CardDescription></CardHeader><CardContent><Button onClick={onOpenSettings}><Settings2 className="size-4" />打开设置</Button></CardContent></Card></div>

  return (
    <ChatCapabilitiesContext.Provider value={{ upscaleModel }}>
    <AssistantRuntimeProvider runtime={runtime}>
      <ChatRuntimeBridge
        models={models}
        maxMediaBytes={maxMediaBytes}
        chatLoaded={state.loaded}
        pendingDraft={pendingDraft}
        onConsumePendingDraft={onConsumePendingDraft}
        selectThreadForDraft={selectThreadForDraft}
        restoreConfig={restoreConfig}
        focusComposer={focusComposer}
        onNotice={setRegenerateNotice}
      />
      <div className="flex h-full min-h-0 min-w-0 flex-1 flex-col">
        {(regenerateNotice || state.error) && <div className="shrink-0 border-b border-primary/15 bg-primary/5 px-4 py-2 text-xs text-primary" role="status">{regenerateNotice || state.error}</div>}
        <SidebarProvider className="relative min-h-0 flex-1 overflow-hidden" style={{ '--sidebar-width': '15rem' } as React.CSSProperties}>
          <ConversationSidebar />
          <ThreadPrimitive.Root className="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
            <div className="flex h-12 shrink-0 items-center gap-2 px-3"><SidebarTrigger aria-label="切换会话列表" title="切换会话列表" /><h2 className="min-w-0 truncate text-xs font-medium text-muted-foreground">{state.threads.find(t => t.id === threadId)?.title || '新会话'}</h2></div>
            <ThreadPrimitive.Viewport className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-1 sm:px-4">
              <ChatEmptyState onSelect={focusComposer} />
              <ThreadPrimitive.Messages components={{ UserMessage, AssistantMessage }} />
            </ThreadPrimitive.Viewport>
            <AuiIf condition={(state) => !state.thread.isEmpty}>
              <div className="shrink-0 border-t border-border/60 bg-background/95 px-1 pb-3 pt-3 backdrop-blur sm:px-4 sm:pb-4">
                <ChatComposer models={models} config={config} setConfig={setConfig} inputRef={composerInputRef} maxMediaBytes={maxMediaBytes} />
              </div>
            </AuiIf>
            <AuiIf condition={(state) => state.thread.isEmpty}>
              <div className="shrink-0 px-1 pb-4 pt-2 sm:px-4 sm:pb-8"><ChatComposer models={models} config={config} setConfig={setConfig} inputRef={composerInputRef} maxMediaBytes={maxMediaBytes} /></div>
            </AuiIf>
          </ThreadPrimitive.Root>
        </SidebarProvider>
      </div>
    </AssistantRuntimeProvider>
    </ChatCapabilitiesContext.Provider>
  )
}
