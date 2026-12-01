<script setup lang="ts">
import { computed } from 'vue'
import {
  CloseOutlined,
  CopyOutlined,
  DownOutlined,
  ExclamationCircleOutlined,
  HolderOutlined,
  UpOutlined,
} from '@ant-design/icons-vue'
import { ConfirmActionButton } from '@auto-mas/ui'
import type { Panel } from './bridge'

const props = defineProps<{
  panel: Panel
  title: string
  missing: boolean
  selected: boolean
  skipped: boolean
  disabled: boolean
  canMoveUp: boolean
  canMoveDown: boolean
  canDuplicate: boolean
  optionIssue: boolean
  weekdays: number[] | null
}>()

const emit = defineEmits<{
  select: []
  toggleChecked: []
  move: [offset: -1 | 1]
  duplicate: []
  remove: []
}>()

const { t } = props.panel
const weekdayLabels = computed(() => (props.weekdays ?? []).map(day => t('day' + day)))
</script>

<template>
  <div
    v-if="missing"
    role="button"
    tabindex="0"
    class="maafw-task-row maafw-task-row--missing"
    :class="{ 'maafw-task-row--selected': selected }"
    @click="emit('select')"
    @keydown.enter="emit('select')"
  >
    <HolderOutlined class="maafw-drag-handle maafw-drag-handle--disabled" aria-hidden="true" />
    <div class="maafw-task-main">
      <span class="maafw-task-title maafw-task-title--missing">{{ title }}</span>
      <span class="maafw-missing-tag">{{ t('missingTask') }}</span>
    </div>
    <ConfirmActionButton
      risk="low"
      tone="danger"
      :danger="false"
      type="text"
      size="small"
      :title="t('confirmRemove')"
      :disabled="disabled"
      :confirm="() => emit('remove')"
      @click.stop
    >
      <template #icon><CloseOutlined /></template>
    </ConfirmActionButton>
  </div>

  <div
    v-else
    role="button"
    tabindex="0"
    class="maafw-task-row"
    :class="{ 'maafw-task-row--selected': selected, 'maafw-task-row--skipped': skipped }"
    @click="emit('select')"
    @keydown.enter="emit('select')"
  >
    <HolderOutlined class="maafw-drag-handle" aria-hidden="true" />
    <div class="maafw-task-main">
      <span class="maafw-task-title">{{ title }}</span>
      <span v-if="weekdayLabels.length" class="maafw-task-weekdays">
        <span v-for="label in weekdayLabels" :key="label">{{ label }}</span>
      </span>
      <a-tooltip v-if="optionIssue" :title="t('checkboxMin', { count: 1 })">
        <ExclamationCircleOutlined class="maafw-task-issue" />
      </a-tooltip>
    </div>
    <span class="maafw-task-actions" @click.stop>
      <a-tooltip :title="t('enabled')">
        <button
          type="button"
          class="maafw-lamp-btn"
          :class="{ 'maafw-lamp-btn--skipped': skipped }"
          :disabled="disabled"
          :aria-label="t('enabled')"
          @click.stop="emit('toggleChecked')"
        >
          <span class="maafw-lamp" aria-hidden="true" />
        </button>
      </a-tooltip>
      <span class="maafw-move-stack">
        <button
          type="button"
          :disabled="disabled || !canMoveUp"
          :aria-label="t('moveUp')"
          @click.stop="emit('move', -1)"
        >
          <UpOutlined />
        </button>
        <button
          type="button"
          :disabled="disabled || !canMoveDown"
          :aria-label="t('moveDown')"
          @click.stop="emit('move', 1)"
        >
          <DownOutlined />
        </button>
      </span>
      <a-tooltip v-if="canDuplicate" :title="t('duplicate')">
        <a-button
          type="text"
          size="small"
          :disabled="disabled"
          @click.stop="emit('duplicate')"
        >
          <template #icon><CopyOutlined /></template>
        </a-button>
      </a-tooltip>
      <ConfirmActionButton
        risk="low"
        tone="danger"
        :danger="false"
        type="text"
        size="small"
        :title="t('confirmRemove')"
        :disabled="disabled"
        :confirm="() => emit('remove')"
        @click.stop
      >
        <template #icon><CloseOutlined /></template>
      </ConfirmActionButton>
    </span>
  </div>
</template>

<style scoped>
.maafw-task-row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 10px 10px;
  border-bottom: 1px solid var(--ant-color-border-secondary);
  background: transparent;
  cursor: pointer;
  transition: background-color 0.15s ease;
  user-select: none;
}

.maafw-task-row:hover {
  background: var(--ant-color-fill-tertiary);
}

.maafw-task-row--selected {
  background: var(--ant-color-primary-bg);
}

.maafw-task-row--selected:hover {
  background: var(--ant-color-primary-bg-hover, var(--ant-color-primary-bg));
}

.maafw-task-row--missing {
  background: var(--ant-color-fill-quaternary);
}

.maafw-drag-handle {
  flex: 0 0 auto;
  padding: 4px;
  border-radius: 4px;
  color: var(--ant-color-text-quaternary);
  font-size: 14px;
  cursor: grab;
}

.maafw-drag-handle:hover {
  color: var(--ant-color-text-secondary);
  background: var(--ant-color-fill-secondary);
}

.maafw-drag-handle--disabled {
  opacity: 0.4;
  cursor: default;
}

.maafw-task-main {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 6px;
}

.maafw-task-title {
  font-size: 13px;
  font-weight: 500;
  color: var(--ant-color-text);
  overflow-wrap: anywhere;
}

.maafw-task-row--skipped .maafw-task-title {
  opacity: 0.45;
}

.maafw-task-title--missing {
  color: var(--ant-color-text-tertiary);
  font-weight: 400;
  text-decoration: line-through;
}

.maafw-missing-tag {
  padding: 0 6px;
  border: 1px dashed var(--ant-color-border);
  border-radius: 4px;
  font-size: 11px;
  color: var(--ant-color-text-secondary);
}

.maafw-task-weekdays {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 0 4px;
  font-size: 11px;
  color: var(--ant-color-text-tertiary);
}

.maafw-task-issue {
  color: var(--ant-color-warning);
  font-size: 13px;
}

.maafw-task-actions {
  display: flex;
  align-items: center;
  flex: none;
  gap: 2px;
}

.maafw-lamp-btn {
  --lamp-color: var(--ant-color-success);
  width: 24px;
  height: 28px;
  padding: 0;
  border: none;
  border-radius: 4px;
  background: transparent;
  display: grid;
  place-items: center;
  cursor: pointer;
}

.maafw-lamp-btn--skipped {
  --lamp-color: var(--ant-color-error);
}

.maafw-lamp {
  width: 11px;
  height: 11px;
  border-radius: 50%;
  background: radial-gradient(
    circle at 35% 35%,
    color-mix(in srgb, var(--lamp-color) 55%, white),
    var(--lamp-color) 70%
  );
  box-shadow:
    inset 0 0 0 1px var(--ant-color-border),
    0 0 5px color-mix(in srgb, var(--lamp-color) 65%, transparent);
}

.maafw-move-stack {
  width: 22px;
  height: 28px;
  display: flex;
  flex-direction: column;
  border-radius: 4px;
  overflow: hidden;
}

.maafw-move-stack button {
  width: 22px;
  height: 14px;
  padding: 0;
  border: none;
  background: transparent;
  color: var(--ant-color-text-secondary);
  display: grid;
  place-items: center;
  font-size: 10px;
  cursor: pointer;
}

.maafw-lamp-btn:hover:not(:disabled),
.maafw-move-stack button:hover:not(:disabled) {
  background: var(--ant-color-fill-secondary);
}

.maafw-lamp-btn:disabled,
.maafw-move-stack button:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
</style>
