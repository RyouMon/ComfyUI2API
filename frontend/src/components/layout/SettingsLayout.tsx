import { useLayoutEffect, useRef, type ReactNode } from 'react'
import { ArrowLeft, Loader2, Pencil, Plus, Save, Search, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'

export function SettingsHeading({ title, description, children }: { title: string; description: ReactNode; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-4">
      <div className="space-y-1.5">
        <h2 className="text-2xl font-semibold tracking-tight">{title}</h2>
        <p className="text-sm leading-6 text-muted-foreground">{description}</p>
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </div>
  )
}

export function SettingsSearch({
  label,
  value,
  onChange,
  className,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  className?: string
}) {
  const input = useRef<HTMLInputElement>(null)
  return (
    <div className={cn('relative w-full sm:max-w-sm', className)}>
      <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
      <Input
        ref={input}
        aria-label={label}
        placeholder={label}
        className="h-10 px-9"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Escape') onChange('')
        }}
      />
      {value && (
        <Button
          type="button"
          size="icon"
          variant="ghost"
          className="absolute right-0.5 top-0.5"
          aria-label="清空搜索"
          onClick={() => {
            onChange('')
            input.current?.focus()
          }}
        >
          <X />
        </Button>
      )}
    </div>
  )
}

export function EmptyList({ filtered, onReset, children }: { filtered: boolean; onReset: () => void; children: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-3 px-4 py-12 text-center text-sm text-muted-foreground" role="status">
      {filtered ? (
        <>
          <span>没有符合条件的结果</span>
          <Button type="button" variant="outline" onClick={onReset}>
            清除筛选
          </Button>
        </>
      ) : (
        children
      )}
    </div>
  )
}

export function SettingsList({
  title,
  description,
  createLabel,
  onNew,
  searchLabel,
  search,
  setSearch,
  count,
  children,
}: {
  title: string
  description: string
  createLabel: string
  onNew: () => void
  searchLabel: string
  search: string
  setSearch: (value: string) => void
  count: number
  children: ReactNode
}) {
  return (
    <div className="space-y-6">
      <SettingsHeading title={title} description={description}>
        <Button type="button" data-focus-key="new" onClick={onNew}>
          <Plus />
          {createLabel}
        </Button>
      </SettingsHeading>
      <div className="space-y-3">
        <div className="flex items-center justify-between gap-3">
          <SettingsSearch label={searchLabel} value={search} onChange={setSearch} />
          <span role="status" className="shrink-0 text-sm tabular-nums text-muted-foreground">
            共 {count} 项
          </span>
        </div>
        <div className="divide-y rounded-xl border bg-card">
          {count ? (
            children
          ) : (
            <EmptyList filtered={!!search} onReset={() => setSearch('')}>
              暂无配置，点击「{createLabel}」开始。
            </EmptyList>
          )}
        </div>
      </div>
    </div>
  )
}

export function EnabledStatus({ enabled }: { enabled: boolean }) {
  return (
    <span className={cn('inline-flex shrink-0 items-center gap-2 text-sm', enabled ? 'text-success' : 'text-muted-foreground')}>
      <span aria-hidden="true" className={cn('size-1.5 rounded-full', enabled ? 'bg-success' : 'bg-muted-foreground')} />
      {enabled ? '已启用' : '已停用'}
    </span>
  )
}

export function SettingsRow({
  id,
  name,
  detail,
  enabled,
  onEdit,
  summary,
  action,
}: {
  id: string
  name: string
  detail: ReactNode
  enabled: boolean
  onEdit: () => void
  summary: ReactNode
  action?: ReactNode
}) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 px-4 py-4 first:rounded-t-xl last:rounded-b-xl hover:bg-muted/25 sm:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)_auto_auto] sm:px-5">
      <div className="min-w-0 space-y-1">
        <p className="break-words text-sm font-medium [overflow-wrap:anywhere]">{name}</p>
        <p className="break-all text-xs leading-5 text-muted-foreground">{detail}</p>
      </div>
      <div className="col-start-1 row-start-2 min-w-0 break-words text-sm text-muted-foreground sm:col-start-auto sm:row-start-auto">{summary}</div>
      <EnabledStatus enabled={enabled} />
      <div className={cn('flex flex-wrap items-center justify-end gap-1 sm:col-span-1', action && 'col-span-2')}>
        {action}
        <EditButton id={id} name={name} onClick={onEdit} />
      </div>
    </div>
  )
}

export function EditButton({ id, name, onClick, disabled }: { id: string; name: string; onClick: () => void; disabled?: boolean }) {
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      className="h-9"
      data-focus-key={'edit-' + id}
      disabled={disabled}
      aria-label={'编辑 ' + name}
      onClick={onClick}
    >
      <Pencil className="size-3.5" />
      编辑
    </Button>
  )
}

export function MissingItem({ onBack }: { onBack: () => void }) {
  return (
    <div className="space-y-4">
      <h2 className="text-xl font-semibold">找不到这项配置</h2>
      <p className="text-sm text-muted-foreground">配置可能已删除，或当前浏览器没有对应的本地草稿。</p>
      <Button type="button" variant="outline" onClick={onBack}>
        <ArrowLeft />
        返回列表
      </Button>
    </div>
  )
}

export function EditorHeader({
  title,
  status,
  onBack,
  saving,
  saveLabel,
  disabled,
  onSave,
  form,
  children,
}: {
  title: string
  status?: ReactNode
  onBack: () => void
  saving: boolean
  saveLabel: string
  disabled?: boolean
  onSave?: () => void
  form?: string
  children?: ReactNode
}) {
  return (
    <div className="sticky top-0 z-20 space-y-3 border-b bg-background py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button type="button" variant="ghost" className="-ml-2 px-2 text-muted-foreground" disabled={saving} onClick={onBack}>
          <ArrowLeft />
          返回列表
        </Button>
        <div className="flex items-center gap-3">
          {status && (
            <span role="status" className="hidden text-xs text-muted-foreground sm:inline-flex sm:items-center sm:gap-1.5">
              {status}
            </span>
          )}
          <Button type={form ? 'submit' : 'button'} form={form} onClick={onSave} disabled={saving || disabled}>
            {saving ? <Loader2 className="animate-spin" /> : <Save />}
            {saving ? '保存中…' : saveLabel}
          </Button>
        </div>
      </div>
      <h2 className="truncate text-xl font-semibold tracking-tight sm:text-2xl" title={title}>
        {title}
      </h2>
      {status && (
        <div role="status" className="flex items-center gap-1.5 text-xs text-muted-foreground sm:hidden">
          {status}
        </div>
      )}
      {children}
    </div>
  )
}

// Attach to the scroll container, which survives list/detail transitions within a section.
export function SettingsContent({ detail, children }: { detail: string; children: ReactNode }) {
  const pane = useRef<HTMLDivElement>(null)
  const list = useRef({ top: 0, focus: '' })
  useLayoutEffect(() => {
    const element = pane.current!
    element.scrollTop = detail ? 0 : list.current.top
    const target = !detail && list.current.focus ? element.querySelector<HTMLElement>(list.current.focus) : null
    const focusTarget = target ?? element
    focusTarget.focus({ preventScroll: true })
  }, [detail])
  return (
    <div
      ref={pane}
      data-settings-scroll=""
      tabIndex={-1}
      className="min-h-0 flex-1 overflow-y-auto overscroll-contain scroll-pt-48 outline-none"
      onScroll={(event) => {
        if (!detail) list.current.top = event.currentTarget.scrollTop
      }}
      onFocus={(event) => {
        if (detail || event.target === pane.current) return
        const attr = event.target.hasAttribute('data-focus-key') ? 'data-focus-key' : 'aria-label'
        const key = event.target.getAttribute(attr)
        list.current.focus = key ? '[' + attr + '="' + CSS.escape(key) + '"]' : ''
      }}
    >
      <div className={cn('min-w-0 pb-8 pr-1 lg:pl-8 lg:pr-3', !detail && 'pt-5 lg:pt-8')}>{children}</div>
    </div>
  )
}
