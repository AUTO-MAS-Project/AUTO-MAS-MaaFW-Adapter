import { inject, provide, ref, shallowReactive, type InjectionKey } from 'vue'
import type { Panel } from '../../shared/bridge'

export const queuePanelKey: InjectionKey<Panel> = Symbol('MaaFW queue panel')
const assetUrlKey: InjectionKey<(path?: string | null) => string> = Symbol('MaaFW queue assets')

export function provideMaaFWAssets(panel: Panel) {
  const assets = shallowReactive(new Map<string, string>())
  const pending = new Set<string>()
  const revision = ref(0)

  function assetUrl(raw?: string | null): string {
    const path = raw?.trim()
    if (!path) return ''
    if (/^(https?:\/\/|data:image\/)/i.test(path)) return path
    const requestedRevision = revision.value
    if (assets.has(path)) return assets.get(path)!
    if (!pending.has(path)) {
      pending.add(path)
      void panel.request<{ url: string | null }>('POST', '/asset', { path }).then(
        ({ url }) => {
          if (requestedRevision !== revision.value) return
          pending.delete(path)
          assets.set(path, url ?? '')
        },
        (error: Error) => {
          if (requestedRevision !== revision.value) return
          pending.delete(path)
          assets.set(path, '')
          panel.host.notify('error', error.message)
        }
      )
    }
    return ''
  }

  provide(assetUrlKey, assetUrl)
  return {
    assetUrl,
    clearAssets() {
      revision.value += 1
      pending.clear()
      assets.clear()
    },
  }
}

export function useMaaFWAssets() {
  return { panel: inject(queuePanelKey)!, assetUrl: inject(assetUrlKey)! }
}
