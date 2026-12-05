<script setup lang="ts">
import { useOperationFeedback } from '../../shared/operationFeedback'
import { panelTranslator } from '../../shared/translatePanel'
import { computed } from 'vue'
import { ConfirmActionButton, NoData } from '@auto-mas/ui'
import { DeleteOutlined } from '@ant-design/icons-vue'
import type {
  MaaFWInterfacePreviewData,
  MaaFWTaskOptionValue,
  MaaFWTaskSnapshot,
} from '../../shared/types'
import MaaFWDescriptionView from './MaaFWDescriptionView.vue'
import MaaFWTaskWeekdaysField from './MaaFWTaskWeekdaysField.vue'
import TaskOptions from './TaskOptions.vue'
import { hideBrokenMaaFWIcon, showLoadedMaaFWIcon } from './maafwIconImage'
import { describeMaaFWMissingTaskSettings } from './maafwTaskChanges'
import {
  maafwDisplayedTaskWeekdays,
  maafwQueueEntryTitle,
  type MaaFWQueueEntry,
} from './maafwTaskSnapshot'
import { useMaaFWAssets } from './queuePanel'

const props = defineProps<{
  preview: MaaFWInterfacePreviewData
  entry?: MaaFWQueueEntry
  snapshot: MaaFWTaskSnapshot
  optionNames: string[]
  controller: string
  resource: string
  save: (snapshot: MaaFWTaskSnapshot) => Promise<void>
}>()
const emit = defineEmits<{
  delete: [id: string]
  weekdaysUpdate: [id: string, days: number[]]
}>()

const { panel, assetUrl } = useMaaFWAssets()
const t = panelTranslator(panel)
const { disabled } = useOperationFeedback()
const selectedTaskId = computed(() => props.entry?.id ?? '')
const saveTaskOptions = computed(() => {
  const id = selectedTaskId.value
  return (values: Record<string, MaaFWTaskOptionValue>) =>
    props.save({
      ...props.snapshot,
      taskOptions: { ...props.snapshot.taskOptions, [id]: values },
    })
})

const task = computed(() => (props.entry?.missing === false ? props.entry.task : undefined))
const title = computed(() => props.entry && maafwQueueEntryTitle(props.entry))
const iconUrl = computed(() => assetUrl(task.value?.icon))
const meta = computed(() => {
  if (!task.value) return t('missingTaskHint')
  const groups = new Map(props.preview.groups.map(group => [group.name, group.label || group.name]))
  return [
    task.value.entry || task.value.name,
    ...task.value.group.map(group => groups.get(group) || group),
  ].join(' | ')
})
const settings = computed(() =>
  props.entry?.missing
    ? describeMaaFWMissingTaskSettings(
        props.snapshot.taskOptions[props.entry.id],
        props.preview.options,
        t
      )
    : []
)
</script>

<template>
  <div v-if="entry && title" class="task-option-panel">
    <div class="selected-task-header">
      <img
        v-if="iconUrl"
        :src="iconUrl"
        alt=""
        width="32"
        height="32"
        class="selected-task-icon"
        @error="hideBrokenMaaFWIcon"
        @load="showLoadedMaaFWIcon"
      />
      <div class="selected-task-heading">
        <div class="selected-task-title" :class="{ 'task-title-missing': entry.missing }">
          {{ title.name }}
          <span v-if="title.index !== null" class="task-copy-index">#{{ title.index }}</span>
        </div>
        <div class="selected-task-meta">{{ meta }}</div>
      </div>
    </div>
    <template v-if="task">
      <MaaFWTaskWeekdaysField
        v-if="task.entry !== 'MXU_PRETASK'"
        :key="`weekdays-${selectedTaskId}`"
        class="selected-task-weekdays"
        :weekdays="maafwDisplayedTaskWeekdays(snapshot, selectedTaskId)"
        :disabled="disabled"
        @update="days => emit('weekdaysUpdate', selectedTaskId, days)"
      />
      <TaskOptions
        :key="selectedTaskId"
        :options="preview.options"
        :names="optionNames"
        :controller="controller"
        :resource="resource"
        :values="snapshot.taskOptions[selectedTaskId] ?? {}"
        :save="saveTaskOptions"
      />
      <div v-if="task.description" class="selected-task-description">
        <div class="selected-task-description-label">{{ t('taskDescriptionLabel') }}</div>
        <MaaFWDescriptionView :content="task.description" />
      </div>
    </template>
    <div v-else-if="settings.length" class="missing-task-settings">
      <div class="missing-task-settings-title">{{ t('missingTaskSettings') }}</div>
      <div v-for="row in settings" :key="row.key" class="missing-task-setting">
        <span class="missing-task-setting-label">{{ row.label }}</span>
        <span class="missing-task-setting-value">{{ row.value }}</span>
      </div>
    </div>
    <div class="delete-task-zone">
      <ConfirmActionButton
        risk="low"
        tone="danger"
        type="text"
        size="small"
        class="delete-task-button"
        :title="t('deleteThisTask2')"
        :ok-text="t('ok')"
        :cancel-text="t('cancel')"
        :disabled="disabled"
        :confirm="() => emit('delete', selectedTaskId)"
      >
        <template #icon><DeleteOutlined /></template>
        {{ t('queueTaskDelete') }}
      </ConfirmActionButton>
    </div>
  </div>
  <div v-else class="task-option-empty">
    <NoData :description="t('pickTaskLeftConfigure')" />
  </div>
</template>

<style scoped>
.task-option-panel {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 20px;
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 8px;
  background: var(--ant-color-bg-container);
}

.selected-task-header {
  display: flex;
  align-items: flex-start;
  gap: 16px;
  margin-bottom: 20px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--ant-color-border-secondary);
}

.selected-task-heading {
  flex: 1;
  min-width: 0;
}

.selected-task-icon {
  width: 32px;
  height: 32px;
  object-fit: contain;
  flex: 0 0 auto;
}

.selected-task-title {
  font-size: 18px;
  font-weight: 700;
  color: var(--ant-color-text);
}

.selected-task-meta {
  margin-top: 4px;
  color: var(--ant-color-text-tertiary);
  font-size: 13px;
}

/* 同一个任务被加了多份时的副本序号（与队列行同一样式） */
.task-copy-index {
  margin-left: 6px;
  font-size: 12px;
  font-weight: 500;
  color: var(--ant-color-text-tertiary);
}

.task-title-missing {
  color: var(--ant-color-text-tertiary);
  font-weight: 400;
  text-decoration: line-through;
}

.selected-task-description {
  margin: 20px 0 0;
  padding: 16px 0 0;
  border-top: 1px solid var(--ant-color-border-secondary);
}

.selected-task-description-label {
  margin-bottom: 6px;
  color: var(--ant-color-text-secondary);
  font-size: 12px;
  font-weight: 600;
}

.missing-task-settings {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 16px;
  border-radius: 6px;
  background: var(--ant-color-fill-quaternary);
}

.missing-task-settings-title {
  color: var(--ant-color-text-secondary);
  font-size: 13px;
  font-weight: 500;
}

.missing-task-setting {
  display: flex;
  gap: 16px;
}

.missing-task-setting-label {
  flex: none;
  width: 120px;
  color: var(--ant-color-text-secondary);
  overflow-wrap: anywhere;
}

.missing-task-setting-value {
  min-width: 0;
  color: var(--ant-color-text);
  overflow-wrap: anywhere;
}

.task-option-empty {
  display: flex;
  flex: 1;
  min-height: 0;
  align-items: center;
  justify-content: center;
  border: 1px dashed var(--ant-color-border);
  border-radius: 8px;
}

/* 删除放在内容底部：危险操作不常驻标题行，与旧版位置一致；用一条分隔线把它和设置分开 */
.delete-task-zone {
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px solid var(--ant-color-border-secondary);
}

.delete-task-button {
  margin-top: 0;
}

/* 运行日在选项编辑器之前，间距同编辑器里各项之间 */
.selected-task-weekdays {
  margin-bottom: 16px;
}
</style>
