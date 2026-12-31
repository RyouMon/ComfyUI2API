const collections = ['models', 'upscale', 'instances', 'providers', 'guides'] as const
export type Collection = typeof collections[number]
export type Page = 'chat' | 'overview' | Collection | 'logs' | 'security' | 'developer'
export type Editor = { mode: 'edit' | 'new' | 'draft'; id: string; tab?: 'workflows' }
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
  return collectionRoute(page as Collection, action, parts)
}

function collectionRoute(page: Collection, action: string, parts: string[]): Route {
  const list = { page }
  const modelEditor = ['models', 'upscale'].includes(page)
  const path = parts.join('/')
  if (page === 'models' && action === 'edit' && path.endsWith('?tab=workflows')) {
    const id = decode(path.split('?')[0])
    if (id) return { page, editor: { mode: 'edit', id, tab: 'workflows' } }
  }
  const id = decode(path)
  if (action === 'new' && (!parts.length || (modelEditor && id))) return { ...list, editor: { mode: action, id } }
  if (id && (action === 'edit' || (modelEditor && action === 'draft'))) return { ...list, editor: { mode: action, id } }
  return list
}

export function routeHash({ page, editor, taskId }: Route) {
  if (taskId) return '#logs/' + encodeURIComponent(taskId)
  if (editor) return '#' + page + '/' + editor.mode + (editor.id ? '/' + encodeURIComponent(editor.id) : '') + (editor.tab ? '?tab=' + editor.tab : '')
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
