import { useState } from 'react'
import { Download } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { type ResultOutput, type StageArtifactKind } from './records'

export const json = (x: unknown) => JSON.stringify(x ?? null, null, 2)

export function JsonBlock({ title, value }: { title: string; value: unknown }) {
  const [expanded, setExpanded] = useState(false)
  return (
    <details className="min-w-0 rounded-lg border bg-background/60" onToggle={(event) => setExpanded(event.currentTarget.open)}>
      <summary className="cursor-pointer rounded-lg px-3.5 py-2.5 text-xs font-medium text-foreground/90 hover:bg-muted/60 focus-visible:outline-ring">
        {title}
      </summary>
      {expanded && (
        <pre
          tabIndex={0}
          aria-label={title}
          className="max-h-[420px] overflow-auto border-t whitespace-pre-wrap break-all p-3.5 font-mono text-xs leading-6"
        >
          {json(value)}
        </pre>
      )}
    </details>
  )
}

export function Fields({ value }: { value: Record<string, unknown> }) {
  const entries = Object.entries(value)
  if (!entries.length) return null
  return (
    <dl className="grid overflow-hidden rounded-lg border bg-background/50 sm:grid-cols-2">
      {entries.map(([key, item]) => (
        <div key={key} className="min-w-0 border-b p-3 last:border-b-0 sm:[&:nth-last-child(2):nth-child(odd)]:border-b-0 even:bg-muted/15">
          <dt className="text-xs text-muted-foreground">{key}</dt>
          <dd className="mt-1 whitespace-pre-wrap break-all text-sm tabular-nums">
            {typeof item === 'object' && item !== null ? json(item) : String(item ?? '—')}
          </dd>
        </div>
      ))}
    </dl>
  )
}

function SubHeading({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="space-y-2">
      <h4 className="text-xs font-semibold text-muted-foreground">{title}</h4>
      {children}
    </div>
  )
}

function InputMediaCard({ item }: { item: any }) {
  const kindLabel = ({ image: '图片', video: '视频', audio: '音频' } as Record<string, string>)[item.kind] || item.kind
  const roleLabel = ({ reference: '参考', first_frame: '首帧', last_frame: '尾帧' } as Record<string, string>)[item.role] || item.role
  return (
    <div className="min-w-0 rounded-lg border bg-background/60 p-3">
      <div className="mb-2.5">
        <p className="truncate text-sm font-medium" title={item.name}>
          {item.name}
        </p>
        <p className="mt-0.5 text-xs text-muted-foreground">
          {kindLabel} {item.index} · {roleLabel}
          {item.mime_type ? ` · ${item.mime_type}` : ''}
        </p>
      </div>
      {item.url ? (
        <>
          {item.kind === 'image' && <img loading="lazy" src={item.url} alt={item.name} className="h-40 w-full rounded bg-muted/20 object-contain" />}
          {item.kind === 'video' && <video controls preload="metadata" src={item.url} className="h-40 w-full rounded bg-black" />}
          {item.kind === 'audio' && <audio controls preload="metadata" src={item.url} className="w-full" />}
          <a className="mt-2.5 inline-flex items-center gap-1 text-xs underline underline-offset-4" href={item.url} download={item.name}>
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

export type StageArtifactContext = {
  detail: any
  task: any
  ir: any
  report: any
  cacheSummary: string
  inputText: string
  prompt: any
  fields: Record<string, unknown>
  outputs: ResultOutput[]
  hasIrStage: boolean
  artifactUrl: (path: string) => string
}

const SUMMARY_HINTS: Record<StageArtifactKind, (ctx: StageArtifactContext) => string> = {
  input: (ctx) => {
    const count = (ctx.detail.media || []).length
    return count > 0 ? `${count} 份输入素材` : ctx.inputText ? '文本请求' : ''
  },
  understanding: (ctx) => {
    if (!ctx.report) return ''
    const read = `${ctx.report.completed ?? ctx.report.assets?.length ?? 0}/${ctx.report.total ?? 0} 份素材`
    return ctx.cacheSummary ? `${read} · ${ctx.cacheSummary}` : read
  },
  ir: (ctx) => ctx.ir?.provider_model || ctx.detail.ir_trace?.provider_model || '结构化提示词',
  workflow: (ctx) => {
    const bindings = ctx.detail.comfyui?.bindings?.length ? `${ctx.detail.comfyui.bindings.length} 项绑定` : ''
    return [ctx.detail.comfyui?.workflow_id, bindings].filter(Boolean).join(' · ')
  },
  submit: (ctx) => ctx.detail.tela?.model || (ctx.detail.comfyui?.prompt_id ? `Prompt ${String(ctx.detail.comfyui.prompt_id).slice(0, 8)}` : ''),
  generating: (ctx) => ctx.detail.tela?.instance_name || ctx.detail.comfyui?.instance_name || '',
  saving: (ctx) => (ctx.outputs.length ? `${ctx.outputs.length} 个产物` : ''),
  result: (ctx) => (ctx.outputs.length ? `${ctx.outputs.length} 个产物` : ''),
}

export function stageSummaryHint(kind: StageArtifactKind | undefined, ctx: StageArtifactContext): string {
  return kind ? SUMMARY_HINTS[kind](ctx) : ''
}

const HAS_ARTIFACT: Record<StageArtifactKind, (ctx: StageArtifactContext) => boolean> = {
  input: () => true,
  understanding: (ctx) => Boolean(ctx.report),
  ir: (ctx) => Boolean(ctx.prompt || ctx.ir || ctx.detail.ir_trace || Object.keys(ctx.fields).length),
  workflow: (ctx) => {
    const hasGraph = Boolean(ctx.detail.comfyui?.workflow_id || ctx.detail.comfyui?.bindings?.length || ctx.detail.comfyui?.workflow)
    const hasDirectFields = !ctx.hasIrStage && Boolean(ctx.prompt || Object.keys(ctx.fields).length)
    return hasGraph || hasDirectFields
  },
  submit: (ctx) => Boolean(ctx.detail.tela || ctx.detail.comfyui?.prompt_id || ctx.detail.comfyui?.submission),
  generating: (ctx) => Boolean(ctx.detail.tela && ctx.task.object === 'image'),
  saving: () => false,
  result: (ctx) => {
    const hasTaskData = Boolean(ctx.task.output || ctx.detail.output || ctx.task.error || ctx.task.cancellation)
    return Boolean(ctx.outputs.length || hasTaskData || ctx.detail.downloads?.length)
  },
}

export function hasStageArtifact(kind: StageArtifactKind | undefined, ctx: StageArtifactContext): boolean {
  return kind ? HAS_ARTIFACT[kind](ctx) : false
}

export function StageArtifactBody({ kind, ctx }: { kind: StageArtifactKind; ctx: StageArtifactContext }) {
  if (kind === 'input') return renderInputArtifacts(ctx)
  if (kind === 'understanding') return renderUnderstandingArtifacts(ctx)
  if (kind === 'ir') return renderIrArtifacts(ctx)
  if (kind === 'workflow') return renderWorkflowArtifacts(ctx)
  if (kind === 'submit' || (kind === 'generating' && ctx.detail.tela)) return renderSubmitArtifacts(ctx)
  if (kind === 'result') return renderResultArtifacts(ctx)
  return null
}

function renderInputArtifacts({ inputText, detail, hasIrStage, prompt, fields }: StageArtifactContext) {
  const inputParams = Object.fromEntries(
    ['model', 'mode', 'duration', 'seconds', 'ratio', 'resolution', 'generateAudio', 'refresh_media_understanding', 'referenceOrder']
      .filter((k) => detail.input?.[k] !== undefined)
      .map((k) => [k, detail.input[k]]),
  )
  const includeFallbackPrompt = !hasIrStage && !detail.comfyui?.workflow_id && !detail.comfyui?.bindings?.length
  return (
    <div className="space-y-4">
      <SubHeading title="用户原始文本">
        <p className="whitespace-pre-wrap break-words rounded-lg border bg-background/60 p-3.5 text-sm leading-6">{inputText || '无文本记录'}</p>
      </SubHeading>
      {(detail.media || []).length > 0 && (
        <SubHeading title={`输入素材 · ${detail.media.length} 个`}>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {detail.media.map((item: any) => (
              <InputMediaCard key={item.id} item={item} />
            ))}
          </div>
        </SubHeading>
      )}
      <Fields value={inputParams} />
      {includeFallbackPrompt && (prompt || Object.keys(fields).length > 0) && (
        <>
          {prompt && (
            <SubHeading title="最终提示词">
              <p className="whitespace-pre-wrap break-words rounded-lg border bg-background/60 p-3.5 text-sm leading-6">{prompt}</p>
            </SubHeading>
          )}
          <Fields value={fields} />
        </>
      )}
      <div className="space-y-2">
        <JsonBlock title="原始 API 请求" value={detail.input} />
        {detail.normalized && <JsonBlock title="规范化请求" value={detail.normalized} />}
      </div>
    </div>
  )
}

function renderUnderstandingArtifacts({ report, cacheSummary, artifactUrl }: StageArtifactContext) {
  if (!report) return null
  return (
    <div className="space-y-4">
      <p className="text-xs text-muted-foreground">
        状态：{report.status} · 已读取 {report.completed ?? report.assets?.length ?? 0} / {report.total ?? 0} 份素材
        {cacheSummary ? ` · ${cacheSummary}` : ''}
      </p>
      {report.error && (
        <p role="alert" className="text-sm text-destructive-soft">
          {report.error}
        </p>
      )}
      {(report.assets || []).map((asset: any) => renderUnderstoodAsset(asset, artifactUrl))}
      <JsonBlock title="完整素材理解报告" value={report} />
    </div>
  )
}

function renderUnderstoodAsset(asset: any, artifactUrl: (path: string) => string) {
  return (
    <div key={asset.id} className="space-y-3 rounded-lg border bg-background/60 p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-sm font-medium">{asset.name || asset.id}</p>
          <p className="text-xs text-muted-foreground">
            {asset.id} · {asset.role} · {asset.status}
          </p>
        </div>
        {asset.cache && <Badge variant="outline">{asset.cache.hit ? '缓存命中' : asset.cache.refreshed ? '已刷新缓存' : '首次理解'}</Badge>}
      </div>
      {asset.dimensions && <Fields value={asset.dimensions} />}
      {asset.visual && (
        <div className="space-y-2.5">
          <p className="text-xs text-muted-foreground">
            视觉模型：{asset.visual.provider_id} / {asset.visual.model}
          </p>
          {asset.artifacts?.[0] && (
            <img loading="lazy" alt="视觉模型实际读取的图片" src={artifactUrl(asset.artifacts[0])} className="max-h-64 w-full rounded object-contain" />
          )}
          <p className="whitespace-pre-wrap text-sm leading-6">{asset.visual.description}</p>
          <JsonBlock title="图片观察和不确定项" value={asset.visual} />
        </div>
      )}
      {(asset.visual_pages || []).map((page: any, index: number) => (
        <SubHeading key={page.artifact || index} title={`视频抽帧 · 第 ${index + 1} 页`}>
          <a href={artifactUrl(page.artifact)} target="_blank" rel="noreferrer">
            <img loading="lazy" alt={`视频抽帧网格 ${index + 1}`} src={artifactUrl(page.artifact)} className="max-h-96 w-full rounded object-contain" />
          </a>
          <p className="text-xs text-muted-foreground">
            取样时间：{page.timestamps?.join('、')} 秒 · {page.provider_id} / {page.model}
          </p>
          <p className="whitespace-pre-wrap text-sm leading-6">{page.description}</p>
          <JsonBlock title="本页观察与抽样信息" value={page} />
        </SubHeading>
      ))}
      {asset.sampling && <JsonBlock title="视频抽样覆盖范围" value={asset.sampling} />}
      {asset.audio && (
        <SubHeading title="音轨处理">
          <p className="text-sm">
            {asset.audio.transcript ||
              asset.audio.text ||
              (asset.audio.status === 'no_audio_stream' ? '视频没有音轨' : '语音转写及基础音量信息见下方记录')}
          </p>
          <JsonBlock title="音频处理结果" value={asset.audio} />
        </SubHeading>
      )}
    </div>
  )
}

function renderIrSkillCard(skill: any) {
  return (
    <div key={skill.id} className="space-y-2 rounded-lg border bg-background/60 p-3.5">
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
  )
}

function renderIrTraceDetails(ir: any, detail: any) {
  const trace = detail.ir_trace
  return (
    <div className="space-y-2">
      <Fields
        value={{
          'LLM 提供商': ir?.provider_id || trace?.provider_id,
          'LLM 模型': ir?.provider_model || trace?.provider_model,
          编排说明: ir?.notes,
          引用安排: ir?.references,
          模型指南: trace?.guide_id || trace?.skills?.[0]?.guide_id,
        }}
      />
      {ir?.input !== undefined && <JsonBlock title="素材与意图：实际交给 IR 的输入" value={ir.input} />}
      <JsonBlock title="LLM 系统提示词与请求消息" value={trace?.messages || '旧任务未保存调用消息快照'} />
      {trace?.llm !== undefined && <JsonBlock title="LLM 调用统计" value={trace.llm} />}
      <JsonBlock title="LLM 原始返回" value={trace?.response || '旧任务未保存原始响应'} />
      {ir && <JsonBlock title="Context IR 结构化输出" value={ir} />}
    </div>
  )
}

function renderIrArtifacts({ prompt, ir, fields, detail }: StageArtifactContext) {
  const skills = detail.ir_trace?.skills || ir?.skills || []
  return (
    <div className="space-y-4">
      <SubHeading title="最终提示词">
        <p className="whitespace-pre-wrap break-words rounded-lg border bg-background/60 p-3.5 text-sm leading-6">
          {prompt || ir?.prompt || '尚未编写最终提示词'}
        </p>
      </SubHeading>
      <SubHeading title="最终生成字段">
        <Fields value={fields} />
      </SubHeading>
      {ir?.prompt_sections && (
        <SubHeading title="官方提示词各字段">
          <Fields value={ir.prompt_sections} />
        </SubHeading>
      )}
      {skills.length > 0 && <SubHeading title="本次实际使用的技能">{skills.map(renderIrSkillCard)}</SubHeading>}
      {detail.mode === 'context-ir' && renderIrTraceDetails(ir, detail)}
    </div>
  )
}

function renderWorkflowArtifacts({ detail, hasIrStage, prompt, fields }: StageArtifactContext) {
  const bindings = detail.comfyui?.bindings || []
  return (
    <div className="space-y-4">
      {!hasIrStage && (prompt || Object.keys(fields).length > 0) && (
        <>
          {prompt && (
            <SubHeading title="最终提示词">
              <p className="whitespace-pre-wrap break-words rounded-lg border bg-background/60 p-3.5 text-sm leading-6">{prompt}</p>
            </SubHeading>
          )}
          <SubHeading title="最终生成字段">
            <Fields value={fields} />
          </SubHeading>
        </>
      )}
      <Fields
        value={{
          'ComfyUI 实例': detail.comfyui?.instance_name,
          '实例 ID': detail.comfyui?.instance_id,
          'ComfyUI 地址': detail.comfyui?.address,
          工作流: detail.comfyui?.workflow_id,
          输出节点: detail.comfyui?.output_node_id,
        }}
      />
      {bindings.length > 0 && (
        <SubHeading title="实际写入工作流的字段">
          <div className="overflow-x-auto rounded-lg border bg-background/60">
            <table className="w-full text-left text-xs">
              <thead className="bg-muted/30">
                <tr>
                  <th className="p-2.5">统一字段</th>
                  <th className="p-2.5">节点输入</th>
                  <th className="p-2.5">最终值</th>
                </tr>
              </thead>
              <tbody>
                {bindings.map((binding: any) => (
                  <tr key={binding.key} className="border-t align-top">
                    <td className="p-2.5">{binding.key}</td>
                    <td className="p-2.5 font-mono">
                      {binding.node_id}.{binding.field}
                    </td>
                    <td className="max-w-lg whitespace-pre-wrap break-words p-2.5">
                      {typeof binding.value === 'string' ? binding.value : json(binding.value)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </SubHeading>
      )}
      <div className="space-y-2">
        {detail.comfyui?.metadata && <JsonBlock title="工作流参数与校验信息" value={detail.comfyui.metadata} />}
        {detail.comfyui?.workflow && <JsonBlock title="完整 ComfyUI API JSON" value={detail.comfyui.workflow} />}
      </div>
    </div>
  )
}

function renderSubmitArtifacts({ detail }: StageArtifactContext) {
  if (detail.tela) {
    const { instance_name, model, job_id, state, options } = detail.tela
    return (
      <div className="space-y-3">
        <Fields value={{ 'Tela 实例': instance_name, 权重: model, '上游任务 ID': job_id, 提交状态: state }} />
        <JsonBlock title="Tela 采样参数" value={options} />
      </div>
    )
  }
  return (
    <div className="space-y-3">
      <Fields
        value={{
          'ComfyUI 实例': detail.comfyui?.instance_name,
          'ComfyUI Prompt ID': detail.comfyui?.prompt_id,
        }}
      />
      <JsonBlock title="ComfyUI 提交记录" value={detail.comfyui?.submission || '旧任务未保存提交时间；Prompt ID 见上方'} />
    </div>
  )
}

function renderResultArtifacts({ detail, task, outputs }: StageArtifactContext) {
  const downloads = detail.downloads || []
  return (
    <div className="space-y-3">
      {outputs.length > 0 && (
        <Fields
          value={{
            输出产物: outputs.map((output) => output.filename || output.id).join('\n'),
          }}
        />
      )}
      <JsonBlock title="任务输出与错误详情" value={{ output: task.output || detail.output, error: task.error, cancellation: task.cancellation }} />
      {downloads.length > 0 && (
        <div className="flex flex-wrap gap-2 pt-1">
          {downloads.map((file: any) => (
            <Button key={file.name} asChild size="sm" variant="outline">
              <a href={file.url} download>
                <Download className="size-3" />
                {file.name}
              </a>
            </Button>
          ))}
        </div>
      )}
    </div>
  )
}
