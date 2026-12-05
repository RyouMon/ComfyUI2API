import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, AudioLines, ChevronRight, CircleCheck, Download, FileText, ImageOff, Loader2, Play, RefreshCw, Trash2 } from 'lucide-react'
import { api, terminal, stateLabel } from '@/lib/api'
import { Button } from '@/components/ui/button'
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
  return <details className="rounded-lg border"><summary className="cursor-pointer bg-muted/20 px-4 py-3 text-sm font-medium">{title}</summary><pre className="max-h-[480px] overflow-auto whitespace-pre-wrap break-all p-4 font-mono text-xs leading-6">{json(value)}</pre></details>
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
function GeneratedOutput({ output, index, count }: { output: ResultOutput; index: number; count: number }) {
  const label = ({ image: '图片', video: '视频', audio: '音频' } as Record<string, string>)[output.type] || '文件'
  const title = `生成${label}${count > 1 ? ` ${index + 1}` : ''}`
  const downloadUrl = `${output.url}${output.url.includes('?') ? '&' : '?'}download=true`
  return <Card className="min-w-0"><CardContent className="space-y-3">
    {output.type === 'image' && <a href={output.url} target="_blank" rel="noreferrer" aria-label={`查看${title}`}><img loading="lazy" src={output.url} alt={title} className="max-h-[560px] w-full rounded-lg bg-muted/20 object-contain" /></a>}
    {output.type === 'video' && <video controls preload="metadata" src={output.url} aria-label={title} className="max-h-[560px] w-full rounded-lg bg-black" />}
    {output.type === 'audio' && <audio controls preload="metadata" src={output.url} aria-label={title} className="w-full" />}
    <Button asChild><a href={downloadUrl} download={output.filename || true}><Download className="size-4" />下载{title}</a></Button>
  </CardContent></Card>
}
function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return <section className="space-y-3"><h3 className="text-sm font-semibold">{title}</h3>{children}</section>
}
function RequestDetail({ detail, onRetried }: { detail: any; onRetried?: () => void }) {
  const [retrying, setRetrying] = useState(false)
  const task = detail.task || {}, ir = detail.context_ir, report = detail.understanding || ir?.media_understanding
  const taskStatus = task.status || detail.status
  const taskProgress = task.progress === 0 && !terminal(task.status) ? '进度待同步' : typeof task.progress === 'number' ? `${task.progress}%` : '进度待同步'
  const final = detail.final_fields || {}, { prompt, ...fields } = final
  const outputs: ResultOutput[] = task.outputs || task.output?.assets || []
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
  return <div className="space-y-5">
    <Card><CardHeader><div className="flex flex-wrap items-center justify-between gap-3"><CardTitle>{detail.model_id}</CardTitle><Badge variant={taskStatus === 'failed' ? 'destructive' : 'secondary'}>{stateLabel(taskStatus)}</Badge></div><p className="break-all font-mono text-xs text-muted-foreground">{detail.task_id || '未创建任务'} · {detail.id}</p></CardHeader><CardContent className="space-y-3"><div className="flex flex-wrap gap-2"><Badge variant="outline">{detail.mode === 'context-ir' ? 'Context IR' : '直连'}</Badge><Badge variant="outline">{stateLabel(task.stage)}</Badge><Badge variant="outline">{taskProgress}</Badge><span className="text-xs text-muted-foreground">{new Date(detail.created_at).toLocaleString()}</span></div>{(task.error?.message || detail.error_message) && <p role="alert" className="rounded-lg bg-destructive/5 p-3 text-sm text-destructive">{task.error?.message || detail.error_message}</p>}<div className="flex flex-wrap gap-2">{detail.task_id && taskStatus === 'failed' && <Button variant="default" size="sm" disabled={retrying} onClick={() => void retryTask()}><RefreshCw className={cn('size-4', retrying && 'animate-spin')} />{retrying ? '正在重试…' : '断点重试生成'}</Button>}<Button variant="outline" size="sm" onClick={saveReport}><Download className="size-4" />导出完整记录 JSON</Button></div></CardContent></Card>
    <Tabs defaultValue="input" className="space-y-4">
      <TabsList className="h-auto max-w-full flex-wrap justify-start"><TabsTrigger value="input">原始输入</TabsTrigger><TabsTrigger value="understanding">素材理解</TabsTrigger><TabsTrigger value="ir">提示词与字段</TabsTrigger><TabsTrigger value="comfy">ComfyUI 提交</TabsTrigger><TabsTrigger value="output">结果与阶段</TabsTrigger></TabsList>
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
        {outputs.length ? <div className={cn('grid min-w-0 gap-4', outputs.length > 1 && 'sm:grid-cols-2')}>{outputs.map((output, index) => <GeneratedOutput key={output.id} output={output} index={index} count={outputs.length} />)}</div> : <p className="text-sm text-muted-foreground">{terminal(task.status) ? '此任务未产生输出。' : '结果生成后会自动显示在这里。'}</p>}
        <Section title="任务阶段时间线"><div className="space-y-3">{detail.events?.length ? detail.events.map((event: any, i: number) => <div key={i} className="flex items-start gap-3 rounded-lg border p-3"><CircleCheck className="mt-0.5 size-4 text-muted-foreground" /><div><p className="text-sm font-medium">{stateLabel(event.stage)} · {stateLabel(event.status)}</p><p className="mt-1 text-xs text-muted-foreground">{new Date(event.at).toLocaleString()}</p>{event.detail && <p className="mt-1 text-sm text-destructive">{event.detail}</p>}</div></div>) : <p className="text-sm text-muted-foreground">此旧任务未记录逐阶段时间，以下为已保存的开始和完成时间。</p>}</div></Section>
        <Fields value={{'开始时间':task.started_at, '完成时间':task.completed_at, '最后更新':task.updated_at, '输出文件':outputs.map(output => output.filename || output.id).join('\n') || task.video_path}} /><JsonBlock title="任务输出与错误" value={{output:task.output || detail.output, error:task.error, cancellation:task.cancellation}} />
      </TabsContent>
    </Tabs>
  </div>
}
type LogPreview = { type: 'image' | 'video' | 'audio'; url: string | null; count: number }
type LogRow = {
  id: string; task_id: string | null; model_id: string; mode: string; status: string
  created_at: string; error_message: string | null; task: { status: string } | null; preview: LogPreview | null
}

function OutputPreview({ preview, onClick }: { preview: LogPreview; onClick: () => void }) {
  const [failed, setFailed] = useState(false)
  const label = { image: '生成图片', video: '生成视频首帧', audio: '生成音频' }[preview.type]
  const description = [label, failed && '预览暂不可用', preview.count > 1 && `共 ${preview.count} 个产物`].filter(Boolean).join(' · ')
  return <button type="button" onClick={(event) => { event.stopPropagation(); onClick() }} aria-label={`${description}，点击查看原文件`} title={`${description}，点击查看原文件`} className="relative flex size-14 shrink-0 items-center justify-center overflow-hidden rounded-lg border bg-muted text-muted-foreground transition hover:border-primary sm:size-16">
    {preview.url && preview.type !== 'audio' && !failed ? <img src={preview.url} alt="" loading="lazy" decoding="async" onError={() => setFailed(true)} className="size-full object-cover" />
      : preview.type === 'audio' ? <AudioLines className="size-5" /> : <ImageOff className="size-5" />}
    {preview.type === 'video' && !failed && <span aria-hidden="true" className="absolute bottom-1 left-1 rounded bg-black/70 p-1 text-white"><Play className="size-3 fill-current" /></span>}
    {preview.count > 1 && <span aria-hidden="true" className="absolute right-1 top-1 rounded bg-black/75 px-1 text-[10px] font-medium leading-4 text-white">+{preview.count - 1}</span>}
  </button>
}

function outputDownloadUrl(url: string) {
  return `${url}${url.includes('?') ? '&' : '?'}download=true`
}

function OutputDialog({ log, detail, loading, error, onOpenChange }: { log: LogRow | null; detail: any; loading: boolean; error: string; onOpenChange: (open: boolean) => void }) {
  const outputs: ResultOutput[] = detail?.task?.outputs || detail?.task?.output?.assets || []
  return <Dialog open={Boolean(log)} onOpenChange={onOpenChange}>
    <DialogContent className="max-h-[90vh] max-w-5xl overflow-y-auto">
      <DialogHeader>
        <DialogTitle>{log?.model_id || '生成产物'}</DialogTitle>
        <DialogDescription>{log ? `${new Date(log.created_at).toLocaleString()} · ${log.task_id || log.id}` : '查看原始生成文件'}</DialogDescription>
      </DialogHeader>
      {loading && <Loader2 className="mx-auto size-6 animate-spin" />}
      {error && <p role="alert" className="rounded-lg bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}
      {!loading && detail && outputs.length > 0 && <div className={cn('grid gap-4', outputs.length > 1 && 'sm:grid-cols-2')}>
        {outputs.map((output, index) => {
          const label = ({ image: '图片', video: '视频', audio: '音频' } as Record<string, string>)[output.type] || '文件'
          const title = `生成${label}${outputs.length > 1 ? ` ${index + 1}` : ''}`
          return <Card key={output.id} className="min-w-0"><CardContent className="space-y-3 p-3">
            <p className="text-sm font-medium">{title}{output.filename ? ` · ${output.filename}` : ''}</p>
            {output.type === 'image' && <img loading="lazy" src={output.url} alt={title} className="max-h-[62vh] w-full rounded-lg bg-muted/20 object-contain" />}
            {output.type === 'video' && <video controls preload="metadata" src={output.url} className="max-h-[62vh] w-full rounded-lg bg-black" />}
            {output.type === 'audio' && <audio controls preload="metadata" src={output.url} className="w-full" />}
            <Button asChild size="sm"><a href={outputDownloadUrl(output.url)} download={output.filename || true}><Download className="size-4" />下载原文件</a></Button>
          </CardContent></Card>
        })}
      </div>}
      {!loading && detail && !outputs.length && <p className="text-sm text-muted-foreground">此请求没有可播放或下载的生成产物，完整任务数据仍可在详情中查看。</p>}
    </DialogContent>
  </Dialog>
}

export function RequestLogs({ taskId, onBack }: { taskId?: string; onBack: () => void }) {
  const { confirm, dialog: confirmDialog } = useConfirm()
  const [logs, setLogs] = useState<LogRow[]>([]), [detail, setDetail] = useState<any>(null)
  const [selected, setSelected] = useState<string>('')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [previewLog, setPreviewLog] = useState<LogRow | null>(null), [previewDetail, setPreviewDetail] = useState<any>(null)
  const [previewLoading, setPreviewLoading] = useState(false), [previewError, setPreviewError] = useState('')
  const [loading, setLoading] = useState(false), [error, setError] = useState('')
  const [busy, setBusy] = useState<'delete' | 'download' | ''>('')
  const [revision, setRevision] = useState(0), [hasMore, setHasMore] = useState(false)
  const serial = useRef(0)
  const path = selected ? `/admin/requests/${encodeURIComponent(selected)}` : taskId ? `/admin/tasks/${encodeURIComponent(taskId)}/detail` : ''
  const list = async (append = false) => {
    setLoading(true); setError('')
    try {
      const result = await api(`/admin/requests?limit=50&offset=${append ? logs.length : 0}`)
      setLogs(x => append ? [...x, ...result.data] : result.data)
      setHasMore(result.data.length === 50)
      if (!append) setSelectedIds([])
    } catch(e) { setError(e instanceof Error ? e.message : String(e)) } finally { setLoading(false) }
  }
  const openPreview = async (log: LogRow) => {
    setPreviewLog(log); setPreviewDetail(null); setPreviewError(''); setPreviewLoading(true)
    try { setPreviewDetail(await api(`/admin/requests/${encodeURIComponent(log.id)}`)) }
    catch(e) { setPreviewError(e instanceof Error ? e.message : String(e)) }
    finally { setPreviewLoading(false) }
  }
  const toggleSelected = (id: string) => setSelectedIds(current => current.includes(id) ? current.filter(item => item !== id) : [...current, id])
  const allSelected = logs.length > 0 && logs.every(log => selectedIds.includes(log.id))
  const toggleAll = () => setSelectedIds(allSelected ? [] : logs.map(log => log.id))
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
      await list(false)
      toast.success('请求日志已永久删除', { description: `已删除 ${result.count ?? ids.length} 条日志，原始任务和产物仍保留` })
    } catch(e) { setError(e instanceof Error ? e.message : String(e)); toast.error('删除请求日志失败', { description: e instanceof Error ? e.message : String(e) }) }
    finally { setBusy('') }
  }
  useEffect(() => { if (!path) { setDetail(null); void list() } }, [path, revision])
  useEffect(() => {
    if (!path) return
    let stopped = false, timer: ReturnType<typeof setTimeout>
    const runId = ++serial.current
    setDetail(null); setLoading(true)
    const load = async () => {
      try {
        const result = await api(path)
        if (stopped || serial.current !== runId) return
        setDetail(result); setError('')
        if (!terminal(result.task?.status || result.status)) timer = setTimeout(load, 4000)
      } catch(e) { if (!stopped) setError(e instanceof Error ? e.message : String(e)) }
      finally { if (!stopped) setLoading(false) }
    }
    void load()
    return () => { stopped = true; clearTimeout(timer) }
  }, [path, revision])
  return <>
    <div className="space-y-5"><div className="flex items-center justify-between gap-3">{path ? <Button variant="outline" onClick={() => { setSelected(''); onBack() }}><ArrowLeft className="size-4" />返回请求列表</Button> : <p className="text-sm text-muted-foreground">点击记录查看输入素材、模型处理、最终字段与生成结果。点击右侧缩略图可播放或下载原文件。</p>}<Button variant="outline" size="sm" onClick={() => setRevision(x => x+1)}><RefreshCw className={cn('size-4', loading && 'animate-spin')} />刷新记录</Button></div>
      {error && <p role="alert" className="rounded-lg bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}
      {path ? (detail ? <RequestDetail detail={detail} onRetried={() => setRevision(x => x + 1)} /> : loading && <Loader2 className="mx-auto size-6 animate-spin" />) : <Card><CardContent>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b px-1 py-2"><label className="inline-flex min-h-9 cursor-pointer items-center gap-2 pr-2 text-sm"><span className="inline-flex size-9 items-center justify-center"><Checkbox checked={allSelected} onCheckedChange={toggleAll} aria-label="全选当前列表" /></span><span>全选当前列表</span>{selectedIds.length > 0 && <Badge variant="secondary" className="tabular-nums">已选 {selectedIds.length}</Badge>}</label>{selectedIds.length > 0 && <div className="flex flex-wrap gap-2"><Button size="sm" variant="outline" disabled={Boolean(busy)} onClick={() => void downloadSelected()}><Download className="size-4" />{busy === 'download' ? '打包中…' : '批量下载'}</Button><Button size="sm" variant="destructive" disabled={Boolean(busy)} onClick={() => void deleteSelected()}><Trash2 className="size-4" />{busy === 'delete' ? '删除中…' : '永久删除'}</Button></div>}</div>
        <div className="divide-y">{logs.map(log => {
          const status = log.task?.status || log.status
          return <div key={log.id} className="relative flex w-full items-center gap-2 rounded-lg px-1 py-2.5 text-left transition-colors hover:bg-muted/50 sm:gap-3">
            <label className="relative z-10 inline-flex size-9 shrink-0 cursor-pointer items-center justify-center rounded-md hover:bg-muted">
              <Checkbox checked={selectedIds.includes(log.id)} onCheckedChange={() => toggleSelected(log.id)} aria-label={`选择 ${log.model_id} ${log.id}`} />
            </label>
            <span aria-hidden="true" className="hidden size-10 shrink-0 items-center justify-center rounded-lg bg-muted sm:flex"><FileText className="size-4 text-muted-foreground" /></span>
            <button type="button" onClick={() => setSelected(log.id)} aria-label={`打开 ${log.model_id} 请求详情`} className="min-w-0 flex-1 rounded-md py-0.5 text-left outline-none after:absolute after:inset-0 after:rounded-lg focus-visible:after:ring-2 focus-visible:after:ring-ring">
              <span className="flex flex-wrap items-center gap-2">
                <span title={log.model_id} className="max-w-full truncate text-sm font-medium">{log.model_id}</span>
                <Badge variant={status === 'failed' ? 'destructive' : 'secondary'}>{stateLabel(status)}</Badge>
                <span className="text-xs text-muted-foreground">{log.mode === 'context-ir' ? 'Context IR' : '直连'}</span>
              </span>
              <span className="mt-1 block truncate text-xs text-muted-foreground tabular-nums">{new Date(log.created_at).toLocaleString()} · {log.task_id || log.id}</span>
              {log.error_message && <span className="mt-1 block truncate text-xs text-destructive">{log.error_message}</span>}
            </button>
            <div className="relative z-10 shrink-0">
              {log.preview ? <OutputPreview preview={log.preview} onClick={() => void openPreview(log)} /> : <ChevronRight aria-hidden="true" className="size-4 text-muted-foreground" />}
            </div>
          </div>
        })}</div>
        {!logs.length && !loading && <p className="p-10 text-center text-sm text-muted-foreground">暂无请求</p>}
        {hasMore && <Button className="mt-4 w-full" variant="outline" disabled={loading || Boolean(busy)} onClick={() => void list(true)}>加载更多请求</Button>}
      </CardContent></Card>}
    </div>
    <OutputDialog log={previewLog} detail={previewDetail} loading={previewLoading} error={previewError} onOpenChange={open => { if (!open) { setPreviewLog(null); setPreviewDetail(null); setPreviewError('') } }} />
    {confirmDialog}
  </>
}
