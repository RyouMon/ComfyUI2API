import { AdminSelect } from '@/components/ui/admin-select'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Switch } from '@/components/ui/switch'
import { currentStrategy, upscaleStrategies, withDefaultStrategy } from '@/lib/upscale'
import { Field, fieldClass } from './ModelField'

export function UpscaleDefaults({ config, setGeneration, setConfig }: {
  config: any
  setGeneration: (patch: any) => void
  setConfig: (patch: any) => void
}) {
  const resolutions: string[] = (config.generation?.resolutions || ['1080P', '2K']).filter((value: string) => value !== 'custom')
  const preferred = config.generation?.defaults?.resolution
  const resolution = resolutions.includes(preferred) ? preferred : resolutions[0]
  const strategies = upscaleStrategies(config)
  const strategy = currentStrategy(config)
  return (
    <div className="space-y-2">
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="默认输出分辨率">
          <AdminSelect aria-label="默认输出分辨率" className={fieldClass} value={resolution} disabled={!resolutions.length}
            onChange={(event) => setGeneration({ defaults: { ...config.generation?.defaults, resolution: event.target.value } })}>
            {resolutions.map((value) => <option key={value} value={value}>{value}</option>)}
          </AdminSelect>
        </Field>
        {strategies.length > 0 && (
          <Field label="默认处理方式">
            <AdminSelect aria-label="默认处理方式" className={fieldClass} value={strategy?.value || ''}
              onChange={(event) => setConfig(withDefaultStrategy(config, event.target.value))}>
              {!strategy && <option value="">自定义参数</option>}
              {strategies.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
            </AdminSelect>
            {strategy && <span className="text-xs text-muted-foreground">{strategy.description}</span>}
          </Field>
        )}
      </div>
      <p className="text-sm leading-6 text-muted-foreground">适用于本地视频和已生成的视频。提交前可以单独调整。</p>
    </div>
  )
}

export function UpscaleProcessing({ config, setConfig, contextIR }: { config: any; contextIR: boolean; setConfig: (patch: any) => void }) {
  return (
    <>
      <section className="space-y-4 border-t pt-5">
        <h3 className="font-semibold">长视频处理</h3>
        <label className="flex items-center justify-between gap-3 text-sm">
          <span>
            <span className="block font-medium">自动分段处理</span>
            <span className="mt-1 block text-xs leading-5 text-muted-foreground">将长视频拆成多段处理，再合并重叠部分，让画面自然衔接。</span>
          </span>
          <Switch
            aria-label="自动分段处理"
            checked={Boolean(config.auto_chunk)}
            onCheckedChange={(auto_chunk) =>
              setConfig({
                auto_chunk,
                ...(auto_chunk
                  ? {
                      chunk_duration: config.chunk_duration ?? 5,
                      chunk_overlap: config.chunk_overlap ?? 0.5,
                      max_input_duration: Math.max(Number(config.max_input_duration || 6), 60),
                    }
                  : {}),
              })
            }
          />
        </label>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="输入时长上限（秒）">
            <Input
              aria-label="输入时长上限"
              type="number"
              min={1}
              max={600}
              step={1}
              value={config.max_input_duration ?? (config.auto_chunk ? 60 : 6)}
              onChange={(event) => {
                const parsed = Math.max(1, Math.min(600, Number(event.target.value) || 60))
                setConfig({ max_input_duration: parsed })
              }}
            />
          </Field>
          {Boolean(config.auto_chunk) && (
            <>
              <Field label="每段时长（秒）">
                <Input
                  aria-label="每段时长"
                  type="number"
                  min={2}
                  max={15}
                  step={0.5}
                  value={config.chunk_duration ?? 5}
                  onChange={(event) => {
                    const parsed = Math.max(2, Math.min(15, Number(event.target.value) || 5))
                    const overlap = Math.min(Number(config.chunk_overlap ?? 0.5), Math.max(0, parsed / 2 - 0.1))
                    setConfig({ chunk_duration: parsed, chunk_overlap: Number(overlap.toFixed(2)) })
                  }}
                />
              </Field>
              <Field label="重叠时长（秒）">
                <Input
                  aria-label="重叠时长"
                  type="number"
                  min={0}
                  max={Math.max(0, Number(config.chunk_duration ?? 5) / 2 - 0.1)}
                  step={0.1}
                  value={config.chunk_overlap ?? 0.5}
                  onChange={(event) => {
                    const maxOv = Math.max(0, Number(config.chunk_duration ?? 5) / 2 - 0.1)
                    const raw = Number(event.target.value)
                    const parsed = Number.isFinite(raw) ? Math.max(0, Math.min(maxOv, raw)) : 0.5
                    setConfig({ chunk_overlap: Number(parsed.toFixed(2)) })
                  }}
                />
              </Field>
            </>
          )}
        </div>
      </section>
      <section className="space-y-4 border-t pt-5">
        <h3 className="font-semibold">音轨与提示词</h3>
        {renderVideoToggles(config, setConfig, contextIR)}
        <Field label="默认提示词（未填写要求时使用）">
          <Textarea
            aria-label="默认保真提示词"
            rows={3}
            value={config.default_prompt || ''}
            placeholder="<Video 1> is the exact reference video. Faithfully upscale..."
            onChange={(event) => setConfig({ default_prompt: event.target.value })}
          />
        </Field>
      </section>
    </>
  )
}

function renderVideoToggles(config: any, setConfig: (patch: any) => void, contextIR: boolean) {
  return (
    <div className="flex flex-col justify-center gap-3">
      <label className="flex items-center justify-between gap-3 text-sm">
        <span className="font-semibold">无音轨时添加静音音轨</span>
        <Switch
          aria-label="无音轨时添加静音音轨"
          checked={config.ensure_audio_track !== false}
          onCheckedChange={(ensure_audio_track) => setConfig({ ensure_audio_track })}
        />
      </label>
      {contextIR && <label className="flex items-center justify-between gap-3 text-sm">
        <span className="font-semibold">默认智能补充提示词</span>
        <Switch
          aria-label="默认智能补充提示词"
          checked={config.default_context_ir === true}
          onCheckedChange={(enabled) => setConfig({ default_context_ir: enabled })}
        />
      </label>}
    </div>
  )
}
