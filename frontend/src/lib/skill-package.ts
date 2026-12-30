import { parse } from 'yaml'
import { unzipSync, zipSync } from 'fflate'
import { createId } from './ids.ts'

export type SkillFile = { path: string; content: string; encoding?: 'utf-8' | 'base64'; include_in_context?: boolean; modes?: string[] }
export type Skill = {
  id: string
  name: string
  format: 'agent-skills/v1'
  content?: string
  files: SkillFile[]
  enabled: boolean
  modes: string[]
  source?: any
  provenance?: string
}
export const modeOptions = [
  { value: 'text', label: '文本生成' },
  { value: 'image', label: '图片 / 关键帧' },
  { value: 'first', label: '仅视频首帧' },
  { value: 'reference', label: '全能参考' },
  { value: 'edit', label: '图像编辑' },
  ...['T2VA', 'I2VA', 'L2VA', 'FL2VA', 'Ref2VA'].map((value) => ({ value, label: value })),
]
const limit = 2 * 1024 * 1024
const totalLimit = 8 * 1024 * 1024
const settingsPath = 'comfyui2api.skill.json'
export function skillMetadata(content: string) {
  const match = content.match(/^\uFEFF?---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/)
  if (!match) throw new Error('SKILL.md 需要 YAML frontmatter：name 和 description。')
  const meta = parse(match[1], { uniqueKeys: true })
  if (!meta || typeof meta.name !== 'string' || !/^[\p{Ll}\p{Lo}\p{N}]+(?:-[\p{Ll}\p{Lo}\p{N}]+)*$/u.test(meta.name) || meta.name.length > 64)
    throw new Error('name 应为小写字母、数字与单连字符，最多 64 字符。')
  if (typeof meta.description !== 'string' || !meta.description.trim() || meta.description.length > 1024)
    throw new Error('description 必须填写，最多 1024 字符。')
  return meta as { name: string; description: string; license?: string; compatibility?: string; metadata?: Record<string, string> }
}
export function safeSkillPath(path: string) {
  if (
    !path ||
    path.length > 240 ||
    /[\\:*?"<>|\x00-\x1f]/.test(path) ||
    path
      .split('/')
      .some((p) => !p || p === '.' || p === '..' || p !== p.trim() || p.endsWith('.') || /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?$/i.test(p))
  )
    throw new Error('请输入有效的相对文件路径，例如 references/example.md')
  return path
}
export function newSkill(): Skill {
  const id = createId()
  const content = `---\nname: custom-skill\ndescription: 说明此技能的用途，以及应该何时使用它。\n---\n\n# 提示词编写\n\n在这里编写步骤、约束与输出要求。\n\n需要详细资料时，可添加 references/ 下的文件。\n`
  return {
    id,
    name: '新技能',
    format: 'agent-skills/v1',
    content,
    files: [{ path: 'SKILL.md', content, include_in_context: true, modes: [] }],
    enabled: true,
    modes: [],
  }
}
const encode64 = (bytes: Uint8Array) => {
  let text = ''
  for (let i = 0; i < bytes.length; i += 8192) text += String.fromCharCode(...bytes.subarray(i, i + 8192))
  return btoa(text)
}
const bytesOf = (file: SkillFile) =>
  file.encoding === 'base64' ? Uint8Array.from(atob(file.content), (c) => c.charCodeAt(0)) : new TextEncoder().encode(file.content)

async function readSkillFiles(input: File[]) {
  let entries: { path: string; bytes: Uint8Array }[]
  if (input.length === 1 && input[0].name.toLowerCase().endsWith('.zip')) {
    if (input[0].size > totalLimit) throw new Error('ZIP 文件超过 8 MiB')
    let total = 0,
      count = 0
    const archive = unzipSync(new Uint8Array(await input[0].arrayBuffer()), {
      filter(file) {
        safeSkillPath(file.name.replace(/\/$/, ''))
        if (file.name.endsWith('/')) return false
        total += file.originalSize
        count++
        if (file.originalSize > limit || total > totalLimit || count > 101) throw new Error('技能包最多 100 个文件，单文件 2 MiB、合计 8 MiB')
        return true
      },
    })
    entries = Object.entries(archive).map(([path, bytes]) => ({ path, bytes }))
  } else {
    if (input.length > 101 || input.some((f) => f.size > limit) || input.reduce((n, f) => n + f.size, 0) > totalLimit)
      throw new Error('技能包最多 100 个文件，单文件 2 MiB、合计 8 MiB')
    entries = await Promise.all(
      input.map(async (file) => ({ path: file.webkitRelativePath || file.name, bytes: new Uint8Array(await file.arrayBuffer()) })),
    )
  }
  return entries
}

export async function importSkill(input: File[]): Promise<Skill> {
  const entries = await readSkillFiles(input)
  const roots = entries.filter((f) => f.path === 'SKILL.md' || f.path.endsWith('/SKILL.md'))
  if (roots.length !== 1) throw new Error('请选择仅包含一个 SKILL.md 的技能目录或 ZIP')
  const prefix = roots[0].path.slice(0, -'SKILL.md'.length)
  if (entries.some((f) => !f.path.startsWith(prefix))) throw new Error('所有文件须位于 SKILL.md 所在的技能目录中')
  const decoder = new TextDecoder('utf-8', { fatal: true })
  const sidecar = entries.find((f) => f.path.slice(prefix.length) === settingsPath)
  const settings = sidecar ? JSON.parse(decoder.decode(sidecar.bytes)) : {}
  const seen = new Set<string>()
  const files = entries
    .filter((f) => f !== sidecar)
    .map(({ path: original, bytes }): SkillFile => {
      const path = safeSkillPath(original.slice(prefix.length))
      const key = path.normalize('NFC').toLowerCase()
      if (seen.has(key)) throw new Error(`文件名重复：${path}`)
      seen.add(key)
      let content: string,
        encoding: 'utf-8' | 'base64' = 'utf-8'
      try {
        content = decoder.decode(bytes)
        if (content.includes('\0')) throw new Error('binary')
      } catch {
        encoding = 'base64'
        content = encode64(bytes)
      }
      const saved = settings.files?.[path]
      return {
        path,
        content,
        encoding,
        include_in_context: path === 'SKILL.md' || (encoding === 'utf-8' && (saved?.include_in_context ?? path.startsWith('references/'))),
        modes: saved?.modes || [],
      }
    })
  const root = files.find((f) => f.path === 'SKILL.md')!
  if (root.encoding === 'base64') throw new Error('SKILL.md 须为 UTF-8 文本')
  const meta = skillMetadata(root.content)
  if (prefix && prefix.split('/').filter(Boolean).at(-1) !== meta.name) throw new Error(`技能文件夹名称须与 SKILL.md name 一致：${meta.name}`)
  return {
    id: createId(),
    name: settings.name || meta.name,
    format: 'agent-skills/v1',
    files,
    content: root.content,
    enabled: true,
    modes: settings.modes || [],
    source: settings.source,
    provenance: settings.provenance,
  }
}
export function exportSkill(skill: Skill) {
  const name = skillMetadata(skill.files.find((f) => f.path === 'SKILL.md')?.content || '').name
  const files: Record<string, Uint8Array> = {}
  for (const file of skill.files) files[`${name}/${safeSkillPath(file.path)}`] = bytesOf(file)
  files[`${name}/${settingsPath}`] = new TextEncoder().encode(
    JSON.stringify(
      {
        name: skill.name,
        modes: skill.modes,
        source: skill.source,
        provenance: skill.provenance,
        files: Object.fromEntries(skill.files.map((f) => [f.path, { include_in_context: f.include_in_context, modes: f.modes }])),
      },
      null,
      2,
    ),
  )
  return { filename: `${name}.zip`, blob: new Blob([zipSync(files) as Uint8Array<ArrayBuffer>], { type: 'application/zip' }) }
}
export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob),
    anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
export function downloadSkillFile(file: SkillFile) {
  downloadBlob(new Blob([bytesOf(file) as Uint8Array<ArrayBuffer>], { type: 'application/octet-stream' }), file.path.split('/').at(-1)!)
}
