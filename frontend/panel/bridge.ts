import { computed, ref, type ComputedRef } from 'vue'
import locale from '../../src/maafw_adapter/i18n/zh-CN.json'

export type Value = string | number | boolean | null
export type Config = Record<string, Record<string, Value>>
export type Target = {
  kind: 'script' | 'setup' | 'user' | 'plan' | 'settings' | 'notification' | 'tools'
  scriptId: string | null
  userId: string | null
  planId: string | null
  configUid: string
}
export type Method = 'GET' | 'POST' | 'PUT' | 'DELETE' | 'PATCH'
export type Change = { group: string; field: string; value: Value }
export type Reply<T> = {
  ok: boolean
  status: number
  data: T & { code?: number; message?: string; detail?: string }
}

export interface HostPluginPanelContext {
  readonly target: Target
  readonly surface: Target['kind']
  readonly locale: ComputedRef<string>
  readonly locked: ComputedRef<boolean>
  readonly busy: ComputedRef<boolean>
  readonly values: ComputedRef<Config>
  readonly fieldErrors: ComputedRef<Record<string, string>>
  readonly configRevision: ComputedRef<number>
  t: (key: string, params?: Record<string, unknown>) => string
  request: (method: string, path: string, body?: unknown) => Promise<Reply<unknown>>
  saveConfig: (
    changes: Change[],
    phase?: 'draft' | 'commit'
  ) => Promise<{ ok: boolean; code?: string; message?: string }>
  pickPath: (options: {
    mode: 'file' | 'folder'
    title?: string
    defaultPath?: string
  }) => Promise<{ cancelled?: boolean; path?: string | null; ok?: boolean; code?: string }>
  confirm: (options: {
    title?: string
    message: string
    danger?: boolean
  }) => Promise<{ confirmed: boolean }>
  notify: (severity: 'info' | 'success' | 'warning' | 'error', message: string) => void
  onConfigReloaded: (listener: (revision: number) => void) => () => void
}

const prefix = 'plugins.maafw_adapter.'

export function usePanel(host: HostPluginPanelContext) {
  const working = ref(false)
  const error = ref('')
  const status = ref('')

  const config = computed<Config>(() => host.values.value ?? {})
  const localeCode = computed(() => host.locale.value)
  const target = computed(() => host.target)
  const disabled = computed(() => host.locked.value || host.busy.value || working.value)

  function t(key: string, params: Record<string, string | number> = {}) {
    // 依赖 localeCode 保证语言切换时响应式刷新
    void localeCode.value
    const full = 'panel.' + key
    const translated = host.t(full, Object.keys(params).length ? params : undefined)
    if (translated && translated !== full) return translated
    const fallback = (locale as Record<string, string>)[prefix + full] ?? key
    return fallback.replace(/\{(\w+)\}/g, (token, name) => String(params[name] ?? token))
  }

  function report(cause: unknown) {
    const message = cause instanceof Error ? cause.message : String(cause)
    error.value = message
    host.notify('error', message)
  }

  function announce(messageKeyOrText: string, severity: 'success' | 'info' = 'success') {
    status.value = messageKeyOrText
    host.notify(severity, t(messageKeyOrText))
  }

  async function run(operation: () => Promise<void>) {
    if (working.value) return
    working.value = true
    error.value = ''
    try {
      await operation()
    } catch (cause) {
      report(cause)
    } finally {
      working.value = false
    }
  }

  async function request<T>(method: Method, suffix = '', body?: unknown): Promise<T> {
    const { scriptId, userId } = host.target
    const path = userId ? `user/${scriptId}/${userId}` : `script/${scriptId}`
    const { ok, status: httpStatus, data } = (await host.request(
      method,
      `/editor/${path}${suffix}`,
      body
    )) as Reply<T>
    if (!ok || (data?.code !== undefined && data.code !== 200)) {
      const message = data?.message || data?.detail
      throw new Error(typeof message === 'string' ? message : `HTTP ${httpStatus}`)
    }
    return data
  }

  async function save(changes: Change[]) {
    const result = await host.saveConfig(changes, 'commit')
    if (!result.ok) throw new Error(result.message || '保存失败')
  }

  function saveField(group: string, field: string, value: Value) {
    return save([{ group, field, value }])
  }

  function value(group: string, field: string) {
    return config.value[group]?.[field]
  }

  function fieldError(group: string, field: string) {
    return host.fieldErrors.value[`${group}.${field}`]
  }

  async function pickPath(mode: 'file' | 'folder', defaultPath?: string) {
    const reply = await host.pickPath({ mode, defaultPath })
    return reply.path ?? null
  }

  async function confirm(message: string, danger = false) {
    return (await host.confirm({ message, danger })).confirmed
  }

  return {
    host,
    config,
    locale: localeCode,
    target,
    disabled,
    working,
    error,
    status,
    t,
    announce,
    request,
    save,
    saveField,
    value,
    fieldError,
    pickPath,
    confirm,
    run,
  }
}

export type Panel = ReturnType<typeof usePanel>
