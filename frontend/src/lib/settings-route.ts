const collections = ['models', 'instances', 'providers', 'guides'] as const
export type Collection = typeof collections[number]
export type Page = 'chat' | 'overview' | Collection | 'logs' | 'security' | 'developer'
export type Editor = { mode: 'edit' | 'new' | 'draft'; id: string }
export type Route = { page: Page; editor?: Editor; taskId?: string }

function decode(value: string) {
  try { return decodeURIComponent(value) } catch { return '' }
}

export function readRoute(hash: string): Route {
  const [page, action, ...parts] = hash.replace(/^#/, '').split('/')
  if (page === 'logs') {
    const taskId = decode([action, ...parts].join('/'))
    return taskId ? { page, taskId } : { page }
  }
  if (page === 'overview' || page === 'security' || page === 'developer') return { page }
  if (!collections.includes(page as Collection)) return { page: 'chat' }
  const list = { page: page as Collection }
  const id = decode(parts.join('/'))
  if (action === 'new' && (!parts.length || (page === 'models' && id))) return { ...list, editor: { mode: action, id } }
  if (id && (action === 'edit' || (page === 'models' && action === 'draft'))) return { ...list, editor: { mode: action, id } }
  return list
}

export function routeHash({ page, editor, taskId }: Route) {
  if (taskId) return '#logs/' + encodeURIComponent(taskId)
  if (editor) return '#' + page + '/' + editor.mode + (editor.id ? '/' + encodeURIComponent(editor.id) : '')
  return '#' + page
}

export type EditorNavigation = {
  editor?: Editor
  onOpen: (mode: Editor['mode'], id?: string) => void
  onBack: () => void
  onDone: () => void
  onDirtyChange: (dirty: boolean | 'draft') => void
}

export type SaveFunction = (path: string, method: string, payload: any, id?: string, options?: { refresh?: boolean; silent?: boolean }) => Promise<boolean>
export type RemoveFunction = (path: string, id: string, name: string) => Promise<boolean>
