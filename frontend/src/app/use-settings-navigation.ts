import { useCallback, useEffect, useRef, useState } from 'react'
import type { ConfirmOptions } from '@/components/ui/confirm-dialog'
import { readRoute, routeHash, type EditorNavigation, type Page, type Route } from '@/lib/settings-route'

function warnBeforeUnload(event: BeforeUnloadEvent) {
  event.preventDefault()
  event.returnValue = ''
}

export function useSettingsNavigation(confirm: (options: ConfirmOptions) => Promise<boolean>) {
  const [route, setRoute] = useState(() => readRoute(location.hash))
  const current = useRef(route)
  const index = useRef<number>(history.state?.settingsIndex ?? 0)
  // A browser history event can arrive immediately after Undo or Save.
  // Keep the guard in sync without waiting for a second React render.
  const changes = useRef<boolean | 'draft'>(false)
  const setDirty = useCallback((value: boolean | 'draft') => {
    changes.current = value
    if (value) window.addEventListener('beforeunload', warnBeforeUnload)
    else window.removeEventListener('beforeunload', warnBeforeUnload)
  }, [])

  const canLeave = useCallback(async () => {
    const dirty = changes.current
    if (!dirty) return true
    return confirm({
      title: dirty === 'draft' ? '离开模型编辑页？' : '放弃未保存的修改？',
      description: dirty === 'draft' ? '修改已保存在此浏览器的草稿中，尚未应用到服务。' : '离开后将丢失当前修改。',
      confirmLabel: dirty === 'draft' ? '保留草稿并离开' : '放弃修改',
      cancelLabel: '继续编辑',
      destructive: dirty === true,
    })
  }, [confirm])

  const commit = useCallback(
    (next: Route, position: number) => {
      index.current = position
      current.current = next
      setDirty(false)
      setRoute(next)
    },
    [setDirty],
  )

  useEffect(() => {
    history.replaceState({ ...history.state, settingsIndex: index.current }, '')
    const sync = async () => {
      const next = readRoute(location.hash)
      const position = history.state?.settingsIndex ?? index.current + 1
      if (history.state?.settingsIndex == null) history.replaceState({ settingsIndex: position }, '')
      if (routeHash(next) !== routeHash(current.current) && changes.current) {
        const accepted = await canLeave()
        if (position !== history.state?.settingsIndex) return
        // Return to the original entry on cancellation, leaving both history entries intact.
        if (!accepted) {
          history.go(index.current - position)
          return
        }
      }
      if (routeHash(next) === routeHash(current.current)) index.current = position
      else commit(next, position)
    }
    window.addEventListener('popstate', sync)
    return () => {
      window.removeEventListener('popstate', sync)
      window.removeEventListener('beforeunload', warnBeforeUnload)
    }
  }, [canLeave, commit])

  const go = async (next: Route, saved = false) => {
    if (route !== current.current || routeHash(next) === routeHash(route)) return
    if (!saved && changes.current && !(await canLeave())) return
    if (route !== current.current) return
    const returning = route.page === next.page && !next.editor && !next.taskId
    if (returning && history.state?.fromList) {
      setDirty(false)
      history.back()
      return
    }
    const position = index.current + (returning ? 0 : 1)
    const state = { settingsIndex: position, fromList: route.page === next.page && !route.editor && !route.taskId }
    if (returning) history.replaceState(state, '', routeHash(next))
    else history.pushState(state, '', routeHash(next))
    commit(next, position)
  }
  const navigate = (page: Page, taskId?: string) => {
    void go({ page, taskId })
  }
  const navigation: EditorNavigation = {
    editor: route.editor,
    onOpen: (mode, id = '') => {
      void go({ page: route.page, editor: { mode, id } })
    },
    onBack: () => navigate(route.page),
    onDone: () => {
      void go({ page: route.page }, true)
    },
    onDirtyChange: setDirty,
  }
  return {
    route,
    navigation,
    navigate,
    canLeave,
    reset: () => {
      history.replaceState({ settingsIndex: index.current }, '', '#overview')
      commit({ page: 'overview' }, index.current)
    },
  }
}
