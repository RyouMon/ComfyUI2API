import type { CSSProperties } from 'react'
import { Toaster as Sonner } from 'sonner'
import { useTheme } from '@/components/theme-provider'

export function Toaster({ settings = false }: { settings?: boolean }) {
  const { theme } = useTheme()
  return <Sonner theme={theme} position={settings ? 'bottom-center' : 'top-right'} closeButton duration={settings ? 3000 : 5000} className="toaster group" style={{
    '--normal-bg': 'var(--popover)', '--normal-text': 'var(--popover-foreground)',
    '--normal-border': 'var(--border)', '--border-radius': 'var(--radius)',
  } as CSSProperties} toastOptions={{ className: 'font-sans', style: { maxWidth: 'calc(100vw - 32px)' } }} />
}
