import { useRef, useState } from 'react'
import * as Popover from '@radix-ui/react-popover'
import { ArrowRight, Check, ChevronDown, Loader2, Scaling } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

type NativeAction = { id: string; name: string; href: string; upscaler?: string; scale: string }

type Target = {
  id: string
  name: string
  resolution: string
  resolutions: string[]
  canvasSize: boolean
  strategy?: string
  strategies: { value: string; label: string; description: string; parameters: Record<string, unknown> }[]
  maxDuration?: number
}

type Props = {
  targets: Target[]
  tela?: NativeAction
  source?: string
  disabled?: boolean
  onSubmit?: (modelId: string, resolution: string, parameters?: Record<string, unknown>) => Promise<boolean>
}

function targetLabel(item: Target) {
  const duration = item.maxDuration ? ' · 最长 ' + item.maxDuration + ' 秒' : ''
  return item.name + ' · ' + (item.canvasSize ? '按画布输出' : item.resolutions.join(' / ') || '自定义') + duration
}

export function UpscaleAction({ targets, source, tela, disabled, onSubmit }: Props) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const lock = useRef(false)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState(targets[0]?.id)
  const target = targets.find((item) => item.id === selected) || targets[0]
  const submit = async (id: string, resolution: string, parameters?: Record<string, unknown>) => {
    if (lock.current || !onSubmit) return false
    lock.current = true
    setBusy(true)
    setError('')
    try {
      const complete = await onSubmit(id, resolution, parameters)
      if (complete) setOpen(false)
      return complete
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : '未能提交超分任务，请重试。')
      return false
    } finally {
      lock.current = false
      setBusy(false)
    }
  }
  return (
    <Popover.Root open={open} onOpenChange={(next) => {
      if (next) {
        setSelected(targets[0]?.id)
        setError('')
      }
      setOpen(next)
    }}>
      <Popover.Trigger asChild>
        <Button type="button" size="sm" variant={source ? 'outline' : 'ghost'} disabled={busy || disabled}
          className={cn('shrink-0', !source && 'text-muted-foreground')}>
          {busy ? <Loader2 className="size-4 motion-safe:animate-spin" /> : <Scaling className="size-4" />}
          {busy ? '正在提交…' : tela ? 'Upscaler' : '视频超分'}
          <ChevronDown className="size-3 opacity-65" />
        </Button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content align="start" sideOffset={8} collisionPadding={12} aria-label="视频超分"
          className="z-[60] max-h-[min(80dvh,var(--radix-popover-content-available-height))] w-[min(352px,calc(100vw-24px))] overflow-y-auto rounded-2xl border bg-popover p-4 text-sm text-popover-foreground shadow-xl outline-none">
          <h3 className="font-semibold">{tela ? 'Tela · Upscaler' : 'ComfyUI · 视频超分'}</h3>
          {tela ? (
            <TelaAction model={tela} source={source} busy={busy} submit={submit} />
          ) : !target ? (
            <div className="mt-2 space-y-3">
              <p className="leading-6 text-muted-foreground">还没有启用的 ComfyUI 超分工作流。可导入专用工作流或使用内置模板。</p>
              <Popover.Close asChild>
                <Button asChild size="sm" variant="outline"><a href="#upscale">配置超分工作流<ArrowRight /></a></Button>
              </Popover.Close>
            </div>
          ) : (
            <>
              <p className="mt-1 truncate text-xs text-muted-foreground" title={source}>{source}</p>
              <fieldset disabled={busy || disabled} className="mt-4 min-w-0 space-y-4">
                <WorkflowPicker target={target} targets={targets} onChange={(id) => { setSelected(id); setError('') }} />
                <UpscaleOptions key={target.id} target={target} busy={busy} submit={submit} />
              </fieldset>
            </>
          )}
          {error && <p role="alert" className="mt-3 text-sm text-destructive-soft">{error}</p>}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}

function WorkflowPicker({ target, targets, onChange }: { target: Target; targets: Target[]; onChange: (id: string) => void }) {
  if (targets.length === 1) return <p className="text-sm font-medium">{target.name}</p>
  return (
    <label className="block space-y-1.5">
      <span className="font-medium">超分工作流</span>
      <select className="h-9 w-full truncate rounded-lg border bg-background px-2 text-sm focus-visible:ring-2 focus-visible:ring-ring"
        value={target.id} onChange={(event) => onChange(event.target.value)}>
        {targets.map((item) => <option key={item.id} value={item.id}>{targetLabel(item)}</option>)}
      </select>
    </label>
  )
}

export function TelaAction({ model, source, busy, submit }: {
  model: NativeAction
  source?: string
  busy: boolean
  submit: NonNullable<Props['onSubmit']>
}) {
  return (
    <div className="mt-2 space-y-3">
      {source && <p className="truncate text-xs text-muted-foreground" title={source}>{source}</p>}
      {model.upscaler && source ? (
        <>
          <p className="font-medium">{model.upscaler}</p>
          <p className="text-xs leading-5 text-muted-foreground">单独放大已有视频，保留原视频。输出尺寸由 Upscaler 的倍率决定。</p>
          <Button type="button" className="w-full" disabled={busy}
            onClick={() => void submit(model.id, model.scale, { tela_upscale: 'standalone' })}>
            {busy ? '正在提交…' : '开始超分 · ' + model.scale}
          </Button>
        </>
      ) : (
        <>
          <p className="text-sm leading-6 text-muted-foreground">「{model.name}」尚未配置 Upscaler。请在该模型的「执行方案」中选择 Tela 超分权重。</p>
          <Popover.Close asChild>
            <Button asChild size="sm" variant="outline"><a href={model.href}>打开 Tela 模型设置<ArrowRight /></a></Button>
          </Popover.Close>
        </>
      )}
    </div>
  )
}

export function UpscaleOptions({ target, busy, submit }: { target: Target; busy: boolean; submit: NonNullable<Props['onSubmit']> }) {
  const [resolution, setResolution] = useState(target.resolution)
  const [strategy, setStrategy] = useState(target.strategy)
  const selected = target.strategies.find((item) => item.value === strategy)
  if (!target.resolutions.length) return <p className="leading-6">此工作流仅支持自定义尺寸，请在对话输入框中上传视频并指定尺寸。</p>
  return (
    <>
      {target.canvasSize ? <p className="text-sm text-muted-foreground">输出尺寸由 ComfyUI 画布中的超分节点决定。</p> : (
      <fieldset className="min-w-0 space-y-2">
        <legend className="font-medium">目标分辨率</legend>
        <div className="flex flex-wrap gap-2">
          {target.resolutions.map((value) => (
            <Button key={value} type="button" size="sm" className="flex-1 tabular-nums" aria-pressed={resolution === value}
              variant={resolution === value ? 'secondary' : 'outline'} onClick={() => setResolution(value)}>
              {resolution === value && <Check className="size-3.5" />}{value}
            </Button>
          ))}
        </div>
      </fieldset>)}
      {target.strategies.length > 0 && (
        <fieldset className="min-w-0 space-y-1">
          <legend className="mb-1 font-medium">处理方式</legend>
          {target.strategies.map((item) => (
            <button key={item.value} type="button" aria-pressed={strategy === item.value} onClick={() => setStrategy(item.value)}
              className="flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2.5 text-left hover:bg-muted/65 aria-pressed:bg-muted focus-visible:outline-2 focus-visible:outline-ring">
              <span className="min-w-0">
                <span className="block font-medium">{item.label}</span>
                <span className="mt-0.5 block text-xs leading-5 text-muted-foreground">{item.description}</span>
              </span>
              {strategy === item.value && <Check className="size-4 shrink-0" />}
            </button>
          ))}
          {!selected && <p className="text-xs text-muted-foreground">当前使用工作流的自定义参数</p>}
        </fieldset>
      )}
      <p className="text-xs leading-5 text-muted-foreground">{target.maxDuration ? `最长 ${target.maxDuration} 秒。` : ''}将生成新视频，原视频保留。</p>
      <Button type="button" className="w-full" disabled={busy} onClick={() => void submit(target.id, resolution, selected?.parameters)}>
        {busy ? '正在提交…' : target.canvasSize ? '开始超分' : '开始超分至 ' + resolution}
      </Button>
    </>
  )
}
