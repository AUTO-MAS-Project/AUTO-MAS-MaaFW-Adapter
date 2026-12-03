import type { PluginPanelContext } from '@auto-mas/host'

export async function requestEditor<T>(
  panel: PluginPanelContext,
  method: 'GET' | 'POST' | 'PUT' | 'DELETE' | 'PATCH',
  suffix = '',
  body?: unknown
): Promise<T> {
  const { scriptId, userId } = panel.target
  const path = userId ? `user/${scriptId}/${userId}` : `script/${scriptId}`
  const { ok, status, data } = await panel.request<T>(method, `/editor/${path}${suffix}`, body)
  if (!ok || (data?.code !== undefined && data.code !== 200)) {
    const message = data?.message || data?.detail
    throw new Error(typeof message === 'string' ? message : `HTTP ${status}`)
  }
  return data
}
