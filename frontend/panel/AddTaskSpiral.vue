<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { PlusOutlined } from '@ant-design/icons-vue'
import {
  layoutMaaFWAddTaskSpiral,
  MAAFW_ADD_TASK_SPIRAL,
  matchesMaaFWAddTaskKeyword,
  orderMaaFWAddTaskCandidates,
} from './queue/maafwAddTaskSpiral'
import type { MaaFWTaskInfo } from './types'

const props = defineProps<{
  tasks: readonly MaaFWTaskInfo[]
  disabled: boolean
  t: (key: string) => string
}>()
const emit = defineEmits<{ add: [task: MaaFWTaskInfo] }>()

const open = ref(false)
const keyword = ref('')
const trigger = ref<{ $el?: HTMLElement }>()
const search = ref<{ focus?: () => void }>()

const candidates = computed(() => orderMaaFWAddTaskCandidates(props.tasks))
const layout = computed(() => layoutMaaFWAddTaskSpiral(candidates.value.length))
const width = computed(() => layout.value.box.right - layout.value.box.left)
const height = computed(() => layout.value.box.bottom - layout.value.box.top)
const modalWidth = computed(() => Math.min(Math.max(width.value + 64, 420), 960))
const px = (value: number) => `${value}px`
// 坐标原点是搜索框左上角，整体平移到画布内
const at = (x: number, y: number, w: number, h: number) => ({
  left: px(x - layout.value.box.left),
  top: px(y - layout.value.box.top),
  width: px(w),
  height: px(h),
})
const searchStyle = computed(() =>
  at(0, 0, MAAFW_ADD_TASK_SPIRAL.searchWidth, MAAFW_ADD_TASK_SPIRAL.searchHeight)
)
const label = (task: MaaFWTaskInfo) => task.label || task.name

async function show() {
  if (props.disabled || !candidates.value.length) return
  keyword.value = ''
  open.value = true
  await nextTick()
  search.value?.focus?.()
}

async function close(restoreFocus = true) {
  if (!open.value) return
  open.value = false
  if (!restoreFocus) return
  await nextTick()
  trigger.value?.$el?.focus()
}

// 选中后父组件会保存，保存期间按钮被禁用、焦点落空；保存完再把焦点还给按钮，方便连续添加
let refocusAfterSave = false

function pick(task: MaaFWTaskInfo) {
  refocusAfterSave = true
  void close()
  emit('add', task)
}

function onEnter(event: KeyboardEvent) {
  // 输入法确认候选词的回车只用来上屏，不加任务（组字期间 v-model 还没更新）
  if (event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  const task = candidates.value.find(item => matchesMaaFWAddTaskKeyword(item, keyword.value))
  if (task) pick(task)
}

watch(
  () => props.disabled,
  async value => {
    // 锁定（运行中、保存中）时收起
    if (value) {
      void close(false)
      return
    }
    if (!refocusAfterSave) return
    refocusAfterSave = false
    await nextTick()
    // 用户已经把焦点挪到别处就不抢
    const active = document.activeElement
    if (!active || active === document.body) trigger.value?.$el?.focus()
  }
)
</script>

<template>
  <a-button
    ref="trigger"
    type="primary"
    size="small"
    :disabled="disabled || !candidates.length"
    @click="show"
  >
    <template #icon><PlusOutlined /></template>
    {{ t('addTask') }}
  </a-button>

  <a-modal
    :open="open"
    :title="t('addTask')"
    :footer="null"
    :width="modalWidth"
    centered
    @cancel="close()"
  >
    <div class="maafw-spiral-menu">
      <div class="maafw-spiral-canvas" :style="{ width: px(width), height: px(height) }">
        <a-input
          ref="search"
          v-model:value="keyword"
          class="maafw-spiral-search"
          :style="searchStyle"
          :placeholder="t('addTask')"
          :aria-label="t('addTask')"
          allow-clear
          @keydown.enter="onEnter"
        />
        <button
          v-for="(task, index) in candidates"
          :key="task.name"
          type="button"
          class="maafw-spiral-item"
          :class="[
            layout.slots[index].kind,
            {
              pretask: task.entry === 'MXU_PRETASK',
              miss: !matchesMaaFWAddTaskKeyword(task, keyword),
            },
          ]"
          :style="
            at(
              layout.slots[index].x,
              layout.slots[index].y,
              layout.slots[index].width,
              layout.slots[index].height
            )
          "
          :title="label(task)"
          @click="pick(task)"
        >
          <span class="maafw-spiral-no" aria-hidden="true">{{ index + 1 }}</span>
          <span class="maafw-spiral-label">{{ label(task) }}</span>
        </button>
      </div>
    </div>
  </a-modal>
</template>

<style scoped>
.maafw-spiral-menu {
  overflow: auto;
  max-height: 72vh;
  padding: 8px 4px;
}

.maafw-spiral-canvas {
  position: relative;
  margin-inline: auto;
}

.maafw-spiral-search {
  position: absolute;
}

.maafw-spiral-item {
  position: absolute;
  box-sizing: border-box;
  display: flex;
  align-items: center;
  gap: 6px;
  min-height: 0;
  padding: 0 8px;
  overflow: hidden;
  border: 1px solid var(--ant-color-border);
  border-radius: 6px;
  background: var(--ant-color-bg-container);
  color: var(--ant-color-text);
  font-size: 13px;
  white-space: nowrap;
  cursor: pointer;
  transition:
    border-color 0.15s ease,
    background-color 0.15s ease,
    opacity 0.15s ease;
}

.maafw-spiral-item.column {
  writing-mode: vertical-rl;
  padding: 8px 0;
}

.maafw-spiral-item:hover:not(:disabled),
.maafw-spiral-item:focus-visible {
  border-color: var(--ant-color-primary);
  background: var(--ant-color-primary-bg);
  color: var(--ant-color-primary);
  outline: none;
}

.maafw-spiral-item.pretask {
  border-color: color-mix(in srgb, #9b6be8 60%, transparent);
}

.maafw-spiral-item.miss {
  opacity: 0.2;
}

.maafw-spiral-no {
  flex: none;
  color: var(--ant-color-text-tertiary);
  font-size: 10px;
  writing-mode: horizontal-tb;
}

.maafw-spiral-label {
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
