import { useEffect, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import { AdminSelect } from '@/components/ui/admin-select'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { api } from '@/lib/api'
import { TelaUpscaleSettings } from './TelaUpscaleSettings'
import type { NativeCard } from '@/lib/tela-upscale'
import type { TelaPlan } from '@/lib/model-editor-config'

const modesById: Record<string, string> = { text: '文本生成', first: '首帧', last: '尾帧', first_last: '首尾帧', reference: '参考素材' }
const allModes = Object.keys(modesById)

export function VideoModes({ modes = allModes, onChange }: { modes?: string[]; onChange: (modes: string[]) => void }) {
  return (
    <fieldset>
      <legend className="text-sm font-medium">生成模式</legend>
      <div className="flex flex-wrap gap-x-5">
        {allModes.map((mode) => (
          <label key={mode} className="flex min-h-10 items-center gap-2 text-sm">
            <input type="checkbox" className="size-4 accent-primary" checked={modes.includes(mode)}
              disabled={modes.length === 1 && modes[0] === mode}
              onChange={(e) => onChange(e.target.checked ? [...modes, mode] : modes.filter((id) => id !== mode))} />
            {modesById[mode]}
          </label>
        ))}
      </div>
    </fieldset>
  )
}

type Card = NativeCard
type Props = { plan: TelaPlan; image: boolean; modes?: string[]; onChange: (plan: TelaPlan) => void }

function useCatalog(id: string, image: boolean) {
  const [version, setVersion] = useState(0)
  const [catalog, setCatalog] = useState<{ models?: string[]; h3Models?: string[]; upscalers?: NativeCard[]; error?: string }>({})
  useEffect(() => {
    let active = true
    setCatalog({})
    api('/admin/generation-backends/' + encodeURIComponent(id) + '/health')
      .then((health) => {
        if (!health.ok) throw new Error(health.message)
        const cards: Card[] = health.models || []
        const models = cards.filter((c) => c.capabilities[image ? 'image' : 'video']).map((c) => c.id)
        const h3Models = cards.filter((item) => item.family === 'h3').map((item) => item.id)
        const upscalers = health.upscalers?.filter((item: NativeCard) => item.capabilities.video)
        if (active) setCatalog({ models, h3Models, upscalers })
      })
      .catch((error) => { if (active) setCatalog({ error: error.message || '无法读取 Tela 权重' }) })
    return () => { active = false }
  }, [id, image, version])
  return { ...catalog, refresh: () => setVersion((n) => n + 1) }
}

function Weight({ label, value, models, onChange, optional }: {
  label: string; value: string; models?: string[]; onChange: (id: string) => void; optional?: boolean
}) {
  const placeholder = optional ? '使用默认权重' : '请选择 Tela 权重'
  return (
    <div className="min-w-0 space-y-2">
      <Label>{label}</Label>
      {models?.length ? (
        <AdminSelect aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">{placeholder}</option>
          {models.map((id) => <option key={id} value={id}>{id}</option>)}
        </AdminSelect>
      ) : (
        <Input aria-label={label} value={value} placeholder={optional ? placeholder : '输入 /v1/models 中的模型 ID'}
          onChange={(e) => onChange(e.target.value)} />
      )}
      {value && models?.length ? <p className="break-all text-xs text-muted-foreground sm:hidden">{value}</p> : null}
      {value && models && !models.includes(value) && (
        <p role="alert" className="text-xs text-destructive-soft">当前目录中未找到该权重，请核对实例和媒体类型。</p>
      )}
    </div>
  )
}

function Sampling({ plan, image, onChange }: Props) {
  const key = plan.default_sampling_profile
  const options = plan.sampling_profiles[key]
  const patch = (values: Partial<typeof options>) => onChange({
    ...plan, sampling_profiles: { ...plan.sampling_profiles, [key]: { ...options, ...values } },
  })
  return (
    <section className="space-y-4 border-t pt-5">
      <h3 className="font-semibold">采样参数</h3>
      <p className="text-sm text-muted-foreground">留空时使用 Tela 服务的默认参数。</p>
      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        {Object.keys(plan.sampling_profiles).length > 1 && (
          <div className="space-y-2">
            <Label htmlFor="tela-profile">默认采样方案</Label>
            <AdminSelect id="tela-profile" value={key} onChange={(e) => onChange({ ...plan, default_sampling_profile: e.target.value })}>
              {Object.keys(plan.sampling_profiles).map((id) => <option key={id} value={id}>{id}</option>)}
            </AdminSelect>
          </div>
        )}
        {(['steps', 'cfg'] as const).map((field) => (
          <div key={field} className="space-y-2">
            <Label htmlFor={'tela-' + field}>{field === 'steps' ? '采样步数' : '引导系数 CFG'}</Label>
            <Input id={'tela-' + field} type="number" placeholder="服务默认值" value={options[field] ?? ''}
              min={field === 'steps' ? 1 : 0} max={field === 'steps' ? 200 : 100} step={field === 'steps' ? 1 : 0.1}
              onChange={(e) => patch({ [field]: e.target.value ? Number(e.target.value) : undefined })} />
          </div>
        ))}
        {!image && (
          <div className="space-y-2">
            <Label htmlFor="tela-audio">音频</Label>
            <AdminSelect id="tela-audio" value={options.audio || ''} onChange={(e) => patch({ audio: (e.target.value || undefined) as typeof options.audio })}>
              <option value="">服务默认值</option>
              <option value="none">静音</option>
              <option value="generate">生成音频</option>
            </AdminSelect>
          </div>
        )}
        {!image && (
          <div className="space-y-2 sm:col-span-2">
            <Label htmlFor="tela-negative">视频负面提示词</Label>
            <Textarea id="tela-negative" rows={2} maxLength={4096} value={options.prompt_neg ?? ''}
              placeholder="例如 blurry, flicker, compression artifacts"
              onChange={(event) => patch({ prompt_neg: event.target.value || undefined })} />
            <p className="text-xs text-muted-foreground">H3 视频的 CFG 大于 1 时需要填写。此设置仅用于当前采样方案。</p>
          </div>
        )}
      </div>
    </section>
  )
}

export function TelaPlanEditor(props: Props) {
  const { plan, image, modes = image ? ['text'] : allModes, onChange } = props
  const { models, h3Models, upscalers, error, refresh } = useCatalog(plan.backend_id, image)
  function override(mode: string, id: string) {
    const mode_models = { ...plan.mode_models }
    if (id) mode_models[mode] = id
    else delete mode_models[mode]
    onChange({ ...plan, mode_models })
  }
  return (
    <div className="min-w-0 space-y-5">
      <div className="flex items-center justify-between gap-3">
        <h3 className="font-semibold">Tela 权重</h3>
        <Button type="button" variant="outline" size="sm" onClick={refresh} disabled={!models && !error}>
          <RefreshCw />刷新目录
        </Button>
      </div>
      <p className="text-sm text-muted-foreground" role="status">
        {error || (models ? '发现 ' + models.length + ' 个可用权重。每次请求都会指定所选权重。' : '正在读取模型目录…')}
      </p>
      <Weight label="默认权重" value={plan.upstream_model} models={models} onChange={(id) => onChange({ ...plan, upstream_model: id })} />
      {modes.filter((id) => id !== 'text' || plan.mode_models.text).map((id) => (
        <Weight key={id} label={modesById[id] + '权重'} value={plan.mode_models[id] || ''} models={models}
          onChange={(weight) => override(id, weight)} optional />
      ))}
      {!image && <TelaUpscaleSettings plan={plan} cards={upscalers} loaded={Boolean(models)}
        h3={Boolean(h3Models?.includes(plan.upstream_model))} onChange={onChange} />}
      <Sampling {...props} />
    </div>
  )
}
