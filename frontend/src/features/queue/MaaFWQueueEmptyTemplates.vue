<template>
  <!-- 队列为空：先列我的模板，再列项目预设，哪组没有就不显示那组 -->
  <div class="preset-section">
    <template v-if="queueTemplates.length > 0">
      <div class="preset-group-title">{{ t('queueTemplateMine') }}</div>
      <MaaFWQueueCard
        v-for="template in queueTemplates"
        :key="template.name"
        kind="template"
        :title="template.name"
        :task-count="template.chips.length"
        :invalid-count="template.invalidCount"
        :chips="template.chips"
      >
        <template #actions>
          <a-button
            type="primary"
            :disabled="disabled || template.entries.length === 0"
            @click="emit('applyQueueTemplate', template.name)"
          >
            {{ t('queueTemplateApply') }}
          </a-button>
        </template>
      </MaaFWQueueCard>
    </template>
    <template v-if="presetTemplates.length > 0">
      <div class="preset-group-title">{{ t('queueTemplatePresets') }}</div>
      <!-- 列出来的预设都能应用（只有前置任务设置的也算）；只有不支持当前控制器的
           （PI v2.10.4）置灰、悬停说明，不隐藏 -->
      <MaaFWQueueCard
        v-for="template in presetTemplates"
        :key="template.preset.name"
        kind="preset"
        :title="template.preset.label || template.preset.name"
        :description="template.preset.description"
        :chips="template.chips"
        :disabled="template.unavailable"
      >
        <template #actions>
          <a-tooltip v-if="template.unavailable" :title="t('presetControllerUnavailable')">
            <span class="preset-apply-disabled">
              <a-button type="primary" disabled>{{ t('applyPreset2') }}</a-button>
            </span>
          </a-tooltip>
          <a-button
            v-else
            type="primary"
            :disabled="disabled"
            @click="emit('applyPresetTemplate', template.preset.name)"
          >
            {{ t('applyPreset2') }}
          </a-button>
        </template>
      </MaaFWQueueCard>
    </template>
  </div>
</template>

<script setup lang="ts">
import { useOperationFeedback } from '../../shared/operationFeedback'
import { panelTranslator } from '../../shared/translatePanel'
import { queuePanelKey } from './queuePanel'
import { inject } from 'vue'
import type { MaaFWQueueTemplateView, PresetTemplate } from './maafwQueueSource'
import MaaFWQueueCard from './MaaFWQueueCard.vue'

/**
 * 队列为空时队列框里的入口：我的模板与项目预设两组卡片，点「应用」交回页面替换队列。
 * 只管显示与交回动作。
 */

defineProps<{
  queueTemplates: MaaFWQueueTemplateView[]
  presetTemplates: PresetTemplate[]
}>()

const emit = defineEmits<{
  applyQueueTemplate: [name: string]
  applyPresetTemplate: [presetName: string]
}>()

const t = panelTranslator(inject(queuePanelKey)!)
const { disabled } = useOperationFeedback()
</script>

<style scoped>
.preset-section {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 12px;
}

/* 禁用的按钮收不到鼠标事件：提示挂在外层 span 上 */
.preset-apply-disabled {
  display: inline-block;
  cursor: not-allowed;
}

.preset-apply-disabled :deep(.ant-btn) {
  pointer-events: none;
}

/* 分组小标题：我的模板 / 项目预设 */
.preset-group-title {
  color: var(--ant-color-text-secondary);
  font-size: 13px;
  font-weight: 600;
}
</style>
