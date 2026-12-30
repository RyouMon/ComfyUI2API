import { useState } from 'react'
import { Download, FileCode2, FileText, FolderTree, Plus, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Switch } from '@/components/ui/switch'
import { Checkbox } from '@/components/ui/checkbox'
import { cn } from '@/lib/utils'
import {
  downloadBlob,
  downloadSkillFile,
  exportSkill,
  modeOptions,
  safeSkillPath,
  skillMetadata,
  type Skill,
  type SkillFile,
} from '@/lib/skill-package'

function Modes({ value, onChange }: { value: string[]; onChange: (modes: string[]) => void }) {
  return (
    <details className="text-xs">
      <summary className="cursor-pointer py-1 text-muted-foreground">生效模式：{value.length ? value.join('、') : '全部'}</summary>
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-2">
        {modeOptions.map((mode) => (
          <label key={mode.value} className="inline-flex min-h-9 cursor-pointer items-center gap-2 pr-1">
            <Checkbox
              checked={value.includes(mode.value)}
              onCheckedChange={(v) => onChange(v ? [...value, mode.value] : value.filter((x) => x !== mode.value))}
            />
            {mode.label}
          </label>
        ))}
      </div>
    </details>
  )
}

export function SkillEditor({ skill, onChange, onRemove }: { skill: Skill; onChange: (skill: Skill) => void; onRemove: () => void }) {
  const [selected, setSelected] = useState('SKILL.md')
  const [newPath, setNewPath] = useState<string | null>(null)
  const [error, setError] = useState('')
  const files = skill.files || []
  const file = files.find((f) => f.path === selected) || files[0]
  let {
    meta,
    metaError,
  }: {
    meta: { name: string; description: string; license?: string; compatibility?: string; metadata?: Record<string, string> } | undefined
    metaError: string
  } = inspectManifest(files)
  const updateFiles = (next: SkillFile[]) => onChange({ ...skill, files: next, content: next.find((f) => f.path === 'SKILL.md')?.content || '' })
  const patchFile = (patch: Partial<SkillFile>) => updateFiles(files.map((f) => (f.path === file.path ? { ...f, ...patch } : f)))
  const addFile = () => {
    try {
      const path = safeSkillPath((newPath || '').trim())
      if (path === 'comfyui2api.skill.json' || files.some((f) => f.path.toLowerCase() === path.toLowerCase()))
        throw new Error('该文件名已存在或为导出配置保留')
      if (files.length >= 100) throw new Error('每个技能最多 100 个文件')
      updateFiles([...files, { path, content: '', encoding: 'utf-8', include_in_context: path.startsWith('references/'), modes: [] }])
      setSelected(path)
      setNewPath(null)
      setError('')
    } catch (e) {
      setError((e as Error).message)
    }
  }
  const exportPackage = () => {
    try {
      const { filename, blob } = exportSkill(skill)
      downloadBlob(blob, filename)
    } catch (e) {
      toast.error((e as Error).message)
    }
  }
  return (
    <details open className="group/skill min-w-0 rounded-xl border bg-background">
      <summary className="cursor-pointer break-words px-4 py-3 text-sm font-medium">
        {skill.name}
        <span className="ml-2 text-xs font-normal text-muted-foreground">{files.length} 个文件</span>
      </summary>
      <div className="min-w-0 space-y-4 border-t p-4">
        <div className="flex flex-wrap items-center gap-3">
          <Input
            aria-label="技能显示名称"
            className="min-w-0 flex-1 basis-48"
            value={skill.name}
            onChange={(e) => onChange({ ...skill, name: e.target.value })}
          />
          <label className="flex items-center gap-2 text-xs">
            <Switch aria-label="启用技能" checked={skill.enabled !== false} onCheckedChange={(v) => onChange({ ...skill, enabled: v })} />
            启用
          </label>
          <Button type="button" size="icon" variant="ghost" aria-label="导出技能 ZIP" onClick={exportPackage}>
            <Download className="size-4" />
          </Button>
          <Button type="button" size="icon" variant="ghost" aria-label="移除技能" onClick={onRemove}>
            <Trash2 className="size-4" />
          </Button>
        </div>
        {skill.source?.url && (
          <a href={skill.source.url} target="_blank" rel="noreferrer" className="inline-flex text-xs text-muted-foreground underline">
            查看技能来源
          </a>
        )}
        <Modes value={skill.modes || []} onChange={(modes) => onChange({ ...skill, modes })} />
        {meta && (
          <div className="space-y-1 rounded-lg bg-muted/40 p-3 text-xs">
            <p className="break-all font-mono font-medium">{meta.name}/</p>
            <p className="break-words leading-5 text-muted-foreground">{meta.description}</p>
            {meta.license && <p>License: {meta.license}</p>}
            {meta.compatibility && <p className="break-words text-muted-foreground">{meta.compatibility}</p>}
          </div>
        )}
        {metaError && (
          <p role="alert" className="text-xs text-destructive">
            {metaError}
          </p>
        )}
        {renderSkillFiles({ setNewPath, files, file, setSelected, newPath, addFile, setError, error, updateFiles, patchFile })}
      </div>
    </details>
  )
}

type RenderSkillFilesOptions = {
  setNewPath: React.Dispatch<React.SetStateAction<string | null>>
  files: SkillFile[]
  file: SkillFile
  setSelected: React.Dispatch<React.SetStateAction<string>>
  newPath: string | null
  addFile: () => void
  setError: React.Dispatch<React.SetStateAction<string>>
  error: string
  updateFiles: (next: SkillFile[]) => void
  patchFile: (patch: Partial<SkillFile>) => void
}

function renderSkillFiles({
  setNewPath,
  files,
  file,
  setSelected,
  newPath,
  addFile,
  setError,
  error,
  updateFiles,
  patchFile,
}: RenderSkillFilesOptions) {
  return (
    <div className="grid min-w-0 overflow-hidden rounded-lg border lg:grid-cols-[minmax(180px,1fr)_minmax(0,3fr)]">
      {renderFileList(setNewPath, files, file, setSelected)}
      <div className="min-w-0 space-y-3 p-3">
        {renderNewFile({ newPath, setNewPath, addFile, setError, error })}
        {file && (
          <>
            {renderFileActions(file, updateFiles, files, setSelected)}
            {file.encoding === 'base64' ? (
              <div className="flex min-h-48 flex-col items-center justify-center gap-3 rounded-md bg-muted/40 text-xs text-muted-foreground">
                <FileCode2 className="size-8" />
                <span>二进制资源 · {Math.round((file.content.length * 0.75) / 1024)} KB</span>
                <Button variant="outline" size="sm" onClick={() => downloadSkillFile(file)}>
                  下载文件
                </Button>
              </div>
            ) : (
              <Textarea
                aria-label={`编辑 ${file.path}`}
                spellCheck={false}
                value={file.content}
                onChange={(e) => patchFile({ content: e.target.value })}
                rows={18}
                className="min-h-80 w-full resize-y font-mono text-xs leading-6 [overflow-wrap:anywhere]"
              />
            )}
            {file.path !== 'SKILL.md' && file.encoding !== 'base64' && (
              <div className="space-y-3">
                <label className="flex items-center gap-2 text-xs">
                  <Switch
                    aria-label="将此文件加入提示词"
                    checked={file.include_in_context !== false}
                    onCheckedChange={(v) => patchFile({ include_in_context: v })}
                  />
                  将此文件加入提示词
                </label>
                {file.include_in_context !== false && <Modes value={file.modes || []} onChange={(modes) => patchFile({ modes })} />}
              </div>
            )}
            <p className="text-[11px] leading-5 text-muted-foreground">
              SKILL.md 包含 YAML 元数据与 Markdown 正文。参考文件可按模式加载；脚本与二进制素材仅作为文件保存，不会自动执行。可用变量：
              {'{{input_mode}}'}、{'{{seconds}}'}。
            </p>
          </>
        )}
      </div>
    </div>
  )
}

function renderFileActions(
  file: SkillFile,
  updateFiles: (next: SkillFile[]) => void,
  files: SkillFile[],
  setSelected: React.Dispatch<React.SetStateAction<string>>,
) {
  return (
    <div className="flex min-w-0 items-center justify-between gap-2">
      <span className="min-w-0 break-all font-mono text-xs">{file.path}</span>
      <div className="flex shrink-0 gap-1">
        <Button type="button" variant="ghost" size="icon" className="size-9" aria-label="下载当前技能文件" onClick={() => downloadSkillFile(file)}>
          <Download className="size-4" />
        </Button>
        {file.path !== 'SKILL.md' && (
          <Button
            type="button"
            size="icon"
            className="size-9"
            variant="ghost"
            aria-label="删除当前技能文件"
            onClick={() => {
              updateFiles(files.filter((f) => f.path !== file.path))
              setSelected('SKILL.md')
            }}
          >
            <Trash2 className="size-4" />
          </Button>
        )}
      </div>
    </div>
  )
}

type RenderNewFileOptions = {
  newPath: string | null
  setNewPath: React.Dispatch<React.SetStateAction<string | null>>
  addFile: () => void
  setError: React.Dispatch<React.SetStateAction<string>>
  error: string
}

function renderNewFile({ newPath, setNewPath, addFile, setError, error }: RenderNewFileOptions) {
  return (
    <>
      {newPath !== null && (
        <div className="space-y-2 rounded-md bg-muted/40 p-3">
          <label className="text-xs">
            新文件路径
            <Input
              aria-label="新文件路径"
              className="mt-2 font-mono text-xs"
              value={newPath}
              onChange={(e) => setNewPath(e.target.value)}
              placeholder="references/example.md"
            />
          </label>
          <div className="flex gap-2">
            <Button size="sm" onClick={addFile}>
              创建文件
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setNewPath(null)
                setError('')
              }}
            >
              取消
            </Button>
          </div>
          {error && (
            <p role="alert" className="text-xs text-destructive">
              {error}
            </p>
          )}
        </div>
      )}
    </>
  )
}

function renderFileList(
  setNewPath: React.Dispatch<React.SetStateAction<string | null>>,
  files: SkillFile[],
  file: SkillFile,
  setSelected: React.Dispatch<React.SetStateAction<string>>,
) {
  return (
    <div className="min-w-0 border-b bg-muted/20 p-2 lg:border-b-0 lg:border-r">
      <div className="mb-2 flex items-center justify-between px-2 text-xs text-muted-foreground">
        <span className="flex items-center gap-2">
          <FolderTree className="size-3.5" />
          技能文件
        </span>
        <Button type="button" size="icon" variant="ghost" className="size-9" aria-label="新增技能文件" onClick={() => setNewPath('references/')}>
          <Plus className="size-4" />
        </Button>
      </div>
      <div className="max-h-64 overflow-y-auto lg:max-h-[580px]" role="navigation" aria-label="技能文件列表">
        {[...files]
          .sort((a, b) => (a.path === 'SKILL.md' ? -1 : b.path === 'SKILL.md' ? 1 : a.path.localeCompare(b.path)))
          .map((f) => (
            <button
              type="button"
              key={f.path}
              aria-label={`打开 ${f.path}`}
              aria-current={file?.path === f.path ? 'page' : undefined}
              onClick={() => setSelected(f.path)}
              className={cn(
                'flex min-h-9 w-full min-w-0 items-center gap-2 rounded-md px-2 py-2 text-left text-xs transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                file?.path === f.path && 'bg-muted font-medium',
              )}
            >
              <FileText className="size-3.5 shrink-0" />
              <span className="min-w-0 break-all">{f.path}</span>
            </button>
          ))}
      </div>
    </div>
  )
}

function inspectManifest(files: SkillFile[]) {
  const root = files.find((f) => f.path === 'SKILL.md')
  let meta: ReturnType<typeof skillMetadata> | undefined,
    metaError = ''
  try {
    meta = skillMetadata(root?.content || '')
  } catch (e) {
    metaError = (e as Error).message
  }
  return { meta, metaError }
}
