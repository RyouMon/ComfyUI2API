import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import * as PopoverPrimitive from '@radix-ui/react-popover'
import { AudioLines, Check, ChevronDown, Cpu, Film, ImageIcon, Images, Settings2, Type, VolumeX } from 'lucide-react'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import type { Capabilities, GenerationModel, Mode } from '@/lib/api'
import type { ChatConfig } from '@/lib/chat-store'
import { isVideoUpscaleModel } from '@/lib/generation-input'
import { cn } from '@/lib/utils'
import { Switch } from '@/components/ui/switch'
import './generation-controls.css'

type Props = { models: GenerationModel[]; config: ChatConfig; setConfig: (patch: Partial<ChatConfig>) => void }

type PickerOption = { value: string; label: string; description?: string; badge?: string }

// Fit the real composer width, including a sidebar and models with long names.
// Hidden labels stay measurable so resizing back restores them without oscillation.
function useControlFit(models: GenerationModel[], config: ChatConfig) {
  const ref = useRef<HTMLDivElement>(null)
  const layoutKey = [
    config.modelId,
    config.irProviderId,
    config.modeId,
    config.ratio,
    config.resolution,
    config.duration,
    config.audio,
    config.n,
    config.outputFormat,
    config.width,
    config.height,
    config.refreshMediaUnderstanding,
  ].join('|')
  useLayoutEffect(() => {
    const strip = ref.current
    if (!strip) return
    const controls = Array.from(strip.querySelectorAll<HTMLButtonElement>('[data-composer-control]'))
    const fit = () => {
      const stripWidth = strip.clientWidth
      if (!stripWidth) return
      const style = getComputedStyle(strip)
      const size = Number.parseFloat(style.getPropertyValue('--control-size')) || 36
      const gap = Number.parseFloat(style.columnGap) || 0
      const entries = controls.map((button) => ({
        button,
        extra: button.querySelector<HTMLElement>('[data-control-copy]')?.getBoundingClientRect().width || 0,
        priority: Number(button.dataset.collapsePriority || 0),
      }))
      let width = controls.length * size + Math.max(0, controls.length - 1) * gap
      for (const entry of entries) if (entry.extra) width += entry.extra + 6
      const compact = new Set<HTMLButtonElement>()
      for (const entry of [...entries].sort((a, b) => a.priority - b.priority)) {
        if (width <= stripWidth - 1) break
        if (entry.extra) {
          compact.add(entry.button)
          width -= entry.extra + 6
        }
      }
      for (const { button } of entries) {
        const next = String(compact.has(button))
        if (button.dataset.compact !== next) button.dataset.compact = next
      }
    }
    fit()
    const observer = new ResizeObserver(fit)
    observer.observe(strip)
    for (const element of strip.querySelectorAll('[data-control-copy]')) observer.observe(element)
    return () => observer.disconnect()
  }, [models, layoutKey])
  return ref
}

const iconClass = 'composer-control-icon'

const panelClass = 'z-50 w-[min(calc(100vw-24px),340px)] rounded-2xl border bg-popover p-2 text-popover-foreground shadow-xl outline-none'

function RatioIcon({ value }: { value: string }) {
  if (value === 'auto') {
    return (
      <svg
        className={iconClass}
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
        data-ratio="auto"
      >
        <path d="M4 9V6a2 2 0 0 1 2-2h3M15 4h3a2 2 0 0 1 2 2v3M20 15v3a2 2 0 0 1-2 2h-3M9 20H6a2 2 0 0 1-2-2v-3" />
        <path d="M12 8.2 13.1 10.9 15.8 12 13.1 13.1 12 15.8 10.9 13.1 8.2 12 10.9 10.9Z" />
      </svg>
    )
  }
  const [a, b] = value.split(':').map(Number)
  const ratio = a > 0 && b > 0 ? a / b : 1
  const width = ratio >= 1 ? 20 : 20 * ratio
  const height = ratio >= 1 ? 20 / ratio : 20
  return (
    <svg className={iconClass} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true" data-ratio={value}>
      <rect x={(24 - width) / 2} y={(24 - height) / 2} width={width} height={height} rx="2" />
      {!a && <path d="m9 12 2 2 4-4" />}
    </svg>
  )
}

function ResolutionIcon({ value }: { value: string }) {
  const text = value === 'custom' ? '自定' : value.replace(/p$/i, '').toUpperCase().split(/[x×]/)[0]
  return (
    <svg className={iconClass} viewBox="0 0 24 24" fill="none" aria-hidden="true" data-resolution={value}>
      <rect x="1.5" y="4" width="21" height="16" rx="3" stroke="currentColor" strokeWidth="1.5" />
      <text
        x="12"
        y="12.5"
        textAnchor="middle"
        dominantBaseline="middle"
        fill="currentColor"
        fontFamily="system-ui, sans-serif"
        fontWeight="650"
        fontSize={text.length > 3 ? 6.5 : 8}
      >
        {text}
      </text>
    </svg>
  )
}

function DurationIcon({ value }: { value: string }) {
  return (
    <svg className={iconClass} viewBox="0 0 24 24" fill="none" aria-hidden="true" data-seconds={value}>
      <circle cx="12" cy="13.5" r="8.5" stroke="currentColor" strokeWidth="1.5" />
      <path d="M9 1.5h6M12 1.5V5m6 2 1.5-1.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      <text
        x="12"
        y="14"
        textAnchor="middle"
        dominantBaseline="middle"
        fill="currentColor"
        fontFamily="system-ui, sans-serif"
        fontWeight="650"
        fontSize="9"
      >
        {value}
      </text>
    </svg>
  )
}

function ValueIcon({ value, stacked = false }: { value: string; stacked?: boolean }) {
  return (
    <svg className={iconClass} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      {stacked && <path d="M6 2h13a3 3 0 0 1 3 3v13" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />}
      <rect x="2" y={stacked ? 6 : 3} width={stacked ? 16 : 20} height={stacked ? 16 : 18} rx="3" stroke="currentColor" strokeWidth="1.5" />
      <text
        x={stacked ? 10 : 12}
        y={stacked ? 14 : 12.5}
        textAnchor="middle"
        dominantBaseline="middle"
        fill="currentColor"
        fontFamily="system-ui, sans-serif"
        fontWeight="650"
        fontSize={value.length > 3 ? 6 : 8}
      >
        {value}
      </text>
    </svg>
  )
}

function modeLabel(mode: Mode) {
  if (mode.first_frame && mode.last_frame) return '首尾帧'
  if (mode.first_frame) return '首帧'
  if (mode.last_frame) return '尾帧'
  if (mode.requires_visual || mode.id === 'reference') return mode.label || '参考生成'
  return mode.label || '文本生成'
}

function ModeIcon({ mode }: { mode: Mode }) {
  if (mode.first_frame || mode.last_frame)
    return (
      <svg className={iconClass} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
        <rect x="2" y="4" width="20" height="16" rx="3" />
        {mode.first_frame && <path d="M6 7v10" strokeWidth="2.5" />}
        {mode.last_frame && <path d="M18 7v10" strokeWidth="2.5" />}
        <path d="m10 9 4 3-4 3" />
      </svg>
    )
  if (mode.requires_visual || mode.id === 'reference') return <Images className={iconClass} />
  return <Type className={iconClass} />
}

function CompactPicker({
  label,
  value,
  options,
  onChange,
  icon,
  optionIcon,
  priority,
  kind,
  children,
  keepOpenValue,
}: {
  label: string
  value: string
  options: PickerOption[]
  onChange: (value: string) => void
  icon: ReactNode
  optionIcon?: (value: string) => ReactNode
  priority: number
  kind?: string
  children?: ReactNode
  keepOpenValue?: string
}) {
  const [open, setOpen] = useState(false)
  const selected = options.find((option) => option.value === value) || options[0]
  const description = `${label}：${selected?.label || '请选择'}`
  return (
    <PopoverPrimitive.Root open={open} onOpenChange={setOpen}>
      <Tooltip>
        <TooltipTrigger asChild>
          <PopoverPrimitive.Trigger asChild>
            <button
              type="button"
              aria-label={label}
              aria-description={description}
              className="composer-control"
              data-composer-control={kind || label}
              data-collapse-priority={priority}
            >
              {icon}
              <span data-control-copy className="composer-control-copy" aria-hidden="true">
                <span className="composer-control-label">{selected?.label || '请选择'}</span>
                <ChevronDown className="size-3 shrink-0 opacity-50" />
              </span>
            </button>
          </PopoverPrimitive.Trigger>
        </TooltipTrigger>
        <TooltipContent side="top">{description}</TooltipContent>
      </Tooltip>
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content align="start" side="top" sideOffset={8} collisionPadding={12} className={panelClass} aria-label={label}>
          <div className="px-2.5 pb-2 pt-1 text-xs font-medium text-muted-foreground">{label}</div>
          <div className="max-h-[min(360px,60svh)] space-y-1 overflow-y-auto">
            {options.map((option) => (
              <button
                key={option.value}
                type="button"
                onClick={() => {
                  onChange(option.value)
                  setOpen(option.value === keepOpenValue)
                }}
                aria-pressed={option.value === value}
                className={cn(
                  'flex w-full items-center gap-3 rounded-xl px-2.5 py-2.5 text-left transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/30',
                  option.value === value && 'bg-muted',
                )}
              >
                {optionIcon && (
                  <span className="flex size-8 shrink-0 items-center justify-center text-muted-foreground">{optionIcon(option.value)}</span>
                )}
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2 text-sm font-medium">
                    <span className="break-words">{option.label}</span>
                    {option.badge && (
                      <span className="shrink-0 rounded-full bg-primary/10 px-1.5 py-0.5 text-[10px] text-primary">{option.badge}</span>
                    )}
                  </span>
                  {option.description && <span className="mt-0.5 block break-words text-xs text-muted-foreground">{option.description}</span>}
                </span>
                <Check className={cn('size-4 shrink-0 text-primary', option.value === value ? 'opacity-100' : 'opacity-0')} />
              </button>
            ))}
          </div>
          {children && <div className="mt-2 border-t p-2.5 pt-4">{children}</div>}
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  )
}

export function GenerationControls({ models, config, setConfig }: Props) {
  const stripRef = useControlFit(models, config)
  const model = models.find((item) => item.id === config.modelId) || models[0]
  const caps = model?.capabilities
  const mode = caps?.modes.find((item) => item.id === config.modeId) || caps?.modes[0]
  if (!model || !caps || !mode) return <div className="min-w-0 flex-1 truncate text-xs text-muted-foreground">请先在设置中配置生成模型。</div>
  const isImage = model.config_json?.media_type === 'image'
  const isUpscale = isVideoUpscaleModel(model)
  const { hasCustomUpscaleParams, stepsSchema, currentSteps, sharpCurveSchema, currentSharpCurve } = upscaleControls(model, config, isUpscale)
  const setParam = (key: string, value: unknown) => setConfig({ parameters: { ...(config.parameters || {}), [key]: value } })
  const { durationValues, audioDescription, audioLabel } = playbackOptions(caps, config)
  return (
    <TooltipProvider delayDuration={350}>
      <div ref={stripRef} className="composer-controls no-scrollbar" aria-label="生成参数">
        {renderModelPickers({ config, models, setConfig, isImage, model, isUpscale, caps, mode })}
        {renderDimensions(config, caps, setConfig)}
        {renderPlayback({ isImage, isUpscale, config, durationValues, setConfig, caps, audioDescription, audioLabel })}
        {renderImageOptions(isImage, config, caps, setConfig)}
        {renderExtraOptions({
          isImage,
          config,
          hasCustomUpscaleParams,
          caps,
          setConfig,
          isUpscale,
          stepsSchema,
          currentSteps,
          setParam,
          sharpCurveSchema,
          currentSharpCurve,
          model,
          audioDescription,
        })}
      </div>
    </TooltipProvider>
  )
}

type RenderExtraOptionsOptions = {
  isImage: boolean
  config: ChatConfig
  hasCustomUpscaleParams: boolean
  caps: Capabilities
  setConfig: (patch: Partial<ChatConfig>) => void
  isUpscale: boolean
  stepsSchema: { type?: string; enum?: unknown[]; default?: unknown; description?: string; minimum?: number; maximum?: number }
  currentSteps: string
  setParam: (key: string, value: unknown) => void
  sharpCurveSchema: { type?: string; enum?: unknown[]; default?: unknown; description?: string; minimum?: number; maximum?: number }
  currentSharpCurve: boolean
  model: GenerationModel
  audioDescription: string
}

function renderExtraOptions({
  isImage,
  config,
  hasCustomUpscaleParams,
  caps,
  setConfig,
  isUpscale,
  stepsSchema,
  currentSteps,
  setParam,
  sharpCurveSchema,
  currentSharpCurve,
  model,
  audioDescription,
}: RenderExtraOptionsOptions) {
  return (
    <PopoverPrimitive.Root>
      {renderOptionsButton(isImage, config, hasCustomUpscaleParams)}
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content
          align="end"
          side="top"
          sideOffset={8}
          collisionPadding={12}
          className={cn(panelClass, 'space-y-4 p-4')}
          aria-label="更多参数"
        >
          <p className="text-sm font-medium">更多参数</p>
          {isImage && caps.negative_prompt && (
            <label className="flex flex-col gap-2 text-xs text-muted-foreground">
              反向提示词
              <textarea
                aria-label="反向提示词"
                className="min-h-20 w-full resize-y rounded-xl border bg-background p-3 text-base text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring md:text-sm"
                placeholder="描述不希望出现的内容…"
                value={config.negativePrompt || ''}
                onChange={(event) => setConfig({ negativePrompt: event.target.value })}
              />
            </label>
          )}
          {renderUpscaleControls({ isUpscale, stepsSchema, currentSteps, setParam, sharpCurveSchema, currentSharpCurve })}
          <div className="flex items-center justify-between gap-3 rounded-xl bg-muted/40 p-3">
            <div>
              <p className="text-sm font-medium">Context IR</p>
              <p className="mt-1 text-xs leading-5 text-muted-foreground">
                {isUpscale
                  ? '超分默认关闭以直通原画保真；开启后先由视觉模型分析原视频再补充超分提示词。'
                  : '默认使用管理台配置的 LLM；关闭后直接提交原始提示词。'}
              </p>
            </div>
            <Switch
              aria-label="启用 Context IR"
              checked={config.contextIR !== false}
              onCheckedChange={(contextIR) => setConfig({ contextIR, apiModelId: undefined })}
            />
          </div>
          <div className="flex items-center justify-between gap-3 rounded-xl bg-muted/40 p-3">
            <div>
              <p className="text-sm font-medium">重新理解全部素材</p>
              <p className="mt-1 text-xs leading-5 text-muted-foreground">
                {config.contextIR === false
                  ? '关闭 Context IR 时不会执行素材理解。'
                  : '默认复用未变化素材的理解缓存；开启后忽略缓存并重新理解全部参考素材。'}
              </p>
            </div>
            <Switch
              aria-label="重新理解全部素材"
              disabled={config.contextIR === false}
              checked={Boolean(config.refreshMediaUnderstanding)}
              onCheckedChange={(refreshMediaUnderstanding) => setConfig({ refreshMediaUnderstanding })}
            />
          </div>
          {isUpscale && (
            <p className="text-xs leading-5 text-muted-foreground">
              {model.config_json?.auto_chunk
                ? `最长支持 ${model.config_json?.max_input_duration ?? 60} 秒视频；超过 ${model.config_json?.chunk_duration ?? 5} 秒自动重叠分片超分并羽化合并，完整保留原始音轨。`
                : `单段视频上限 ${model.config_json?.max_input_duration ?? 6} 秒；自动保持原视频时长与音轨（无音轨时自动补静音轨）。`}
            </p>
          )}
          {!isImage && !isUpscale && <p className="text-xs leading-5 text-muted-foreground">{audioDescription}</p>}
          <PopoverPrimitive.Close asChild>
            <button
              type="button"
              onClick={() => window.dispatchEvent(new CustomEvent('media-gateway:open-settings'))}
              className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-sm text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <Settings2 className="size-4" />
              打开模型设置
            </button>
          </PopoverPrimitive.Close>
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
  )
}

type RenderUpscaleControlsOptions = {
  isUpscale: boolean
  stepsSchema: { type?: string; enum?: unknown[]; default?: unknown; description?: string; minimum?: number; maximum?: number }
  currentSteps: string
  setParam: (key: string, value: unknown) => void
  sharpCurveSchema: { type?: string; enum?: unknown[]; default?: unknown; description?: string; minimum?: number; maximum?: number }
  currentSharpCurve: boolean
}

function renderUpscaleControls({
  isUpscale,
  stepsSchema,
  currentSteps,
  setParam,
  sharpCurveSchema,
  currentSharpCurve,
}: RenderUpscaleControlsOptions) {
  return (
    <>
      {isUpscale && stepsSchema && Array.isArray(stepsSchema.enum) && (
        <div className="space-y-2 rounded-xl bg-muted/40 p-3">
          <p className="text-sm font-medium">超分步数</p>
          <div className="grid grid-cols-2 gap-1.5">
            {stepsSchema.enum.map((option) => {
              const val = String(option)
              const active = currentSteps === val
              return (
                <button
                  key={val}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setParam('steps', val)}
                  className={cn(
                    'rounded-lg border px-2.5 py-2 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                    active ? 'border-primary bg-primary text-primary-foreground' : 'border-border bg-background text-foreground hover:bg-muted',
                  )}
                >
                  {val === '2' ? '2 步 · 原画保真' : val === '3' ? '3 步 · 写实精修' : `${val} 步`}
                </button>
              )
            })}
          </div>
          <p className="text-xs leading-5 text-muted-foreground">2 步最忠实原画风与文字；3 步适合写实画面增强纹理细节。</p>
        </div>
      )}
      {isUpscale && sharpCurveSchema && (
        <div className="flex items-center justify-between gap-3 rounded-xl bg-muted/40 p-3">
          <div>
            <p className="text-sm font-medium">高锐度分支</p>
            <p className="mt-1 text-xs leading-5 text-muted-foreground">写实场景更锐利；二次元或插画建议保持关闭以防画风漂移。</p>
          </div>
          <Switch aria-label="高锐度分支" checked={currentSharpCurve} onCheckedChange={(enabled) => setParam('sharp_curve', enabled)} />
        </div>
      )}
    </>
  )
}

function renderOptionsButton(isImage: boolean, config: ChatConfig, hasCustomUpscaleParams: boolean) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <PopoverPrimitive.Trigger asChild>
          <button
            type="button"
            data-active={String(
              Boolean(
                (isImage && config.negativePrompt) || (config.contextIR !== false && config.refreshMediaUnderstanding) || hasCustomUpscaleParams,
              ),
            )}
            className="composer-control"
            data-composer-control="more"
            aria-label="更多参数"
          >
            <Settings2 className={iconClass} />
          </button>
        </PopoverPrimitive.Trigger>
      </TooltipTrigger>
      <TooltipContent side="top">
        {config.contextIR !== false && config.refreshMediaUnderstanding
          ? '更多参数与模型设置 · 已开启重新理解全部素材'
          : hasCustomUpscaleParams
            ? '更多参数与模型设置 · 已调整超分参数'
            : '更多参数与模型设置'}
      </TooltipContent>
    </Tooltip>
  )
}

function renderImageOptions(isImage: boolean, config: ChatConfig, caps: Capabilities, setConfig: (patch: Partial<ChatConfig>) => void) {
  return (
    <>
      {isImage && (
        <>
          <CompactPicker
            label="图片数量"
            value={String(config.n || 1)}
            options={Array.from({ length: caps.n?.max || 1 }, (_, i) => ({ value: String(i + 1), label: `${i + 1} 张` }))}
            onChange={(value) => setConfig({ n: Number(value) })}
            icon={<ValueIcon value={String(config.n || 1)} stacked />}
            priority={6}
          />
          <CompactPicker
            label="输出格式"
            value={config.outputFormat || 'png'}
            options={(caps.output_formats || ['png']).map((value) => ({ value, label: value.toUpperCase() }))}
            onChange={(outputFormat) => setConfig({ outputFormat })}
            icon={<ValueIcon value={(config.outputFormat || 'png').toUpperCase()} />}
            priority={0}
          />
        </>
      )}
    </>
  )
}

type RenderPlaybackOptions = {
  isImage: boolean
  isUpscale: boolean
  config: ChatConfig
  durationValues: number[]
  setConfig: (patch: Partial<ChatConfig>) => void
  caps: Capabilities
  audioDescription: string
  audioLabel: string
}

function renderPlayback({ isImage, isUpscale, config, durationValues, setConfig, caps, audioDescription, audioLabel }: RenderPlaybackOptions) {
  return (
    <>
      {!isImage && !isUpscale && (
        <CompactPicker
          label="时长"
          value={String(config.duration)}
          options={durationValues.map((item) => ({ value: String(item), label: `${item}s` }))}
          onChange={(value) => setConfig({ duration: Number(value) })}
          icon={<DurationIcon value={String(config.duration)} />}
          optionIcon={(value) => <DurationIcon value={value} />}
          priority={6}
        />
      )}
      {!isImage && !isUpscale && (
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label={caps.audio.toggle ? '生成音频' : '固定音频'}
              aria-description={audioDescription}
              aria-disabled={!caps.audio.toggle}
              aria-pressed={config.audio}
              data-active={String(Boolean(config.audio && caps.audio.toggle))}
              onClick={() => caps.audio.toggle && setConfig({ audio: !config.audio })}
              className="composer-control"
              data-composer-control="audio"
              data-collapse-priority="0"
            >
              {(caps.audio.toggle ? config.audio : caps.audio.default) ? <AudioLines className={iconClass} /> : <VolumeX className={iconClass} />}
              <span data-control-copy className="composer-control-copy" aria-hidden="true">
                <span className="composer-control-label">{audioLabel}</span>
              </span>
            </button>
          </TooltipTrigger>
          <TooltipContent side="top">{audioDescription}</TooltipContent>
        </Tooltip>
      )}
    </>
  )
}

function renderDimensions(config: ChatConfig, caps: Capabilities, setConfig: (patch: Partial<ChatConfig>) => void) {
  return (
    <>
      <CompactPicker
        label="画面比例"
        value={config.ratio}
        options={caps.ratios.map((value) => ({
          value,
          label: value === 'auto' ? '自动' : value,
          description: value === 'auto' ? '优先保持参考图 / 视频原始比例；纯文本自动决定' : undefined,
        }))}
        onChange={(ratio) => setConfig({ ratio })}
        icon={<RatioIcon value={config.ratio} />}
        optionIcon={(value) => <RatioIcon value={value} />}
        priority={7}
      />
      <CompactPicker
        label="分辨率"
        value={config.resolution}
        options={caps.resolutions.map((value) => ({ value, label: value === 'custom' ? `自定义 ${config.width} × ${config.height}` : value }))}
        onChange={(resolution) => setConfig({ resolution })}
        icon={<ResolutionIcon value={config.resolution} />}
        optionIcon={(value) => <ResolutionIcon value={value} />}
        priority={4}
        keepOpenValue="custom"
      >
        {config.resolution === 'custom' && (
          <div className="grid grid-cols-2 gap-3">
            <NumberField label="宽度" value={config.width} {...caps.custom_dimensions} onChange={(width) => setConfig({ width })} />
            <NumberField label="高度" value={config.height} {...caps.custom_dimensions} onChange={(height) => setConfig({ height })} />
          </div>
        )}
      </CompactPicker>
    </>
  )
}

type RenderModelPickersOptions = {
  config: ChatConfig
  models: GenerationModel[]
  setConfig: (patch: Partial<ChatConfig>) => void
  isImage: boolean
  model: GenerationModel
  isUpscale: boolean
  caps: Capabilities
  mode: Mode
}

function renderModelPickers({ config, models, setConfig, isImage, model, isUpscale, caps, mode }: RenderModelPickersOptions) {
  return (
    <>
      <CompactPicker
        label="生成模型"
        value={config.modelId}
        options={models.map((item) => ({
          value: item.id,
          label: item.name,
          description: item.id,
          badge: isVideoUpscaleModel(item) ? '2K 超分' : item.context_ir_enabled ? 'Context IR' : '直连',
        }))}
        onChange={(modelId) => setConfig({ modelId })}
        icon={isImage ? <ImageIcon className={iconClass} /> : <Film className={iconClass} />}
        priority={9}
        kind="model"
      />
      {model.context_ir_enabled && (!isUpscale || config.contextIR !== false) && (
        <CompactPicker
          label="IR 使用的 LLM"
          value={config.irProviderId || ''}
          options={(model.ir_llms || []).map((p) => ({ value: p.id, label: p.name, description: p.model }))}
          onChange={(irProviderId) => setConfig({ irProviderId, apiModelId: undefined })}
          icon={<Cpu className={iconClass} />}
          priority={1}
          kind="provider"
        />
      )}
      {(!isUpscale || caps.modes.length > 1) && (
        <CompactPicker
          label="生成模式"
          value={mode.id}
          options={caps.modes.map((item) => ({ value: item.id, label: modeLabel(item), description: item.label }))}
          onChange={(modeId) => setConfig({ modeId })}
          icon={<ModeIcon mode={mode} />}
          optionIcon={(value) => <ModeIcon mode={caps.modes.find((m) => m.id === value)!} />}
          priority={2}
        />
      )}
    </>
  )
}

function playbackOptions(caps: Capabilities, config: ChatConfig) {
  const durationValues = Array.from(
    { length: Math.floor((caps.duration.max - caps.duration.min) / caps.duration.step) + 1 },
    (_, index) => caps.duration.min + index * caps.duration.step,
  )
  const audioLabel = caps.audio.toggle ? (config.audio ? '音频开' : '音频关') : '固定音频'
  const audioDescription = caps.audio.toggle
    ? `生成音频：${config.audio ? '开启' : '关闭'}`
    : `固定音频：${caps.audio.default ? '开启' : '关闭'}${caps.audio.description ? ` · ${caps.audio.description}` : ''}`
  return { durationValues, audioDescription, audioLabel }
}

function upscaleControls(model: GenerationModel, config: ChatConfig, isUpscale: boolean) {
  const schemaProps = model.config_json?.parameters_schema?.properties || {}
  const stepsSchema = schemaProps.steps
  const sharpCurveSchema = schemaProps.sharp_curve
  const currentSteps = String(config.parameters?.steps ?? stepsSchema?.default ?? '2')
  const currentSharpCurve = Boolean(config.parameters?.sharp_curve ?? sharpCurveSchema?.default ?? false)
  const hasCustomUpscaleParams = Boolean(
    isUpscale &&
    ((stepsSchema && currentSteps !== String(stepsSchema.default ?? '2')) ||
      (sharpCurveSchema && currentSharpCurve !== Boolean(sharpCurveSchema.default ?? false))),
  )
  return { hasCustomUpscaleParams, stepsSchema, currentSteps, sharpCurveSchema, currentSharpCurve }
}

function NumberField({
  label,
  value,
  min,
  max,
  step,
  onChange,
}: {
  label: string
  value: number
  min?: number
  max?: number
  step?: number
  onChange: (value: number) => void
}) {
  return (
    <label className="flex min-w-0 flex-col gap-2 text-xs text-muted-foreground">
      {label}
      <input
        aria-label={label}
        type="number"
        value={value}
        min={min}
        max={max}
        step={step}
        onChange={(event) => onChange(Number(event.target.value))}
        className="h-9 w-full min-w-0 rounded-lg border bg-background px-3 text-base text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring md:text-sm"
      />
    </label>
  )
}
