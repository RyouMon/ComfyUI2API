import { useState } from 'react'
import { ArrowUpRight, CircleCheck, Download, Loader2, RefreshCw, RotateCcw, Sparkles } from 'lucide-react'
import { api, terminal, stateLabel, type GenerationModel } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { cn } from '@/lib/utils'
import { toast } from 'sonner'
import { type ResultOutput, type UpscalePresetMode, isAlreadyUpscaled } from './records'
import { RequestStatus } from './RequestStatus'

const json = (x: unknown) => JSON.stringify(x ?? null, null, 2)

function JsonBlock({ title, value }: { title: string; value: unknown }) {
  const [expanded, setExpanded] = useState(false)
  return (
    <details className="min-w-0 rounded-lg border" onToggle={(event) => setExpanded(event.currentTarget.open)}>
      <summary className="cursor-pointer rounded-lg bg-muted/20 px-4 py-3 text-sm font-medium hover:bg-muted focus-visible:outline-ring">
        {title}
      </summary>
      {expanded && (
        <pre tabIndex={0} aria-label={title} className="max-h-[480px] overflow-auto whitespace-pre-wrap break-all p-4 font-mono text-xs leading-6">
          {json(value)}
        </pre>
      )}
    </details>
  )
}

function Fields({ value }: { value: Record<string, unknown> }) {
  return (
    <dl className="grid overflow-hidden rounded-lg border sm:grid-cols-2">
      {Object.entries(value).map(([key, item]) => (
        <div key={key} className="min-w-0 border-b p-3 even:bg-muted/20">
          <dt className="text-xs text-muted-foreground">{key}</dt>
          <dd className="mt-1 whitespace-pre-wrap break-all text-sm">{typeof item === 'object' ? json(item) : String(item ?? '—')}</dd>
        </div>
      ))}
    </dl>
  )
}

function Media({ item }: { item: any }) {
  return (
    <div className="min-w-0 rounded-lg border p-3">
      <div className="mb-3">
        <p className="truncate text-sm font-medium" title={item.name}>
          {item.name}
        </p>
        <p className="mt-1 text-xs text-muted-foreground">
          {({ image: '图片', video: '视频', audio: '音频' } as any)[item.kind]} {item.index} ·{' '}
          {({ reference: '参考', first_frame: '首帧', last_frame: '尾帧' } as any)[item.role]} · {item.mime_type}
        </p>
      </div>
      {item.url ? (
        <>
          {item.kind === 'image' && <img loading="lazy" src={item.url} alt={item.name} className="h-44 w-full rounded object-contain bg-muted/20" />}
          {item.kind === 'video' && <video controls preload="metadata" src={item.url} className="h-44 w-full rounded bg-black" />}
          {item.kind === 'audio' && <audio controls preload="metadata" src={item.url} className="w-full" />}
          <a className="mt-3 inline-flex items-center gap-1 text-xs underline underline-offset-4" href={item.url} download={item.name}>
            <Download className="size-3" />
            下载原素材
          </a>
        </>
      ) : (
        <p className="text-xs text-muted-foreground">任务未保存此素材，原始描述见请求 JSON。</p>
      )}
    </div>
  )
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

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <h3 className="text-sm font-semibold">{title}</h3>
      {children}
    </section>
  )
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
  const taskProgress =
    task.progress === 0 && !terminal(task.status) ? '进度待同步' : typeof task.progress === 'number' ? `${task.progress}%` : '进度待同步'
  const final = detail.final_fields || {},
    { prompt, ...fields } = final
  const {
    isUpscaleRecord,
    canUpscale,
    primaryVideo,
    supportsPresetSwitch,
    sourceTaskId,
    outputs,
  }: {
    isUpscaleRecord: boolean
    canUpscale: boolean
    primaryVideo: ResultOutput | undefined
    supportsPresetSwitch: boolean
    sourceTaskId: any
    outputs: ResultOutput[]
  } = requestOptions(task, detail, upscaleModel, taskStatus)
  const artifact = (path: string) => `/admin/tasks/${detail.task_id}/files/${path.split('/').map(encodeURIComponent).join('/')}`
  const inputText = inputPrompt(detail)
  const { retryTask, saveReport } = reportActions(detail, retrying, setRetrying, onRetried)
  const cacheSummary = cacheMessage(report)
  return (
    <div className="min-w-0 space-y-5 [overflow-wrap:anywhere]">
      {renderRequestHeader({
        detail,
        isUpscaleRecord,
        taskStatus,
        task,
        taskProgress,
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
      <Tabs defaultValue="input" className="min-w-0 gap-5">
        <TabsList aria-label="请求详情" className="h-auto max-w-full flex-wrap justify-start gap-1 [&>button]:min-h-10 sm:[&>button]:min-h-9">
          <TabsTrigger value="input">原始输入</TabsTrigger>
          <TabsTrigger value="understanding">素材理解</TabsTrigger>
          <TabsTrigger value="ir">提示词与字段</TabsTrigger>
          <TabsTrigger value="comfy">ComfyUI 提交</TabsTrigger>
          <TabsTrigger value="output">结果与阶段</TabsTrigger>
        </TabsList>
        {renderInput(inputText, detail)}
        {renderUnderstanding(report, cacheSummary, detail, artifact)}
        {renderPrompt(prompt, ir, fields, detail)}
        {renderExecution(detail)}
        {renderOutputHistory({ outputs, canUpscale, upscaling, onUpscale, detail, task })}
      </Tabs>
    </div>
  )
}

type RenderOutputHistoryOptions = {
  outputs: ResultOutput[]
  canUpscale: boolean
  upscaling: boolean | undefined
  onUpscale: ((output: ResultOutput, sourceTaskId?: string) => void) | undefined
  detail: any
  task: any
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

function renderOutputHistory({ outputs, canUpscale, upscaling, onUpscale, detail, task }: RenderOutputHistoryOptions) {
  return (
    <TabsContent value="output" className="space-y-5">
      {outputs.length ? (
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
      ) : (
        <p className="text-sm text-muted-foreground">{terminal(task.status) ? '此任务未产生输出。' : '结果生成后会自动显示在这里。'}</p>
      )}
      <Section title="任务阶段时间线">
        <div className="space-y-3">
          {detail.events?.length ? (
            detail.events.map((event: any, i: number) => (
              <div key={i} className="flex items-start gap-3 rounded-lg border p-3">
                <CircleCheck className="mt-0.5 size-4 text-muted-foreground" />
                <div>
                  <p className="text-sm font-medium">
                    {stateLabel(event.stage)} · {stateLabel(event.status)}
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">{new Date(event.at).toLocaleString()}</p>
                  {event.detail && <p className="mt-1 text-sm text-destructive">{event.detail}</p>}
                </div>
              </div>
            ))
          ) : (
            <p className="text-sm text-muted-foreground">此旧任务未记录逐阶段时间，以下为已保存的开始和完成时间。</p>
          )}
        </div>
      </Section>
      <Fields
        value={{
          开始时间: task.started_at,
          完成时间: task.completed_at,
          最后更新: task.updated_at,
          输出文件: outputs.map((output) => output.filename || output.id).join('\n') || task.video_path,
        }}
      />
      <JsonBlock title="任务输出与错误" value={{ output: task.output || detail.output, error: task.error, cancellation: task.cancellation }} />
    </TabsContent>
  )
}

function renderExecution(detail: any) {
  return (
    <TabsContent value="comfy" className="space-y-5">
      <Fields
        value={{
          'ComfyUI 实例': detail.comfyui?.instance_name,
          '实例 ID': detail.comfyui?.instance_id,
          'ComfyUI 地址': detail.comfyui?.address,
          工作流: detail.comfyui?.workflow_id,
          'ComfyUI Prompt ID': detail.comfyui?.prompt_id,
          输出节点: detail.comfyui?.output_node_id,
        }}
      />
      <Section title="实际写入工作流的字段">
        <div className="overflow-x-auto rounded-lg border">
          <table className="w-full text-left text-xs">
            <thead className="bg-muted/30">
              <tr>
                <th className="p-3">统一字段</th>
                <th className="p-3">节点输入</th>
                <th className="p-3">最终值</th>
              </tr>
            </thead>
            <tbody>
              {(detail.comfyui?.bindings || []).map((b: any) => (
                <tr key={b.key} className="border-t align-top">
                  <td className="p-3">{b.key}</td>
                  <td className="p-3">
                    {b.node_id}.{b.field}
                  </td>
                  <td className="max-w-lg whitespace-pre-wrap break-words p-3">{typeof b.value === 'string' ? b.value : json(b.value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>
      <JsonBlock title="ComfyUI 提交记录" value={detail.comfyui?.submission || '旧任务未保存提交时间；Prompt ID 和实际工作流见上方'} />
      <JsonBlock title="工作流参数与校验信息" value={detail.comfyui?.metadata} />
      <JsonBlock title="完整 ComfyUI API JSON" value={detail.comfyui?.workflow} />
      <div className="flex flex-wrap gap-2">
        {(detail.downloads || []).map((x: any) => (
          <Button key={x.name} asChild size="sm" variant="outline">
            <a href={x.url} download>
              <Download className="size-3" />
              {x.name}
            </a>
          </Button>
        ))}
      </div>
    </TabsContent>
  )
}

function renderPrompt(prompt: any, ir: any, fields: any, detail: any) {
  return (
    <TabsContent value="ir" className="space-y-5">
      <Section title="最终提示词">
        <p className="whitespace-pre-wrap break-words rounded-lg border bg-card p-4 text-sm leading-7">
          {prompt || ir?.prompt || '尚未编写最终提示词'}
        </p>
      </Section>
      <Section title="最终生成字段">
        <Fields value={fields} />
      </Section>
      {ir?.prompt_sections && (
        <Section title="官方提示词各字段">
          <Fields value={ir.prompt_sections} />
        </Section>
      )}
      {(detail.ir_trace?.skills || ir?.skills)?.length > 0 && (
        <Section title="本次实际使用的技能">
          {(detail.ir_trace?.skills || ir.skills).map((skill: any) => (
            <div key={skill.id} className="space-y-2 rounded-lg border p-4">
              <div className="flex flex-wrap items-center gap-2">
                <p className="text-sm font-medium">{skill.name}</p>
                {skill.repository && <Badge variant="outline">{skill.official ? '官方原文' : '官方基础上修改'}</Badge>}
                {skill.mode && <Badge variant="secondary">{skill.mode}</Badge>}
              </div>
              {skill.source_url && (
                <a href={skill.source_url} target="_blank" rel="noreferrer" className="text-xs underline">
                  {skill.repository}
                </a>
              )}
              {skill.commit && <p className="break-all font-mono text-xs text-muted-foreground">版本 {skill.commit}</p>}
              <JsonBlock title="技能版本与文件校验" value={skill} />
            </div>
          ))}
        </Section>
      )}

      {detail.mode === 'context-ir' && (
        <>
          <Fields
            value={{
              'LLM 提供商': ir?.provider_id || detail.ir_trace?.provider_id,
              'LLM 模型': ir?.provider_model || detail.ir_trace?.provider_model,
              编排说明: ir?.notes,
              引用安排: ir?.references,
              模型指南: detail.ir_trace?.guide_id || detail.ir_trace?.skills?.[0]?.guide_id,
            }}
          />
          <JsonBlock title="素材与意图：实际交给 IR 的输入" value={ir?.input} />
          <JsonBlock title="LLM 系统提示词与请求消息" value={detail.ir_trace?.messages || '旧任务未保存调用消息快照'} />
          <JsonBlock title="LLM 调用统计" value={detail.ir_trace?.llm} />
          <JsonBlock title="LLM 原始返回" value={detail.ir_trace?.response || '旧任务未保存原始响应'} />
          <JsonBlock title="Context IR 结构化输出" value={ir} />
        </>
      )}
    </TabsContent>
  )
}

function renderUnderstanding(report: any, cacheSummary: string, detail: any, artifact: (path: string) => string) {
  return (
    <TabsContent value="understanding" className="space-y-4">
      <p className="text-sm text-muted-foreground">
        {report
          ? `状态：${report.status} · 已读取 ${report.completed ?? report.assets?.length ?? 0} / ${report.total ?? 0} 份素材${cacheSummary ? ` · ${cacheSummary}` : ''}`
          : detail.mode === 'context-ir'
            ? '素材理解尚未开始，或旧任务未记录理解结果。'
            : '直连模式使用用户完整提示词，不运行素材理解。'}
      </p>
      {report?.error && (
        <p role="alert" className="text-sm text-destructive">
          {report.error}
        </p>
      )}
      {(report?.assets || []).map((asset: any) => (
        <Card key={asset.id}>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle className="text-base">{asset.name || asset.id}</CardTitle>
              {asset.cache && <Badge variant="outline">{asset.cache.hit ? '缓存命中' : asset.cache.refreshed ? '已刷新缓存' : '首次理解'}</Badge>}
            </div>
            <p className="text-xs text-muted-foreground">
              {asset.id} · {asset.role} · {asset.status}
            </p>
          </CardHeader>
          <CardContent className="space-y-4">
            {asset.dimensions && <Fields value={asset.dimensions} />}
            {asset.visual && (
              <>
                <p className="text-xs text-muted-foreground">
                  视觉模型：{asset.visual.provider_id} / {asset.visual.model}
                </p>
                {asset.artifacts?.[0] && (
                  <img
                    loading="lazy"
                    alt="视觉模型实际读取的图片"
                    src={artifact(asset.artifacts[0])}
                    className="max-h-72 w-full rounded object-contain"
                  />
                )}
                <p className="whitespace-pre-wrap text-sm leading-7">{asset.visual.description}</p>
                <JsonBlock title="图片观察和不确定项" value={asset.visual} />
              </>
            )}
            {(asset.visual_pages || []).map((page: any, i: number) => (
              <Section key={page.artifact || i} title={`视频抽帧 · 第 ${i + 1} 页`}>
                <a href={artifact(page.artifact)} target="_blank" rel="noreferrer">
                  <img
                    loading="lazy"
                    alt={`视频抽帧网格 ${i + 1}`}
                    src={artifact(page.artifact)}
                    className="max-h-[520px] w-full rounded object-contain"
                  />
                </a>
                <p className="text-xs text-muted-foreground">
                  取样时间：{page.timestamps?.join('、')} 秒 · {page.provider_id} / {page.model}
                </p>
                <p className="whitespace-pre-wrap text-sm leading-7">{page.description}</p>
                <JsonBlock title="本页观察与抽样信息" value={page} />
              </Section>
            ))}
            {asset.sampling && <JsonBlock title="视频抽样覆盖范围" value={asset.sampling} />}
            {asset.audio && (
              <Section title="音轨处理">
                <p className="text-sm">
                  {asset.audio.transcript ||
                    asset.audio.text ||
                    (asset.audio.status === 'no_audio_stream' ? '视频没有音轨' : '语音转写及基础音量信息见下方记录')}
                </p>
                <JsonBlock title="音频处理结果" value={asset.audio} />
              </Section>
            )}
          </CardContent>
        </Card>
      ))}
      {report && <JsonBlock title="完整素材理解报告" value={report} />}
    </TabsContent>
  )
}

function renderInput(inputText: any, detail: any) {
  return (
    <TabsContent value="input" className="space-y-5">
      <Section title="用户原始文本">
        <p className="whitespace-pre-wrap break-words rounded-lg border bg-card p-4 text-sm leading-7">{inputText || '无文本记录'}</p>
      </Section>
      <Section title={`原始素材 · ${(detail.media || []).length} 个`}>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {(detail.media || []).map((x: any) => (
            <Media key={x.id} item={x} />
          ))}
        </div>
        {!detail.media?.length && <p className="text-sm text-muted-foreground">此请求没有参考素材。</p>}
      </Section>
      <Fields
        value={Object.fromEntries(
          ['model', 'mode', 'duration', 'seconds', 'ratio', 'resolution', 'generateAudio', 'refresh_media_understanding', 'referenceOrder']
            .filter((k) => detail.input?.[k] !== undefined)
            .map((k) => [k, detail.input[k]]),
        )}
      />
      <JsonBlock title="原始 API 请求（媒体数据另行预览）" value={detail.input} />
      <JsonBlock title="规范化请求" value={detail.normalized} />
    </TabsContent>
  )
}

type RenderRequestHeaderOptions = {
  detail: any
  isUpscaleRecord: boolean
  taskStatus: any
  task: any
  taskProgress: string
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
          {new Date(detail.created_at).toLocaleString()}
        </time>
        <span>{detail.mode === 'context-ir' ? 'Context IR' : '直连'}</span>
        {task.stage && <span>{stateLabel(task.stage)}</span>}
        {detail.task_id && (!terminal(taskStatus) || typeof task.progress === 'number') && <span className="tabular-nums">{taskProgress}</span>}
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
      {detail.task_id && taskStatus === 'failed' && (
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
