import { useState } from 'react'
import { AdminSelect } from '@/components/ui/admin-select'
import { Input } from '@/components/ui/input'
import type { TelaPlan } from '@/lib/model-editor-config'
import { latentPresets, nativeChoices, nativeUpscalerName, upscalerScale, type NativeCard, type TelaChoice } from '@/lib/tela-upscale'
import { Field } from './ModelField'

type Props = {
  plan: TelaPlan
  cards?: NativeCard[]
  loaded: boolean
  h3: boolean
  onChange: (plan: TelaPlan) => void
}

export function TelaUpscaleSettings({ plan, cards, loaded, h3, onChange }: Props) {
  const choices = nativeChoices(plan)
  const change = (patch: Partial<TelaPlan>) => {
    const next = { ...plan, ...patch }
    if (!nativeChoices(next).some((item) => item.value === next.default_upscale)) next.default_upscale = 'off'
    onChange(next)
  }
  const unsupported = loaded && !cards
  const id = plan.upscaler?.split(':')[0] || ''
  return (
    <section className="min-w-0 space-y-4 border-t pt-5" aria-labelledby="native-upscale-title">
      <div className="space-y-1">
        <h3 id="native-upscale-title" className="font-semibold">Tela 原生超分</h3>
        <p className="text-sm leading-6 text-muted-foreground">
          Upscaler 在视频生成后放大画面，也能单独处理已有视频。Latent Upscaler 在 H3 采样过程中放大，两者单次只能选一个。
        </p>
      </div>
      {unsupported && <p role="status" className="text-sm text-muted-foreground">当前网关尚未接入 Tela 原生超分。已保留原生成设置。</p>}
      <fieldset disabled={!cards} className="grid min-w-0 gap-4 disabled:opacity-60 md:grid-cols-2">
        <Field label="Upscaler · 像素超分">
          <AdminSelect aria-label="Upscaler" disabled={!cards} value={id} onChange={(event) => {
            const value = event.target.value
            change({ upscaler: value ? value + ':' + upscalerScale(value) : undefined })
          }}>
            <option value="">不启用</option>
            {cards?.map((card) => <option key={card.id} value={card.id}>{nativeUpscalerName(card.id)}</option>)}
          </AdminSelect>
          {id ? <span className="break-all text-xs text-muted-foreground">{id}</span> : (
            <span className="text-xs text-muted-foreground">{cards?.length === 0 ? '当前服务未返回视频超分权重。' : '从 Tela 的模型目录中选择 RelayVSR 或 SeedVR2。'}</span>
          )}
        </Field>
        {(h3 || plan.latent_upscaler) && (
          <LatentUpscaler plan={plan} h3={h3} disabled={!cards}
            onChange={(latent_upscaler) => change({ latent_upscaler })} />
        )}
        {choices.length > 1 && (
          <Field label="生成时默认超分">
            <AdminSelect aria-label="生成时默认超分" value={plan.default_upscale || 'off'} disabled={!cards}
              onChange={(event) => change({ default_upscale: event.target.value as TelaChoice })}>
              {choices.map((choice) => <option key={choice.value} value={choice.value}>{choice.label}</option>)}
            </AdminSelect>
            <span className="text-xs text-muted-foreground">可在对话中为单次生成调整。</span>
          </Field>
        )}
      </fieldset>
    </section>
  )
}

function LatentUpscaler({ plan, h3, disabled, onChange }: {
  plan: TelaPlan
  h3: boolean
  disabled: boolean
  onChange: (spec?: string) => void
}) {
  const [editing, setEditing] = useState(false)
  const presets = h3 ? latentPresets(plan.sampling_profiles) : []
  const spec = plan.latent_upscaler || ''
  const custom = editing || Boolean(spec && !presets.some((option) => option.value === spec))
  return (
    <Field label="Latent Upscaler · 潜空间超分">
      <AdminSelect aria-label="Latent Upscaler" disabled={disabled} value={custom ? 'custom' : spec}
        onChange={(event) => {
          const value = event.target.value
          setEditing(value === 'custom')
          if (value !== 'custom') onChange(value || undefined)
        }}>
        <option value="">不启用</option>
        {presets.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
        <option value="custom">自定义权重与参数</option>
      </AdminSelect>
      {custom ? (
        <>
          <Input aria-label="自定义 Latent Upscaler" spellCheck={false} value={spec}
            onChange={(event) => { setEditing(true); onChange(event.target.value.trim() || undefined) }}
            placeholder="文件名.safetensors:x2" />
          <span className="text-xs leading-5 text-muted-foreground">
            填写 latent_upscale_models 下的文件名和参数。分段步数之和须与每个采样方案的步数一致。
          </span>
        </>
      ) : (
        <span className="break-all text-xs leading-5 text-muted-foreground">
          {spec || 'H3 预设需在 Tela 服务端安装对应的潜空间权重。'}
        </span>
      )}
    </Field>
  )
}
