import type { ReactNode } from 'react'
import { LogOut, MessageCircle, Settings } from 'lucide-react'
import { AppMark } from './AppMark'
import { ThemeToggle } from './ThemeToggle'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'

interface WorkspaceHeaderProps {
  title: string
  isChat: boolean
  navigationTrigger?: ReactNode
  onSwitchWorkspace: () => void
  onLogout: () => void
}

export function WorkspaceHeader({ title, isChat, navigationTrigger, onSwitchWorkspace, onLogout }: WorkspaceHeaderProps) {
  const destination = isChat ? '设置' : '返回对话'
  const SwitchIcon = isChat ? Settings : MessageCircle

  return (
    <header className="relative z-40 h-16 shrink-0 border-b bg-background/85 backdrop-blur-md supports-[backdrop-filter]:bg-background/75">
      <div className="workspace-frame flex h-full items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2 sm:gap-3">
          {navigationTrigger}
          <AppMark className={isChat ? 'size-8 sm:size-9' : 'hidden size-9 lg:block'} />
          <div className="min-w-0 sm:flex sm:items-center sm:gap-4">
            <span className="block truncate text-sm font-semibold leading-5">ComfyUI2API</span>
            <span aria-hidden="true" className="hidden h-4 w-px shrink-0 bg-border sm:block" />
            <h1
              id="workspace-title"
              title={title}
              className="truncate text-xs leading-4 text-muted-foreground sm:text-sm sm:font-medium sm:text-foreground"
            >
              {title}
            </h1>
          </div>
        </div>
        <TooltipProvider delayDuration={300}>
          <div className="flex shrink-0 items-center gap-1">
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label="退出登录"
                  title="退出登录"
                  onClick={onLogout}
                  className="text-muted-foreground hover:bg-destructive/10 hover:text-destructive focus-visible:text-destructive"
                >
                  <LogOut className="size-4" />
                </Button>
              </TooltipTrigger>
              <TooltipContent side="bottom">退出登录</TooltipContent>
            </Tooltip>
            <ThemeToggle />
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  aria-label={destination}
                  title={destination}
                  onClick={onSwitchWorkspace}
                  className="h-9 w-9 px-0 sm:w-auto sm:px-3"
                >
                  <SwitchIcon className="size-4" />
                  <span className="hidden sm:inline">{destination}</span>
                </Button>
              </TooltipTrigger>
              <TooltipContent side="bottom">{destination}</TooltipContent>
            </Tooltip>
          </div>
        </TooltipProvider>
      </div>
    </header>
  )
}
