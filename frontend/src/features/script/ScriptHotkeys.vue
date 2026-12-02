<script setup lang="ts">
import { computed, ref } from 'vue'
import { KeyOutlined, UndoOutlined } from '@ant-design/icons-vue'
import type { Panel } from '../../shared/bridge'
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
  panel: Panel
  preview: MaaFWInterfacePreviewData
  controller: string
  resource: string
}>()
const { t } = panel
const modalOpen = ref(false)
const options = computed(() => collectHotkeyOptions(preview, controller, resource))
const stored = computed(() => parseHotkeyMap(String(panel.value('Game', 'Hotkeys') ?? '')))
const values = computed(() => effectiveHotkeyValues(options.value, stored.value))
const totalHotkeys = computed(() =>
  options.value.reduce((count, item) => count + item.hotkeys.length, 0)
)
type Hotkey = MaaFWOptionInfo['hotkeys'][number]

function save(option: MaaFWOptionInfo, field: Hotkey, value: string) {
  return panel.run(async () => {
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
    await panel.saveField(
      'Game',
      'Hotkeys',
      JSON.stringify(mergeHotkeyMap(stored.value, [option], next))
    )
  })
}

function capture(event: KeyboardEvent, option: MaaFWOptionInfo, field: Hotkey) {
  if (event.key === 'Tab') return
  event.preventDefault()
  const combo = hotkeyFromKeyboardEvent(event)
  if (combo.kind === 'combo') void save(option, field, formatHotkey(combo.keys))
  if (combo.kind === 'unsupported' || combo.kind === 'too-many-modifiers')
    panel.host.notify('warning', t('invalidHotkey'))
}
</script>

<template>
  <a-form-item v-if="options.length" :label="t('hotkeys')">
    <a-button size="large" :disabled="panel.disabled.value" @click="modalOpen = true">
      <template #icon><KeyOutlined /></template>
      {{ t('hotkeys') }} ({{ totalHotkeys }})
    </a-button>
  </a-form-item>

  <a-modal
    v-model:open="modalOpen"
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
                  :disabled="panel.disabled.value"
                  readonly
                  @keydown="capture($event, option, field)"
                />
                <a-tooltip :title="t('reset')">
                  <a-button
                    size="large"
                    class="maafw-path-btn"
                    :disabled="panel.disabled.value"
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
