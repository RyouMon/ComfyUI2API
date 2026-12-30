import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { FolderOpen, Loader2, Plus, Trash2, Upload } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '@/lib/api'
import type { EditorNavigation, RemoveFunction, SaveFunction } from '@/lib/settings-route'
import { importSkill, newSkill, skillMetadata, type Skill } from '@/lib/skill-package'
import { EditorHeader, MissingItem, SettingsList, SettingsRow } from '@/components/layout/SettingsLayout'
import { SkillEditor } from './SkillEditor'
import { AdminSelect } from '@/components/ui/admin-select'
import { Button } from '@/components/ui/button'
import { ConfirmOptions, useConfirm } from '@/components/ui/confirm-dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'

type Guide = { id: string; name: string; description: string; system_prompt: string; skills_json: Skill[]; enabled: boolean }

type Props = { items: Guide[]; navigation: EditorNavigation; save: SaveFunction; remove: RemoveFunction }

const endpoint = '/admin/model-guides'

const blankGuide = (): Guide => ({ id: '', name: '', description: '', system_prompt: '', skills_json: [], enabled: true })

export function GuideEditor(props: Props) {
  const { items, navigation } = props
  const { editor } = navigation
  const [search, setSearch] = useState('')
  if (editor) {
    const saved = editor.mode === 'edit' ? items.find((item) => item.id === editor.id) : undefined
    if (!saved && editor.mode !== 'new') return <MissingItem onBack={navigation.onBack} />
    return <GuideForm key={editor.mode + '/' + editor.id} {...props} saved={saved} />
  }

  const query = search.trim().toLowerCase()
  const filtered = items.filter((item) => [item.name, item.id].some((value) => value.toLowerCase().includes(query)))
  return (
    <SettingsList
      title="模型指南"
      description="管理生成模型引用的系统提示词与技能。新指南可从官方模板创建。"
      createLabel="新增模型指南"
      onNew={() => navigation.onOpen('new')}
      searchLabel="搜索指南名称或 ID"
      search={search}
      setSearch={setSearch}
      count={filtered.length}
    >
      {filtered.map((item) => (
        <SettingsRow
          key={item.id}
          id={item.id}
          name={item.name}
          detail={item.id}
          enabled={item.enabled !== false}
          summary={item.skills_json.length ? item.skills_json.length + ' 个技能' : '仅系统提示词'}
          onEdit={() => navigation.onOpen('edit', item.id)}
        />
      ))}
    </SettingsList>
  )
}

function GuideForm({ items, saved, navigation, save, remove }: Props & { saved?: Guide }) {
  const { onDirtyChange, onDone, onBack } = navigation
  const { confirm, dialog } = useConfirm()
  const [initial] = useState(() => saved ?? blankGuide())
  const [current, setCurrent] = useState(initial)
  const [presets, setPresets] = useState<Guide[] | null>(null)
  const [presetId, setPresetId] = useState('')
  const [busy, setBusy] = useState<'save' | 'remove' | 'import' | null>(null)
  const folderInput = useRef<HTMLInputElement>(null)
  const zipInput = useRef<HTMLInputElement>(null)
  const id = current.id.trim()
  const duplicate = !saved && items.some((item) => item.id === id)
  // Skill files can contain several MiB. All edits replace the skills array immutably.
  const dirty =
    current.id !== initial.id ||
    current.name !== initial.name ||
    current.description !== initial.description ||
    current.system_prompt !== initial.system_prompt ||
    current.enabled !== initial.enabled ||
    current.skills_json !== initial.skills_json
  useLayoutEffect(() => {
    onDirtyChange(dirty)
  }, [dirty, onDirtyChange])
  useGuidePresets(saved, setPresets)

  const update = (patch: Partial<Guide>) => setCurrent((previous) => ({ ...previous, ...patch }))
  const choosePreset = guidePresetAction({ dirty, confirm, presets, setPresetId, setCurrent, initial, items })

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (busy || duplicate) return
    if (!id || !current.name.trim() || !current.system_prompt.trim()) {
      toast.error('请填写指南 ID、名称和系统提示词。')
      return
    }
    for (const skill of current.skills_json) {
      try {
        skillMetadata(skill.files.find((file) => file.path === 'SKILL.md')?.content || '')
      } catch (error) {
        toast.error('请检查技能“' + skill.name + '”的 SKILL.md', { description: (error as Error).message })
        return
      }
    }
    setBusy('save')
    try {
      if (await save(endpoint, saved ? 'PATCH' : 'POST', { ...current, id, name: current.name.trim() }, saved?.id)) onDone()
    } finally {
      setBusy(null)
    }
  }
  const deleteGuide = async () => {
    if (!saved || busy) return
    setBusy('remove')
    try {
      if (await remove(endpoint, saved.id, saved.name)) onDone()
    } finally {
      setBusy(null)
    }
  }
  const importFiles = importSkillAction({ busy, setBusy, update, current, folderInput, zipInput })

  return (
    <>
      <EditorHeader
        title={saved ? '编辑模型指南 · ' + saved.name : '新增模型指南'}
        onBack={onBack}
        form="guide-form"
        status={busy === 'remove' ? '正在删除…' : dirty ? '有未保存的修改' : undefined}
        saving={busy === 'save'}
        disabled={!!busy || duplicate}
        saveLabel="保存指南"
      />
      <fieldset disabled={!!busy} className="mt-5 min-w-0 space-y-6">
        {renderGuideFields({ submit, saved, presetId, presets, busy, choosePreset, current, update, duplicate })}
        {renderSkillList({ folderInput, zipInput, update, current, importFiles, busy })}
        {saved && (
          <div className="border-t pt-5">
            <Button type="button" variant="outline" className="text-destructive-soft" onClick={() => void deleteGuide()}>
              <Trash2 />
              删除指南
            </Button>
          </div>
        )}
      </fieldset>
      {dialog}
    </>
  )
}

type RenderSkillListOptions = {
  folderInput: React.RefObject<HTMLInputElement | null>
  zipInput: React.RefObject<HTMLInputElement | null>
  update: (patch: Partial<Guide>) => void
  current: Guide
  importFiles: (files: FileList | null) => Promise<void>
  busy: string | null
}

type ImportSkillActionOptions = {
  busy: string | null
  setBusy: React.Dispatch<React.SetStateAction<'save' | 'remove' | 'import' | null>>
  update: (patch: Partial<Guide>) => void
  current: Guide
  folderInput: React.RefObject<HTMLInputElement | null>
  zipInput: React.RefObject<HTMLInputElement | null>
}

function importSkillAction({ busy, setBusy, update, current, folderInput, zipInput }: ImportSkillActionOptions) {
  return async (files: FileList | null) => {
    if (!files?.length || busy) return
    setBusy('import')
    try {
      const skill = await importSkill(Array.from(files))
      update({ skills_json: [...current.skills_json, skill] })
      toast.success('技能已导入编辑器', { description: skill.name + ' · ' + skill.files.length + ' 个文件。保存指南后生效。' })
    } catch (error) {
      toast.error('导入失败', { description: (error as Error).message })
    } finally {
      setBusy(null)
      if (folderInput.current) folderInput.current.value = ''
      if (zipInput.current) zipInput.current.value = ''
    }
  }
}

type GuidePresetActionOptions = {
  dirty: boolean
  confirm: (next: ConfirmOptions) => Promise<boolean>
  presets: Guide[] | null
  setPresetId: React.Dispatch<React.SetStateAction<string>>
  setCurrent: React.Dispatch<React.SetStateAction<Guide>>
  initial: Guide
  items: Guide[]
}

function guidePresetAction({ dirty, confirm, presets, setPresetId, setCurrent, initial, items }: GuidePresetActionOptions) {
  return async (value: string) => {
    if (
      dirty &&
      !(await confirm({
        title: '替换当前指南内容？',
        description: '将覆盖已填写的基本信息、系统提示词和技能。',
        confirmLabel: '替换内容',
        cancelLabel: '继续编辑',
        destructive: true,
      }))
    )
      return
    const preset = presets?.find((item) => item.id === value)
    setPresetId(value)
    if (!preset) {
      setCurrent(initial)
      return
    }
    // New guides use POST, which would overwrite a guide with the same ID.
    let nextId = preset.id
    let suffix = 2
    while (items.some((item) => item.id === nextId)) nextId = preset.id + '-' + suffix++
    setCurrent({ ...preset, id: nextId, name: nextId === preset.id ? preset.name : preset.name + '（副本）' })
  }
}

function useGuidePresets(saved: Guide | undefined, setPresets: React.Dispatch<React.SetStateAction<Guide[] | null>>) {
  useEffect(() => {
    if (saved) return
    const controller = new AbortController()
    void api('/admin/guide-presets', { signal: controller.signal })
      .then((result) => setPresets(result.data || []))
      .catch(() => {
        if (!controller.signal.aborted) {
          setPresets([])
          toast.error('无法读取官方模板，仍可手动填写指南。')
        }
      })
    return () => controller.abort()
  }, [saved])
}

function renderSkillList({ folderInput, zipInput, update, current, importFiles, busy }: RenderSkillListOptions) {
  return (
    <section className="min-w-0 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="font-semibold">技能（Skills）</h3>
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" onClick={() => folderInput.current?.click()}>
            <FolderOpen />
            导入文件夹
          </Button>
          <Button type="button" variant="outline" onClick={() => zipInput.current?.click()}>
            <Upload />
            导入 ZIP
          </Button>
          <Button type="button" variant="outline" onClick={() => update({ skills_json: [...current.skills_json, newSkill()] })}>
            <Plus />
            新建技能
          </Button>
        </div>
      </div>
      <p className="text-sm leading-6 text-muted-foreground">每个技能包需要一个 SKILL.md 文件。展开技能可编辑文件和生效模式。</p>
      <input
        ref={folderInput}
        type="file"
        multiple
        {...{ webkitdirectory: '' }}
        className="hidden"
        aria-label="导入技能文件夹"
        onChange={(event) => void importFiles(event.target.files)}
      />
      <input
        ref={zipInput}
        type="file"
        accept=".zip"
        className="hidden"
        aria-label="导入技能 ZIP"
        onChange={(event) => void importFiles(event.target.files)}
      />
      {busy === 'import' && (
        <p role="status" className="flex items-center gap-2 text-sm">
          <Loader2 className="size-4 animate-spin" />
          正在读取技能文件…
        </p>
      )}
      {current.skills_json.map((skill, index) => (
        <SkillEditor
          key={skill.id}
          skill={skill}
          onChange={(next) => update({ skills_json: current.skills_json.map((item, i) => (i === index ? next : item)) })}
          onRemove={() => update({ skills_json: current.skills_json.filter((_, i) => i !== index) })}
        />
      ))}
    </section>
  )
}

type RenderGuideFieldsOptions = {
  submit: (event: FormEvent<HTMLFormElement>) => Promise<void>
  saved: Guide | undefined
  presetId: string
  presets: Guide[] | null
  busy: string | null
  choosePreset: (value: string) => Promise<void>
  current: Guide
  update: (patch: Partial<Guide>) => void
  duplicate: boolean
}

function renderGuideFields({ submit, saved, presetId, presets, busy, choosePreset, current, update, duplicate }: RenderGuideFieldsOptions) {
  return (
    <form id="guide-form" onSubmit={submit} className="min-w-0 space-y-4 rounded-xl border bg-card p-4 sm:p-6">
      <h3 className="font-semibold">基本信息</h3>
      {!saved && (
        <div className="space-y-2">
          <Label htmlFor="guide-preset">官方指南模板（可选）</Label>
          <AdminSelect
            id="guide-preset"
            aria-label="官方指南模板"
            value={presetId}
            disabled={!presets?.length || !!busy}
            onChange={(event) => void choosePreset(event.target.value)}
          >
            <option value="">{presets === null ? '正在读取模板…' : '空白指南'}</option>
            {presets?.map((preset) => (
              <option key={preset.id} value={preset.id}>
                {preset.name}
              </option>
            ))}
          </AdminSelect>
        </div>
      )}
      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        <div className="min-w-0 space-y-2">
          <Label htmlFor="guide-id">指南 ID</Label>
          <Input
            id="guide-id"
            required
            readOnly={!!saved}
            value={current.id}
            onChange={(event) => update({ id: event.target.value })}
            aria-invalid={duplicate}
            aria-describedby="guide-id-help"
          />
          {duplicate ? (
            <p id="guide-id-help" role="alert" className="text-xs text-destructive-soft">
              该 ID 已被使用，请填写新的指南 ID。
            </p>
          ) : (
            <p id="guide-id-help" className="text-xs leading-5 text-muted-foreground">
              指南 ID 保存后不可修改。
            </p>
          )}
        </div>
        <div className="min-w-0 space-y-2">
          <Label htmlFor="guide-name">指南名称</Label>
          <Input id="guide-name" required value={current.name} onChange={(event) => update({ name: event.target.value })} />
        </div>
      </div>
      <div className="space-y-2">
        <Label htmlFor="guide-description">来源与说明（可选）</Label>
        <Textarea
          id="guide-description"
          rows={2}
          value={current.description || ''}
          onChange={(event) => update({ description: event.target.value })}
        />
      </div>
      <div className="space-y-2">
        <Label htmlFor="guide-prompt">系统提示词</Label>
        <Textarea
          id="guide-prompt"
          required
          rows={6}
          className="resize-y leading-6"
          value={current.system_prompt}
          onChange={(event) => update({ system_prompt: event.target.value })}
        />
      </div>
      <div className="flex items-center justify-between gap-3">
        <div>
          <Label htmlFor="guide-enabled">启用指南</Label>
          <p className="mt-1 text-xs leading-5 text-muted-foreground">停用后，引用此指南的模型将无法使用 Context IR。</p>
        </div>
        <Switch id="guide-enabled" checked={current.enabled !== false} onCheckedChange={(enabled) => update({ enabled })} />
      </div>
    </form>
  )
}
