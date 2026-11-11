import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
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
import * as PopoverPrimitive from '@radix-ui/react-popover'
import { ArrowDownToLine, AudioLines, Check, ChevronDown, CircleStop, Film, FolderCog, ImageIcon, Loader2, Menu, MessageSquare, Paperclip, Plus, RotateCcw, Send, Settings2, Sparkles, Trash2, X } from 'lucide-react'
import { stateLabel, terminal, type GenerationModel, type Mode } from '@/lib/api'
import { chatStore, type ChatConfig, type TaskMeta, type ChatMessage } from '@/lib/chat-store'
import { chatJobs } from '@/lib/chat-jobs'
import { attachmentFile, legacySubmission, promptText } from '@/lib/chat-generation'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { cn } from '@/lib/utils'

type MediaKind = 'image' | 'video' | 'audio'
type AssistantGenerationChatProps = {
  models: GenerationModel[]
  maxMediaBytes: number
  onOpenTask: (id: string) => void
  onOpenSettings: () => void
}
const ACTIVE_THREAD_STORAGE_KEY = 'media-gateway:chat-active-thread-v2'
function newThreadId() { return `chat_${crypto.randomUUID()}` }
function readActiveThreadId() {
  try { return window.sessionStorage.getItem(ACTIVE_THREAD_STORAGE_KEY) || newThreadId() }
  catch { return newThreadId() }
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
  accept = 'image/*,video/*,audio/*'

  async add({ file }: { file: File }): Promise<PendingAttachment> {
    const kind = mediaKindOf(mimeOf(file))
    if (!kind) throw new Error(`${file.name} 不是支持的图片、视频或音频文件`)
    return {
      id: crypto.randomUUID(),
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

function optionLabel(mode: Mode) {
  if (mode.first_frame && mode.last_frame) return '首尾帧'
  if (mode.first_frame) return '首帧'
  if (mode.last_frame) return '尾帧'
  if (mode.requires_visual) return mode.label || '全能参考'
  return mode.label || mode.id
}

function configDefaults(model?: GenerationModel): ChatConfig {
  const caps = model?.capabilities
  return {
    modelId: model?.id || '',
    modeId: caps?.defaults.mode || caps?.modes[0]?.id || '',
    ratio: caps?.defaults.ratio || caps?.ratios[0] || '',
    resolution: caps?.defaults.resolution || caps?.resolutions[0] || '',
    duration: caps?.defaults.duration || caps?.duration.min || 1,
    width: 864,
    height: 480,
    audio: caps?.audio.default ?? true,
  }
}

const MarkdownText = () => <MarkdownTextPrimitive />

function useAttachmentPreviewUrl(attachment: Attachment, kind: MediaKind | null) {
  const [url, setUrl] = useState<string>()

  useEffect(() => {
    if (kind !== 'image' && kind !== 'video') {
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
}

function AttachmentPreview({ attachment, removable = false, variant = 'composer' }: AttachmentPreviewProps) {
  const kind = mediaKindOf(attachment.contentType || '') || (attachment.type === 'image' ? 'image' : null)
  const url = useAttachmentPreviewUrl(attachment, kind)
  const Icon = kind === 'image' ? ImageIcon : kind === 'video' ? Film : kind === 'audio' ? AudioLines : Paperclip
  const detail = `${attachment.name} · ${kind ? labelForKind(kind) : '素材'}`

  if (variant === 'message') {
    return (
      <AttachmentPrimitive.Root className="group relative aspect-[4/3] w-44 shrink-0 overflow-hidden rounded-xl bg-primary-foreground/10 ring-1 ring-primary-foreground/20" title={detail} aria-label={detail}>
        {url && kind === 'image' ? <img src={url} alt="" className="size-full object-cover" /> : url && kind === 'video' ? <video src={url} muted preload="metadata" className="size-full object-cover" /> : <div className="flex size-full items-center justify-center text-primary-foreground/80"><Icon className="size-8" /></div>}
        {attachment.status.type === 'running' && <div className="absolute inset-0 flex items-center justify-center bg-primary/40"><Loader2 className="size-5 animate-spin" /></div>}
        <div className="pointer-events-none absolute inset-x-0 bottom-0 translate-y-1 bg-gradient-to-t from-black/75 via-black/25 to-transparent px-2 pb-2 pt-6 text-[11px] text-white opacity-0 transition-all group-hover:translate-y-0 group-hover:opacity-100">
          <p className="truncate font-medium">{attachment.name}</p>
          <p className="mt-0.5 text-white/70">{kind ? labelForKind(kind) : '素材'}</p>
        </div>
      </AttachmentPrimitive.Root>
    )
  }

  return (
    <AttachmentPrimitive.Root className="group relative flex min-w-0 items-center gap-2 rounded-2xl border border-border/80 bg-muted/30 p-1.5 pr-2.5 transition-colors hover:bg-muted/60">
      <div className="relative flex size-12 shrink-0 items-center justify-center overflow-hidden rounded-xl bg-muted text-muted-foreground">
        {url && kind === 'image' ? <img src={url} alt="" className="size-full object-cover" /> : url && kind === 'video' ? <video src={url} muted preload="metadata" className="size-full object-cover" /> : <Icon className="size-5" />}
        {attachment.status.type === 'running' && <div className="absolute inset-0 flex items-center justify-center bg-background/70"><Loader2 className="size-4 animate-spin text-primary" /></div>}
      </div>
      <div className="min-w-0 max-w-40 leading-tight">
        <p className="truncate text-xs font-medium">{attachment.name}</p>
        <p className="mt-1 text-[11px] text-muted-foreground">{kind ? labelForKind(kind) : '素材'}</p>
      </div>
      {removable && <AttachmentPrimitive.Remove asChild><button type="button" aria-label={`移除 ${attachment.name}`} title={`移除 ${attachment.name}`} className="absolute -right-1.5 -top-1.5 flex size-5 items-center justify-center rounded-full border bg-background text-muted-foreground shadow-sm transition-colors hover:text-foreground"><X className="size-3" /></button></AttachmentPrimitive.Remove>}
    </AttachmentPrimitive.Root>
  )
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
      <div className="max-w-[min(92%,860px)] space-y-3">
        <div className="flex items-center gap-2 text-xs text-muted-foreground"><div className="flex size-7 items-center justify-center rounded-full bg-primary/10 text-primary"><Sparkles className="size-4" /></div><span>ComfyUI2API</span>{meta?.modelName && <Badge variant="outline" className="max-w-48 truncate">{meta.modelName}</Badge>}</div>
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
      <div className="max-w-[min(92%,780px)] rounded-2xl rounded-br-md bg-primary px-4 py-3 text-primary-foreground shadow-sm sm:px-5">
        <div className="mb-3 flex flex-wrap justify-end gap-2"><MessagePrimitive.Attachments>{({ attachment }) => <AttachmentPreview attachment={attachment} variant="message" />}</MessagePrimitive.Attachments></div>
        <MessagePrimitive.Parts />
      </div>
    </MessagePrimitive.Root>
  )
}

function TaskResult({ meta, messageId, threadId }: { meta: TaskMeta; messageId: string; threadId: string }) {
  const done = meta.status === 'completed' && Boolean(meta.videoUrl || meta.outputs?.length)
  const failed = meta.status === 'failed'
  const cancelled = meta.status === 'cancelled'
  return (
    <div className="space-y-3 pt-1">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
        <span className="font-medium text-foreground">{done ? '生成结果' : failed ? '生成失败' : cancelled ? '任务已停止' : meta.status === 'unknown' ? '历史状态未记录' : '正在生成'}</span>
        <Badge variant={failed ? 'destructive' : done ? 'default' : 'secondary'}>{stateLabel(meta.status || meta.stage)}</Badge>
      </div>
      {!done && !failed && !cancelled && meta.status !== 'unknown' && <div className="space-y-2"><div className="flex justify-between text-xs text-muted-foreground"><span>{stateLabel(meta.stage)}</span><span>{meta.progress ?? 0}%</span></div><progress className="h-1.5 w-full accent-primary" max={100} value={meta.progress ?? 0} /></div>}
      {meta.outputs?.some(o => o.type === 'image') && <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">{meta.outputs.filter(o=>o.type==='image').map(o=><a key={o.id} href={o.url} target="_blank" rel="noreferrer" className="group relative block overflow-hidden rounded-xl bg-muted/20"><img src={o.url} alt="生成图片" className="max-h-[600px] w-full object-contain" loading="lazy"/><span className="absolute bottom-2 right-2 rounded-lg bg-background/90 px-3 py-1 text-xs opacity-0 transition group-hover:opacity-100">查看原图</span></a>)}</div>}
      {meta.videoUrl && <video controls preload="metadata" src={meta.videoUrl} className="max-h-[520px] w-full rounded-xl bg-black shadow-sm" />}
      {meta.syncError && <p className="break-words text-sm text-amber-700">{meta.syncError}</p>}
      {meta.cancelRequested && !terminal(meta.status) && <p className="text-xs text-muted-foreground">正在停止此任务…</p>}
      <div className="flex flex-wrap gap-2">
        {meta.taskId && <Button variant="ghost" size="sm" onClick={() => window.dispatchEvent(new CustomEvent('media-gateway:open-task', { detail: meta.taskId }))}><FolderCog className="size-3.5" />查看任务详情</Button>}
        {!terminal(meta.status) && Boolean(meta.taskId || meta.requestConfig) && <Button variant="ghost" size="sm" disabled={meta.cancelRequested} onClick={() => void chatJobs.stop(threadId, messageId)}><CircleStop className="size-3.5" />停止</Button>}
        <Button variant="ghost" size="sm" onClick={() => window.dispatchEvent(new CustomEvent('media-gateway:regenerate', { detail: { threadId, messageId } }))}><RotateCcw className="size-3.5" />重新生成</Button>
        {meta.outputs?.filter(o=>o.type==='image').map((o,i)=><Button key={o.id} asChild variant="ghost" size="sm"><a href={o.url+'?download=true'} download><ArrowDownToLine className="size-3.5"/>下载图片{(meta.outputs?.length||0)>1?' '+(i+1):''}</a></Button>)}
        {meta.videoUrl && <Button asChild variant="ghost" size="sm"><a href={meta.videoUrl} download><ArrowDownToLine className="size-3.5" />下载视频</a></Button>}
      </div>
    </div>
  )
}

function ChatEmptyState() {
  return (
    <ThreadPrimitive.Empty>
      <div className="mx-auto flex max-w-3xl flex-col items-center px-4 pb-8 pt-[clamp(4rem,16vh,10rem)] text-center sm:pb-12">
        <p className="mb-4 text-[11px] font-medium uppercase tracking-[0.28em] text-muted-foreground">ComfyUI2API</p>
        <h1 className="text-3xl font-semibold tracking-[-0.04em] text-foreground sm:text-5xl">你想创作什么？</h1>
        <div className="mt-8 flex flex-wrap justify-center gap-2"><Suggestion text="雨夜街角的固定镜头" /><Suggestion text="橘猫回头看向镜头" /><Suggestion text="柔和光线下的产品展示" /></div>
      </div>
    </ThreadPrimitive.Empty>
  )
}

function Suggestion({ text }: { text: string }) {
  return <span className="rounded-full border border-border/80 bg-background px-3.5 py-2 text-xs text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground">{text}</span>
}

type PickerOption = { value: string; label: string; description?: string; badge?: string }

function CompactPicker({ label, value, options, onChange, icon: Icon, className }: { label: string; value: string; options: PickerOption[]; onChange: (value: string) => void; icon: typeof Sparkles; className?: string }) {
  const selected = options.find((option) => option.value === value) || options[0]
  return (
    <PopoverPrimitive.Root>
      <PopoverPrimitive.Trigger asChild>
        <button type="button" aria-label={label} title={label} className={cn('group inline-flex h-9 min-w-0 max-w-full shrink-0 items-center gap-1.5 rounded-xl border border-transparent px-2.5 text-xs font-medium text-muted-foreground transition-colors hover:border-border hover:bg-muted/60 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/30', className)}>
          <Icon className="size-3.5 shrink-0 text-muted-foreground transition-colors group-hover:text-primary" />
          <span className="min-w-0 truncate text-foreground">{selected?.label || label}</span>
          <ChevronDown className="size-3.5 shrink-0 opacity-60" />
        </button>
      </PopoverPrimitive.Trigger>
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content align="start" sideOffset={8} className="z-50 w-[min(92vw,340px)] rounded-2xl border bg-popover p-2 text-popover-foreground shadow-xl outline-none">
          <div className="px-2.5 pb-2 pt-1 text-[11px] font-medium uppercase tracking-[0.16em] text-muted-foreground">{label}</div>
          <div className="space-y-1">
            {options.map((option) => <PopoverPrimitive.Close key={option.value} asChild><button type="button" onClick={() => onChange(option.value)} className={cn('flex w-full items-center gap-3 rounded-xl px-2.5 py-2.5 text-left transition-colors hover:bg-muted', option.value === value && 'bg-muted')}><span className={cn('flex size-7 shrink-0 items-center justify-center rounded-lg border bg-background text-muted-foreground', option.value === value && 'border-primary/30 text-primary')}><Check className={cn('size-3.5', option.value === value ? 'opacity-100' : 'opacity-0')} /></span><span className="min-w-0 flex-1"><span className="flex items-center gap-2 text-sm font-medium"><span className="truncate">{option.label}</span>{option.badge && <span className="shrink-0 rounded-full bg-primary/10 px-1.5 py-0.5 text-[10px] text-primary">{option.badge}</span>}</span>{option.description && <span className="mt-0.5 block truncate text-xs text-muted-foreground">{option.description}</span>}</span></button></PopoverPrimitive.Close>)}
          </div>
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  )
}

function GenerationControls({ models, config, setConfig }: { models: GenerationModel[]; config: ChatConfig; setConfig: (patch: Partial<ChatConfig>) => void }) {
  const model = models.find((item) => item.id === config.modelId) || models[0]
  const caps = model?.capabilities
  const mode = caps?.modes.find((item) => item.id === config.modeId) || caps?.modes[0]
  if (!model || !caps || !mode) return <div className="border-b bg-muted/20 p-4 text-sm text-muted-foreground">请先在设置中的生成模型里启用并配置生成能力。</div>
  const isImage = model.config_json?.media_type === 'image'
  const durationValues = Array.from({ length: Math.floor((caps.duration.max - caps.duration.min) / caps.duration.step) + 1 }, (_, index) => caps.duration.min + index * caps.duration.step)
  return (
    <div className="flex min-w-0 flex-1 flex-wrap items-center gap-0.5">
      <CompactPicker label="生成模型" value={config.modelId} options={models.map((item) => ({ value: item.id, label: item.name, description: item.id, badge: item.context_ir_enabled ? 'Context IR' : '直连' }))} onChange={(value) => setConfig({ modelId: value })} icon={Sparkles} className="max-w-full sm:min-w-[210px]" />
      <CompactPicker label="生成模式" value={mode.id} options={caps.modes.map((item) => ({ value: item.id, label: optionLabel(item), description: item.label }))} onChange={(value) => setConfig({ modeId: value })} icon={Film} />
      <CompactPicker label="画面比例" value={config.ratio} options={caps.ratios.map((item) => ({ value: item, label: item }))} onChange={(value) => setConfig({ ratio: value })} icon={ImageIcon} />
      <CompactPicker label="分辨率" value={config.resolution} options={caps.resolutions.map((item) => ({ value: item, label: item }))} onChange={(value) => setConfig({ resolution: value })} icon={ImageIcon} />
      {!isImage && <CompactPicker label="时长" value={String(config.duration)} options={durationValues.map((item) => ({ value: String(item), label: `${item}s` }))} onChange={(value) => setConfig({ duration: Number(value) })} icon={AudioLines} />}
      {!isImage && <button type="button" aria-label={caps.audio.toggle ? '生成音频' : '固定音频'} title={caps.audio.toggle ? '生成音频' : '固定音频'} disabled={!caps.audio.toggle} onClick={() => caps.audio.toggle && setConfig({ audio: !config.audio })} className={cn('inline-flex h-9 items-center gap-1.5 rounded-xl border border-transparent px-2.5 text-xs font-medium text-muted-foreground transition-colors hover:border-border hover:bg-muted/60 hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50', config.audio && caps.audio.toggle && 'bg-primary/10 text-primary')}><AudioLines className="size-3.5" /><span>{caps.audio.toggle ? (config.audio ? '音频开' : '音频关') : '固定音频'}</span></button>}
      {isImage && <><CompactPicker label="图片数量" value={String(config.n||1)} options={Array.from({length:caps.n?.max||1},(_,i)=>({value:String(i+1),label:(i+1)+' 张'}))} onChange={value=>setConfig({n:Number(value)})} icon={ImageIcon}/><CompactPicker label="输出格式" value={config.outputFormat||'png'} options={(caps.output_formats||['png']).map(x=>({value:x,label:x.toUpperCase()}))} onChange={value=>setConfig({outputFormat:value})} icon={ImageIcon}/></>}
      <div className="ml-auto flex items-center gap-0.5"><button type="button" aria-label="打开设置" title="打开设置" onClick={() => window.dispatchEvent(new CustomEvent('media-gateway:open-settings'))} className="inline-flex size-9 items-center justify-center rounded-xl text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"><Settings2 className="size-4" /></button></div>
      {isImage && caps.negative_prompt && <details className="w-full px-2 text-xs text-muted-foreground"><summary className="cursor-pointer">反向提示词</summary><input aria-label="反向提示词" className="mt-2 h-9 w-full rounded-lg border bg-background px-3 text-foreground" value={config.negativePrompt||''} onChange={e=>setConfig({negativePrompt:e.target.value})}/></details>}
      {config.resolution === 'custom' && <div className="mt-2 grid max-w-md gap-2 sm:grid-cols-2"><NumberField label="宽度" value={config.width} min={caps.custom_dimensions?.min} max={caps.custom_dimensions?.max} step={caps.custom_dimensions?.step} onChange={(value) => setConfig({ width: value })} /><NumberField label="高度" value={config.height} min={caps.custom_dimensions?.min} max={caps.custom_dimensions?.max} step={caps.custom_dimensions?.step} onChange={(value) => setConfig({ height: value })} /></div>}
    </div>
  )
}

function NumberField({ label, value, min, max, step, onChange }: { label: string; value: number; min?: number; max?: number; step?: number; onChange: (value: number) => void }) {
  return <label className="space-y-1.5 text-xs"><span className="text-muted-foreground">{label}</span><input className="h-9 w-full rounded-lg border bg-background px-3 text-sm outline-none focus:ring-2 focus:ring-ring/30" type="number" value={value} min={min} max={max} step={step} onChange={(event) => onChange(Number(event.target.value))} /></label>
}

function ConversationSidebar({ mobileOpen, onClose }: { mobileOpen: boolean; onClose: () => void }) {
  const hasThreads = useAuiState((state) => state.threads.threadIds.length > 0)
  return (
    <>
      {mobileOpen && <button type="button" aria-label="关闭会话列表" className="fixed inset-0 z-20 bg-black/25 lg:hidden" onClick={onClose} />}
      <ThreadListPrimitive.Root className={cn('absolute inset-y-0 left-0 z-30 flex h-full min-h-0 w-72 shrink-0 flex-col border-r bg-background shadow-xl lg:static lg:z-auto lg:w-64 lg:shadow-none', mobileOpen ? 'translate-x-0' : '-translate-x-full lg:translate-x-0')}>
        <div className="flex shrink-0 items-center justify-between border-b px-4 py-3">
          <div>
            <p className="text-sm font-semibold">会话</p>
            <p className="mt-0.5 text-[11px] text-muted-foreground">历史创作记录</p>
          </div>
          <div className="flex items-center gap-1">
            <ThreadListPrimitive.New asChild>
              <button type="button" aria-label="新会话" title="新会话" className="inline-flex size-9 items-center justify-center rounded-xl text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/30"><Plus className="size-4" /></button>
            </ThreadListPrimitive.New>
            <button type="button" aria-label="关闭会话列表" title="关闭会话列表" className="inline-flex size-9 items-center justify-center rounded-xl text-muted-foreground transition-colors hover:bg-muted hover:text-foreground lg:hidden" onClick={onClose}><X className="size-4" /></button>
          </div>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-2 py-3">
          {hasThreads ? <div className="space-y-1">
            <ThreadListPrimitive.Items>
              {() => <ThreadListItemPrimitive.Root className="group relative flex items-center rounded-xl transition-colors data-[active=true]:bg-muted">
                <ThreadListItemPrimitive.Trigger asChild>
                  <button type="button" onClick={onClose} className="flex min-w-0 flex-1 items-center gap-2.5 rounded-xl px-3 py-2.5 text-left text-sm text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/30">
                    <MessageSquare className="size-4 shrink-0 opacity-70" />
                    <span className="min-w-0 flex-1 truncate"><ThreadListItemPrimitive.Title fallback="新会话" /></span>
                  </button>
                </ThreadListItemPrimitive.Trigger>
                <ThreadListItemPrimitive.Delete asChild>
                  <button type="button" aria-label="删除会话" title="删除会话" className="mr-1.5 inline-flex size-7 shrink-0 items-center justify-center rounded-lg text-muted-foreground opacity-0 transition-opacity hover:bg-destructive/10 hover:text-destructive group-hover:opacity-100 focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/30"><Trash2 className="size-3.5" /></button>
                </ThreadListItemPrimitive.Delete>
              </ThreadListItemPrimitive.Root>}
            </ThreadListPrimitive.Items>
          </div> : <div className="px-3 py-8 text-center text-xs text-muted-foreground">还没有历史会话</div>}
        </div>
        <div className="shrink-0 border-t px-4 py-3 text-[11px] leading-5 text-muted-foreground">会话保存在当前浏览器中，切换时不会重新提交任务。</div>
      </ThreadListPrimitive.Root>
    </>
  )
}

function ChatComposer({ models, config, setConfig }: { models: GenerationModel[]; config: ChatConfig; setConfig: (patch: Partial<ChatConfig>) => void }) {
  return (
    <ComposerPrimitive.Root className="mx-auto flex w-full max-w-4xl flex-col overflow-hidden rounded-[28px] border border-border/80 bg-background shadow-[0_24px_70px_-38px_rgb(15_23_42_/_0.35)] transition-shadow focus-within:shadow-[0_26px_80px_-38px_rgb(15_23_42_/_0.48)]">
      <div className="flex min-h-16 items-center gap-2 px-3 pt-3 sm:px-4">
        <ComposerPrimitive.AddAttachment asChild><button type="button" aria-label="添加素材" title="添加素材" className="flex size-10 shrink-0 items-center justify-center rounded-2xl border border-transparent text-muted-foreground transition-colors hover:border-border hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/30"><Plus className="size-5" /></button></ComposerPrimitive.AddAttachment>
        <div className="flex min-w-0 flex-1 items-center gap-2 overflow-x-auto pb-1"><ComposerPrimitive.Attachments>{({ attachment }) => <AttachmentPreview attachment={attachment} removable />}</ComposerPrimitive.Attachments></div>
      </div>
      <ComposerPrimitive.Input autoFocus submitMode="ctrlEnter" placeholder="输入想法、剧本或上传参考素材…" className="min-h-28 max-h-64 w-full resize-none bg-transparent px-5 py-3 text-[15px] leading-7 outline-none placeholder:text-muted-foreground/70 sm:px-6" />
      <div className="px-3 pb-3 sm:px-4">
        <div className="flex min-w-0 flex-wrap items-center gap-1.5 border-t border-border/70 pt-2.5">
          <GenerationControls models={models} config={config} setConfig={setConfig} />
          <div className="ml-auto flex shrink-0 items-center gap-1.5">
            <ComposerPrimitive.Send asChild><button type="button" aria-label="生成" title="生成" className="flex h-9 items-center gap-2 rounded-full bg-primary px-3.5 text-xs font-medium text-primary-foreground shadow-sm transition-colors hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/30"><Send className="size-3.5" /><span className="hidden sm:inline">生成</span></button></ComposerPrimitive.Send>
          </div>
        </div>
        <p className="mt-2 hidden text-[11px] text-muted-foreground sm:block">Enter 换行 · Ctrl/⌘ + Enter 发送</p>
      </div>
    </ComposerPrimitive.Root>
  )
}

function ChatRuntimeBridge({ models, setConfig, onNotice }: { models: GenerationModel[]; setConfig: (patch: Partial<ChatConfig>) => void; onNotice: (message: string) => void }) {
  const aui = useAui()
  const busyRef = useRef(false)
  useEffect(() => {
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
        if (saved.config) setConfig(saved.config)
        await aui.composer.clearAttachments()
        for (const file of files) {
          if (disposed || aui.threads.getState().mainThreadId !== threadId) return
          await aui.composer.addAttachment(file)
        }
        aui.composer.setText(saved.prompt)
        onNotice(saved.config ? '已恢复原始提示词、参数和素材。可以修改后点击“生成”。' : '已恢复原始提示词和素材；这条旧记录未保存模型参数，请核对后生成。')
      } catch (error) {
        if (!disposed) onNotice(`恢复输入失败：${error instanceof Error ? error.message : String(error)}`)
      } finally { busyRef.current = false }
    }
    window.addEventListener('media-gateway:regenerate', handleRegenerate)
    return () => { disposed = true; window.removeEventListener('media-gateway:regenerate', handleRegenerate) }
  }, [aui, models, onNotice, setConfig])
  return null
}

export function AssistantGenerationChat({ models: allModels, maxMediaBytes, onOpenTask, onOpenSettings }: AssistantGenerationChatProps) {
  const models = useMemo(() => allModels.filter((model) => model.enabled && model.capabilities?.modes?.length), [allModels])
  const [config, setConfigState] = useState<ChatConfig>(() => configDefaults(models.find((model) => model.id === 'minimaxh3-context-ir') || models[0]))
  const configRef = useRef(config)
  const openTaskRef = useRef(onOpenTask)
  configRef.current = config
  openTaskRef.current = onOpenTask

  const setConfig = useCallback((patch: Partial<ChatConfig>) => setConfigState(current => ({ ...current, ...patch })), [])
  const selectedModel = models.find((model) => model.id === config.modelId) || models[0]
  const caps = selectedModel?.capabilities
  useEffect(() => {
    if (!selectedModel) return
    const defaults = configDefaults(selectedModel)
    setConfigState((current) => ({ ...current, modeId: caps?.modes.some((item) => item.id === current.modeId) ? current.modeId : defaults.modeId, ratio: caps?.ratios.includes(current.ratio) ? current.ratio : defaults.ratio, resolution: caps?.resolutions.includes(current.resolution) ? current.resolution : defaults.resolution, duration: current.duration >= (caps?.duration.min || 0) && current.duration <= (caps?.duration.max || Number.MAX_SAFE_INTEGER) && ((current.duration - (caps?.duration.min || 0)) % (caps?.duration.step || 1) === 0) ? current.duration : defaults.duration, audio: caps?.audio.toggle ? current.audio : defaults.audio }))
  }, [selectedModel?.id, caps])

  const attachmentAdapter = useMemo<AttachmentAdapter>(() => new MediaAttachmentAdapter(), [])
  const state = useSyncExternalStore(chatStore.subscribe, chatStore.getSnapshot)
  const [threadId, setThreadId] = useState(readActiveThreadId)
  const [regenerateNotice, setRegenerateNotice] = useState('')
  const switchThread = useCallback((id: string) => {
    setThreadId(id)
    setRegenerateNotice('')
    try { window.sessionStorage.setItem(ACTIVE_THREAD_STORAGE_KEY, id) } catch { /* Selection still lives in memory. */ }
  }, [])
  useEffect(() => {
    chatJobs.configure(models, maxMediaBytes)
    void chatStore.open(window.localStorage).then(() => chatJobs.start()).catch(error => setRegenerateNotice(String(error)))
  }, [models, maxMediaBytes])
  const messages = useMemo<ThreadMessageLike[]>(() => (state.messages[threadId] || []).map(message => ({ ...message, createdAt: new Date(message.createdAt) })), [state.messages, threadId])
  const runtime = useExternalStoreRuntime({
    messages, convertMessage: message => message, isRunning: false, isLoading: !state.loaded, isDisabled: !state.loaded,
    unstable_persistsHistory: true,
    adapters: {
      attachments: attachmentAdapter,
      threadList: {
        threadId, isLoading: !state.loaded,
        threads: state.threads.filter(thread => thread.status === 'regular').map(thread => ({ id: thread.id, remoteId: thread.id, title: thread.title, status: 'regular' as const })),
        onSwitchToNewThread: () => switchThread(newThreadId()),
        onSwitchToThread: switchThread,
        onRename: (id, title) => chatStore.updateThread(id, { title }),
        onDelete: async id => { await chatStore.updateThread(id, { deleted: true }); if (threadId === id) switchThread(newThreadId()) },
      },
    },
    onNew: async message => {
      const currentConfig = { ...configRef.current }
      const now = new Date().toISOString()
      const userId = crypto.randomUUID(), responseId = crypto.randomUUID()
      const user: ChatMessage = { id: userId, threadId, role: 'user', createdAt: now, content: [...message.content], attachments: message.role === 'user' ? (message.attachments || []).map(({ file: _file, ...attachment }) => attachment) : [], metadata: { custom: {} } }
      const assistant: ChatMessage = { id: responseId, threadId, role: 'assistant', createdAt: now, content: [{ type: 'text', text: '正在提交生成请求…' }], status: { type: 'complete', reason: 'stop' }, metadata: { custom: { status: 'creating', stage: 'creating', userMessageId: userId, requestConfig: currentConfig, modelName: models.find(model => model.id === currentConfig.modelId)?.name } } }
      try {
        await chatStore.appendPair(threadId, user, assistant)
        try { window.sessionStorage.setItem(ACTIVE_THREAD_STORAGE_KEY, threadId) } catch { /* No impact on persisted messages. */ }
        void chatJobs.tick()
      } catch (error) {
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

  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false)

  if (!models.length) return <div className="mx-auto w-full max-w-3xl"><Card><CardHeader><CardTitle>还没有可用的生成模型</CardTitle><CardDescription>进入设置，配置至少一个生成模型和 ComfyUI 工作流后才能开始生成。</CardDescription></CardHeader><CardContent><Button onClick={onOpenSettings}><Settings2 className="size-4" />打开设置</Button></CardContent></Card></div>

  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <ChatRuntimeBridge models={models} setConfig={setConfig} onNotice={setRegenerateNotice} />
      <div className="flex h-full min-h-0 min-w-0 flex-1 flex-col">
        {(regenerateNotice || state.error) && <div className="shrink-0 border-b border-primary/15 bg-primary/5 px-4 py-2 text-xs text-primary" role="status">{regenerateNotice || state.error}</div>}
        <div className="flex shrink-0 items-center justify-between border-b px-2 py-2 lg:hidden">
          <button type="button" onClick={() => setMobileSidebarOpen(true)} className="inline-flex items-center gap-2 rounded-xl px-3 py-2 text-sm text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"><Menu className="size-4" />会话</button>
          <span className="text-xs text-muted-foreground">新会话</span>
        </div>
        <div className="relative flex min-h-0 min-w-0 flex-1">
          <ConversationSidebar mobileOpen={mobileSidebarOpen} onClose={() => setMobileSidebarOpen(false)} />
          <ThreadPrimitive.Root className="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
            <ThreadPrimitive.Viewport className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-1 sm:px-4">
              <ChatEmptyState />
              <ThreadPrimitive.Messages components={{ UserMessage, AssistantMessage }} />
            </ThreadPrimitive.Viewport>
            <AuiIf condition={(state) => !state.thread.isEmpty}>
              <div className="shrink-0 border-t border-border/60 bg-background/95 px-1 pb-3 pt-3 backdrop-blur sm:px-4 sm:pb-4">
                <ChatComposer models={models} config={config} setConfig={setConfig} />
              </div>
            </AuiIf>
            <AuiIf condition={(state) => state.thread.isEmpty}>
              <div className="shrink-0 px-1 pb-4 pt-2 sm:px-4 sm:pb-8"><ChatComposer models={models} config={config} setConfig={setConfig} /></div>
            </AuiIf>
          </ThreadPrimitive.Root>
        </div>
      </div>
    </AssistantRuntimeProvider>
  )
}


