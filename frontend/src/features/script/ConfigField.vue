<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { FolderOpenOutlined, QuestionCircleOutlined } from '@ant-design/icons-vue'
import { SwitchTile } from '@auto-mas/ui'
import type { Panel, Value } from '../../shared/bridge'

const props = defineProps<{
  panel: Panel
  group: string
  field: string
  kind?: 'file' | 'number' | 'select' | 'toggle'
  choices?: string[]
  hint?: string
  placeholder?: string
  min?: number
  max?: number
}>()

const currentValue = computed(() => props.panel.value(props.group, props.field))
const fieldError = computed(() => props.panel.fieldError(props.group, props.field))
const textDraft = ref(String(currentValue.value ?? ''))
const numberDraft = ref<number | null>(
  typeof currentValue.value === 'number' ? currentValue.value : null
)

watch(currentValue, next => {
  textDraft.value = String(next ?? '')
  numberDraft.value = typeof next === 'number' ? next : null
})

function save(value: Value) {
  if (value === currentValue.value) return
  return props.panel.run(() => props.panel.saveField(props.group, props.field, value))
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
  return props.panel.run(async () => {
    const current = props.panel.value(props.group, props.field)
    const path = await props.panel.pickPath(
      'file',
      typeof current === 'string' ? current : undefined
    )
    if (path) await props.panel.saveField(props.group, props.field, path)
  })
}
</script>

<template>
  <SwitchTile
    v-if="kind === 'toggle'"
    :title="panel.t(field)"
    :description="hint"
    :checked="currentValue === true"
    :disabled="panel.disabled.value"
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
          {{ panel.t(field) }}
          <QuestionCircleOutlined class="maafw-help-icon" aria-hidden="true" />
        </span>
      </a-tooltip>
      <span v-else class="maafw-form-label">{{ panel.t(field) }}</span>
    </template>

    <a-select
      v-if="kind === 'select'"
      size="large"
      :value="currentValue ? String(currentValue) : undefined"
      :disabled="panel.disabled.value"
      style="width: 100%"
      @change="(val: unknown) => save(String(val ?? ''))"
    >
      <a-select-option v-for="choice in choices" :key="choice" :value="choice">
        {{ panel.t(choice) }}
      </a-select-option>
    </a-select>

    <a-input-group v-else-if="kind === 'file'" compact class="maafw-path-group">
      <a-input
        v-model:value="textDraft"
        size="large"
        :disabled="panel.disabled.value"
        :placeholder="placeholder"
        allow-clear
        @blur="commitText"
        @press-enter="commitText"
      />
      <a-button size="large" class="maafw-path-btn" :disabled="panel.disabled.value" @click="pick">
        <template #icon><FolderOpenOutlined /></template>
        {{ panel.t('browse') }}
      </a-button>
    </a-input-group>

    <a-input-number
      v-else-if="kind === 'number'"
      v-model:value="numberDraft"
      size="large"
      :min="min"
      :max="max"
      :disabled="panel.disabled.value"
      style="width: 100%"
      @blur="commitNumber"
      @press-enter="commitNumber"
    />

    <a-input
      v-else
      v-model:value="textDraft"
      size="large"
      :disabled="panel.disabled.value"
      :placeholder="placeholder"
      allow-clear
      @blur="commitText"
      @press-enter="commitText"
    />
  </a-form-item>
</template>
