import { AdminSelect } from '@/components/ui/admin-select'
import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Check, Copy, Film, Image, Plus, ScanLine, Sparkles, Trash2, Upload, WandSparkles } from 'lucide-react'
import { Button } from './ui/button'
import { toast } from 'sonner'
import { Tabs, TabsContent, TabsList, TabsTrigger } from './ui/tabs'
import { EditButton, EditorHeader, EmptyList, MissingItem, SettingsHeading, SettingsSearch } from './SettingsLayout'
import type { EditorNavigation, Page, RemoveFunction, SaveFunction } from '@/lib/settings-route'
import { createId } from '@/lib/ids'
import { cn } from '@/lib/utils'
import { Input } from './ui/input'
import { Label } from './ui/label'
import { Textarea } from './ui/textarea'
import { Switch } from './ui/switch'
import { useConfirm } from './ui/confirm-dialog'

const fieldClass = 'h-10 w-full min-w-0 rounded-lg border bg-background px-3 text-base md:text-sm'
const videoFields = ['prompt', 'video_1', 'input_video', 'video_2', 'video_3', 'image_1', 'audio_1', 'seed', 'duration', 'seconds', 'ratio', 'resolution', 'width', 'height', 'mode', 'media_state', 'filename_prefix', 'keyframe_role', 'ref_image_size', 'generate_audio', 'sampling_profile']
const imageFields = ['prompt', 'negative_prompt', 'seed', 'images', 'image_count', 'n', 'width', 'height', 'ratio', 'resolution', 'filename_prefix']
const videoResolutionChoices = ['360P', '480P', '720P', '1080P', '2K', 'custom']
const defaultVideoResolutions = ['360P', '416P', '480P', '540P', '640P', '720P', '768P', '832P', '928P', '1024P', '1080P', 'custom']
const videoUpscaleGeneration = {
  modes: ['reference'],
  ratios: ['auto', '16:9', '9:16', '4:3', '3:4', '1:1', '2:3', '3:2', '21:9'],
  resolutions: ['1080P', '2K', 'custom'],
  duration: { min: 1, max: 6, step: 1 },
  max_images: 0,
  max_videos: 1,
  max_audios: 0,
  defaults: { mode: 'reference', ratio: 'auto', resolution: '2K', duration: 5 },
}
const imageGeneration = { modes: ['text'], ratios: ['auto', '1:1', '16:9', '9:16', '4:3', '3:4'], resolutions: ['1MP', 'custom'], max_images: 0, max_outputs: 4, negative_prompt: true, output_formats: ['png', 'jpeg', 'webp'], custom_dimensions: { min: 512, max: 4096, step: 16 }, defaults: { mode: 'text', ratio: '1:1', resolution: '1MP', output_format: 'png' } }
const draftPrefix = 'comfyui2api:model-draft:'
const newDraftId = '__new__'

type DraftRecord = { savedAt: string; model: any; sourceId?: string | null; rawConfigText?: string }
type DraftEntry = DraftRecord & { id: string }

function emptyWorkflow() {
  return { id: 'default', name: '默认工作流', api_json: '', input_bindings: [], comfyui_instance_id: null, output_node_id: '', enabled: true }
}

function newModel(instances: any[]) {
  const enabledInstances = instances.filter((item: any) => item.enabled)
  return { id: '', name: '', description: '', enabled: true, context_ir_enabled: true, ir_provider_ids: [], comfyui_instance_id: enabledInstances.length === 1 ? enabledInstances[0].id : '', config_json: { media_type: 'image', generation: imageGeneration }, workflows: [emptyWorkflow()] }
}

function Field({ label, children }: any) {
  return <div className="flex min-w-0 flex-col gap-2 text-sm"><span className="font-medium">{label}</span>{children}</div>
}

function infer(graph: any) {
  const result: any[] = []
  for (const [id, node] of Object.entries<any>(graph)) {
    for (const [field, key] of Object.entries<any>(node._meta?.comfyui2api || {})) {
      if (field in node.inputs) result.push({ key, label: key, node_id: id, field })
    }
  }
  if (result.length) return result
  const add = (key: string, node: string, field: string) => {
    if (graph[node]?.inputs && field in graph[node].inputs && !result.some(binding => binding.key === key)) result.push({ key, label: key, node_id: node, field })
  }
  if (graph['3']?.inputs?.keyframe_role !== undefined) {
    for (const [key, node, field] of [['prompt', '8', 'value'], ['seed', '60', 'noise_seed'], ['media_state', '2', 'media_state'], ['mode', '3', 'mode'], ['resolution', '3', 'resolution'], ['ratio', '3', 'aspect_ratio'], ['width', '3', 'width'], ['height', '3', 'height'], ['seconds', '3', 'seconds'], ['keyframe_role', '3', 'keyframe_role'], ['ref_image_size', '3', 'ref_image_size'], ['filename_prefix', '7', 'filename_prefix']]) add(key, node, field)
    return result
  }
  for (const [id, node] of Object.entries<any>(graph)) {
    if (node.class_type === 'SaveImage' || node.class_type === 'SaveVideo') add('filename_prefix', id, 'filename_prefix')
    if (node.class_type === 'LoadVideo') add('video_1', id, 'file')
    if (node.class_type === 'KSampler') add('seed', id, 'seed')
    if (node.class_type === 'RandomNoise') add('seed', id, 'noise_seed')
    if (/Empty.*LatentImage/.test(node.class_type)) {
      for (const field of ['width', 'height', 'batch_size']) add(field === 'batch_size' ? 'n' : field, id, field)
    }
    if (node.class_type === 'CLIPTextEncode') add(/negative|反向|负面/i.test(node._meta?.title || '') ? 'negative_prompt' : 'prompt', id, 'text')
    if (node.class_type === 'MiniMaxH3ReferenceToVideo') add('prompt', id, 'prompt')
    if (node.class_type === 'AILab_OpenH3_Regenerate_2K') {
      for (const field of ['steps', 'sharp_curve', 'strength']) add('parameters.' + field, id, field)
    }
    if (/MiniMaxH3ImageConditioning|TextEncodeQwenImage21/.test(node.class_type)) {
      for (const field of ['prompt', 'width', 'height', 'negative_prompt']) add(field, id, field)
      add('images', id, 'images.image_1')
    }
  }
  return result
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function draftKey(id: string) {
  return draftPrefix + encodeURIComponent(id || newDraftId)
}

function serializeConfig(value: any) {
  return JSON.stringify(value || {}, null, 2)
}

function readDraft(id: string): DraftRecord | null {
  if (typeof window === 'undefined') return null
  try {
    const raw = window.localStorage.getItem(draftKey(id))
    if (!raw) return null
    const value = JSON.parse(raw) as DraftRecord
    return value?.model ? value : null
  } catch {
    return null
  }
}

function listDrafts(): DraftEntry[] {
  if (typeof window === 'undefined') return []
  const drafts: DraftEntry[] = []
  try {
    for (let index = 0; index < window.localStorage.length; index += 1) {
      const key = window.localStorage.key(index)
      if (!key?.startsWith(draftPrefix)) continue
      let id = ''
      try { id = decodeURIComponent(key.slice(draftPrefix.length)) } catch { continue }
      const record = readDraft(id)
      if (record) drafts.push({ id, ...record })
    }
  } catch {
    return []
  }
  return drafts.sort((a, b) => b.savedAt.localeCompare(a.savedAt))
}

function sanitizeDraft(model: any) {
  const copy = clone(model)
  delete copy.comfyui_token
  copy.workflows = (copy.workflows || copy.workflows_json || []).map((workflow: any) => {
    const next = { ...workflow }
    delete next.comfyui_token
    return next
  })
  copy.workflows_json = copy.workflows
  return copy
}

function saveDraft(id: string, model: any, sourceId?: string | null, rawConfigText?: string): { savedAt?: string; error?: string } {
  if (typeof window === 'undefined') return {}
  const savedAt = new Date().toISOString()
  try {
    window.localStorage.setItem(draftKey(id), JSON.stringify({ savedAt, sourceId: sourceId || null, rawConfigText: rawConfigText ?? serializeConfig(model.config_json), model: sanitizeDraft(model) }))
    return { savedAt }
  } catch {
    return { error: '本地草稿保存失败，可能是浏览器存储空间不足。' }
  }
}

function removeDraft(id: string) {
  if (typeof window === 'undefined') return
  try { window.localStorage.removeItem(draftKey(id)) } catch { /* local storage can be unavailable */ }
}


function formatDraftTime(value?: string) {
  if (!value) return ''
  const timestamp = Date.parse(value)
  if (!Number.isFinite(timestamp)) return ''
  return new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }).format(timestamp)
}

type ModelProps = {
  data: { videoModels: any[]; modelPresets?: any[]; modelGuides: any[]; comfyuiInstances: any[] }
  navigation: EditorNavigation
  onNavigate: (page: Page) => void
  onRefresh: () => Promise<void>
  save: SaveFunction
  remove: RemoveFunction
}

function modelType(model: any) {
  if (model.config_json?.media_type === 'image') return '图片'
  return model.config_json?.role === 'video_upscale' ? '超分 2K' : '视频'
}

function ModelCheck({ label, checked, partial, disabled, onChange }: {
  label: string; checked: boolean; partial?: boolean; disabled: boolean; onChange: () => void
}) {
  return <label className="inline-flex size-10 shrink-0 cursor-pointer items-center justify-center rounded-lg hover:bg-muted">
    <input type="checkbox" ref={input => { if (input) input.indeterminate = Boolean(partial) }}
      aria-label={label} checked={checked} disabled={disabled} onChange={onChange} className="size-4 accent-primary" />
  </label>
}

export function ModelEditor(props: ModelProps) {
  const { data, navigation, save, onRefresh } = props
  const { editor, onOpen, onBack } = navigation
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('全部')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [bulkSaving, setBulkSaving] = useState(false)
  const [temporary, setTemporary] = useState<{ id: string; model: any; error: string }>()
  const drafts = useMemo(() => editor ? [] : listDrafts(), [editor, data.videoModels])
  const instances = data.comfyuiInstances || []

  if (editor) {
    const id = editor.id || newDraftId
    if (editor.mode === 'new' && !id.startsWith(newDraftId)) return <MissingItem onBack={onBack} />
    const draft = readDraft(id)
    const source = editor.mode === 'edit' ? data.videoModels.find(item => item.id === id) : undefined
    const fallback = temporary?.id === id ? temporary : undefined
    if ((editor.mode === 'edit' && !source) || (editor.mode === 'draft' && !draft && !fallback)) return <MissingItem onBack={onBack} />
    return <ModelForm key={editor.mode + ':' + id} {...props} draftId={id} sourceModel={source}
      initialDraft={draft} initialError={fallback?.error} initialModel={draft?.model || fallback?.model || source || newModel(instances)} />
  }

  const draftsById = new Map(drafts.map(entry => [entry.id, entry]))
  const serverIds = new Set(data.videoModels.map(model => model.id))
  const rows = [
    ...drafts.filter(entry => !serverIds.has(entry.id)).map(entry => ({ model: entry.model, id: entry.id, local: true })),
    ...data.videoModels.map(model => ({ model, id: model.id as string, local: false })),
  ]
  const query = search.trim().toLowerCase()
  const visible = rows.filter(({ model }) => (filter === '全部' || filter === modelType(model))
    && [model.name, model.id].join(' ').toLowerCase().includes(query))
  const selectable = visible.filter(row => !row.local).map(row => row.id)
  const selected = selectable.filter(id => selectedIds.includes(id))
  const allSelected = selectable.length > 0 && selected.length === selectable.length
  const reset = () => { setSearch(''); setFilter('全部'); setSelectedIds([]) }

  const createFrom = (model: any, baseId: string) => {
    const usedIds = new Set([...rows.map(row => row.model.id), ...drafts.map(entry => entry.model.id)])
    let id = baseId
    let suffix = 2
    while (usedIds.has(id)) { id = baseId + '-' + suffix; suffix += 1 }
    const next = { ...model, id }
    const key = newDraftId + createId()
    const result = saveDraft(key, next)
    setTemporary(result.error ? { id: key, model: next, error: result.error } : undefined)
    onOpen('draft', key)
  }

  const selectPresetModel = (preset: any) => {
    if (!preset?.model) return
    const baseId = String(preset.model.id || 'minimax-h3-upscale-2k')
    const next = clone(preset.model)
    const enabledInstances = instances.filter((item: any) => item.enabled)
    next.comfyui_instance_id = enabledInstances.length === 1 ? enabledInstances[0].id : (enabledInstances[0]?.id || '')
    const enabledGuides = (data.modelGuides || []).filter((guide: any) => guide.enabled)
    const preferredGuide = enabledGuides.find((guide: any) => guide.id === 'open-h3-regenerate-2k')
      || enabledGuides.find((guide: any) => guide.id === next.config_json?.guide_id)
      || enabledGuides.find((guide: any) => guide.id === 'minimax-h3')
      || enabledGuides[0]
    if (preferredGuide) next.config_json = { ...(next.config_json || {}), guide_id: preferredGuide.id }
    next.workflows_json = next.workflows
    createFrom(next, baseId)
  }

  const updateEnabled = async (ids: string[], enabled: boolean, bulk = false) => {
    if (!ids.length || bulkSaving) return
    setBulkSaving(true)
    const failed: string[] = []
    try {
      for (const id of ids) {
        const ok = await save('/admin/video-models', 'PATCH', { enabled }, id, { refresh: false, silent: bulk })
        if (!ok) { failed.push(id); continue }
        // A later draft restore must not silently reverse this status change.
        const draft = draftsById.get(id)
        if (draft) {
          const result = saveDraft(id, { ...draft.model, enabled }, id, draft.rawConfigText)
          if (result.error) toast.error('已更新模型状态，但未能同步本地草稿')
        }
      }
      if (bulk) {
        setSelectedIds(failed)
        if (failed.length) toast.error(failed.length + ' 个模型更新失败，已保留选中项')
        else toast.success('已' + (enabled ? '启用 ' : '停用 ') + ids.length + ' 个模型')
      }
      await onRefresh()
    } finally { setBulkSaving(false) }
  }

  const columns = 'grid grid-cols-[2.5rem_minmax(0,1fr)_auto] items-center sm:grid-cols-[2.5rem_minmax(0,1fr)_6.5rem_7rem_7.5rem] xl:grid-cols-[2.5rem_minmax(0,1.6fr)_7rem_minmax(0,1fr)_7.5rem_8rem]'
  return <div className="space-y-6">
    <SettingsHeading title="生成模型" description={data.videoModels.length + ' 个模型，已启用 ' + data.videoModels.filter(item => item.enabled).length + ' 个。图片与视频共用任务队列。'}>
      {(data.modelPresets || []).map(preset => <Button key={preset.preset_id} variant="outline" disabled={bulkSaving}
        title={preset.summary} onClick={() => selectPresetModel(preset)}><Sparkles />新增 2K 超分模型</Button>)}
      <Button disabled={bulkSaving} data-focus-key="new" onClick={() => onOpen('new', newDraftId + createId())}><Plus />新增模型</Button>
    </SettingsHeading>
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div role="group" aria-label="按媒体类型筛选" className="flex max-w-full items-center gap-0.5 rounded-lg bg-muted p-1">
          {['全部', '图片', '视频', '超分 2K'].map(type => <button key={type} type="button" aria-pressed={filter === type}
            className={cn('rounded-md px-3 py-2 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring', filter === type && 'bg-background text-foreground shadow-sm')}
            onClick={() => { setFilter(type); setSelectedIds([]) }}>{type}</button>)}
        </div>
        <SettingsSearch label="搜索名称或模型 ID" value={search} onChange={value => { setSearch(value); setSelectedIds([]) }} className="sm:max-w-[17rem]" />
      </div>
      <div className="divide-y rounded-xl border bg-card">
        <div className={cn(columns, 'sticky top-0 z-10 min-h-12 rounded-t-xl bg-card px-1 py-1 text-xs font-medium text-muted-foreground sm:px-3')}>
          <ModelCheck label="全选当前列表中的模型" checked={allSelected} partial={!allSelected && selected.length > 0}
            disabled={bulkSaving || !selectable.length} onChange={() => setSelectedIds(allSelected ? [] : selectable)} />
          {selected.length ? <div className="col-start-2 -col-end-1 flex flex-wrap items-center gap-2">
            <span role="status" className="mr-1 text-foreground">已选 {selected.length} 个</span>
            <Button type="button" size="sm" variant="outline" disabled={bulkSaving} onClick={() => void updateEnabled(selected, true, true)}>批量启用</Button>
            <Button type="button" size="sm" variant="outline" disabled={bulkSaving} onClick={() => void updateEnabled(selected, false, true)}>批量停用</Button>
          </div> : <>
            <span className="pl-2">模型名称 / ID</span>
            <span className="hidden sm:block">类型</span>
            <span className="hidden xl:block">默认实例</span>
            <span className="hidden sm:block">启用状态</span>
            <span className="pr-3 text-right">操作</span>
          </>}
        </div>
        {visible.map(({ model, id, local }) => {
          const draft = draftsById.get(id)
          const type = modelType(model)
          const Icon = type === '图片' ? Image : type === '视频' ? Film : ScanLine
          const name = model.name || '新模型草稿'
          const typeLabel = <span className="inline-flex items-center gap-1.5 text-muted-foreground"><Icon className="size-4" />{type}</span>
          const status = local ? <span className="text-xs text-warning">未发布</span> : <label className="inline-flex min-h-9 cursor-pointer items-center gap-2 text-xs">
            <Switch disabled={bulkSaving} aria-label={'启用 ' + name} checked={model.enabled !== false} onCheckedChange={enabled => void updateEnabled([id], enabled)} />
            <span className={model.enabled === false ? 'text-muted-foreground' : 'text-success'}>{model.enabled === false ? '已停用' : '已启用'}</span>
          </label>
          return <div key={id} className={cn(columns, 'px-1 py-3 text-sm last:rounded-b-xl hover:bg-muted/25 sm:px-3 sm:py-4', selected.includes(id) && 'bg-muted/50')}>
            {local ? <span /> : <ModelCheck label={'选择模型 ' + name} checked={selected.includes(id)} disabled={bulkSaving}
              onChange={() => setSelectedIds(selected.includes(id) ? selected.filter(item => item !== id) : [...selected, id])} />}
            <div className="min-w-0 space-y-1 pl-2 pr-3">
              <p className="font-medium [overflow-wrap:anywhere]">{name}</p>
              <p className="break-all text-xs leading-5 text-muted-foreground">{model.id || '尚未填写 ID'}</p>
              {draft && <p className="text-xs text-warning">草稿 · {formatDraftTime(draft.savedAt)}</p>}
            </div>
            <div className="col-start-2 row-start-2 flex items-center pl-2 text-xs sm:col-start-auto sm:row-start-auto sm:pl-0 sm:text-sm">{typeLabel}</div>
            <span className="hidden pr-4 text-sm text-muted-foreground [overflow-wrap:anywhere] xl:block">
              {instances.find(item => item.id === model.comfyui_instance_id)?.name || '未指定'}
            </span>
            <div className="col-start-3 row-start-2 justify-self-end pr-3 sm:col-start-auto sm:row-start-auto sm:justify-self-start sm:pr-0">{status}</div>
            <div className="col-start-3 row-start-1 flex items-center justify-end gap-1 pr-1 sm:col-start-auto sm:row-start-auto">
              <Button type="button" variant="ghost" size="icon" disabled={bulkSaving} aria-label={'复制模型 ' + name} title="复制为新模型"
                onClick={() => createFrom({ ...model, name: name + ' 副本', enabled: false }, (model.id || 'model') + '-copy')}><Copy /></Button>
              <EditButton id={id} name={name} disabled={bulkSaving} onClick={() => onOpen(local ? 'draft' : 'edit', id)} />
            </div>
          </div>
        })}
        {!visible.length && <EmptyList filtered={!!query || filter !== '全部'} onReset={reset}>还没有模型。新增模型后，可以导入 ComfyUI 导出的 API JSON。</EmptyList>}
      </div>
    </div>
  </div>
}

function parseConfig(text: string) {
  const config = JSON.parse(text)
  if (!config || typeof config !== 'object' || Array.isArray(config)) throw new Error('请填写 JSON 对象')
  for (const key of ['resolutions', 'modes']) {
    const list = config.generation?.[key]
    if (list != null && !Array.isArray(list)) throw new Error('generation.' + key + ' 需要填写数组')
  }
  return config
}

function ModelForm({ data, navigation, save, remove, onNavigate, draftId, sourceModel, initialModel, initialDraft, initialError }: ModelProps & {
  draftId: string; sourceModel?: any; initialModel: any; initialDraft: DraftRecord | null; initialError?: string
}) {
  const { confirm, dialog: confirmDialog } = useConfirm()
  const { onBack, onDone, onDirtyChange } = navigation
  const [current, setValue] = useState(initialModel)
  const tabs = useRef<HTMLDivElement>(null)
  const [tab, setTab] = useState(() => {
    if (initialDraft?.rawConfigText != null) {
      try { parseConfig(initialDraft.rawConfigText) } catch { return 'advanced' }
    }
    return 'basic'
  })
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [draftSavedAt, setDraftSavedAt] = useState(initialDraft?.savedAt)
  const [rawConfigText, setRawConfigText] = useState(() => initialDraft?.rawConfigText ?? serializeConfig(current.config_json))
  const [draftError, setDraftError] = useState(initialError || '')
  const editingExisting = Boolean(sourceModel)
  const config = current.config_json || {}
  const image = config.media_type === 'image'
  const isVideoUpscale = !image && config.role === 'video_upscale'
  const instances = data.comfyuiInstances || []
  const workflows = current.workflows || current.workflows_json || []
  const dirty = draftError ? true : draftSavedAt ? 'draft' : false
  useLayoutEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange])

  const storeDraft = (model: any, text: string) => {
    const result = saveDraft(draftId, model, sourceModel?.id, text)
    setDraftSavedAt(result.savedAt)
    setDraftError(result.error || '')
  }

  const update = (patch: any) => {
    const next = { ...current, ...patch, ...(patch.workflows ? { workflows_json: patch.workflows } : {}) }
    const text = patch.config_json ? serializeConfig(next.config_json) : rawConfigText
    setValue(next)
    setRawConfigText(text)
    storeDraft(next, text)
    setError('')
  }

  const updateAdvancedConfigText = (text: string) => {
    setRawConfigText(text)
    try {
      const next = { ...current, config_json: parseConfig(text) }
      setValue(next)
      storeDraft(next, text)
      setError('')
    } catch {
      storeDraft(current, text)
    }
  }

  const showSection = (next: string) => {
    tabs.current?.closest('[data-settings-scroll]')?.scrollTo({ top: 0 })
    setTab(next)
  }
  const changeTab = (next: string) => {
    if (next !== 'advanced') {
      try { parseConfig(rawConfigText) } catch {
        showSection('advanced')
        setError('高级能力配置格式有误，请修正 JSON 后再切换。')
        return
      }
    }
    setError('')
    showSection(next)
  }

  const setConfig = (patch: any) => update({ config_json: { ...config, ...patch } })
  const setGeneration = (patch: any) => setConfig({ generation: { ...config.generation, ...patch } })
  const updateWorkflow = (index: number, patch: any) => {
    const next = workflows.map((workflow: any, itemIndex: number) => itemIndex === index ? { ...workflow, ...patch } : workflow)
    update({ workflows: next, workflows_json: next })
  }

  const parse = (index: number, text?: string) => {
    try {
      const graph = JSON.parse(text ?? workflows[index].api_json)
      if (!Object.keys(graph).length || Object.values<any>(graph).some(node => !node.class_type || !node.inputs)) throw new Error('请选择 ComfyUI 导出的 API JSON。画布 JSON 无法用于执行工作流。')
      const output = Object.keys(graph).find(key => ['SaveImage', 'SaveVideo', 'VHS_VideoCombine'].includes(graph[key].class_type))
      updateWorkflow(index, { api_json: JSON.stringify(graph, null, 2), input_bindings: infer(graph), output_node_id: output || workflows[index].output_node_id })
      setError('')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'JSON 无效')
    }
  }

  const submit = async () => {
    if (saving) return
    const invalid = (message: string, section = 'basic') => { showSection(section); setError(message) }
    try { parseConfig(rawConfigText) } catch { return invalid('高级能力配置格式有误，请检查 JSON 和生成参数。', 'advanced') }
    if (!current.id?.trim() || !current.name?.trim()) return invalid('请填写模型 ID 和显示名称')
    if (editingExisting && current.id !== sourceModel.id) return invalid('已保存模型的 ID 不能直接修改，请复制模型创建新的 ID')
    if (!editingExisting && data.videoModels.some(model => model.id === current.id.trim())) return invalid('模型 ID 已存在，请修改 ID 后再保存')
    if (!current.comfyui_instance_id) return invalid('请选择 ComfyUI 实例')
    if (!config.guide_id) return invalid('请选择模型指南')
    if (workflows.some((workflow: any) => !workflow.api_json?.trim() && !workflow.path && !workflow.api_json_configured)) {
      return invalid('请为每个工作流导入或粘贴 ComfyUI 导出的 API JSON。', 'workflows')
    }
    setError('')
    setSaving(true)
    try {
      const payload = {
        ...current,
        context_ir_enabled: true,
        ir_use_all: true,
        workflows_json: workflows.map((workflow: any) => { const copy = { ...workflow }; if (!copy.comfyui_token) delete copy.comfyui_token; return copy }),
      }
      const ok = await save('/admin/video-models', editingExisting ? 'PATCH' : 'POST', payload, editingExisting ? sourceModel.id : undefined)
      if (ok) {
        removeDraft(draftId)
        onDone()
      }
    } finally { setSaving(false) }
  }

  const clearDraft = async () => {
    if (!(await confirm({
      title: '清除本地草稿？', description: editingExisting ? '恢复最近保存到服务的配置，当前修改将丢失。' : '此草稿尚未保存到服务，清除后无法恢复。',
      confirmLabel: '清除草稿', destructive: true,
    }))) return
    removeDraft(draftId)
    if (!sourceModel) { onDone(); return }
    setDraftSavedAt(undefined)
    setDraftError('')
    setValue(sourceModel)
    setRawConfigText(serializeConfig(sourceModel.config_json))
    setError('')
  }

  const deleteModel = async () => {
    if (!sourceModel) return
    setSaving(true)
    try {
      if (await remove('/admin/video-models', sourceModel.id, sourceModel.name)) {
        removeDraft(draftId)
        onDone()
      }
    } finally { setSaving(false) }
  }

  const status = draftSavedAt && <><Check className="size-3.5 text-success" />本地草稿 · {formatDraftTime(draftSavedAt)}</>
  return <><Tabs ref={tabs} value={tab} onValueChange={changeTab} className="gap-6">
    <EditorHeader title={editingExisting ? '编辑模型 · ' + sourceModel.name : '新增生成模型'}
      onBack={onBack} saving={saving} saveLabel="保存模型" onSave={() => void submit()} status={status}>
      <TabsList aria-label="模型配置" className="grid h-10 w-full grid-cols-4 sm:inline-flex sm:w-fit">
        <TabsTrigger className="px-1 sm:px-4" value="basic">基本信息</TabsTrigger>
        <TabsTrigger className="px-1 sm:px-4" value="capabilities">生成能力</TabsTrigger>
        <TabsTrigger className="px-1 sm:px-4" value="workflows">工作流</TabsTrigger>
        <TabsTrigger className="px-1 sm:px-4" value="advanced">高级配置</TabsTrigger>
      </TabsList>
      {(draftError || error) && <p role="alert" className="break-words text-sm text-destructive-soft">{error || draftError}</p>}
    </EditorHeader>
    <fieldset disabled={saving} className="min-w-0">
      <TabsContent value="basic" className="space-y-5">
        <div className="flex items-center justify-between gap-3">
          <h3 className="font-semibold">模型信息</h3>
          <label className="flex items-center gap-2 text-sm"><Switch aria-label="启用模型" checked={current.enabled !== false} onCheckedChange={enabled => update({ enabled })} />启用模型</label>
        </div>
        <div className="grid min-w-0 gap-5 sm:grid-cols-2">
          <Field label="模型 ID">
            <Input aria-label="模型 ID" readOnly={editingExisting} className="read-only:bg-muted/50 read-only:text-muted-foreground" value={current.id} onChange={event => update({ id: event.target.value })} />
            {editingExisting && <span className="text-xs text-muted-foreground">ID 固定。如需更换，请在列表中复制模型。</span>}
          </Field>
          <Field label="显示名称"><Input aria-label="显示名称" value={current.name} onChange={event => update({ name: event.target.value })} /></Field>
          <Field label="媒体类型"><AdminSelect aria-label="媒体类型" className={fieldClass} value={image ? 'image' : 'video'} onChange={event => setConfig({ media_type: event.target.value, generation: event.target.value === 'image' ? imageGeneration : undefined })}><option value="image">图片</option><option value="video">视频</option></AdminSelect></Field>
          <Field label="模型指南"><AdminSelect aria-label="模型指南" className={fieldClass} value={config.guide_id || ''} onChange={event => setConfig({ guide_id: event.target.value })}><option value="">选择模型指南</option>{(data.modelGuides || []).filter(guide => guide.enabled).map(guide => <option key={guide.id} value={guide.id}>{guide.name}</option>)}</AdminSelect></Field>
        </div>
        <div className="min-w-0 space-y-2"><div className="flex items-center justify-between gap-2"><Label htmlFor="model-comfyui-instance">ComfyUI 实例</Label><Button type="button" variant="link" size="sm" onClick={() => onNavigate?.('instances')}>管理实例</Button></div><AdminSelect id="model-comfyui-instance" aria-label="ComfyUI 实例" value={current.comfyui_instance_id || ''} onChange={event => update({ comfyui_instance_id: event.target.value })}><option value="">选择 ComfyUI 实例</option>{instances.map((item: any) => <option key={item.id} value={item.id} disabled={!item.enabled && item.id !== current.comfyui_instance_id}>{item.name}{item.enabled ? '' : '（已停用）'}</option>)}</AdminSelect><p className="text-xs text-muted-foreground">地址与 Token 在实例中集中维护。工作流默认使用此实例。</p></div>
        <Field label="说明"><Textarea aria-label="模型说明" rows={2} value={current.description || ''} onChange={event => update({ description: event.target.value })} /></Field>
        <p className="text-sm leading-6 text-muted-foreground">Context IR 使用已配置的 LLM 和模型指南处理提示词。请求时可传入 <code>context_ir=false</code> 关闭。</p>
        {(editingExisting || dirty) && <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-5">
          {editingExisting && <Button type="button" variant="outline" className="text-destructive-soft" onClick={() => void deleteModel()}><Trash2 />删除模型</Button>}
          {dirty && <Button type="button" variant="ghost" onClick={() => void clearDraft()}>清除草稿</Button>}
        </div>}
      </TabsContent>
      <TabsContent value="capabilities">
        {!image && <section className="space-y-5"><h3 className="font-semibold">视频能力</h3><div className="grid min-w-0 gap-4 sm:grid-cols-2">
          <Field label="模型用途"><AdminSelect aria-label="模型用途" className={fieldClass} value={isVideoUpscale ? 'video_upscale' : 'video_generation'} onChange={event => {
            const nextRole = event.target.value
            if (nextRole === 'video_upscale') {
              setConfig({
                role: 'video_upscale',
                default_context_ir: config.default_context_ir ?? false,
                auto_chunk: config.auto_chunk ?? true,
                chunk_duration: config.chunk_duration ?? 5,
                chunk_overlap: config.chunk_overlap ?? 0.5,
                max_input_duration: config.max_input_duration ?? 60,
                ensure_audio_track: config.ensure_audio_track ?? true,
                generation: config.generation?.resolutions?.includes('2K') ? config.generation : videoUpscaleGeneration,
              })
            } else {
              const nextConfig = { ...config, role: 'video_generation' }
              delete nextConfig.default_context_ir
              delete nextConfig.auto_chunk
              delete nextConfig.chunk_duration
              delete nextConfig.chunk_overlap
              delete nextConfig.max_input_duration
              delete nextConfig.ensure_audio_track
              update({ config_json: nextConfig })
            }
          }}><option value="video_generation">常规视频生成</option><option value="video_upscale">视频超分（2K）</option></AdminSelect></Field>
          <Field label="分辨率档位"><div className="flex flex-wrap gap-3 pt-1">{videoResolutionChoices.map(tier => {
            const activeList: string[] = Array.isArray(config.generation?.resolutions) && config.generation.resolutions.length
              ? config.generation.resolutions
              : (isVideoUpscale ? ['1080P', '2K', 'custom'] : defaultVideoResolutions)
            const checked = activeList.includes(tier)
            return <label key={tier} className="flex min-h-8 cursor-pointer items-center gap-1.5 text-sm"><input type="checkbox" className="size-4 accent-primary" checked={checked} onChange={event => {
              const nextResolutions = event.target.checked
                ? [...activeList, tier]
                : activeList.filter(item => item !== tier)
              if (!nextResolutions.length) return
              const currentDefault = config.generation?.defaults?.resolution
              const nextDefault = currentDefault && nextResolutions.includes(currentDefault) ? currentDefault : nextResolutions[0]
              setGeneration({ resolutions: nextResolutions, defaults: { ...(config.generation?.defaults || {}), resolution: nextDefault } })
            }} />{tier === 'custom' ? '自定义' : tier}</label>
          })}</div></Field>
          {isVideoUpscale && <>
            <Field label="最大输入总时长（秒）"><Input aria-label="最大输入总时长" type="number" min={1} max={600} step={1} value={config.max_input_duration ?? (config.auto_chunk !== false ? 60 : 6)} onChange={event => {
              const parsed = Math.max(1, Math.min(600, Number(event.target.value) || 60))
              setConfig({ max_input_duration: parsed })
            }} /></Field>
            <div className="flex flex-col justify-center gap-3">
              <label className="flex items-center justify-between gap-3 text-sm"><span className="font-semibold">超长视频自动重叠分片超分</span><Switch aria-label="超长视频自动重叠分片超分" checked={Boolean(config.auto_chunk)} onCheckedChange={auto_chunk => setConfig({ auto_chunk, ...(auto_chunk ? { chunk_duration: config.chunk_duration ?? 5, chunk_overlap: config.chunk_overlap ?? 0.5, max_input_duration: Math.max(Number(config.max_input_duration || 6), 60) } : {}) })} /></label>
              <label className="flex items-center justify-between gap-3 text-sm"><span className="font-semibold">无音轨视频自动补静音轨</span><Switch aria-label="无音轨视频自动补静音轨" checked={config.ensure_audio_track !== false} onCheckedChange={ensure_audio_track => setConfig({ ensure_audio_track })} /></label>
              <label className="flex items-center justify-between gap-3 text-sm"><span className="font-semibold">对话默认关闭 Context IR</span><Switch aria-label="对话默认关闭 Context IR" checked={config.default_context_ir === false} onCheckedChange={direct => setConfig({ default_context_ir: !direct })} /></label>
            </div>
            {Boolean(config.auto_chunk) && <>
              <Field label="单段窗口时长（秒，建议 5）"><Input aria-label="单段窗口时长" type="number" min={2} max={15} step={0.5} value={config.chunk_duration ?? 5} onChange={event => {
                const parsed = Math.max(2, Math.min(15, Number(event.target.value) || 5))
                const overlap = Math.min(Number(config.chunk_overlap ?? 0.5), Math.max(0, parsed / 2 - 0.1))
                setConfig({ chunk_duration: parsed, chunk_overlap: Number(overlap.toFixed(2)) })
              }} /></Field>
              <Field label="相邻分片重叠时长（秒，建议 0.5）"><Input aria-label="相邻分片重叠时长" type="number" min={0} max={Math.max(0, Number(config.chunk_duration ?? 5) / 2 - 0.1)} step={0.1} value={config.chunk_overlap ?? 0.5} onChange={event => {
                const maxOv = Math.max(0, Number(config.chunk_duration ?? 5) / 2 - 0.1)
                const raw = Number(event.target.value)
                const parsed = Number.isFinite(raw) ? Math.max(0, Math.min(maxOv, raw)) : 0.5
                setConfig({ chunk_overlap: Number(parsed.toFixed(2)) })
              }} /></Field>
            </>}
            <div className="sm:col-span-2"><Field label="默认保真提示词（用户留空或一键超分时自动使用）"><Textarea aria-label="默认保真提示词" rows={3} value={config.default_prompt || ''} placeholder="<Video 1> is the exact reference video. Faithfully upscale..." onChange={event => setConfig({ default_prompt: event.target.value })} /></Field></div>
          </>}
        </div></section>}
        {image && <section className="space-y-5"><h3 className="font-semibold">图片能力</h3><div className="grid min-w-0 gap-4 sm:grid-cols-2"><Field label="生成模式"><div className="flex flex-wrap gap-3">{[['text', '文本生成'], ['reference', '参考图生成']].map(([mode, label]) => <label key={mode} className="flex min-h-9 items-center gap-2"><input type="checkbox" className="size-4 accent-primary" checked={(config.generation?.modes || ['text']).includes(mode)} onChange={event => { const modes = config.generation?.modes || ['text']; setGeneration({ modes: event.target.checked ? [...modes, mode] : modes.filter((item: string) => item !== mode) }) }} />{label}</label>)}</div></Field><Field label="最大参考图数量"><Input aria-label="最大参考图数量" type="number" min={0} max={16} value={config.generation?.max_images ?? 0} onChange={event => setGeneration({ max_images: Number(event.target.value) })} /></Field><Field label="分辨率档位（逗号分隔）"><Input aria-label="分辨率档位" defaultValue={(config.generation?.resolutions || ['1MP', 'custom']).join(', ')} onChange={event => { const resolutions = event.target.value.split(/[,，]/).map(item => item.trim()).filter(Boolean); setGeneration({ resolutions, defaults: { ...config.generation?.defaults, resolution: resolutions[0] } }) }} /></Field><Field label="最小边长"><Input aria-label="最小边长" type="number" value={config.generation?.custom_dimensions?.min ?? 512} onChange={event => setGeneration({ custom_dimensions: { min: Number(event.target.value), max: config.generation?.custom_dimensions?.max || 4096, step: config.generation?.custom_dimensions?.step || 16 } })} /></Field><Field label="最大边长"><Input aria-label="最大边长" type="number" value={config.generation?.custom_dimensions?.max ?? 4096} onChange={event => setGeneration({ custom_dimensions: { ...config.generation?.custom_dimensions, max: Number(event.target.value) } })} /></Field><Field label="尺寸步长"><AdminSelect aria-label="尺寸步长" className={fieldClass} value={config.generation?.custom_dimensions?.step ?? 16} onChange={event => setGeneration({ custom_dimensions: { ...config.generation?.custom_dimensions, step: Number(event.target.value) } })}>{[8, 16, 32, 64].map(size => <option key={size} value={size}>{size} 像素</option>)}</AdminSelect></Field><Field label="反向提示词"><Switch aria-label="支持反向提示词" checked={Boolean(config.generation?.negative_prompt)} onCheckedChange={enabled => setGeneration({ negative_prompt: enabled })} /></Field><Field label="最多输出张数"><Input aria-label="最多输出张数" type="number" min={1} max={16} value={config.generation?.max_outputs ?? 4} onChange={event => setGeneration({ max_outputs: Number(event.target.value) })} /></Field></div></section>}
      </TabsContent>
      <TabsContent value="workflows">
        <section className="min-w-0 space-y-4"><div className="flex flex-wrap items-center justify-between gap-3"><h3 className="font-medium">ComfyUI 工作流</h3><Button variant="outline" onClick={() => update({ workflows: [...workflows, { ...emptyWorkflow(), id: 'workflow-' + Date.now() }] })}><Plus className="size-4" />添加工作流</Button></div><p className="text-xs text-muted-foreground">直接导入 ComfyUI 导出的 API JSON。解析后从节点列表中确认输出节点和输入绑定。</p>
          {tab === 'workflows' && workflows.map((workflow: any, index: number) => { let graph: any = {}; try { const nodes = JSON.parse(workflow.api_json || '{}'); if (nodes && typeof nodes === 'object' && Object.values(nodes).every(node => node && typeof node === 'object')) graph = nodes } catch { /* show the editable JSON */ } const bindings = workflow.input_bindings || []; const fields = [...(image ? imageFields : videoFields), ...Object.keys(config.parameters_schema?.properties || {}).map(key => 'parameters.' + key)]; return <div key={index} className="min-w-0 space-y-4 rounded-xl border p-4"><div className="flex flex-wrap items-center justify-between gap-3"><h4 className="min-w-0 break-all text-sm font-medium">{index + 1}. {workflow.name}</h4>{workflows.length > 1 && <Button size="sm" variant="ghost" onClick={() => update({ workflows: workflows.filter((_: any, itemIndex: number) => itemIndex !== index) })}>移除</Button>}</div><div className="grid min-w-0 gap-3 sm:grid-cols-2"><Field label="工作流 ID"><Input aria-label={'工作流 ID ' + (index + 1)} value={workflow.id} onChange={event => updateWorkflow(index, { id: event.target.value })} /></Field><Field label="工作流名称"><Input aria-label={'工作流名称 ' + (index + 1)} value={workflow.name} onChange={event => updateWorkflow(index, { name: event.target.value })} /></Field>{(workflows.length > 1 || workflow.comfyui_instance_id) && <Field label="执行实例"><AdminSelect aria-label={'执行实例 ' + (index + 1)} value={workflow.comfyui_instance_id || ''} onChange={event => updateWorkflow(index, { comfyui_instance_id: event.target.value || null })}><option value="">使用模型默认实例</option>{instances.map((item: any) => <option key={item.id} value={item.id} disabled={!item.enabled && item.id !== workflow.comfyui_instance_id}>{item.name}{item.enabled ? '' : '（已停用）'}</option>)}</AdminSelect></Field>}</div>
            <div className="flex flex-wrap items-center gap-2"><label className="inline-flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-sm hover:bg-muted focus-within:ring-2 focus-within:ring-ring"><Upload className="size-4" />导入 API JSON<input aria-label={'导入 API JSON ' + (index + 1)} type="file" accept=".json,application/json" className="sr-only" onChange={async event => { const file = event.target.files?.[0]; if (file) parse(index, await file.text()) }} /></label><Button variant="outline" size="sm" onClick={() => parse(index)}><WandSparkles className="size-4" />解析与建议绑定</Button><span className="text-xs text-muted-foreground">{Object.keys(graph).length} 个节点</span></div>
            <details className="min-w-0"><summary className="cursor-pointer text-sm text-muted-foreground">查看 / 粘贴 API JSON</summary><Textarea aria-label={'API JSON ' + (index + 1)} className="mt-3 min-w-0 max-w-full resize-y font-mono text-xs" style={{ overflowWrap: 'anywhere' }} rows={8} value={workflow.api_json || ''} onChange={event => updateWorkflow(index, { api_json: event.target.value })} /></details>
            <Field label="输出节点"><AdminSelect aria-label={'输出节点 ' + (index + 1)} className={fieldClass} value={workflow.output_node_id || ''} onChange={event => updateWorkflow(index, { output_node_id: event.target.value })}><option value="">选择保存产物的节点</option>{Object.entries<any>(graph).filter(([, node]) => /Save|Combine/.test(node.class_type)).map(([id, node]) => <option key={id} value={id}>{id} · {node._meta?.title || node.class_type}</option>)}</AdminSelect></Field>
            <div className="min-w-0 space-y-3"><div className="flex items-center justify-between"><h4 className="text-sm font-medium">输入绑定</h4><Button variant="ghost" size="sm" onClick={() => updateWorkflow(index, { input_bindings: [...bindings, { key: 'prompt', label: 'prompt', node_id: '', field: '' }] })}>添加绑定</Button></div>{bindings.map((binding: any, bindingIndex: number) => { const patch = (next: any) => updateWorkflow(index, { input_bindings: bindings.map((item: any, itemIndex: number) => bindingIndex === itemIndex ? { ...item, ...next } : item) }); return <div key={bindingIndex} className="grid min-w-0 grid-cols-1 gap-2 rounded-lg bg-muted/30 p-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_minmax(0,1fr)_auto]"><AdminSelect aria-label={'统一字段 ' + (index + 1) + '-' + (bindingIndex + 1)} className={fieldClass} value={binding.key} onChange={event => patch({ key: event.target.value, label: event.target.value })}>{!fields.includes(binding.key) && <option>{binding.key}</option>}{fields.map(field => <option key={field}>{field}</option>)}</AdminSelect><AdminSelect aria-label={'节点 ' + (index + 1) + '-' + (bindingIndex + 1)} className={fieldClass} value={binding.node_id} onChange={event => patch({ node_id: event.target.value, field: Object.keys(graph[event.target.value]?.inputs || {})[0] || '' })}><option value="">选择节点</option>{Object.entries<any>(graph).map(([id, node]) => <option key={id} value={id}>{id} · {node._meta?.title || node.class_type}</option>)}</AdminSelect><AdminSelect aria-label={'节点输入 ' + (index + 1) + '-' + (bindingIndex + 1)} className={fieldClass} value={binding.field} onChange={event => patch({ field: event.target.value })}>{Object.keys(graph[binding.node_id]?.inputs || {}).map(field => <option key={field}>{field}</option>)}</AdminSelect><Button aria-label={'删除绑定 ' + (bindingIndex + 1)} variant="ghost" size="icon" onClick={() => updateWorkflow(index, { input_bindings: bindings.filter((_: any, itemIndex: number) => bindingIndex !== itemIndex) })}><Trash2 className="size-4" /></Button></div> })}</div>
          </div> })}
        </section>
      </TabsContent>
      <TabsContent value="advanced" className="space-y-3">
        <h3 className="font-semibold">高级能力配置</h3>
        <p className="text-sm text-muted-foreground">直接编辑模型能力的 JSON。修改会同步到其他选项卡，保存模型后生效。</p>
        <Textarea aria-label="高级能力 JSON" rows={18} spellCheck={false} className="min-h-80 resize-y font-mono text-sm" value={rawConfigText} onChange={event => updateAdvancedConfigText(event.target.value)} />
        <Button variant="outline" type="button" onClick={() => {
          try { updateAdvancedConfigText(serializeConfig(parseConfig(rawConfigText))) }
          catch { setError('高级能力配置格式有误，请检查 JSON 和生成参数。') }
        }}>格式化 JSON</Button>
        {dirty && <Button type="button" variant="ghost" className="ml-2" onClick={() => void clearDraft()}>清除草稿</Button>}
      </TabsContent>
    </fieldset>
  </Tabs>{confirmDialog}</>
}
