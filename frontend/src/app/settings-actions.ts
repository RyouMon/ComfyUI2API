import { toast } from 'sonner'
import { type ConfirmOptions } from '@/components/ui/confirm-dialog'
import { api } from '@/lib/api'
import { type SaveFunction, type RemoveFunction } from '@/lib/settings-route'

export function settingsActions(refresh: () => Promise<void>, confirm: (next: ConfirmOptions) => Promise<boolean>) {
  const save: SaveFunction = async (path, method, payload, id, options = {}) => {
    const deleting = method === 'DELETE'
    const notification = saveNotification(options, deleting)
    try {
      await api(path + (id ? '/' + encodeURIComponent(id) : ''), { method, body: JSON.stringify(payload) })
      if (options.refresh !== false) await refresh()
      if (!options.silent) toast.success(deleting ? '已删除' : '保存成功', { id: notification, description: payload.name || undefined })
      return true
    } catch (error) {
      if (!options.silent)
        toast.error(deleting ? '删除失败' : '保存失败', { id: notification, description: error instanceof Error ? error.message : '请稍后重试' })
      return false
    }
  }
  const remove: RemoveFunction = async (path, id, name) => {
    const accepted = await confirm({
      title: '删除「' + name + '」？',
      description: '删除后无法恢复，未保存的修改也将丢失。',
      confirmLabel: '确认删除',
      destructive: true,
    })
    return accepted && save(path, 'DELETE', {}, id)
  }
  return { save, remove }
}

function saveNotification(options: { refresh?: boolean; silent?: boolean }, deleting: boolean) {
  return options.silent ? undefined : toast.loading(deleting ? '正在删除…' : '正在保存…')
}
