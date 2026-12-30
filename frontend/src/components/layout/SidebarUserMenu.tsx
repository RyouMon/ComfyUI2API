import { ChevronsUpDown, LogOut, Settings, User } from 'lucide-react'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'

interface SidebarUserMenuProps {
  authRequired?: boolean
  onOpenSettings?: () => void
  onLogout?: () => void
}

export function SidebarUserMenu({ authRequired = true, onOpenSettings, onLogout }: SidebarUserMenuProps) {
  const statusText = authRequired ? '已登录' : '免密访问'

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label="打开用户菜单"
          className="flex min-h-12 w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm text-sidebar-foreground outline-none ring-sidebar-ring transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-2 data-[state=open]:bg-sidebar-accent data-[state=open]:text-sidebar-accent-foreground"
        >
          <span
            aria-hidden="true"
            className="flex size-8 shrink-0 items-center justify-center rounded-full bg-sidebar-accent text-sidebar-foreground ring-1 ring-sidebar-border"
          >
            <User className="size-4" />
          </span>
          <span className="grid min-w-0 flex-1 leading-tight">
            <span className="truncate text-sm font-medium">管理员</span>
            <span className="truncate text-xs text-muted-foreground">{statusText}</span>
          </span>
          <ChevronsUpDown aria-hidden="true" className="ml-auto size-4 shrink-0 text-muted-foreground" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        side="top"
        align="start"
        sideOffset={6}
        className="w-[var(--radix-dropdown-menu-trigger-width)] min-w-52 rounded-xl p-1.5"
      >
        <DropdownMenuLabel className="flex items-center gap-2.5 px-2 py-1.5 font-normal">
          <span
            aria-hidden="true"
            className="flex size-8 shrink-0 items-center justify-center rounded-full bg-muted text-foreground ring-1 ring-border"
          >
            <User className="size-4" />
          </span>
          <span className="grid min-w-0 flex-1 leading-tight">
            <span className="truncate text-sm font-medium text-foreground">管理员</span>
            <span className="truncate text-xs text-muted-foreground">{statusText}</span>
          </span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        {onOpenSettings && (
          <>
            <DropdownMenuItem onSelect={onOpenSettings} className="cursor-pointer rounded-lg py-2">
              <Settings className="size-4" />
              <span>设置</span>
            </DropdownMenuItem>
            <DropdownMenuSeparator />
          </>
        )}
        <DropdownMenuItem
          onSelect={onLogout}
          className="cursor-pointer rounded-lg py-2 text-destructive-soft focus:bg-destructive-surface focus:text-destructive-soft"
        >
          <LogOut className="size-4" />
          <span>退出登录</span>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
