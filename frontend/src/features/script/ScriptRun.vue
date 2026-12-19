<script setup lang="ts">
import type { PluginPanelContext } from '@auto-mas/host'
import { selectPopup } from '../../shared/popup'
import { useOperationFeedback } from '../../shared/operationFeedback'
import { panelTranslator } from '../../shared/translatePanel'
import { requireSaved } from '../../shared/requireSaved'
import { computed, reactive, ref, watch } from 'vue'
import { SettingOutlined } from '@ant-design/icons-vue'
import { SectionCard } from '@auto-mas/ui'
import ConfigField from './ConfigField.vue'
import {
  buildPeriodTaskOptions,
  periodTaskUpdate,
  PERIOD_KEYS,
  visiblePeriodTasks,
  type PeriodKey,
} from './periodTasks'
import { parseTaskLimitOverrides, taskLimitChanges } from './taskTimeLimits'
import type { MaaFWInterfacePreviewData } from '../../shared/types'

const props = defineProps<{
  panel: PluginPanelContext
  preview: MaaFWInterfacePreviewData | null
}>()
const { panel } = props
const { run, disabled, working } = useOperationFeedback()
const t = panelTranslator(panel)
const replayHint = computed(() =>
  panel.groups.value.find(group => group.name === 'Run')?.hints.find(
    hint => hint.field === 'failure_replay_enabled'
  )
)

const taskOptions = computed(() => buildPeriodTaskOptions(props.preview?.tasks ?? []))
const taskNames = computed(() => new Set(taskOptions.value.map(option => option.value)))
const taskEditingDisabled = computed(() => disabled.value || !taskNames.value.size)
const limits = computed(() => parseTaskLimitOverrides(panel.values.value.Run?.['TaskTimeLimitOverrides']))
const overrideCount = computed(() => Object.keys(limits.value).length)
const defaultMinutes = computed(() => Number(panel.values.value.Run?.['TaskTimeLimit'] ?? 0))
const loopGuard = computed(() => Boolean(panel.values.value.Run?.['LoopGuard']))

const limitModalOpen = ref(false)
const limitSearch = ref('')
const draftLimits = reactive(new Map<string, number | null>())
const loopGuardDraft = ref<boolean>()

const limitSummary = computed(() =>
  overrideCount.value > 0
    ? `${t('taskLimits')} (${overrideCount.value})`
    : t('taskLimitDefault')
)

const filteredTaskOptions = computed(() => {
  const query = limitSearch.value.trim().toLowerCase()
  if (!query) return taskOptions.value
  return taskOptions.value.filter(
    item => item.label.toLowerCase().includes(query) || item.value.toLowerCase().includes(query)
  )
})

function draftMinutes(name: string) {
  if (draftLimits.has(name)) return draftLimits.get(name) ?? null
  return Object.hasOwn(limits.value, name) ? limits.value[name] : null
}

const hasOverrides = computed(() => taskOptions.value.some(item => draftMinutes(item.value) !== null))

watch(limitModalOpen, open => {
  if (!open) return
  limitSearch.value = ''
  draftLimits.clear()
  loopGuardDraft.value = undefined
})

function periodValues(field: PeriodKey) {
  return visiblePeriodTasks(panel.values.value.Run?.[field], taskNames.value)
}

function updatePeriod(field: PeriodKey, selected: unknown) {
  const value = periodTaskUpdate(
    panel.values.value.Run?.[field], selected, taskNames.value, disabled.value
  )
  if (value === null) return
  return run(async () =>
    requireSaved(await panel.saveConfig([{ group: 'Run', field, value }], 'commit'))
  )
}

function setDraftMinutes(name: string, value: number | string | null) {
  if (taskEditingDisabled.value || !taskNames.value.has(name)) return
  draftLimits.set(name, value === null || value === '' ? null : Number(value))
}

function resetAllDrafts() {
  if (taskEditingDisabled.value) return
  for (const name of taskNames.value) draftLimits.set(name, null)
}

function saveLimitModal() {
  if (taskEditingDisabled.value) return
  const changes = taskLimitChanges(
    limits.value,
    draftLimits,
    taskNames.value,
    loopGuard.value,
    loopGuardDraft.value,
    disabled.value
  )
  return run(async () => {
    if (changes.length) requireSaved(await panel.saveConfig(changes, 'commit'))
    limitModalOpen.value = false
  })
}
</script>

<template>
  <SectionCard variant="plain" :title="t('run')">
    <!-- 第 1 行：代理次数 / 运行次数 / 账号运行时限（v5.10.0-beta.1 三等分） -->
    <a-row :gutter="24">
      <a-col :xs="24" :md="8">
        <ConfigField :panel="panel" group="Run" field="ProxyTimesLimit" kind="number" :min="0" :max="9999" />
      </a-col>
      <a-col :xs="24" :md="8">
        <ConfigField :panel="panel" group="Run" field="RunTimesLimit" kind="number" :min="1" :max="9999" />
      </a-col>
      <a-col :xs="24" :md="8">
        <ConfigField :panel="panel" group="Run" field="RunTimeLimit" kind="number" :min="1" :max="9999" />
      </a-col>
    </a-row>

    <!-- 第 2 行：每天一次 / 每周一次 / 每月一次（v5.10.0-beta.1 三等分） -->
    <a-row :gutter="24" class="maafw-run-row">
      <a-col v-for="field in PERIOD_KEYS" :key="field" :xs="24" :md="8">
        <a-form-item>
          <template #label>
            <span class="maafw-form-label">{{ t(field) }}</span>
          </template>
          <a-select
            v-bind="selectPopup"
            :value="periodValues(field)"
            mode="multiple"
            size="large"
            :options="taskOptions"
            :disabled="taskEditingDisabled"
            option-filter-prop="label"
            show-search
            max-tag-count="responsive"
            style="width: 100%"
            @change="(val: unknown) => updatePeriod(field, val)"
          />
        </a-form-item>
      </a-col>
    </a-row>

    <!-- 第 3 行：默认任务时限 / 按任务覆盖时限（v5.10.0-beta.1 二等分；检测卡死收进弹窗） -->
    <a-row :gutter="24" class="maafw-run-row">
      <a-col :xs="24" :md="12">
        <ConfigField :panel="panel" group="Run" field="TaskTimeLimit" kind="number" :min="0" :max="9999" />
      </a-col>
      <a-col :xs="24" :md="12">
        <a-form-item>
          <template #label>
            <span class="maafw-form-label">{{ t('taskLimits') }}</span>
          </template>
          <a-input-group compact class="maafw-path-group">
            <a-input :value="limitSummary" size="large" readonly />
            <a-button
              size="large"
              class="maafw-path-btn"
              :disabled="taskEditingDisabled"
              @click="limitModalOpen = true"
            >
              <template #icon><SettingOutlined /></template>
              {{ t('editTask') }}
            </a-button>
          </a-input-group>
        </a-form-item>
      </a-col>
    </a-row>
    <ConfigField
      v-if="replayHint"
      :panel="panel"
      group="Run"
      field="failure_replay_enabled"
      kind="toggle"
      :hint="t('failureReplayHint')"
      :readonly="!replayHint.editable"
    />
  </SectionCard>

  <a-modal
    v-model:open="limitModalOpen"
    wrap-class-name="mas-plugin-maafw_adapter"
    :title="t('taskLimits')"
    :width="560"
    :confirm-loading="working"
    :ok-button-props="{ disabled: taskEditingDisabled }"
    @ok="saveLimitModal"
  >
    <div class="maafw-limit-modal">
      <div class="maafw-limit-row maafw-loop-guard-row">
        <span class="maafw-limit-name">{{ t('LoopGuard') }}</span>
        <a-switch
          :checked="loopGuardDraft ?? loopGuard"
          :disabled="taskEditingDisabled"
          @update:checked="(checked: boolean) => { if (!taskEditingDisabled) loopGuardDraft = checked }"
        />
      </div>

      <div class="maafw-limit-toolbar">
        <a-input
          v-model:value="limitSearch"
          allow-clear
          :placeholder="t('chooseTask')"
        />
        <a-button
          type="link"
          size="small"
          :disabled="!hasOverrides || taskEditingDisabled"
          @click="resetAllDrafts"
        >
          {{ t('reset') }}
        </a-button>
      </div>

      <div class="maafw-limit-list">
        <div
          v-for="item in filteredTaskOptions"
          :key="item.value"
          class="maafw-limit-row"
          :class="{ 'maafw-limit-row--changed': draftMinutes(item.value) !== null }"
        >
          <span class="maafw-limit-name" :title="item.label">{{ item.label }}</span>
          <a-button
            v-if="draftMinutes(item.value) !== null"
            type="link"
            size="small"
            :disabled="taskEditingDisabled"
            class="maafw-limit-reset"
            @click="setDraftMinutes(item.value, null)"
          >
            {{ t('reset') }}
          </a-button>
          <a-input-number
            :value="draftMinutes(item.value)"
            :min="0"
            :max="9999"
            :precision="0"
            :disabled="taskEditingDisabled"
            :placeholder="String(defaultMinutes)"
            style="width: 112px; flex: none"
            @update:value="(val: number | string | null) => setDraftMinutes(item.value, val)"
          />
        </div>
      </div>
    </div>
  </a-modal>
</template>

<style scoped>
.maafw-run-row {
  margin-top: 4px;
}

.maafw-limit-modal {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.maafw-limit-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
}

.maafw-limit-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 50vh;
  overflow-y: auto;
  padding-right: 4px;
}

.maafw-limit-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 8px;
}

.maafw-loop-guard-row {
  justify-content: space-between;
  background: var(--ant-color-fill-quaternary);
}

.maafw-limit-row--changed {
  border-color: var(--ant-color-primary-border);
  background: var(--ant-color-primary-bg);
}

.maafw-limit-name {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
  font-size: 13px;
  font-weight: 500;
  color: var(--ant-color-text);
}

.maafw-limit-reset {
  flex: none;
  font-size: 12px;
  cursor: pointer;
}
</style>
