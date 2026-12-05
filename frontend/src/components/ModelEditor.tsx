import { AdminSelect } from '@/components/ui/admin-select'
import { useEffect, useMemo, useState } from 'react'
import { Check, Copy, Plus, Save, Search, Trash2, Upload, WandSparkles } from 'lucide-react'
import { Button } from './ui/button'
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from './ui/card'
import { Input } from './ui/input'
import { Label } from './ui/label'
import { Textarea } from './ui/textarea'
import { Switch } from './ui/switch'
import { Badge } from './ui/badge'
import { useConfirm } from './ui/confirm-dialog'

const fieldClass = 'h-10 w-full min-w-0 rounded-lg border bg-background px-3 text-base md:text-sm'
const videoFields = ['prompt', 'seed', 'duration', 'seconds', 'ratio', 'resolution', 'width', 'height', 'mode', 'media_state', 'filename_prefix', 'keyframe_role', 'ref_image_size', 'generate_audio', 'sampling_profile']
const imageFields = ['prompt', 'negative_prompt', 'seed', 'images', 'image_count', 'n', 'width', 'height', 'ratio', 'resolution', 'filename_prefix']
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
  return <label className="flex min-w-0 flex-col gap-2 text-sm"><span className="font-medium">{label}</span>{children}</label>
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
    if (node.class_type === 'SaveImage') add('filename_prefix', id, 'filename_prefix')
    if (node.class_type === 'KSampler') add('seed', id, 'seed')
    if (/Empty.*LatentImage/.test(node.class_type)) {
      for (const field of ['width', 'height', 'batch_size']) add(field === 'batch_size' ? 'n' : field, id, field)
    }
    if (node.class_type === 'CLIPTextEncode') add(/negative|反向|负面/i.test(node._meta?.title || '') ? 'negative_prompt' : 'prompt', id, 'text')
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

function JsonConfig({ value, rawText, onTextChange, onError }: any) {
  const text = rawText ?? serializeConfig(value)
  const updateText = (next: string) => {
    onTextChange(next)
    try { JSON.parse(next); onError('') } catch { /* Keep the editable text until it becomes valid JSON. */ }
  }
  return <Textarea aria-label="高级能力 JSON" rows={10} className="mt-3 font-mono text-xs" value={text} onChange={event => updateText(event.target.value)} onBlur={() => { try { JSON.parse(text); onError('') } catch { onError('高级配置不是有效 JSON') } }} />
}

export function ModelEditor({ data, value, setValue, save, remove, onDirtyChange, onNavigate, onRefresh }: any) {
  const { confirm, dialog: confirmDialog } = useConfirm()
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [bulkSaving, setBulkSaving] = useState(false)
  const [search, setSearch] = useState('')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [draftRevision, setDraftRevision] = useState(0)
  const initialDraft = useMemo(() => readDraft(value?.id || newDraftId), [])
  const [draftId, setDraftId] = useState(() => value?.id || newDraftId)
  const [draftSavedAt, setDraftSavedAt] = useState<string | undefined>(() => initialDraft?.savedAt)
  const [rawConfigText, setRawConfigText] = useState(() => initialDraft?.rawConfigText ?? serializeConfig(value?.config_json))
  const [draftError, setDraftError] = useState('')
  const [sourceModel, setSourceModel] = useState<any | null>(() => value ? clone(value) : null)
  const current = value
  const config = current?.config_json || {}
  const image = config.media_type === 'image'
  const instances = data.comfyuiInstances || []
  const workflows = current?.workflows || current?.workflows_json || []
  const drafts = useMemo(() => listDrafts(), [draftRevision])
  const draftsById = useMemo(() => new Map(drafts.map(entry => [entry.id, entry])), [drafts])
  const newDraft = draftsById.get(newDraftId)
  const serverIds = new Set(data.videoModels.map((model: any) => model.id))
  const localOnlyDrafts = drafts.filter(entry => entry.id !== newDraftId && entry.model?.id && !serverIds.has(entry.model.id))
  const modelRows = [
    ...data.videoModels.map((model: any) => ({ model, draftId: model.id, localOnly: false })),
    ...localOnlyDrafts.map(entry => ({ model: entry.model, draftId: entry.id, localOnly: true })),
  ].filter(({ model }) => {
    const query = search.trim().toLowerCase()
    return !query || String(model.name || '').toLowerCase().includes(query) || String(model.id || '').toLowerCase().includes(query)
  })
  const editingExisting = Boolean(sourceModel && data.videoModels.some((model: any) => model.id === sourceModel.id))
  const isDirty = Boolean(current && (draftSavedAt || (sourceModel ? JSON.stringify(current) !== JSON.stringify(sourceModel) : Boolean(current.id || current.name))))

  useEffect(() => {
    onDirtyChange?.(isDirty)
  }, [isDirty, onDirtyChange])

  useEffect(() => {
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      if (!isDirty) return
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => window.removeEventListener('beforeunload', onBeforeUnload)
  }, [isDirty])

  const confirmLeaveDirty = async (actionText: string) => {
    if (!isDirty) return true
    return confirm({
      title: '有未保存的模型修改',
      description: `当前模型有未保存修改，确定${actionText}吗？本地草稿仍会保留。`,
      confirmLabel: '继续切换',
    })
  }

  const selectModel = async (model: any) => {
    if (!(await confirmLeaveDirty('切换模型'))) return
    const draft = draftsById.get(model.id) || readDraft(model.id)
    const nextModel = draft?.model || model
    setDraftId(model.id)
    setSourceModel(clone(model))
    setValue(clone(nextModel))
    setDraftSavedAt(draft?.savedAt)
    setRawConfigText(draft?.rawConfigText ?? serializeConfig(nextModel.config_json))
    setDraftError('')
    setError('')
  }

  const selectDraft = async (id: string) => {
    if (!(await confirmLeaveDirty('切换到草稿'))) return
    const draft = draftsById.get(id) || readDraft(id)
    if (!draft?.model) return
    const sourceId = draft.sourceId || (id === newDraftId ? '' : draft.model.id)
    const source = sourceId ? data.videoModels.find((model: any) => model.id === sourceId) : undefined
    setDraftId(id)
    setSourceModel(source ? clone(source) : null)
    setValue(clone(draft.model))
    setDraftSavedAt(draft.savedAt)
    setRawConfigText(draft.rawConfigText ?? serializeConfig(draft.model.config_json))
    setDraftError('')
    setError('')
  }

  const selectNewModel = async () => {
    if (!(await confirmLeaveDirty('新建模型'))) return
    const draft = draftsById.get(newDraftId) || readDraft(newDraftId)
    const next = draft?.model || newModel(instances)
    setDraftId(newDraftId)
    setSourceModel(null)
    setValue(clone(next))
    setDraftSavedAt(draft?.savedAt)
    setRawConfigText(draft?.rawConfigText ?? serializeConfig(next.config_json))
    setDraftError('')
    setError('')
  }

  const update = (patch: any, draftText?: string) => {
    if (!current) return
    const next = { ...current, ...patch, ...(patch.workflows ? { workflows_json: patch.workflows } : {}) }
    const nextRawConfigText = draftText ?? (patch.config_json ? serializeConfig(next.config_json) : rawConfigText)
    setValue(next)
    setRawConfigText(nextRawConfigText)
    const result = saveDraft(draftId, next, sourceModel?.id, nextRawConfigText)
    setDraftRevision(rev => rev + 1)
    setDraftSavedAt(result.savedAt)
    setDraftError(result.error || '')
  }

  const updateAdvancedConfigText = (nextText: string) => {
    if (!current) return
    setRawConfigText(nextText)
    try {
      update({ config_json: JSON.parse(nextText) }, nextText)
      setError('')
    } catch {
      const result = saveDraft(draftId, current, sourceModel?.id, nextText)
      setDraftRevision(rev => rev + 1)
      setDraftSavedAt(result.savedAt)
      setDraftError(result.error || '')
    }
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
      if (!Object.keys(graph).length || Object.values<any>(graph).some(node => !node.class_type || !node.inputs)) throw new Error('请选择 ComfyUI 导出的 API JSON，而不是画布 JSON')
      const output = Object.keys(graph).find(key => ['SaveImage', 'SaveVideo', 'VHS_VideoCombine'].includes(graph[key].class_type))
      updateWorkflow(index, { api_json: JSON.stringify(graph, null, 2), input_bindings: infer(graph), output_node_id: output || workflows[index].output_node_id })
      setError('')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'JSON 无效')
    }
  }

  const submit = async () => {
    if (!current || saving) return
    if (!current.id?.trim() || !current.name?.trim()) { setError('请填写模型 ID 和显示名称'); return }
    if (editingExisting && current.id !== sourceModel.id) { setError('已保存模型的 ID 不能直接修改，请复制模型创建新的 ID'); return }
    if (!editingExisting && data.videoModels.some((model: any) => model.id === current.id)) { setError('模型 ID 已存在，请修改 ID 后再保存'); return }
    if (!current.comfyui_instance_id) { setError('请选择 ComfyUI 实例'); return }
    if (!config.guide_id) { setError('请选择模型指南'); return }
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
        setDraftRevision(rev => rev + 1)
        setDraftSavedAt(undefined)
        setDraftError('')
        setSourceModel(null)
        setValue(null)
      }
    } finally {
      setSaving(false)
    }
  }

  const clearDraft = () => {
    removeDraft(draftId)
    setDraftRevision(rev => rev + 1)
    setDraftSavedAt(undefined)
    setDraftError('')
    if (sourceModel) {
      setValue(clone(sourceModel))
      setRawConfigText(serializeConfig(sourceModel.config_json))
    } else {
      setValue(null)
      setRawConfigText(serializeConfig(undefined))
    }
    setError('')
  }

  const duplicate = async (model: any) => {
    if (!(await confirmLeaveDirty('切换到副本'))) return
    const usedIds = new Set([...data.videoModels.map((item: any) => item.id), ...drafts.map(entry => entry.id)])
    const baseId = String(model.id || 'model') + '-copy'
    let id = baseId
    let suffix = 2
    while (usedIds.has(id)) { id = baseId + '-' + suffix; suffix += 1 }
    const copy = clone(model)
    copy.id = id
    copy.name = String(model.name || model.id) + ' 副本'
    copy.enabled = false
    setDraftId(id)
    setSourceModel(null)
    setValue(copy)
    setRawConfigText(serializeConfig(copy.config_json))
    const result = saveDraft(id, copy, null, serializeConfig(copy.config_json))
    setDraftRevision(rev => rev + 1)
    setDraftSavedAt(result.savedAt)
    setDraftError(result.error || '')
    setError('')
  }

  const toggleSelected = (id: string) => setSelectedIds(currentIds => currentIds.includes(id) ? currentIds.filter(item => item !== id) : [...currentIds, id])

  const updateSelected = async (enabled: boolean) => {
    if (!selectedIds.length || bulkSaving) return
    setBulkSaving(true)
    let failures = 0
    const failedIds: string[] = []
    try {
      const targets = data.videoModels.filter((model: any) => selectedIds.includes(model.id))
      for (const model of targets) {
        const ok = await save('/admin/video-models', 'PATCH', { enabled }, model.id, { refresh: false })
        if (!ok) { failures += 1; failedIds.push(model.id) }
      }
      await onRefresh?.()
      setSelectedIds(failedIds)
      if (failures) setError(failures + ' 个模型更新失败，请检查保存提示')
      else setError('')
    } finally {
      setBulkSaving(false)
    }
  }

  return <><div className="grid min-w-0 gap-5 2xl:grid-cols-[280px_minmax(0,1fr)]">
    <Card className="h-fit min-w-0">
      <CardHeader className="space-y-3">
        <div className="flex items-center justify-between gap-3"><CardTitle>生成模型</CardTitle><Button variant="outline" size="icon" aria-label="新增模型" onClick={() => void selectNewModel()}><Plus className="size-4" /></Button></div>
        <CardDescription>图片与视频共用任务队列。工作流使用 ComfyUI 导出的 API JSON。</CardDescription>
        <div className="relative"><Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" /><Input aria-label="搜索生成模型" value={search} onChange={event => setSearch(event.target.value)} placeholder="搜索名称或模型 ID" className="pl-9" /></div>
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground"><span className="tabular-nums">已选 {selectedIds.length} 个</span><Button size="sm" variant="outline" disabled={!selectedIds.length || bulkSaving} onClick={() => void updateSelected(true)}>{bulkSaving ? '更新中…' : '批量启用'}</Button><Button size="sm" variant="outline" disabled={!selectedIds.length || bulkSaving} onClick={() => void updateSelected(false)}>批量停用</Button></div>
      </CardHeader>
      <CardContent className="grid min-w-0 gap-2 sm:grid-cols-2 2xl:grid-cols-1">
        {newDraft && <div className={'flex min-w-0 items-start gap-2 rounded-xl p-2 transition ' + (draftId === newDraftId ? 'bg-muted' : 'hover:bg-muted/60')}>
          <button type="button" onClick={() => void selectDraft(newDraftId)} className="flex min-w-0 flex-1 items-start gap-2 rounded-lg p-1 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><div className="min-w-0 flex-1"><p className="break-words text-sm font-medium">{newDraft.model.name || '新模型草稿'}</p><p className="mt-1 break-all text-xs text-muted-foreground">尚未保存到服务端</p><div className="mt-1 flex flex-wrap gap-1"><Badge variant="outline" className="text-[10px]">草稿 {formatDraftTime(newDraft.savedAt)}</Badge></div></div><Badge variant="secondary">{newDraft.model.config_json?.media_type === 'image' ? '图片' : '视频'}</Badge></button>
        </div>}
        {modelRows.length ? modelRows.map(({ model, draftId: rowDraftId, localOnly }) => {
          const draft = draftsById.get(rowDraftId)
          return <div key={rowDraftId} className={'flex min-w-0 items-start gap-1 rounded-xl p-1.5 transition ' + (current?.id === model.id && draftId === rowDraftId ? 'bg-muted' : 'hover:bg-muted/60')}>
            {localOnly ? <span className="size-9 shrink-0" aria-hidden="true" /> : <label className="inline-flex size-9 shrink-0 cursor-pointer items-center justify-center rounded-lg hover:bg-muted"><input type="checkbox" aria-label={'选择模型 ' + model.name} checked={selectedIds.includes(model.id)} onChange={() => toggleSelected(model.id)} className="size-4 accent-primary" /></label>}
            <button type="button" onClick={() => void (localOnly ? selectDraft(rowDraftId) : selectModel(model))} className="flex min-w-0 flex-1 items-start gap-2 rounded-lg p-1.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><div className="min-w-0 flex-1"><p className="break-words text-sm font-medium">{model.name}</p><p className="mt-1 break-all text-xs text-muted-foreground">{model.id}</p><div className="mt-1 flex flex-wrap gap-1">{draft && <Badge variant="outline" className="text-[10px]">草稿 {formatDraftTime(draft.savedAt)}</Badge>}{localOnly && <Badge variant="outline" className="text-[10px]">未保存</Badge>}{model.enabled === false && <Badge variant="secondary" className="text-[10px]">已停用</Badge>}</div></div><Badge variant="secondary">{model.config_json?.media_type === 'image' ? '图片' : '视频'}</Badge></button>
            <Button type="button" variant="ghost" size="icon" aria-label={'复制模型 ' + model.name} title="复制模型" onClick={() => void duplicate(model)}><Copy className="size-4" /></Button>
          </div>
        }) : !newDraft && <p className="px-2 py-6 text-sm text-muted-foreground">没有匹配的生成模型。</p>}
      </CardContent>
    </Card>

    <Card className="min-w-0"><CardHeader><div className="flex flex-wrap items-center justify-between gap-3"><div><CardTitle>{current ? '编辑生成模型' : '选择或新增模型'}</CardTitle><CardDescription>API JSON 定义执行方式，模型指南定义提示词规则。导入后检查建议绑定即可。</CardDescription></div>{draftSavedAt && <div className="flex items-center gap-2 text-xs text-muted-foreground tabular-nums"><Check className="size-3.5 text-success" />草稿已保存 {formatDraftTime(draftSavedAt)}</div>}</div></CardHeader><CardContent className="min-w-0">
      {current ? <fieldset disabled={saving} className="min-w-0 space-y-6">
        <div className="grid min-w-0 gap-4 sm:grid-cols-2"><Field label="模型 ID"><Input aria-label="模型 ID" value={current.id} onChange={event => update({ id: event.target.value })} /></Field><Field label="显示名称"><Input aria-label="显示名称" value={current.name} onChange={event => update({ name: event.target.value })} /></Field><Field label="媒体类型"><AdminSelect aria-label="媒体类型" className={fieldClass} value={image ? 'image' : 'video'} onChange={event => setConfig({ media_type: event.target.value, generation: event.target.value === 'image' ? imageGeneration : undefined })}><option value="image">图片</option><option value="video">视频</option></AdminSelect></Field><Field label="模型指南"><AdminSelect aria-label="模型指南" className={fieldClass} value={config.guide_id || ''} onChange={event => setConfig({ guide_id: event.target.value })}><option value="">选择模型指南</option>{(data.modelGuides || []).filter((guide: any) => guide.enabled).map((guide: any) => <option key={guide.id} value={guide.id}>{guide.name}</option>)}</AdminSelect></Field></div>
        <div className="min-w-0 space-y-2"><div className="flex items-center justify-between gap-2"><Label htmlFor="model-comfyui-instance">ComfyUI 实例</Label><Button type="button" variant="link" size="sm" onClick={() => onNavigate?.('instances')}>管理实例</Button></div><AdminSelect id="model-comfyui-instance" aria-label="ComfyUI 实例" value={current.comfyui_instance_id || ''} onChange={event => update({ comfyui_instance_id: event.target.value })}><option value="">选择 ComfyUI 实例</option>{instances.map((item: any) => <option key={item.id} value={item.id} disabled={!item.enabled && item.id !== current.comfyui_instance_id}>{item.name}{item.enabled ? '' : '（已停用）'}</option>)}</AdminSelect><p className="text-xs text-muted-foreground">地址与 Token 在实例中集中维护。工作流默认使用此实例。</p></div>
        <Field label="说明"><Textarea aria-label="模型说明" rows={2} value={current.description || ''} onChange={event => update({ description: event.target.value })} /></Field>
        <div className="rounded-xl bg-muted/40 p-4"><p className="font-medium">Context IR</p><p className="mt-1 text-xs leading-5 text-muted-foreground">所有图片和视频模型默认使用管理台已配置的 LLM 进行 Context IR。发送请求时可传 context_ir=false 关闭，此处只配置模型指南和工作流。</p></div>
        {image && <section className="space-y-4 rounded-xl border p-4"><h3 className="font-medium">图片能力</h3><div className="grid min-w-0 gap-4 sm:grid-cols-2"><Field label="生成模式"><div className="flex flex-wrap gap-3">{[['text', '文本生成'], ['reference', '参考图生成']].map(([mode, label]) => <label key={mode} className="flex items-center gap-2"><input type="checkbox" checked={(config.generation?.modes || ['text']).includes(mode)} onChange={event => { const modes = config.generation?.modes || ['text']; setGeneration({ modes: event.target.checked ? [...modes, mode] : modes.filter((item: string) => item !== mode) }) }} />{label}</label>)}</div></Field><Field label="最大参考图数量"><Input aria-label="最大参考图数量" type="number" min={0} max={16} value={config.generation?.max_images ?? 0} onChange={event => setGeneration({ max_images: Number(event.target.value) })} /></Field><Field label="分辨率档位（逗号分隔）"><Input aria-label="分辨率档位" value={(config.generation?.resolutions || ['1MP', 'custom']).join(', ')} onChange={event => { const resolutions = event.target.value.split(',').map(item => item.trim()).filter(Boolean); setGeneration({ resolutions, defaults: { ...config.generation?.defaults, resolution: resolutions[0] } }) }} /></Field><Field label="最小边长"><Input aria-label="最小边长" type="number" value={config.generation?.custom_dimensions?.min ?? 512} onChange={event => setGeneration({ custom_dimensions: { min: Number(event.target.value), max: config.generation?.custom_dimensions?.max || 4096, step: config.generation?.custom_dimensions?.step || 16 } })} /></Field><Field label="最大边长"><Input aria-label="最大边长" type="number" value={config.generation?.custom_dimensions?.max ?? 4096} onChange={event => setGeneration({ custom_dimensions: { ...config.generation?.custom_dimensions, max: Number(event.target.value) } })} /></Field><Field label="尺寸步长"><AdminSelect aria-label="尺寸步长" className={fieldClass} value={config.generation?.custom_dimensions?.step ?? 16} onChange={event => setGeneration({ custom_dimensions: { ...config.generation?.custom_dimensions, step: Number(event.target.value) } })}>{[8, 16, 32, 64].map(size => <option key={size} value={size}>{size} 像素</option>)}</AdminSelect></Field><Field label="反向提示词"><Switch aria-label="支持反向提示词" checked={Boolean(config.generation?.negative_prompt)} onCheckedChange={enabled => setGeneration({ negative_prompt: enabled })} /></Field><Field label="最多输出张数"><Input aria-label="最多输出张数" type="number" min={1} max={16} value={config.generation?.max_outputs ?? 4} onChange={event => setGeneration({ max_outputs: Number(event.target.value) })} /></Field></div></section>}
        <section className="min-w-0 space-y-4"><div className="flex flex-wrap items-center justify-between gap-3"><h3 className="font-medium">ComfyUI 工作流</h3><Button variant="outline" onClick={() => update({ workflows: [...workflows, { ...emptyWorkflow(), id: 'workflow-' + Date.now() }] })}><Plus className="size-4" />添加工作流</Button></div><p className="text-xs text-muted-foreground">直接导入 ComfyUI 导出的 API JSON。解析后从节点列表中确认输出节点和输入绑定。</p>
          {workflows.map((workflow: any, index: number) => { let graph: any = {}; try { graph = JSON.parse(workflow.api_json || '{}') } catch { /* show the editable JSON */ } const bindings = workflow.input_bindings || []; const fields = [...(image ? imageFields : videoFields), ...Object.keys(config.parameters_schema?.properties || {}).map(key => 'parameters.' + key)]; return <div key={index} className="min-w-0 space-y-4 rounded-xl border p-4"><div className="flex flex-wrap items-center justify-between gap-3"><h4 className="text-sm font-medium">{index + 1}. {workflow.name}</h4>{workflows.length > 1 && <Button size="sm" variant="ghost" onClick={() => update({ workflows: workflows.filter((_: any, itemIndex: number) => itemIndex !== index) })}>移除</Button>}</div><div className="grid min-w-0 gap-3 sm:grid-cols-2"><Field label="工作流 ID"><Input value={workflow.id} onChange={event => updateWorkflow(index, { id: event.target.value })} /></Field><Field label="工作流名称"><Input value={workflow.name} onChange={event => updateWorkflow(index, { name: event.target.value })} /></Field>{(workflows.length > 1 || workflow.comfyui_instance_id) && <Field label="执行实例"><AdminSelect aria-label={'执行实例 ' + (index + 1)} value={workflow.comfyui_instance_id || ''} onChange={event => updateWorkflow(index, { comfyui_instance_id: event.target.value || null })}><option value="">使用模型默认实例</option>{instances.map((item: any) => <option key={item.id} value={item.id} disabled={!item.enabled && item.id !== workflow.comfyui_instance_id}>{item.name}{item.enabled ? '' : '（已停用）'}</option>)}</AdminSelect></Field>}</div>
            <div className="flex flex-wrap items-center gap-2"><label className="inline-flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-sm hover:bg-muted"><Upload className="size-4" />导入 API JSON<input aria-label={'导入 API JSON ' + (index + 1)} type="file" accept=".json,application/json" className="sr-only" onChange={async event => { const file = event.target.files?.[0]; if (file) parse(index, await file.text()) }} /></label><Button variant="outline" size="sm" onClick={() => parse(index)}><WandSparkles className="size-4" />解析与建议绑定</Button><span className="text-xs text-muted-foreground">{Object.keys(graph).length} 个节点</span></div>
            <details className="min-w-0"><summary className="cursor-pointer text-sm text-muted-foreground">查看 / 粘贴 API JSON</summary><Textarea aria-label={'API JSON ' + (index + 1)} className="mt-3 min-w-0 max-w-full resize-y font-mono text-xs" style={{ overflowWrap: 'anywhere' }} rows={8} value={workflow.api_json || ''} onChange={event => updateWorkflow(index, { api_json: event.target.value })} /></details>
            <Field label="输出节点"><AdminSelect aria-label={'输出节点 ' + (index + 1)} className={fieldClass} value={workflow.output_node_id || ''} onChange={event => updateWorkflow(index, { output_node_id: event.target.value })}><option value="">选择保存产物的节点</option>{Object.entries<any>(graph).filter(([, node]) => /Save|Combine/.test(node.class_type)).map(([id, node]) => <option key={id} value={id}>{id} · {node._meta?.title || node.class_type}</option>)}</AdminSelect></Field>
            <div className="min-w-0 space-y-3"><div className="flex items-center justify-between"><h4 className="text-sm font-medium">输入绑定</h4><Button variant="ghost" size="sm" onClick={() => updateWorkflow(index, { input_bindings: [...bindings, { key: 'prompt', label: 'prompt', node_id: '', field: '' }] })}>添加绑定</Button></div>{bindings.map((binding: any, bindingIndex: number) => { const patch = (next: any) => updateWorkflow(index, { input_bindings: bindings.map((item: any, itemIndex: number) => bindingIndex === itemIndex ? { ...item, ...next } : item) }); return <div key={bindingIndex} className="grid min-w-0 grid-cols-[minmax(0,1fr)_auto] gap-2 rounded-lg bg-muted/30 p-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_minmax(0,1fr)_auto]"><AdminSelect aria-label={'统一字段 ' + (index + 1) + '-' + (bindingIndex + 1)} className={fieldClass} value={binding.key} onChange={event => patch({ key: event.target.value, label: event.target.value })}>{!fields.includes(binding.key) && <option>{binding.key}</option>}{fields.map(field => <option key={field}>{field}</option>)}</AdminSelect><AdminSelect aria-label={'节点 ' + (index + 1) + '-' + (bindingIndex + 1)} className={fieldClass} value={binding.node_id} onChange={event => patch({ node_id: event.target.value, field: Object.keys(graph[event.target.value]?.inputs || {})[0] || '' })}><option value="">选择节点</option>{Object.entries<any>(graph).map(([id, node]) => <option key={id} value={id}>{id} · {node._meta?.title || node.class_type}</option>)}</AdminSelect><AdminSelect aria-label={'节点输入 ' + (index + 1) + '-' + (bindingIndex + 1)} className={fieldClass} value={binding.field} onChange={event => patch({ field: event.target.value })}>{Object.keys(graph[binding.node_id]?.inputs || {}).map(field => <option key={field}>{field}</option>)}</AdminSelect><Button aria-label={'删除绑定 ' + (bindingIndex + 1)} variant="ghost" size="icon" onClick={() => updateWorkflow(index, { input_bindings: bindings.filter((_: any, itemIndex: number) => bindingIndex !== itemIndex) })}><Trash2 className="size-4" /></Button></div> })}</div>
          </div> })}
        </section>
        <details className="min-w-0"><summary className="cursor-pointer text-sm text-muted-foreground">高级能力配置</summary><JsonConfig value={config} rawText={rawConfigText} onTextChange={updateAdvancedConfigText} onError={setError} /></details>
        {(draftError || error) && <p role="alert" className="text-sm text-destructive">{draftError || error}</p>}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4"><label className="flex items-center gap-2 text-sm"><Switch aria-label="启用模型" checked={current.enabled !== false} onCheckedChange={enabled => update({ enabled })} />启用模型</label><div className="flex flex-wrap gap-2">{draftSavedAt && <Button type="button" variant="ghost" onClick={clearDraft}>清除草稿</Button>}{editingExisting && <Button type="button" variant="outline" onClick={() => void remove('/admin/video-models', sourceModel.id)}><Trash2 className="size-4" />删除</Button>}<Button type="button" disabled={saving} onClick={() => void submit()}><Save className="size-4" />{saving ? '保存中…' : '保存模型'}</Button></div></div>
      </fieldset> : <p className="py-12 text-center text-sm text-muted-foreground">从左侧选择模型，或新建一个模型开始配置。</p>}
    </CardContent></Card>
  </div>{confirmDialog}</>
}
