<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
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
const root = ref<HTMLElement>()
const trigger = ref<HTMLButtonElement>()
const search = ref<HTMLInputElement>()

const candidates = computed(() => orderMaaFWAddTaskCandidates(props.tasks))
const layout = computed(() => layoutMaaFWAddTaskSpiral(candidates.value.length))
const width = computed(() => layout.value.box.right - layout.value.box.left)
const height = computed(() => layout.value.box.bottom - layout.value.box.top)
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

function onPointerDown(event: PointerEvent) {
  if (root.value && !root.value.contains(event.target as Node)) close(false)
}

async function show() {
  if (props.disabled || !candidates.value.length) return
  keyword.value = ''
  open.value = true
  document.addEventListener('pointerdown', onPointerDown)
  await nextTick()
  search.value?.focus()
}

async function close(restoreFocus = true) {
  if (!open.value) return
  open.value = false
  document.removeEventListener('pointerdown', onPointerDown)
  if (!restoreFocus) return
  await nextTick()
  trigger.value?.focus()
}

function pick(task: MaaFWTaskInfo) {
  void close()
  emit('add', task)
}

function pickFirst() {
  const task = candidates.value.find(item => matchesMaaFWAddTaskKeyword(item, keyword.value))
  if (task) pick(task)
}

// 锁定（运行中、保存中）时收起
watch(
  () => props.disabled,
  value => {
    if (value) void close(false)
  }
)
onBeforeUnmount(() => document.removeEventListener('pointerdown', onPointerDown))
</script>

<template>
  <div ref="root" class="add-task">
    <button
      v-if="!open"
      ref="trigger"
      type="button"
      class="add-task-trigger"
      aria-haspopup="dialog"
      :disabled="disabled || !candidates.length"
      @click="show"
    >
      <span>{{ t('addTask') }}</span><span aria-hidden="true">+</span>
    </button>
    <div
      v-else
      class="add-task-menu"
      role="dialog"
      :aria-label="t('addTask')"
      @keydown.esc.stop.prevent="close()"
    >
      <div class="add-task-canvas" :style="{ width: px(width), height: px(height) }">
        <input
          ref="search"
          v-model="keyword"
          class="add-task-search"
          :style="searchStyle"
          :placeholder="t('addTask')"
          :aria-label="t('addTask')"
          @keydown.enter.prevent="pickFirst"
        />
        <button
          v-for="(task, index) in candidates"
          :key="task.name"
          type="button"
          class="add-task-item"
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
          <span class="add-task-no" aria-hidden="true">{{ index + 1 }}</span>
          <span class="add-task-label">{{ label(task) }}</span>
        </button>
      </div>
    </div>
  </div>
</template>
