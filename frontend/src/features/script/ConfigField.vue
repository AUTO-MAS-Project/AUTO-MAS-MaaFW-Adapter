<script setup lang="ts">
import type { PluginPanelContext, PluginPanelValue } from '@auto-mas/host'
import { selectPopup } from '../../shared/popup'
import { useOperationFeedback } from '../../shared/operationFeedback'
import { panelTranslator } from '../../shared/translatePanel'
import { requireSaved } from '../../shared/requireSaved'
import { computed, ref, watch } from 'vue'
import { FolderOpenOutlined, QuestionCircleOutlined } from '@ant-design/icons-vue'
import { SwitchTile } from '@auto-mas/ui'

const props = defineProps<{
  panel: PluginPanelContext
  group: string
  field: string
  kind?: 'file' | 'number' | 'select' | 'toggle'
  choices?: string[]
  hint?: string
  readonly?: boolean
  placeholder?: string
  min?: number
  max?: number
}>()

const t = panelTranslator(props.panel)
const { run, disabled } = useOperationFeedback()
const currentValue = computed(() => {
  void props.panel.configRevision.value
  return props.panel.values.value[props.group]?.[props.field]
})
const fieldError = computed(() => props.panel.fieldErrors.value[`${props.group}.${props.field}`])
const textDraft = ref(String(currentValue.value ?? ''))
const numberDraft = ref<number | null>(
  typeof currentValue.value === 'number' ? currentValue.value : null
)

watch(currentValue, next => {
  textDraft.value = String(next ?? '')
  numberDraft.value = typeof next === 'number' ? next : null
})

async function saveField(value: PluginPanelValue) {
  const { panel, group, field } = props
  requireSaved(await panel.saveConfig([{ group, field, value }], 'commit'))
}

function save(value: PluginPanelValue) {
  if (value === currentValue.value) return
  return run(() => saveField(value))
}

function commitText() {
  const next = props.kind === 'file' ? textDraft.value || null : textDraft.value
  return save(next)
}

function commitNumber() {
  if (numberDraft.value === null || Number.isNaN(numberDraft.value)) return
  return save(numberDraft.value)
}

function pick() {
  return run(async () => {
    const current = currentValue.value
    const { path } = await props.panel.pickPath({
      mode: 'file',
      defaultPath: typeof current === 'string' ? current : undefined,
    })
    if (path) await saveField(path)
  })
}
</script>

<template>
  <SwitchTile
    v-if="kind === 'toggle'"
    :title="t(field)"
    :description="hint"
    :checked="currentValue === true"
    :disabled="disabled || props.readonly"
    @change="(checked: boolean) => save(checked)"
  />
  <a-form-item
    v-else
    :validate-status="fieldError ? 'error' : undefined"
    :help="fieldError"
  >
    <template #label>
      <a-tooltip v-if="hint" :title="hint">
        <span class="maafw-form-label">
          {{ t(field) }}
          <QuestionCircleOutlined class="maafw-help-icon" aria-hidden="true" />
        </span>
      </a-tooltip>
      <span v-else class="maafw-form-label">{{ t(field) }}</span>
    </template>

    <a-select
      v-if="kind === 'select'"
      v-bind="selectPopup"
      size="large"
      :value="currentValue ? String(currentValue) : undefined"
      :disabled="disabled"
      style="width: 100%"
      @change="(val: unknown) => save(String(val ?? ''))"
    >
      <a-select-option v-for="choice in choices" :key="choice" :value="choice">
        {{ t(choice) }}
      </a-select-option>
    </a-select>

    <a-input-group v-else-if="kind === 'file'" compact class="maafw-path-group">
      <a-input
        v-model:value="textDraft"
        size="large"
        :disabled="disabled"
        :placeholder="placeholder"
        allow-clear
        @blur="commitText"
        @press-enter="commitText"
      />
      <a-button size="large" class="maafw-path-btn" :disabled="disabled" @click="pick">
        <template #icon><FolderOpenOutlined /></template>
        {{ t('browse') }}
      </a-button>
    </a-input-group>

    <a-input-number
      v-else-if="kind === 'number'"
      v-model:value="numberDraft"
      size="large"
      :min="min"
      :max="max"
      :disabled="disabled"
      style="width: 100%"
      @blur="commitNumber"
      @press-enter="commitNumber"
    />

    <a-input
      v-else
      v-model:value="textDraft"
      size="large"
      :disabled="disabled"
      :placeholder="placeholder"
      allow-clear
      @blur="commitText"
      @press-enter="commitText"
    />
  </a-form-item>
</template>
