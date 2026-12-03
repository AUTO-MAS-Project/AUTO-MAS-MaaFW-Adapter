<script setup lang="ts">
import { panelTranslator } from '../../shared/translatePanel'
import { computed, inject } from 'vue'
import { queuePanelKey } from './queuePanel'

const props = defineProps<{
  show: boolean
  controller: string
  resource: string
  hiddenTasks: string[]
}>()
const t = panelTranslator(inject(queuePanelKey)!)
const contextText = computed(() =>
  [
    props.controller &&
      t('maafwQueueContextItem', { label: t('controller'), value: props.controller }),
    props.resource && t('maafwQueueContextItem', { label: t('resource'), value: props.resource }),
  ]
    .filter(Boolean)
    .join(' · ')
)
const hiddenLabels = computed(() => {
  const counts = new Map<string, number>()
  for (const name of props.hiddenTasks) counts.set(name, (counts.get(name) ?? 0) + 1)
  return Array.from(counts, ([name, count]) => (count > 1 ? `${name} ×${count}` : name))
})
</script>

<template>
  <div v-if="show || hiddenTasks.length" class="queue-context">
    <span class="queue-context-text">{{ contextText }}</span>
    <a-tooltip
      v-if="hiddenTasks.length"
      placement="bottomLeft"
      :overlay-style="{ maxWidth: '360px' }"
    >
      <template #title>
        <div>{{ t('maafwHiddenTaskTooltip') }}</div>
        <div v-for="name in hiddenLabels" :key="name">{{ name }}</div>
      </template>
      <span class="queue-context-hidden">
        {{ t('maafwHiddenTaskCount', { count: hiddenTasks.length }) }}
      </span>
    </a-tooltip>
  </div>
</template>

<style scoped>
/* 滚动时钉在队列框顶上 */
.queue-context {
  position: sticky;
  top: 0;
  z-index: 1;
  flex: none;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 12px;
  padding: 6px 16px;
  border-bottom: 1px solid var(--ant-color-border-secondary);
  /* 填充色是半透明的，垫一层容器底色，滚过去的行不透上来 */
  background:
    linear-gradient(var(--ant-color-fill-quaternary), var(--ant-color-fill-quaternary)),
    var(--ant-color-bg-container);
  color: var(--ant-color-text-secondary);
  font-size: 12px;
  line-height: 20px;
}

.queue-context-text {
  min-width: 0;
  overflow-wrap: anywhere;
}

.queue-context-hidden {
  color: var(--ant-color-warning);
  cursor: help;
  white-space: nowrap;
}
</style>
