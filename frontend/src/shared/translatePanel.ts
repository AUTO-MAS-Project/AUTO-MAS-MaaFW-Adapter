import type { PluginPanelContext } from '@auto-mas/host'

export function panelTranslator(panel: PluginPanelContext) {
  return (key: string, params?: Record<string, string | number>) => {
    void panel.locale.value
    const fullKey = 'panel.' + key
    const translated = panel.t(fullKey, params)
    return translated && translated !== fullKey ? translated : key
  }
}

export type PanelTranslator = ReturnType<typeof panelTranslator>
