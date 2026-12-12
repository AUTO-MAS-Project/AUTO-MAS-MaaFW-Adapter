<script setup lang="ts">
import type { PluginPanelContext } from '@auto-mas/host'
import { useOperationFeedback } from '../../shared/operationFeedback'
import { panelTranslator } from '../../shared/translatePanel'
import { requireSaved } from '../../shared/requireSaved'
import { computed, ref } from 'vue'
import { KeyOutlined, UndoOutlined } from '@ant-design/icons-vue'
import {
  collectHotkeyOptions,
  effectiveHotkeyValues,
  hotkeyModifierProblem,
  mergeHotkeyMap,
  parseHotkeyMap,
} from './hotkeyOptions'
import {
  canonicalHotkey,
  formatHotkey,
  hotkeyFromKeyboardEvent,
  isStorableHotkey,
  parseHotkey,
} from './maafwHotkey'
import type { MaaFWInterfacePreviewData, MaaFWOptionInfo } from '../../shared/types'

const { panel, preview, controller, resource } = defineProps<{
  panel: PluginPanelContext
  preview: MaaFWInterfacePreviewData
  controller: string
  resource: string
}>()
const t = panelTranslator(panel)
const { run, disabled } = useOperationFeedback()
const modalOpen = ref(false)
const options = computed(() => collectHotkeyOptions(preview, controller, resource))
const stored = computed(() => parseHotkeyMap(String(panel.values.value.Game?.Hotkeys ?? '')))
const values = computed(() => effectiveHotkeyValues(options.value, stored.value))
const totalHotkeys = computed(() =>
  options.value.reduce((count, item) => count + item.hotkeys.length, 0)
)
type Hotkey = MaaFWOptionInfo['hotkeys'][number]

function save(option: MaaFWOptionInfo, field: Hotkey, value: string) {
  return run(async () => {
    if (
      value &&
      (!isStorableHotkey(value) || hotkeyModifierProblem(parseHotkey(value), field.modifierCount))
    )
      throw new Error(t('invalidHotkey'))
    const next = {
      ...values.value,
      [option.name]: {
        ...values.value[option.name],
        [field.name]: canonicalHotkey(value || field.default),
      },
    }
    requireSaved(await panel.saveConfig([{ group: 'Game', field: 'Hotkeys', value: JSON.stringify(mergeHotkeyMap(stored.value, [option], next)) }], 'commit'))
  })
}

function capture(event: KeyboardEvent, option: MaaFWOptionInfo, field: Hotkey) {
  if (event.key === 'Tab') return
  event.preventDefault()
  const combo = hotkeyFromKeyboardEvent(event)
  if (combo.kind === 'combo') void save(option, field, formatHotkey(combo.keys))
  if (combo.kind === 'unsupported' || combo.kind === 'too-many-modifiers')
    panel.notify('warning', t('invalidHotkey'))
}
</script>

<template>
  <a-form-item v-if="options.length" :label="t('hotkeys')">
    <a-button size="large" :disabled="disabled" @click="modalOpen = true">
      <template #icon><KeyOutlined /></template>
      {{ t('hotkeys') }} ({{ totalHotkeys }})
    </a-button>
  </a-form-item>

  <a-modal
    v-model:open="modalOpen"
    wrap-class-name="mas-plugin-maafw_adapter"
    :title="t('hotkeys')"
    :footer="null"
    :width="640"
  >
    <div class="maafw-hotkey-modal">
      <div v-for="option in options" :key="option.name" class="maafw-hotkey-group">
        <div class="maafw-hotkey-group-title">{{ option.label || option.name }}</div>
        <a-row :gutter="16">
          <a-col v-for="field in option.hotkeys" :key="field.name" :xs="24" :md="12">
            <a-form-item :label="field.label || field.name">
              <a-input-group compact class="maafw-path-group">
                <a-input
                  size="large"
                  :value="values[option.name]?.[field.name]"
                  :placeholder="t('recordHotkey')"
                  :disabled="disabled"
                  readonly
                  @keydown="capture($event, option, field)"
                />
                <a-tooltip :title="t('reset')">
                  <a-button
                    size="large"
                    class="maafw-path-btn"
                    :disabled="disabled"
                    @click="save(option, field, '')"
                  >
                    <template #icon><UndoOutlined /></template>
                  </a-button>
                </a-tooltip>
              </a-input-group>
            </a-form-item>
          </a-col>
        </a-row>
      </div>
    </div>
  </a-modal>
</template>

<style scoped>
.maafw-hotkey-modal {
  display: flex;
  flex-direction: column;
  gap: 16px;
  max-height: 60vh;
  overflow-y: auto;
}

.maafw-hotkey-group-title {
  margin-bottom: 10px;
  font-size: 14px;
  font-weight: 600;
  color: var(--ant-color-text);
}
</style>
