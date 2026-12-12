<script setup lang="ts">
import { selectPopup } from '../../shared/popup'
import { useOperationFeedback } from '../../shared/operationFeedback'
import { requestEditor } from '../../shared/requestEditor'
import { panelTranslator } from '../../shared/translatePanel'
import { computed, h, inject, ref, useId } from 'vue'
import { notification } from 'ant-design-vue'
import { ImportOutlined } from '@ant-design/icons-vue'
import { AppModal, NoData } from '@auto-mas/ui'
import type {
  MaaFWShellInstanceImportItem,
  MaaFWShellInstanceItem,
  MaaFWTaskSnapshot,
} from '../../shared/types'
import MaaFWQueueChips from './MaaFWQueueChips.vue'
import type { MaaFWQueueSource } from './maafwQueueSource'
import { queuePanelKey } from './queuePanel'

const props = defineProps<{
  ready: boolean
  describeSource: (snapshot: MaaFWTaskSnapshot) => MaaFWQueueSource
  replaceQueue: (source: MaaFWQueueSource) => Promise<void>
}>()
const emit = defineEmits<{
  imported: [snapshot: MaaFWTaskSnapshot, maskedGlobalInputs: Record<string, string[]>]
}>()

const panel = inject(queuePanelKey)!
const t = panelTranslator(panel)
const { disabled, working, run } = useOperationFeedback()
const userGroupName = useId()
const modalOpen = ref(false)
const applying = ref(false)
const sourceChanged = ref(false)
const sourceKind = ref<'users' | 'shell'>('users')
const pickedUserId = ref('')
const picked = ref('')
const pickedDir = ref<string>()
const instances = ref<MaaFWShellInstanceItem[]>([])
const users = ref<{ id: string; name: string; snapshot: MaaFWTaskSnapshot }[]>([])
const userCandidates = computed(() =>
  users.value
    .map(user => ({
      userId: user.id,
      name: user.name,
      ...props.describeSource(user.snapshot),
    }))
    .filter(candidate => candidate.chips.length)
)

const sourceKindOptions = computed(() => [
  { value: 'users', label: t('queueImportFromUsers') },
  { value: 'shell', label: t('queueImportFromShell') },
])
const pickedUser = computed(() =>
  userCandidates.value.find(item => item.userId === pickedUserId.value)
)
const canApply = computed(
  () =>
    !disabled.value &&
    (sourceKind.value === 'users'
      ? Boolean(pickedUser.value?.entries.length)
      : Boolean(picked.value))
)
const shownDir = computed(
  () =>
    pickedDir.value ||
    instances.value.find(item => item.sourceDir)?.sourceDir ||
    t('shellQueueImportDefaultDir')
)
const instanceOptions = computed(() =>
  instances.value.map(item => ({
    value: item.id,
    label: [
      item.name,
      item.source,
      item.active && t('shellImportActive'),
      t('shellQueueImportTaskCount', { count: item.taskCount ?? 0 }),
    ]
      .filter(Boolean)
      .join(' · '),
  }))
)

async function scan(path?: string) {
  const { data } = await requestEditor<{ data: MaaFWShellInstanceItem[] }>(panel, 'POST', '/shell', {
    path,
  })
  instances.value = data
  picked.value = (data.find(item => item.active) ?? data[0])?.id ?? ''
  pickedDir.value = path
}

function openDialog() {
  sourceKind.value = 'users'
  pickedUserId.value = ''
  users.value = []
  instances.value = []
  picked.value = ''
  pickedDir.value = undefined
  modalOpen.value = true
  sourceChanged.value = false
  return run(async () => {
    const readUsers = async () => {
      users.value = await requestEditor<typeof users.value>(panel, 'GET', '/queues')
    }
    // Wait for both reads so a failure in one tab cannot leave the other request running.
    const results = await Promise.allSettled([readUsers(), scan()])
    if (!sourceChanged.value && !userCandidates.value.length && instances.value.length) {
      sourceKind.value = 'shell'
    }
    for (const result of results) {
      if (result.status === 'rejected') throw result.reason
    }
  })
}

function pickDirectory() {
  return run(async () => {
    const { path } = await panel.pickPath({ mode: 'folder', defaultPath: pickedDir.value })
    if (path) await scan(path)
  })
}

function apply() {
  if (!canApply.value) return
  applying.value = true
  return run(async () => {
      if (sourceKind.value === 'users' && pickedUser.value) {
        await props.replaceQueue(pickedUser.value)
      } else {
        const { data } = await requestEditor<{
          data: {
            result: MaaFWShellInstanceImportItem | null
            snapshot: MaaFWTaskSnapshot | null
            maskedGlobalInputs: Record<string, string[]>
          }
        }>(panel, 'POST', '/shell/apply', { instance: picked.value, path: pickedDir.value })
        if (!data.result?.success || !data.snapshot) {
          throw new Error(data.result?.error || t('shellQueueImportFailed'))
        }
        emit('imported', data.snapshot, data.maskedGlobalInputs)
        panel.notify(
          'success',
          t('shellQueueImportDone', { count: data.result.importedTaskCount ?? 0 })
        )
        const skipped = data.result.skipped ?? []
        if (skipped.length) {
          notification.warning({
            message: t('shellQueueImportSkippedTitle', { count: skipped.length }),
            description: h(
              'ul',
              skipped.map(item => h('li', item))
            ),
            duration: 0,
          })
        }
      }
      modalOpen.value = false
    })
    .finally(() => {
      applying.value = false
    })
}
</script>

<template>
  <a-button size="small" :disabled="disabled || !ready" @click="openDialog">
    <template #icon>
      <ImportOutlined />
    </template>
    {{ t('shellQueueImport') }}
  </a-button>

  <AppModal
    v-model:open="modalOpen"
    wrap-class-name="mas-plugin-maafw_adapter"
    :title="t('shellQueueImportTitle')"
    :ok-text="t('shellQueueImportOk')"
    :cancel-text="t('cancel')"
    :ok-disabled="!canApply"
    :submitting="working && applying"
    @ok="apply"
  >
    <a-segmented
      v-model:value="sourceKind"
      block
      class="queue-import-switch"
      :options="sourceKindOptions"
      @change="sourceChanged = true"
    />

    <!-- 本脚本的其他用户：单选卡片，选中的那份队列覆盖当前用户的 -->
    <template v-if="sourceKind === 'users'">
      <a-spin :spinning="working" :class="{ 'queue-import-spin': working }">
        <a-radio-group
          v-if="userCandidates.length > 0"
          v-model:value="pickedUserId"
          :name="userGroupName"
          class="queue-import-users"
          role="radiogroup"
          :aria-label="t('queueImportFromUsers')"
        >
          <a-radio
            v-for="candidate in userCandidates"
            :key="candidate.userId"
            :value="candidate.userId"
            class="queue-import-user"
            :class="{ 'queue-import-user-selected': pickedUserId === candidate.userId }"
          >
            <div class="queue-import-user-head">
              <span class="queue-import-user-name">{{ candidate.name }}</span>
              <span class="queue-import-user-count">
                {{ t('queueTaskCount', { count: candidate.chips.length }) }}
              </span>
              <span v-if="candidate.invalidCount > 0" class="queue-invalid-tag">
                {{ t('queueInvalidCount', { count: candidate.invalidCount }) }}
              </span>
              <span v-if="candidate.passwordCount > 0" class="queue-password-tag">
                {{ t('queueImportPasswordCount', { count: candidate.passwordCount }) }}
              </span>
            </div>
            <MaaFWQueueChips :chips="candidate.chips" />
          </a-radio>
        </a-radio-group>
        <NoData
          v-else-if="!working"
          class="shell-queue-import-empty"
          :description="t('queueImportNoUsers')"
        />
      </a-spin>
    </template>

    <template v-else>
      <!-- 从哪儿读：默认按脚本的项目来源目录（后端先来源、再内嵌副本），也能临时改指别的目录——
           用户把脚本位置挪了、或者平时用的是另一份外壳时用得上 -->
      <div class="shell-queue-import-source">
        <span class="shell-queue-import-dir" :title="shownDir">
          {{ t('shellQueueImportDir', { dir: shownDir }) }}
        </span>
        <a-button type="link" size="small" :disabled="disabled" @click="pickDirectory">
          {{ t('mfwHotkeyImportPickDir') }}
        </a-button>
      </div>

      <a-spin :spinning="working" :class="{ 'queue-import-spin': working }">
        <a-select
          v-if="instances.length > 0"
          v-bind="selectPopup"
          v-model:value="picked"
          class="shell-queue-import-select"
          :options="instanceOptions"
        />
        <NoData
          v-else-if="!working"
          class="shell-queue-import-empty"
          :description="t('shellQueueImportNone')"
        />
      </a-spin>
    </template>

    <a-alert type="warning" show-icon :message="t('shellQueueImportNote')" />
  </AppModal>
</template>

<style scoped>
.shell-queue-import-source {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}

.shell-queue-import-dir {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  color: var(--ant-color-text-secondary);
}

.shell-queue-import-select {
  width: 100%;
  margin-bottom: 12px;
}

.shell-queue-import-empty {
  margin-bottom: 12px;
}

.queue-import-switch {
  margin-bottom: 12px;
}

/* 读用户列表 / 外壳实例时还没有内容，留出转圈的位置 */
.queue-import-spin {
  display: block;
  min-height: 64px;
}

.queue-import-users {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 12px;
}

.queue-import-user {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-inline-end: 0;
  padding: 12px;
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 8px;
  background: var(--ant-color-bg-container);
  cursor: pointer;
  transition:
    border-color 0.2s ease,
    background-color 0.2s ease;
}

.queue-import-users .queue-import-user :deep(.ant-radio + span) {
  flex: 1;
  min-width: 0;
}

.queue-import-user:hover {
  border-color: var(--ant-color-primary-hover);
}

.queue-import-user-selected,
.queue-import-user-selected:hover {
  border-color: var(--ant-color-primary);
  background: var(--ant-color-primary-bg);
}

.queue-import-user-head {
  margin-bottom: 8px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.queue-import-user-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--ant-color-text);
  font-weight: 600;
}

.queue-import-user-count {
  color: var(--ant-color-text-secondary);
  font-size: 13px;
}

/* 「N 个不可用」：虚线灰标签 */
.queue-invalid-tag {
  flex: none;
  padding: 0 7px;
  border: 1px dashed var(--ant-color-border);
  border-radius: 4px;
  color: var(--ant-color-text-secondary);
  font-size: 12px;
  line-height: 20px;
  white-space: nowrap;
}

/* 「N 项密码需重填」：警告色标签 */
.queue-password-tag {
  flex: none;
  padding: 0 7px;
  border: 1px solid var(--ant-color-warning-border);
  border-radius: 4px;
  background: var(--ant-color-warning-bg);
  color: var(--ant-color-warning-text);
  font-size: 12px;
  line-height: 20px;
  white-space: nowrap;
}
</style>
