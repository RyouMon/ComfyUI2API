import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowLeft, ArrowUpRight, AudioLines, ChevronRight, CircleCheck, Download, ImageOff, Loader2, Play, RefreshCw, RotateCcw, Sparkles, Trash2 } from 'lucide-react'
import { api, terminal, stateLabel, type GenerationModel } from '@/lib/api'
import { buildDirectUpscaleRequest } from '@/lib/chat-generation'
import { findVideoUpscaleModel } from '@/lib/generation-input'
import { routeHash } from '@/lib/settings-route'
import { Button } from '@/components/ui/button'
import { EmptyList, SettingsHeading, SettingsSearch } from '@/components/SettingsLayout'
import { AdminSelect } from '@/components/ui/admin-select'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { cn } from '@/lib/utils'
import { Checkbox } from '@/components/ui/checkbox'
import { useConfirm } from '@/components/ui/confirm-dialog'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { toast } from 'sonner'

const json = (x: unknown) => JSON.stringify(x ?? null, null, 2)
function JsonBlock({ title, value }: { title: string; value: unknown }) {
  const [expanded, setExpanded] = useState(false)
  return <details className="min-w-0 rounded-lg border" onToggle={event => setExpanded(event.currentTarget.open)}>
    <summary className="cursor-pointer rounded-lg bg-muted/20 px-4 py-3 text-sm font-medium hover:bg-muted focus-visible:outline-ring">{title}</summary>
    {expanded && <pre tabIndex={0} aria-label={title} className="max-h-[480px] overflow-auto whitespace-pre-wrap break-all p-4 font-mono text-xs leading-6">{json(value)}</pre>}
  </details>
}
function Fields({ value }: { value: Record<string, unknown> }) {
  return <dl className="grid overflow-hidden rounded-lg border sm:grid-cols-2">{Object.entries(value).map(([key, item]) => <div key={key} className="min-w-0 border-b p-3 even:bg-muted/20"><dt className="text-xs text-muted-foreground">{key}</dt><dd className="mt-1 whitespace-pre-wrap break-all text-sm">{typeof item === 'object' ? json(item) : String(item ?? '—')}</dd></div>)}</dl>
}
function Media({ item }: { item: any }) {
  return <div className="min-w-0 rounded-lg border p-3"><div className="mb-3"><p className="truncate text-sm font-medium" title={item.name}>{item.name}</p><p className="mt-1 text-xs text-muted-foreground">{({image:'图片',video:'视频',audio:'音频'} as any)[item.kind]} {item.index} · {({reference:'参考', first_frame:'首帧', last_frame:'尾帧'} as any)[item.role]} · {item.mime_type}</p></div>
    {item.url ? <>{item.kind === 'image' && <img loading="lazy" src={item.url} alt={item.name} className="h-44 w-full rounded object-contain bg-muted/20" />}{item.kind === 'video' && <video controls preload="metadata" src={item.url} className="h-44 w-full rounded bg-black" />}{item.kind === 'audio' && <audio controls preload="metadata" src={item.url} className="w-full" />}<a className="mt-3 inline-flex items-center gap-1 text-xs underline underline-offset-4" href={item.url} download={item.name}><Download className="size-3" />下载原素材</a></> : <p className="text-xs text-muted-foreground">任务未保存此素材，原始描述见请求 JSON。</p>}
  </div>
}
type ResultOutput = { id: string; type: string; url: string; filename?: string }
type UpscalePresetMode = 'fidelity' | 'realistic'
const UPSCALE_PRESET_PARAMS: Record<UpscalePresetMode, Record<string, unknown>> = {
  fidelity: { steps: '2', sharp_curve: false },
  realistic: { steps: '3', sharp_curve: true },
}

function isAlreadyUpscaled(detail: any): boolean {
  const action = detail?.input?.metadata?.action || detail?.normalized?.metadata?.action
  const resolution = detail?.final_fields?.resolution || detail?.input?.resolution || detail?.normalized?.resolution
  return action === 'upscale_2k' || String(resolution || '').toUpperCase() === '2K'
}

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
  return <Card className="min-w-0"><CardContent className="space-y-3">
    {output.type === 'image' && <a href={output.url} target="_blank" rel="noreferrer" aria-label={`查看${title}`}><img loading="lazy" src={output.url} alt={title} className="max-h-[560px] w-full rounded-lg bg-muted/20 object-contain" /></a>}
    {output.type === 'video' && <video controls preload="metadata" src={output.url} aria-label={title} className="max-h-[560px] w-full rounded-lg bg-black" />}
    {output.type === 'audio' && <audio controls preload="metadata" src={output.url} aria-label={title} className="w-full" />}
    <div className="flex flex-wrap gap-2">
      <Button asChild><a href={downloadUrl} download={output.filename || true}><Download className="size-4" />下载{title}</a></Button>
      {canUpscale && output.type === 'video' && onUpscale && (
        <Button type="button" variant="outline" disabled={upscaling} onClick={() => onUpscale(output)}>
          {upscaling ? <Loader2 className="size-4 animate-spin" /> : <Sparkles className="size-4" />}
          {upscaling ? '正在提交…' : '超分 2K'}
        </Button>
      )}
    </div>
  </CardContent></Card>
}
function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return <section className="space-y-3"><h3 className="text-sm font-semibold">{title}</h3>{children}</section>
}
function RequestDetail({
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
  const task = detail.task || {}, ir = detail.context_ir, report = detail.understanding || ir?.media_understanding
  const taskStatus = task.status || detail.status
  const taskProgress = task.progress === 0 && !terminal(task.status) ? '进度待同步' : typeof task.progress === 'number' ? `${task.progress}%` : '进度待同步'
  const final = detail.final_fields || {}, { prompt, ...fields } = final
  const outputs: ResultOutput[] = task.outputs || task.output?.assets || []
  const primaryVideo = outputs.find(output => output.type === 'video' && output.url)
  const isUpscaleRecord = detail.input?.metadata?.action === 'upscale_2k' || detail.normalized?.metadata?.action === 'upscale_2k'
  const sourceTaskId = detail.input?.metadata?.source_task_id || detail.normalized?.metadata?.source_task_id
  const canUpscale = Boolean(upscaleModel && taskStatus === 'completed' && primaryVideo && !isAlreadyUpscaled(detail))
  const supportsPresetSwitch = Boolean(
    upscaleModel?.config_json?.parameters_schema?.properties?.steps &&
    upscaleModel?.config_json?.parameters_schema?.properties?.sharp_curve,
  )
  const artifact = (path: string) => `/admin/tasks/${detail.task_id}/files/${path.split('/').map(encodeURIComponent).join('/')}`
  const inputText = detail.input?.other?.composer_prompt || detail.input?.prompt || detail.input?.content?.filter((part: any) => part.type === 'text').map((part: any) => part.text).join('\n')
  const saveReport = () => {
    const url = URL.createObjectURL(new Blob([json(detail)], {type:'application/json'}))
    const a = document.createElement('a'); a.href = url; a.download = `${detail.id}.json`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000)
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
  const cacheSummary = report?.cache
    ? [
        report.cache.hits > 0 ? `缓存命中 ${report.cache.hits} 份` : '',
        report.cache.refresh_requested ? '本次已强制重新理解' : '',
      ].filter(Boolean).join(' · ')
    : ''
  return <div className="min-w-0 space-y-5 [overflow-wrap:anywhere]">
    <header className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-2xl font-semibold">{detail.model_id || '请求详情'}</h2>
        {isUpscaleRecord && <Badge variant="secondary">2K 超分</Badge>}
        <RequestStatus status={taskStatus} />
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
        <time dateTime={detail.created_at} className="tabular-nums">{new Date(detail.created_at).toLocaleString()}</time>
        <span>{detail.mode === 'context-ir' ? 'Context IR' : '直连'}</span>
        {task.stage && <span>{stateLabel(task.stage)}</span>}
        {detail.task_id && (!terminal(taskStatus) || typeof task.progress === 'number') && <span className="tabular-nums">{taskProgress}</span>}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        <span>请求 ID <code>{detail.id}</code></span>
        <span>{detail.task_id ? <>任务 ID <code>{detail.task_id}</code></> : '未创建任务'}</span>
      </div>
      {(task.error?.message || detail.error_message) && <p role="alert" className="rounded-lg bg-destructive-surface p-3 text-sm text-destructive-soft">{task.error?.message || detail.error_message}</p>}
      <div className="flex flex-wrap items-center gap-2 pt-1">
      {canUpscale && primaryVideo && onUpscale && <>
        <Button type="button" variant="default" size="sm" disabled={upscaling} title={`使用 ${upscaleModel?.name || '2K 超分模型'} 将当前视频超分至 2K`} onClick={() => onUpscale(primaryVideo, detail.task_id || undefined)}>
          {upscaling ? <Loader2 className="size-4 animate-spin" /> : <Sparkles className="size-4" />}
          {upscaling ? '正在提交超分…' : '超分 2K'}
        </Button>
        {supportsPresetSwitch && <select aria-label="超分策略" value={upscalePreset} disabled={upscaling} onChange={event => onUpscalePresetChange(event.target.value as UpscalePresetMode)} className="h-9 rounded-md border bg-background px-2.5 text-xs text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
          <option value="fidelity">2 步 · 原画保真（推荐）</option>
          <option value="realistic">3 步 · 写实精修</option>
        </select>}
      </>}
      {sourceTaskId && onOpenTask && <Button type="button" variant="outline" size="sm" onClick={() => onOpenTask(String(sourceTaskId))}><ArrowUpRight className="size-4" />查看源任务</Button>}
      {detail.task_id && taskStatus === 'failed' && <Button variant="default" size="sm" disabled={retrying} onClick={() => void retryTask()}><RefreshCw className={cn('size-4', retrying && 'animate-spin')} />{retrying ? '正在重试…' : '断点重试生成'}</Button>}
      {onEditRegenerate && <Button type="button" variant="outline" size="sm" title="跳转到对话工作台并恢复原始提示词、参数与参考素材，修改后再生成" onClick={() => onEditRegenerate(detail)}><RotateCcw className="size-4" />编辑并重新生成</Button>}
      <Button variant="outline" size="sm" onClick={saveReport}><Download className="size-4" />导出完整记录 JSON</Button>
      </div>
    </header>
    <Tabs defaultValue="input" className="min-w-0 gap-5">
      <TabsList aria-label="请求详情" className="h-auto max-w-full flex-wrap justify-start gap-1 [&>button]:min-h-10 sm:[&>button]:min-h-9">
        <TabsTrigger value="input">原始输入</TabsTrigger>
        <TabsTrigger value="understanding">素材理解</TabsTrigger>
        <TabsTrigger value="ir">提示词与字段</TabsTrigger>
        <TabsTrigger value="comfy">ComfyUI 提交</TabsTrigger>
        <TabsTrigger value="output">结果与阶段</TabsTrigger>
      </TabsList>
      <TabsContent value="input" className="space-y-5">
        <Section title="用户原始文本"><p className="whitespace-pre-wrap break-words rounded-lg border bg-card p-4 text-sm leading-7">{inputText || '无文本记录'}</p></Section>
        <Section title={`原始素材 · ${(detail.media || []).length} 个`}><div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{(detail.media || []).map((x: any) => <Media key={x.id} item={x} />)}</div>{!detail.media?.length && <p className="text-sm text-muted-foreground">此请求没有参考素材。</p>}</Section>
        <Fields value={Object.fromEntries(['model','mode','duration','seconds','ratio','resolution','generateAudio','refresh_media_understanding','referenceOrder'].filter(k => detail.input?.[k] !== undefined).map(k => [k, detail.input[k]]))} />
        <JsonBlock title="原始 API 请求（媒体数据另行预览）" value={detail.input} /><JsonBlock title="规范化请求" value={detail.normalized} />
      </TabsContent>
      <TabsContent value="understanding" className="space-y-4">
        <p className="text-sm text-muted-foreground">{report ? `状态：${report.status} · 已读取 ${report.completed ?? report.assets?.length ?? 0} / ${report.total ?? 0} 份素材${cacheSummary ? ` · ${cacheSummary}` : ''}` : detail.mode === 'context-ir' ? '素材理解尚未开始，或旧任务未记录理解结果。' : '直连模式使用用户完整提示词，不运行素材理解。'}</p>
        {report?.error && <p role="alert" className="text-sm text-destructive">{report.error}</p>}
        {(report?.assets || []).map((asset: any) => <Card key={asset.id}><CardHeader><div className="flex flex-wrap items-center justify-between gap-2"><CardTitle className="text-base">{asset.name || asset.id}</CardTitle>{asset.cache && <Badge variant="outline">{asset.cache.hit ? '缓存命中' : asset.cache.refreshed ? '已刷新缓存' : '首次理解'}</Badge>}</div><p className="text-xs text-muted-foreground">{asset.id} · {asset.role} · {asset.status}</p></CardHeader><CardContent className="space-y-4">
          {asset.dimensions && <Fields value={asset.dimensions} />}
          {asset.visual && <><p className="text-xs text-muted-foreground">视觉模型：{asset.visual.provider_id} / {asset.visual.model}</p>{asset.artifacts?.[0] && <img loading="lazy" alt="视觉模型实际读取的图片" src={artifact(asset.artifacts[0])} className="max-h-72 w-full rounded object-contain" />}<p className="whitespace-pre-wrap text-sm leading-7">{asset.visual.description}</p><JsonBlock title="图片观察和不确定项" value={asset.visual} /></>}
          {(asset.visual_pages || []).map((page: any, i: number) => <Section key={page.artifact || i} title={`视频抽帧 · 第 ${i + 1} 页`}><a href={artifact(page.artifact)} target="_blank" rel="noreferrer"><img loading="lazy" alt={`视频抽帧网格 ${i+1}`} src={artifact(page.artifact)} className="max-h-[520px] w-full rounded object-contain" /></a><p className="text-xs text-muted-foreground">取样时间：{page.timestamps?.join('、')} 秒 · {page.provider_id} / {page.model}</p><p className="whitespace-pre-wrap text-sm leading-7">{page.description}</p><JsonBlock title="本页观察与抽样信息" value={page} /></Section>)}
          {asset.sampling && <JsonBlock title="视频抽样覆盖范围" value={asset.sampling} />}
          {asset.audio && <Section title="音轨处理"><p className="text-sm">{asset.audio.transcript || asset.audio.text || (asset.audio.status === 'no_audio_stream' ? '视频没有音轨' : '语音转写及基础音量信息见下方记录')}</p><JsonBlock title="音频处理结果" value={asset.audio} /></Section>}
        </CardContent></Card>)}
        {report && <JsonBlock title="完整素材理解报告" value={report} />}
      </TabsContent>
      <TabsContent value="ir" className="space-y-5">
        <Section title="最终提示词"><p className="whitespace-pre-wrap break-words rounded-lg border bg-card p-4 text-sm leading-7">{prompt || ir?.prompt || '尚未编写最终提示词'}</p></Section>
        <Section title="最终生成字段"><Fields value={fields} /></Section>
        {ir?.prompt_sections && <Section title="官方提示词各字段"><Fields value={ir.prompt_sections} /></Section>}
        {(detail.ir_trace?.skills || ir?.skills)?.length > 0 && <Section title="本次实际使用的技能">{(detail.ir_trace?.skills || ir.skills).map((skill: any) => <div key={skill.id} className="space-y-2 rounded-lg border p-4"><div className="flex flex-wrap items-center gap-2"><p className="text-sm font-medium">{skill.name}</p>{skill.repository && <Badge variant="outline">{skill.official ? '官方原文' : '官方基础上修改'}</Badge>}{skill.mode && <Badge variant="secondary">{skill.mode}</Badge>}</div>{skill.source_url && <a href={skill.source_url} target="_blank" rel="noreferrer" className="text-xs underline">{skill.repository}</a>}{skill.commit && <p className="break-all font-mono text-xs text-muted-foreground">版本 {skill.commit}</p>}<JsonBlock title="技能版本与文件校验" value={skill} /></div>)}</Section>}

        {detail.mode === 'context-ir' && <><Fields value={{'LLM 提供商':ir?.provider_id || detail.ir_trace?.provider_id, 'LLM 模型':ir?.provider_model || detail.ir_trace?.provider_model, '编排说明':ir?.notes, '引用安排':ir?.references, '模型指南':detail.ir_trace?.guide_id || detail.ir_trace?.skills?.[0]?.guide_id}} /><JsonBlock title="素材与意图：实际交给 IR 的输入" value={ir?.input} /><JsonBlock title="LLM 系统提示词与请求消息" value={detail.ir_trace?.messages || '旧任务未保存调用消息快照'} /><JsonBlock title="LLM 调用统计" value={detail.ir_trace?.llm} /><JsonBlock title="LLM 原始返回" value={detail.ir_trace?.response || '旧任务未保存原始响应'} /><JsonBlock title="Context IR 结构化输出" value={ir} /></>}
      </TabsContent>
      <TabsContent value="comfy" className="space-y-5">
        <Fields value={{'ComfyUI 实例':detail.comfyui?.instance_name, '实例 ID':detail.comfyui?.instance_id, 'ComfyUI 地址':detail.comfyui?.address, '工作流':detail.comfyui?.workflow_id, 'ComfyUI Prompt ID':detail.comfyui?.prompt_id, '输出节点':detail.comfyui?.output_node_id}} />
        <Section title="实际写入工作流的字段"><div className="overflow-x-auto rounded-lg border"><table className="w-full text-left text-xs"><thead className="bg-muted/30"><tr><th className="p-3">统一字段</th><th className="p-3">节点输入</th><th className="p-3">最终值</th></tr></thead><tbody>{(detail.comfyui?.bindings || []).map((b: any) => <tr key={b.key} className="border-t align-top"><td className="p-3">{b.key}</td><td className="p-3">{b.node_id}.{b.field}</td><td className="max-w-lg whitespace-pre-wrap break-words p-3">{typeof b.value === 'string' ? b.value : json(b.value)}</td></tr>)}</tbody></table></div></Section>
        <JsonBlock title="ComfyUI 提交记录" value={detail.comfyui?.submission || '旧任务未保存提交时间；Prompt ID 和实际工作流见上方'} /><JsonBlock title="工作流参数与校验信息" value={detail.comfyui?.metadata} /><JsonBlock title="完整 ComfyUI API JSON" value={detail.comfyui?.workflow} />
        <div className="flex flex-wrap gap-2">{(detail.downloads || []).map((x: any) => <Button key={x.name} asChild size="sm" variant="outline"><a href={x.url} download><Download className="size-3" />{x.name}</a></Button>)}</div>
      </TabsContent>
      <TabsContent value="output" className="space-y-5">
        {outputs.length ? <div className={cn('grid min-w-0 gap-4', outputs.length > 1 && 'sm:grid-cols-2')}>{outputs.map((output, index) => <GeneratedOutput key={output.id} output={output} index={index} count={outputs.length} canUpscale={canUpscale} upscaling={upscaling} onUpscale={item => onUpscale?.(item, detail.task_id || undefined)} />)}</div> : <p className="text-sm text-muted-foreground">{terminal(task.status) ? '此任务未产生输出。' : '结果生成后会自动显示在这里。'}</p>}
        <Section title="任务阶段时间线"><div className="space-y-3">{detail.events?.length ? detail.events.map((event: any, i: number) => <div key={i} className="flex items-start gap-3 rounded-lg border p-3"><CircleCheck className="mt-0.5 size-4 text-muted-foreground" /><div><p className="text-sm font-medium">{stateLabel(event.stage)} · {stateLabel(event.status)}</p><p className="mt-1 text-xs text-muted-foreground">{new Date(event.at).toLocaleString()}</p>{event.detail && <p className="mt-1 text-sm text-destructive">{event.detail}</p>}</div></div>) : <p className="text-sm text-muted-foreground">此旧任务未记录逐阶段时间，以下为已保存的开始和完成时间。</p>}</div></Section>
        <Fields value={{'开始时间':task.started_at, '完成时间':task.completed_at, '最后更新':task.updated_at, '输出文件':outputs.map(output => output.filename || output.id).join('\n') || task.video_path}} /><JsonBlock title="任务输出与错误" value={{output:task.output || detail.output, error:task.error, cancellation:task.cancellation}} />
      </TabsContent>
    </Tabs>
  </div>
}
type LogPreview = { type: 'image' | 'video' | 'audio'; url: string | null; count: number }
type LogRow = {
  id: string; task_id: string | null; model_id: string; mode: string; status: string
  created_at: string; error_message: string | null; task: { status: string; error?: { message: string } } | null; preview: LogPreview | null
}

// A rejected request may have no task. Route by log ID while retaining task links from chat.
const requestPrefix = 'request:'
const pageSize = 50
const batchLimit = 500

function RequestStatus({ status }: { status: string }) {
  return <Badge variant={status === 'failed' ? 'destructive' : 'secondary'} className={cn(
    status === 'completed' && 'border-success-border bg-success-surface text-success',
  )}>{stateLabel(status)}</Badge>
}

function OutputPreview({ preview, onClick }: { preview: LogPreview; onClick: () => void }) {
  const [failed, setFailed] = useState(false)
  const label = { image: '生成图片', video: '生成视频首帧', audio: '生成音频' }[preview.type]
  const description = [label, failed && '预览暂不可用', preview.count > 1 && `共 ${preview.count} 个产物`].filter(Boolean).join(' · ')
  return <button type="button" onClick={onClick} aria-label={`${description}，查看原文件`} title={`${description}，查看原文件`} className="relative flex size-14 shrink-0 items-center justify-center overflow-hidden rounded-lg border bg-muted text-muted-foreground transition-colors hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
    {preview.url && preview.type !== 'audio' && !failed ? <img src={preview.url} alt="" loading="lazy" decoding="async" onError={() => setFailed(true)} className="size-full object-cover" />
      : preview.type === 'audio' ? <AudioLines className="size-5" /> : <ImageOff className="size-5" />}
    {preview.type === 'video' && !failed && <span aria-hidden="true" className="absolute bottom-1 left-1 rounded bg-black/70 p-1 text-white"><Play className="size-3 fill-current" /></span>}
    {preview.count > 1 && <span aria-hidden="true" className="absolute right-1 top-1 rounded bg-black/75 px-1 text-[10px] font-medium leading-4 text-white">+{preview.count - 1}</span>}
  </button>
}

function outputDownloadUrl(url: string) {
  return `${url}${url.includes('?') ? '&' : '?'}download=true`
}

function OutputDialog({
  log,
  detail,
  loading,
  error,
  upscaleModel,
  upscaling,
  upscalePreset,
  onUpscalePresetChange,
  onUpscale,
  onEditRegenerate,
  onOpenChange,
}: {
  log: LogRow | null
  detail: any
  loading: boolean
  error: string
  upscaleModel?: GenerationModel
  upscaling?: boolean
  upscalePreset: UpscalePresetMode
  onUpscalePresetChange: (mode: UpscalePresetMode) => void
  onUpscale?: (output: ResultOutput, sourceTaskId?: string) => void
  onEditRegenerate?: (detail: any) => void
  onOpenChange: (open: boolean) => void
}) {
  const outputs: ResultOutput[] = detail?.task?.outputs || detail?.task?.output?.assets || []
  const canUpscale = Boolean(upscaleModel && detail && (detail.task?.status || detail.status) === 'completed' && !isAlreadyUpscaled(detail))
  const supportsPresetSwitch = Boolean(
    upscaleModel?.config_json?.parameters_schema?.properties?.steps &&
    upscaleModel?.config_json?.parameters_schema?.properties?.sharp_curve,
  )
  const triggerEditRegenerate = () => {
    if (!detail || !onEditRegenerate) return
    onOpenChange(false)
    onEditRegenerate(detail)
  }
  return <Dialog open={Boolean(log)} onOpenChange={onOpenChange}>
    <DialogContent className="max-h-[90dvh] max-w-5xl overflow-y-auto p-4 [overflow-wrap:anywhere] sm:p-6">
      <DialogHeader className="min-w-0 pr-9 text-left">
        <DialogTitle>{log?.model_id || '生成产物'}</DialogTitle>
        <DialogDescription>{log ? `${new Date(log.created_at).toLocaleString()} · ${log.task_id || log.id}` : '查看原始生成文件'}</DialogDescription>
      </DialogHeader>
      {loading && <p role="status" className="py-6 text-center text-sm text-muted-foreground">正在读取生成文件…</p>}
      {error && <p role="alert" className="rounded-lg bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}
      {!loading && detail && outputs.length > 0 && <div className={cn('grid min-w-0 gap-4', outputs.length > 1 && 'sm:grid-cols-2')}>
        {outputs.map(function renderOutput(output, index) {
          const label = ({ image: '图片', video: '视频', audio: '音频' } as Record<string, string>)[output.type] || '文件'
          const title = `生成${label}${outputs.length > 1 ? ` ${index + 1}` : ''}`
          return <Card key={output.id} className="min-w-0"><CardContent className="space-y-3 p-3">
            <p className="text-sm font-medium">{title}{output.filename ? ` · ${output.filename}` : ''}</p>
            {output.type === 'image' && <img loading="lazy" src={output.url} alt={title} className="max-h-[62vh] w-full rounded-lg bg-muted/20 object-contain" />}
            {output.type === 'video' && <video controls preload="metadata" src={output.url} aria-label={title} className="max-h-[62vh] w-full rounded-lg bg-black" />}
            {output.type === 'audio' && <audio controls preload="metadata" src={output.url} aria-label={title} className="w-full" />}
            <div className="flex flex-wrap items-center gap-2">
              <Button asChild size="sm"><a href={outputDownloadUrl(output.url)} download={output.filename || true}><Download className="size-4" />下载原文件</a></Button>
              {canUpscale && output.type === 'video' && onUpscale && <>
                <Button type="button" size="sm" variant="outline" disabled={upscaling} onClick={() => onUpscale(output, detail?.task_id || log?.task_id || undefined)}>
                  {upscaling ? <Loader2 className="size-4 animate-spin" /> : <Sparkles className="size-4" />}
                  {upscaling ? '正在提交…' : '超分 2K'}
                </Button>
                {supportsPresetSwitch && <select aria-label="超分策略" value={upscalePreset} disabled={upscaling} onChange={event => onUpscalePresetChange(event.target.value as UpscalePresetMode)} className="h-9 rounded-md border bg-background px-2.5 text-xs text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                  <option value="fidelity">2 步 · 原画保真</option>
                  <option value="realistic">3 步 · 写实精修</option>
                </select>}
              </>}
              {outputs.length === 1 && onEditRegenerate && (
                <Button type="button" size="sm" variant="outline" title="跳转到对话工作台并恢复原始提示词、参数与参考素材，修改后再生成" onClick={triggerEditRegenerate}>
                  <RotateCcw className="size-4" />
                  编辑并重新生成
                </Button>
              )}
            </div>
          </CardContent></Card>
        })}
      </div>}
      {!loading && detail && !outputs.length && <p className="text-sm text-muted-foreground">此请求没有可播放或下载的生成产物，完整任务数据仍可在详情中查看。</p>}
      {!loading && detail && outputs.length !== 1 && onEditRegenerate && (
        <div className="flex justify-end border-t pt-3">
          <Button type="button" size="sm" variant="outline" title="跳转到对话工作台并恢复原始提示词、参数与参考素材，修改后再生成" onClick={triggerEditRegenerate}>
            <RotateCcw className="size-4" />
            编辑并重新生成
          </Button>
        </div>
      )}
    </DialogContent>
  </Dialog>
}

export function RequestLogs({
  taskId,
  models = [],
  onOpenTask,
  onEditRegenerate,
  onBack,
}: {
  taskId?: string
  models?: GenerationModel[]
  onOpenTask?: (taskId: string) => void
  onEditRegenerate?: (detail: any) => void
  onBack: () => void
}) {
  const { confirm, dialog: confirmDialog } = useConfirm()
  const upscaleModel = useMemo(() => findVideoUpscaleModel(models), [models])
  const [logs, setLogs] = useState<LogRow[]>([])
  const [detail, setDetail] = useState<{ path: string; data: any } | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState('')
  const [localRoute, setLocalRoute] = useState('')
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [previewLog, setPreviewLog] = useState<LogRow | null>(null), [previewDetail, setPreviewDetail] = useState<any>(null)
  const [previewLoading, setPreviewLoading] = useState(false), [previewError, setPreviewError] = useState('')
  const [loading, setLoading] = useState(!taskId), [error, setError] = useState('')
  const [busy, setBusy] = useState<'delete' | 'download' | ''>('')
  const [upscaling, setUpscaling] = useState(false)
  const [upscalePreset, setUpscalePreset] = useState<UpscalePresetMode>('fidelity')
  const [revision, setRevision] = useState(0), [hasMore, setHasMore] = useState(false)
  const listRequested = useRef(false)
  const route = localRoute || taskId
  const path = !route ? '' : route.startsWith(requestPrefix)
    ? `/admin/requests/${encodeURIComponent(route.slice(requestPrefix.length))}`
    : `/admin/tasks/${encodeURIComponent(route)}/detail`
  const navigateToTask = (nextTaskId: string) => {
    if (onOpenTask) onOpenTask(nextTaskId)
    else setLocalRoute(nextTaskId)
  }
  const upscaleOutput = async (output: ResultOutput, sourceTaskId?: string) => {
    if (!upscaleModel || upscaling || output.type !== 'video' || !output.url) return
    setUpscaling(true)
    try {
      const { body, idempotencyKey, resolution } = buildDirectUpscaleRequest({
        sourceVideoUrl: output.url,
        sourceVideoName: output.filename || `${sourceTaskId || output.id}.mp4`,
        sourceTaskId,
        model: upscaleModel,
        parameters: UPSCALE_PRESET_PARAMS[upscalePreset],
        clientId: 'comfyui2api-logs',
      })
      const task = await api('/v1/videos/generations', {
        method: 'POST',
        headers: { 'Idempotency-Key': idempotencyKey },
        body: JSON.stringify(body),
      })
      setPreviewLog(null)
      setPreviewDetail(null)
      setPreviewError('')
      toast.success(`已提交 ${resolution} 超分任务`, { description: `使用 ${upscaleModel.name} 处理视频` })
      if (task?.id) navigateToTask(String(task.id))
      else if (path) setRevision(x => x + 1)
      else void list()
    } catch (e) {
      toast.error('提交 2K 超分失败', { description: e instanceof Error ? e.message : String(e) })
    } finally {
      setUpscaling(false)
    }
  }
  const list = async (append = false) => {
    listRequested.current = true
    setLoading(true); setError('')
    try {
      const result = await api(`/admin/requests?limit=${pageSize}&offset=${append ? logs.length : 0}`)
      const rows: LogRow[] = result.data
      // New requests can shift the offset between pages.
      setLogs(current => {
        if (!append) return rows
        const existing = new Set(current.map(row => row.id))
        return [...current, ...rows.filter(row => !existing.has(row.id))]
      })
      setHasMore(rows.length === pageSize)
      if (!append) setSelectedIds([])
    } catch(e) { setError(e instanceof Error ? e.message : String(e)) } finally { setLoading(false) }
  }
  useEffect(() => {
    if (!previewLog) return
    const controller = new AbortController()
    const { signal } = controller
    api(`/admin/requests/${encodeURIComponent(previewLog.id)}`, { signal })
      .then(result => { if (!signal.aborted) setPreviewDetail(result) })
      .catch(e => { if (!signal.aborted) setPreviewError(e instanceof Error ? e.message : String(e)) })
      .finally(() => { if (!signal.aborted) setPreviewLoading(false) })
    return () => controller.abort()
  }, [previewLog])
  const openPreview = (log: LogRow) => {
    setPreviewLog(log); setPreviewDetail(null); setPreviewError(''); setPreviewLoading(true)
  }
  const query = search.trim().toLowerCase()
  const visibleLogs = logs.filter(log => {
    const status = log.task?.status || log.status
    if (filter && (filter === 'active' ? terminal(status) : status !== filter)) return false
    return !query || [log.model_id, log.task_id, log.id].some(value => value?.toLowerCase().includes(query))
  })
  const selected = new Set(selectedIds)
  const toggleSelected = (id: string) => setSelectedIds(current => current.includes(id) ? current.filter(item => item !== id) : [...current, id])
  const allSelected = visibleLogs.length > 0 && visibleLogs.every(log => selected.has(log.id))
  const toggleAll = () => {
    if (visibleLogs.length > batchLimit) {
      toast.info(`一次最多处理 ${batchLimit} 条请求，请先筛选或分批选择`)
      return
    }
    setSelectedIds(allSelected ? [] : visibleLogs.map(log => log.id))
  }
  const resetFilters = () => { setSearch(''); setFilter(''); setSelectedIds([]) }
  const downloadSelected = async () => {
    if (!selectedIds.length || busy) return
    setBusy('download'); setError('')
    try {
      const response = await fetch('/admin/requests/export', { method: 'POST', headers: { Accept: 'application/zip', 'Content-Type': 'application/json' }, body: JSON.stringify({ ids: selectedIds }) })
      if (!response.ok) {
        let payload: any = {}
        try { payload = await response.json() } catch { /* the server may return plain text */ }
        const detail = payload?.error || payload?.detail
        throw new Error(typeof detail === 'object' ? detail.message || JSON.stringify(detail) : detail || `HTTP ${response.status}`)
      }
      const url = URL.createObjectURL(await response.blob())
      const anchor = document.createElement('a')
      anchor.href = url; anchor.download = 'request-logs.zip'; document.body.appendChild(anchor); anchor.click(); anchor.remove()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      toast.success('请求日志归档已开始下载', { description: `已打包 ${selectedIds.length} 条记录` })
    } catch(e) { setError(e instanceof Error ? e.message : String(e)); toast.error('下载请求日志失败', { description: e instanceof Error ? e.message : String(e) }) }
    finally { setBusy('') }
  }
  const deleteSelected = async () => {
    if (!selectedIds.length || busy) return
    const accepted = await confirm({
      title: `永久删除 ${selectedIds.length} 条请求日志？`,
      description: '请求日志将被永久删除，对应的任务、输入素材和输出文件会继续保留。',
      confirmLabel: '确认删除',
      destructive: true,
    })
    if (!accepted) return
    setBusy('delete'); setError('')
    try {
      const ids = [...selectedIds]
      const result = await api('/admin/requests', { method: 'DELETE', body: JSON.stringify({ ids }) })
      setSelectedIds([])
      setLogs(current => current.filter(row => !ids.includes(row.id)))
      await list(false)
      toast.success('请求日志已永久删除', { description: `已删除 ${result.count ?? ids.length} 条日志，原始任务和产物仍保留` })
    } catch(e) { setError(e instanceof Error ? e.message : String(e)); toast.error('删除请求日志失败', { description: e instanceof Error ? e.message : String(e) }) }
    finally { setBusy('') }
  }
  useEffect(() => {
    if (path) setPreviewLog(null)
    else {
      setDetail(null)
      setDetailError('')
      if (!listRequested.current) void list()
    }
  }, [path])
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    const { signal } = controller
    let timer: ReturnType<typeof setTimeout>
    setDetailError(''); setDetailLoading(true)
    const load = async () => {
      try {
        const result = await api(path, { signal })
        if (signal.aborted) return
        setDetail({ path, data: result }); setDetailError('')
        if (!terminal(result.task?.status || result.status)) timer = setTimeout(load, 4000)
      } catch(e) { if (!signal.aborted) setDetailError(e instanceof Error ? e.message : String(e)) }
      finally { if (!signal.aborted) setDetailLoading(false) }
    }
    void load()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [path, revision])
  const currentError = path ? detailError : error
  const currentLoading = path ? detailLoading : loading
  const locked = Boolean(busy || loading)
  const filtered = Boolean(query || filter)
  const refreshButton = (
    <Button variant="outline" disabled={currentLoading || Boolean(busy)}
      onClick={() => path ? setRevision(x => x + 1) : void list()}>
      <RefreshCw className={cn('size-4', currentLoading && 'motion-safe:animate-spin')} />
      {path ? '刷新详情' : '刷新记录'}
    </Button>
  )
  return <>
    <div className="min-w-0 space-y-6">
      {path ? (
        <div className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-2 border-b bg-background py-3">
          <Button variant="ghost" className="-ml-2 px-2 text-muted-foreground" onClick={() => { setLocalRoute(''); onBack() }}>
            <ArrowLeft className="size-4" />返回请求列表
          </Button>
          {refreshButton}
        </div>
      ) : (
        <SettingsHeading title="请求与日志" description="查看任务各阶段的记录，点击缩略图预览或下载原文件。">
          {refreshButton}
        </SettingsHeading>
      )}
      {currentError && <p role="alert" className="rounded-lg bg-destructive-surface p-3 text-sm break-words text-destructive-soft">{currentError}</p>}
      {path ? (
        detail?.path === path ? (
          <RequestDetail key={path} detail={detail.data} upscaleModel={upscaleModel} upscaling={upscaling}
            upscalePreset={upscalePreset} onUpscalePresetChange={setUpscalePreset}
            onUpscale={(output, sourceTaskId) => void upscaleOutput(output, sourceTaskId)}
            onOpenTask={navigateToTask} onEditRegenerate={onEditRegenerate} onRetried={() => setRevision(x => x + 1)} />
        ) : !detailError && <p role="status" className="py-10 text-center text-sm text-muted-foreground">正在读取请求详情…</p>
      ) : <div className="space-y-3">
        <fieldset disabled={Boolean(busy)} className="flex min-w-0 flex-wrap items-center gap-2">
          <SettingsSearch label="搜索模型、任务 ID 或请求 ID" value={search} className="min-w-0 flex-[1_1_16rem]"
            onChange={value => { setSearch(value); setSelectedIds([]) }} />
          <AdminSelect aria-label="按任务状态筛选" className="h-10 w-full sm:w-36" value={filter} disabled={Boolean(busy)}
            onChange={event => { setFilter(event.target.value); setSelectedIds([]) }}>
            <option value="">全部状态</option>
            <option value="active">进行中</option>
            <option value="completed">已完成</option>
            <option value="failed">失败</option>
            <option value="cancelled">已停止</option>
          </AdminSelect>
        </fieldset>
        <div className="rounded-xl border bg-card">
          <div className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 rounded-t-xl border-b bg-card px-2 py-1.5 sm:px-4">
            <label className="inline-flex min-h-10 cursor-pointer items-center gap-2 text-sm">
              <span className="inline-flex size-9 items-center justify-center">
                <Checkbox checked={allSelected ? true : selectedIds.length ? 'indeterminate' : false}
                  disabled={locked || !visibleLogs.length} onCheckedChange={toggleAll} aria-label="全选当前列表" />
              </span>
              {selectedIds.length ? <span className="tabular-nums">已选 {selectedIds.length} 条{selectedIds.length === batchLimit && '（已达上限）'}</span> : '全选'}
            </label>
            {selectedIds.length > 0 ? (
              <div className="flex flex-wrap items-center gap-2">
                <Button size="sm" variant="ghost" disabled={locked} onClick={() => setSelectedIds([])}>取消选择</Button>
                <Button size="sm" variant="outline" disabled={locked} onClick={() => void downloadSelected()}>
                  <Download className="size-4" />{busy === 'download' ? '打包中…' : '批量下载'}
                </Button>
                <Button size="sm" variant="outline" className="text-destructive-soft hover:bg-destructive-surface hover:text-destructive-soft"
                  disabled={locked} onClick={() => void deleteSelected()}>
                  <Trash2 className="size-4" />{busy === 'delete' ? '删除中…' : '永久删除'}
                </Button>
              </div>
            ) : (
              <span role="status" className="pr-2 text-xs text-muted-foreground tabular-nums">
                {filtered && `匹配 ${visibleLogs.length} 条 · `}已加载 {logs.length} 条
              </span>
            )}
          </div>
          <ul className="divide-y" aria-label="请求记录" aria-busy={loading}>
            {visibleLogs.map(log => {
              const status = log.task?.status || log.status
              const message = log.task?.error?.message || log.error_message
              const checked = selected.has(log.id)
              return <li key={log.id} className={cn('flex min-w-0 items-center gap-2 px-2 py-2 transition-colors hover:bg-muted/50 sm:gap-3 sm:px-4', checked && 'bg-muted/60')}>
                <label className="inline-flex h-11 w-9 shrink-0 cursor-pointer items-center justify-center rounded-md hover:bg-muted">
                  <Checkbox checked={checked} disabled={locked || (!checked && selectedIds.length >= batchLimit)} onCheckedChange={() => toggleSelected(log.id)} aria-label={`选择 ${log.model_id} ${log.id}`} />
                </label>
                <a href={routeHash({ page: 'logs', taskId: requestPrefix + log.id })}
                  onClick={event => {
                    if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return
                    event.preventDefault()
                    if (!busy) navigateToTask(requestPrefix + log.id)
                  }}
                  aria-disabled={Boolean(busy)} aria-label={`打开 ${log.model_id} 请求详情，${stateLabel(status)}，${log.id}`}
                  className="flex min-w-0 flex-1 items-center gap-2 rounded-md py-1.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:gap-4">
                  <span className="min-w-0 flex-1">
                    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span title={log.model_id} className="max-w-full truncate text-sm font-medium">{log.model_id}</span>
                      <RequestStatus status={status} />
                      <span className="text-xs text-muted-foreground">{log.mode === 'context-ir' ? 'Context IR' : '直连'}</span>
                    </span>
                    <span className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground sm:flex-nowrap">
                      <time dateTime={log.created_at} className="tabular-nums sm:shrink-0">{new Date(log.created_at).toLocaleString()}</time>
                      <span className="truncate" title={log.task_id || log.id}>{log.task_id || log.id}</span>
                    </span>
                    {message && <span className="mt-1 block truncate text-xs text-destructive-soft" title={message}>{message}</span>}
                  </span>
                  <span className="flex shrink-0 items-center gap-1 text-sm text-muted-foreground">
                    <span className="sr-only sm:not-sr-only">详情</span>
                    <ChevronRight aria-hidden="true" className="size-4" />
                  </span>
                </a>
                {log.preview && <OutputPreview preview={log.preview} onClick={() => openPreview(log)} />}
              </li>
            })}
          </ul>
          {loading && !logs.length && <p role="status" className="py-10 text-center text-sm text-muted-foreground">正在读取请求记录…</p>}
          {!visibleLogs.length && !loading && !error && (
            <EmptyList filtered={filtered} onReset={resetFilters}>暂无请求记录。提交生成任务后，可在这里查看请求详情。</EmptyList>
          )}
          {hasMore && <div className="flex justify-center border-t p-3">
            <Button variant="ghost" disabled={locked} onClick={() => void list(true)}>{loading ? '加载中…' : '加载更多请求'}</Button>
          </div>}
        </div>
      </div>}
    </div>
    <OutputDialog log={previewLog} detail={previewDetail} loading={previewLoading} error={previewError} upscaleModel={upscaleModel} upscaling={upscaling} upscalePreset={upscalePreset} onUpscalePresetChange={setUpscalePreset} onUpscale={(output, sourceTaskId) => void upscaleOutput(output, sourceTaskId)} onEditRegenerate={onEditRegenerate} onOpenChange={open => { if (!open) { setPreviewLog(null); setPreviewDetail(null); setPreviewError('') } }} />
    {confirmDialog}
  </>
}
