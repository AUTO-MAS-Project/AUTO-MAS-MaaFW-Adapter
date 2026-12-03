import type { PluginPanelSaveResult } from '@auto-mas/host'

export function requireSaved(result: PluginPanelSaveResult) {
  if (!result.ok) throw new Error(result.message || '保存失败')
}
