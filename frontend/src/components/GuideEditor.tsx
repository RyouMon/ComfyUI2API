import { useEffect, useRef, useState } from 'react'
import { BookOpen, FolderOpen, Loader2, Plus, Save, Trash2, Upload, X } from 'lucide-react'
import { toast } from 'sonner'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from './ui/card'
import { Button } from './ui/button'
import { Input } from './ui/input'
import { Textarea } from './ui/textarea'
import { Switch } from './ui/switch'
import { AdminSelect } from './ui/admin-select'
import { SkillEditor } from './SkillEditor'
import { importSkill, newSkill, skillMetadata, type Skill } from '@/lib/skill-package'

type Guide = { id: string; name: string; description: string; system_prompt: string; skills_json: Skill[]; enabled: boolean }
export function GuideEditor({ items, save, remove }: { items: Guide[]; save: (path: string, method: string, payload: unknown, id?: string) => Promise<boolean>; remove: (path: string, id: string) => Promise<void> }) {
  const [current, setCurrent] = useState<Guide | null>(null)
  const [presets, setPresets] = useState<Guide[]>([])
  const [saving, setSaving] = useState(false)
  const [importing, setImporting] = useState(false)
  const folderInput = useRef<HTMLInputElement>(null)
  const zipInput = useRef<HTMLInputElement>(null)
  useEffect(() => { fetch('/admin/guide-presets').then(r => { if (!r.ok) throw new Error('无法读取指南模板'); return r.json() }).then(r => setPresets(r.data || [])).catch(e => toast.error(e.message)) }, [])
  const update = (patch: Partial<Guide>) => setCurrent(c => c ? { ...c, ...patch } : c)
  const isExisting = items.some(g => g.id === current?.id)
  const submit = async () => {
    if (!current || saving) return
    try { for (const skill of current.skills_json) skillMetadata(skill.files.find(f => f.path === 'SKILL.md')?.content || '') }
    catch (e) { toast.error('技能格式不完整', { description: (e as Error).message }); return }
    setSaving(true)
    try { if (await save('/admin/model-guides', isExisting ? 'PATCH' : 'POST', current, isExisting ? current.id : undefined)) setCurrent(null) }
    finally { setSaving(false) }
  }
  const importFiles = async (files: FileList | null) => {
    if (!files?.length || !current) return
    setImporting(true)
    try {
      const skill = await importSkill(Array.from(files))
      setCurrent(c => c ? { ...c, skills_json: [...c.skills_json, skill] } : c)
      toast.success('技能已导入编辑器', { description: `${skill.name} · ${skill.files.length} 个文件。保存指南后生效。` })
    } catch (e) { toast.error('导入失败', { description: (e as Error).message }) }
    finally { setImporting(false); if (folderInput.current) folderInput.current.value = ''; if (zipInput.current) zipInput.current.value = '' }
  }
  return <div className="grid min-w-0 gap-5 2xl:grid-cols-[260px_minmax(0,1fr)]">
    <Card className="h-fit min-w-0"><CardHeader><div className="flex items-center justify-between"><CardTitle>模型指南</CardTitle><Button variant="outline" size="icon" aria-label="新增模型指南" disabled={saving} onClick={() => setCurrent({ id: '', name: '', description: '', system_prompt: '', skills_json: [], enabled: true })}><Plus className="size-4" /></Button></div><CardDescription>系统提示词和 Skills 随指南一起管理。</CardDescription></CardHeader>
      <CardContent className="space-y-2">{items.map(g => <button key={g.id} type="button" disabled={saving} onClick={() => setCurrent(structuredClone(g))} className={'flex w-full min-w-0 items-start gap-2 rounded-xl p-3 text-left transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ' + (g.id === current?.id ? 'bg-muted' : '')}><BookOpen className="mt-1 size-4 shrink-0" /><span className="min-w-0"><span className="block break-words text-sm font-medium">{g.name}</span><span className="mt-1 block break-all text-xs text-muted-foreground">{g.id}</span></span></button>)}
        <div className="border-t pt-4"><label className="space-y-2 text-sm"><span>从模型资料创建</span><AdminSelect aria-label="官方指南模板" value="" disabled={saving} onChange={e => { const g = presets.find(x => x.id === e.target.value); if (g) setCurrent(structuredClone(g)) }}><option value="">选择模型资料</option>{presets.map(g => <option key={g.id} value={g.id}>{g.name}</option>)}</AdminSelect></label></div>
      </CardContent>
    </Card>
    <Card className="min-w-0"><CardHeader><div className="flex items-center justify-between gap-3"><CardTitle>{current ? '编辑模型指南' : '选择或新增模型指南'}</CardTitle>{current && <Button size="icon" variant="ghost" aria-label="关闭指南表单" disabled={saving} onClick={() => setCurrent(null)}><X className="size-4" /></Button>}</div><CardDescription>生成模型只加载所引用指南中的系统提示词和技能文件。</CardDescription></CardHeader>
      <CardContent>{current && <fieldset disabled={saving || importing} className="min-w-0 space-y-5">
        <div className="grid min-w-0 gap-3 sm:grid-cols-2"><label className="min-w-0 space-y-2 text-sm">指南 ID<Input aria-label="指南 ID" value={current.id} onChange={e => update({ id: e.target.value })} /></label><label className="min-w-0 space-y-2 text-sm">名称<Input aria-label="指南名称" value={current.name} onChange={e => update({ name: e.target.value })} /></label></div>
        <label className="block space-y-2 text-sm">来源与说明<Textarea aria-label="指南说明" rows={2} value={current.description || ''} onChange={e => update({ description: e.target.value })} /></label>
        <label className="block space-y-2 text-sm">系统提示词<Textarea aria-label="指南系统提示词" rows={6} value={current.system_prompt} onChange={e => update({ system_prompt: e.target.value })} /></label>
        <div className="space-y-3"><div className="flex flex-wrap items-center justify-between gap-3"><h3 className="font-medium">Skills</h3><div className="flex flex-wrap gap-2"><Button variant="outline" size="sm" onClick={() => folderInput.current?.click()}><FolderOpen className="size-4" />导入文件夹</Button><Button variant="outline" size="sm" onClick={() => zipInput.current?.click()}><Upload className="size-4" />导入 ZIP</Button><Button variant="outline" size="sm" onClick={() => update({ skills_json: [...current.skills_json, newSkill()] })}><Plus className="size-4" />新建技能</Button></div></div>
          <p className="text-xs leading-5 text-muted-foreground">使用 Agent Skills 目录结构：SKILL.md、references/、scripts/、assets/。展开技能即可查看并编辑全部文件。</p>
          <input ref={folderInput} type="file" multiple {...{ webkitdirectory: '' }} className="hidden" aria-label="导入技能文件夹" onChange={e => void importFiles(e.target.files)} />
          <input ref={zipInput} type="file" accept=".zip" className="hidden" aria-label="导入技能 ZIP" onChange={e => void importFiles(e.target.files)} />
          {importing && <p className="flex items-center gap-2 text-xs"><Loader2 className="size-4 animate-spin" />正在读取技能文件…</p>}
        </div>
        {!current.skills_json.length && <div className="rounded-xl border border-dashed p-6 text-center text-sm text-muted-foreground">新建一个技能，或导入含 SKILL.md 的技能文件夹。</div>}
        {current.skills_json.map((skill, i) => <SkillEditor key={skill.id} skill={skill} onChange={next => update({ skills_json: current.skills_json.map((s, j) => i === j ? next : s) })} onRemove={() => update({ skills_json: current.skills_json.filter((_, j) => i !== j) })} />)}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4"><label className="flex items-center gap-2 text-sm"><Switch aria-label="启用指南" checked={current.enabled !== false} onCheckedChange={v => update({ enabled: v })} />启用指南</label><div className="flex gap-2">{isExisting && <Button variant="outline" onClick={() => void remove('/admin/model-guides', current.id)}><Trash2 className="size-4" />删除</Button>}<Button disabled={!current.id || !current.name || !current.system_prompt || saving} onClick={() => void submit()}>{saving ? <Loader2 className="size-4 animate-spin" /> : <Save className="size-4" />}{saving ? '保存中…' : '保存指南'}</Button></div></div>
      </fieldset>}</CardContent>
    </Card>
  </div>
}
