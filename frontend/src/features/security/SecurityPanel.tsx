import { useEffect, useLayoutEffect, useState, type FormEvent } from 'react'
import { Copy, Eye, EyeOff, Loader2, RefreshCw, Save } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '@/lib/api'
import { Button } from '@/components/ui/button'
import { type ConfirmOptions, useConfirm } from '@/components/ui/confirm-dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

function generateApiKey(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(32))
  return btoa(String.fromCharCode(...bytes))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/g, '')
}

type CredentialFieldProps = {
  id: string
  label: string
  value: string
  onChange: (value: string) => void
  autoComplete: 'current-password' | 'new-password' | 'off'
  required?: boolean
  hint?: string
  error?: string
}

function CredentialField({ id, label, value, onChange, autoComplete, required, hint, error }: CredentialFieldProps) {
  const [visible, setVisible] = useState(false)
  return (
    <div className="min-w-0 space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <div className="relative">
        <Input
          id={id}
          className="h-11 pr-12 md:h-9"
          type={visible ? 'text' : 'password'}
          value={value}
          autoComplete={autoComplete}
          autoCapitalize="none"
          spellCheck={false}
          required={required}
          aria-invalid={!!error}
          aria-describedby={error || hint ? id + '-help' : undefined}
          onChange={(event) => onChange(event.target.value)}
        />
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="absolute inset-y-0 right-0 size-11 text-muted-foreground md:size-9"
          onClick={() => setVisible(!visible)}
          aria-label={(visible ? '隐藏' : '显示') + label}
          aria-controls={id}
        >
          {visible ? <EyeOff /> : <Eye />}
        </Button>
      </div>
      {error ? (
        <p id={id + '-help'} role="alert" className="text-sm text-destructive-soft">
          {error}
        </p>
      ) : (
        hint && (
          <p id={id + '-help'} className="text-xs leading-5 text-muted-foreground">
            {hint}
          </p>
        )
      )}
    </div>
  )
}

type Props = {
  onPasswordChanged: () => void
  onDirtyChange: (dirty: boolean) => void
}

const currentHint = '网关未启用身份验证时可留空。'

const sectionLayout = 'grid min-w-0 gap-5 p-4 sm:p-6 md:grid-cols-[minmax(0,1fr)_minmax(0,2fr)] md:gap-8'

export function SecurityPanel({ onPasswordChanged, onDirtyChange }: Props) {
  const { confirm, dialog } = useConfirm()
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [savedKey, setSavedKey] = useState<string | null>(null)
  const [apiKey, setApiKey] = useState('')
  const [keyPassword, setKeyPassword] = useState('')
  const [loadError, setLoadError] = useState('')
  const [retry, setRetry] = useState(0)
  const [saving, setSaving] = useState<'password' | 'key' | null>(null)
  const keyChanged = savedKey !== null && savedKey !== apiKey
  const passwordDirty = Boolean(currentPassword || newPassword || confirmPassword)
  const keyDirty = keyChanged || Boolean(keyPassword)
  const mismatch = Boolean(confirmPassword && confirmPassword !== newPassword)
  const invalidKey = /\s/.test(apiKey)

  useLayoutEffect(() => {
    onDirtyChange(passwordDirty || keyDirty)
  }, [onDirtyChange, passwordDirty, keyDirty])

  useEffect(() => {
    const controller = new AbortController()
    void api('/auth/api-key/settings', { signal: controller.signal })
      .then((payload) => {
        if (controller.signal.aborted) return
        const key = typeof payload?.api_key === 'string' ? payload.api_key : ''
        setSavedKey(key)
        setApiKey(key)
      })
      .catch((error) => {
        if (!controller.signal.aborted) setLoadError(error instanceof Error ? error.message : '请稍后重试')
      })
    return () => controller.abort()
  }, [retry])

  const submitPassword = passwordHandler({
    saving,
    mismatch,
    newPassword,
    keyChanged,
    confirm,
    setSaving,
    currentPassword,
    confirmPassword,
    onDirtyChange,
    onPasswordChanged,
  })

  const { saveKey, copyKey } = keyActions({
    saving,
    keyChanged,
    invalidKey,
    apiKey,
    confirm,
    savedKey,
    setSaving,
    keyPassword,
    setSavedKey,
    setApiKey,
    setKeyPassword,
  })

  return (
    <div className="min-w-0 space-y-6">
      <header className="space-y-1.5">
        <h2 className="text-2xl font-semibold tracking-tight">安全设置</h2>
        <p className="text-sm text-muted-foreground">管理登录密码和外部应用访问网关的凭据。</p>
      </header>
      <div className="divide-y rounded-xl border bg-card text-card-foreground">
        {renderPasswordForm({
          submitPassword,
          saving,
          currentPassword,
          setCurrentPassword,
          newPassword,
          setNewPassword,
          confirmPassword,
          setConfirmPassword,
          mismatch,
          passwordDirty,
        })}
        {renderKeyForm({
          saveKey,
          loadError,
          setLoadError,
          setRetry,
          savedKey,
          saving,
          apiKey,
          setApiKey,
          invalidKey,
          keyChanged,
          copyKey,
          keyPassword,
          setKeyPassword,
          keyDirty,
        })}
      </div>
      {dialog}
    </div>
  )
}

type KeyActionsOptions = {
  saving: string | null
  keyChanged: boolean
  invalidKey: boolean
  apiKey: string
  confirm: (next: ConfirmOptions) => Promise<boolean>
  savedKey: string | null
  setSaving: React.Dispatch<React.SetStateAction<'password' | 'key' | null>>
  keyPassword: string
  setSavedKey: React.Dispatch<React.SetStateAction<string | null>>
  setApiKey: React.Dispatch<React.SetStateAction<string>>
  setKeyPassword: React.Dispatch<React.SetStateAction<string>>
}

function keyActions({
  saving,
  keyChanged,
  invalidKey,
  apiKey,
  confirm,
  savedKey,
  setSaving,
  keyPassword,
  setSavedKey,
  setApiKey,
  setKeyPassword,
}: KeyActionsOptions) {
  const saveKey = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (saving || !keyChanged || invalidKey || !apiKey) return
    if (
      !(await confirm({
        title: savedKey ? '替换长期 API Key？' : '启用长期 API Key？',
        description: savedKey ? '旧 Key 将立即失效。请同步更新所有使用旧 Key 的客户端。' : '请先妥善保管新 Key。保存后，调用网关需要身份验证。',
        confirmLabel: savedKey ? '确认替换' : '确认启用',
        destructive: Boolean(savedKey),
      }))
    )
      return
    setSaving('key')
    try {
      const response = await api('/auth/api-key/settings', {
        method: 'POST',
        body: JSON.stringify({ current_password: keyPassword, api_key: apiKey }),
      })
      const key = typeof response?.api_key === 'string' ? response.api_key : apiKey
      setSavedKey(key)
      setApiKey(key)
      setKeyPassword('')
      toast.success('API Key 已保存', { description: savedKey ? '旧 Key 已失效' : '新 Key 已启用' })
    } catch (error) {
      toast.error('保存 API Key 失败', { description: error instanceof Error ? error.message : '请稍后重试' })
    } finally {
      setSaving(null)
    }
  }

  const copyKey = async () => {
    try {
      await navigator.clipboard.writeText(apiKey)
      toast.success(keyChanged ? '已复制新 Key，保存后生效' : '已复制 API Key')
    } catch {
      toast.error('复制失败，请显示 API Key 后手动复制')
    }
  }
  return { saveKey, copyKey }
}

type PasswordHandlerOptions = {
  saving: string | null
  mismatch: boolean
  newPassword: string
  keyChanged: boolean
  confirm: (next: ConfirmOptions) => Promise<boolean>
  setSaving: React.Dispatch<React.SetStateAction<'password' | 'key' | null>>
  currentPassword: string
  confirmPassword: string
  onDirtyChange: (dirty: boolean) => void
  onPasswordChanged: () => void
}

function passwordHandler({
  saving,
  mismatch,
  newPassword,
  keyChanged,
  confirm,
  setSaving,
  currentPassword,
  confirmPassword,
  onDirtyChange,
  onPasswordChanged,
}: PasswordHandlerOptions) {
  return async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (saving || mismatch || !newPassword.trim()) return
    if (
      keyChanged &&
      !(await confirm({
        title: '修改密码并放弃 API Key 更改？',
        description: '修改密码后需要重新登录。未保存的 API Key 会丢失，原有 Key 仍有效。',
        confirmLabel: '继续修改密码',
        cancelLabel: '返回设置',
        destructive: true,
      }))
    )
      return
    setSaving('password')
    try {
      await api('/auth/password', {
        method: 'POST',
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword, confirm_password: confirmPassword }),
      })
      toast.success('密码已修改，请使用新密码重新登录')
      onDirtyChange(false)
      onPasswordChanged()
    } catch (error) {
      toast.error('修改密码失败', { description: error instanceof Error ? error.message : '请稍后重试' })
    } finally {
      setSaving(null)
    }
  }
}

type RenderKeyFormOptions = {
  saveKey: (event: FormEvent<HTMLFormElement>) => Promise<void>
  loadError: string
  setLoadError: React.Dispatch<React.SetStateAction<string>>
  setRetry: React.Dispatch<React.SetStateAction<number>>
  savedKey: string | null
  saving: string | null
  apiKey: string
  setApiKey: React.Dispatch<React.SetStateAction<string>>
  invalidKey: boolean
  keyChanged: boolean
  copyKey: () => Promise<void>
  keyPassword: string
  setKeyPassword: React.Dispatch<React.SetStateAction<string>>
  keyDirty: boolean
}

function renderKeyForm({
  saveKey,
  loadError,
  setLoadError,
  setRetry,
  savedKey,
  saving,
  apiKey,
  setApiKey,
  invalidKey,
  keyChanged,
  copyKey,
  keyPassword,
  setKeyPassword,
  keyDirty,
}: RenderKeyFormOptions) {
  return (
    <form className={sectionLayout} aria-labelledby="key-heading" onSubmit={saveKey}>
      <div className="space-y-2">
        <h3 id="key-heading" className="font-semibold">
          长期 API Key
        </h3>
        <p className="text-sm leading-relaxed text-muted-foreground">用于 API 和 MCP 调用。替换后旧 Key 立即失效。</p>
        <details className="text-sm">
          <summary className="cursor-pointer rounded-sm py-2 font-medium focus-visible:ring-2 focus-visible:ring-ring">查看请求头示例</summary>
          <p className="text-xs leading-5 text-muted-foreground">任选一种请求头</p>
          <code className="mt-1 block break-all text-xs">Authorization: Bearer &lt;API Key&gt;</code>
          <code className="mt-1 block break-all text-xs">X-API-Key: &lt;API Key&gt;</code>
        </details>
      </div>
      {loadError ? (
        <div className="space-y-3">
          <p role="alert" className="break-words text-sm text-destructive-soft">
            读取 API Key 失败。{loadError}
          </p>
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              setLoadError('')
              setRetry((n) => n + 1)
            }}
          >
            <RefreshCw />
            重新读取
          </Button>
        </div>
      ) : savedKey === null ? (
        <p role="status" className="text-sm text-muted-foreground">
          正在读取 API Key…
        </p>
      ) : (
        <fieldset className="min-w-0 space-y-4" disabled={!!saving}>
          {renderKeyInput({ apiKey, setApiKey, invalidKey, keyChanged, savedKey })}
          <div className="flex flex-wrap gap-2">
            <Button type="button" variant="outline" onClick={() => setApiKey(generateApiKey())}>
              <RefreshCw />
              生成随机 Key
            </Button>
            <Button type="button" variant="outline" disabled={!apiKey || invalidKey} onClick={() => void copyKey()}>
              <Copy />
              {keyChanged ? '复制新 Key' : '复制 Key'}
            </Button>
          </div>
          <CredentialField
            id="key-password"
            label="当前密码"
            value={keyPassword}
            onChange={setKeyPassword}
            autoComplete="current-password"
            hint={currentHint}
          />
          <div className="flex flex-wrap justify-end gap-2">
            {keyDirty && (
              <Button
                variant="ghost"
                type="button"
                onClick={() => {
                  setApiKey(savedKey)
                  setKeyPassword('')
                }}
              >
                撤销更改
              </Button>
            )}
            <Button type="submit" disabled={!!saving || !keyChanged || invalidKey || !apiKey}>
              {saving === 'key' ? <Loader2 className="animate-spin" /> : <Save />}
              {saving === 'key' ? '正在保存…' : '保存 API Key'}
            </Button>
          </div>
        </fieldset>
      )}
    </form>
  )
}

type RenderKeyInputOptions = { apiKey: string; setApiKey: any; invalidKey: boolean; keyChanged: boolean; savedKey: string }

function renderKeyInput({ apiKey, setApiKey, invalidKey, keyChanged, savedKey }: RenderKeyInputOptions) {
  return (
    <CredentialField
      id="api-key"
      label="API Key"
      value={apiKey}
      onChange={setApiKey}
      autoComplete="off"
      required
      error={invalidKey ? 'API Key 不能包含空白字符。' : keyChanged && !apiKey ? '请输入新 Key 或恢复原值。' : undefined}
      hint={keyChanged ? '新 Key 尚未保存。' : savedKey ? '当前 Key 已生效。' : '尚未配置，可自行输入或生成随机 Key。'}
    />
  )
}

type RenderPasswordFormOptions = {
  submitPassword: (event: FormEvent<HTMLFormElement>) => Promise<void>
  saving: string | null
  currentPassword: string
  setCurrentPassword: React.Dispatch<React.SetStateAction<string>>
  newPassword: string
  setNewPassword: React.Dispatch<React.SetStateAction<string>>
  confirmPassword: string
  setConfirmPassword: React.Dispatch<React.SetStateAction<string>>
  mismatch: boolean
  passwordDirty: boolean
}

function renderPasswordForm({
  submitPassword,
  saving,
  currentPassword,
  setCurrentPassword,
  newPassword,
  setNewPassword,
  confirmPassword,
  setConfirmPassword,
  mismatch,
  passwordDirty,
}: RenderPasswordFormOptions) {
  return (
    <form className={sectionLayout} aria-labelledby="password-heading" onSubmit={submitPassword}>
      <div className="space-y-2">
        <h3 id="password-heading" className="font-semibold">
          登录密码
        </h3>
        <p className="text-sm leading-relaxed text-muted-foreground">保存后需重新登录管理台。长期 API Key 保持不变。</p>
      </div>
      <fieldset className="min-w-0 space-y-4" disabled={!!saving}>
        <CredentialField
          id="current-password"
          label="当前密码"
          value={currentPassword}
          onChange={setCurrentPassword}
          autoComplete="current-password"
          hint={currentHint}
        />
        <CredentialField
          id="new-password"
          label="新密码"
          value={newPassword}
          onChange={setNewPassword}
          autoComplete="new-password"
          required
          error={newPassword && !newPassword.trim() ? '密码不能全为空白字符' : undefined}
        />
        <CredentialField
          id="confirm-password"
          label="确认新密码"
          value={confirmPassword}
          onChange={setConfirmPassword}
          autoComplete="new-password"
          required
          error={mismatch ? '两次输入的密码不一致，请检查后重试。' : undefined}
        />
        <div className="flex flex-wrap justify-end gap-2">
          {passwordDirty && (
            <Button
              variant="ghost"
              type="button"
              onClick={() => {
                setCurrentPassword('')
                setNewPassword('')
                setConfirmPassword('')
              }}
            >
              清空输入
            </Button>
          )}
          <Button type="submit" disabled={!!saving || !newPassword.trim() || !confirmPassword || mismatch}>
            {saving === 'password' ? <Loader2 className="animate-spin" /> : <Save />}
            {saving === 'password' ? '正在保存…' : '保存新密码'}
          </Button>
        </div>
      </fieldset>
    </form>
  )
}
