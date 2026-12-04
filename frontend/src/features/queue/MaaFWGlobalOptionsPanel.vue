<script setup lang="ts">
import { panelTranslator } from '../../shared/translatePanel'
import { inject } from 'vue'
import type { MaaFWInterfacePreviewData, MaaFWTaskOptionValue } from '../../shared/types'
import TaskOptions from './TaskOptions.vue'
import { queuePanelKey } from './queuePanel'

type Values = Record<string, MaaFWTaskOptionValue>
defineProps<{
  preview: MaaFWInterfacePreviewData
  values: Values
  controller: string
  resource: string
  save: (values: Values) => Promise<void>
}>()
const t = panelTranslator(inject(queuePanelKey)!)
</script>

<template>
  <div class="global-options-panel">
    <div class="global-options-header">
      <div class="global-options-title">{{ t('maafwGlobalOptions') }}</div>
      <div class="global-options-hint">{{ t('maafwGlobalOptionsHint') }}</div>
    </div>
    <TaskOptions
      :names="preview.globalOption"
      :options="preview.options"
      :values="values"
      :controller="controller"
      :resource="resource"
      :save="save"
    />
  </div>
</template>

<style scoped>
/* 框线、内距与任务配置面板（MaaFWTaskConfigPanel）一致，切换时右栏不跳 */
.global-options-panel {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 20px;
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 8px;
  background: var(--ant-color-bg-container);
}

.global-options-header {
  margin-bottom: 20px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--ant-color-border-secondary);
}

.global-options-title {
  font-size: 18px;
  font-weight: 700;
  color: var(--ant-color-text);
}

.global-options-hint {
  margin-top: 4px;
  color: var(--ant-color-text-tertiary);
  font-size: 13px;
}
</style>
