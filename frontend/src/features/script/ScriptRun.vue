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
  parseTaskNameList,
  PERIOD_KEYS,
  stringifyTaskNameList,
  type PeriodKey,
} from './periodTasks'
import { parseTaskLimitOverrides, stringifyTaskLimitOverrides } from './taskTimeLimits'
import type { MaaFWInterfacePreviewData } from '../../shared/types'

const props = defineProps<{
  panel: PluginPanelContext
  preview: MaaFWInterfacePreviewData | null
}>()
const { panel } = props
const { run, disabled, working } = useOperationFeedback()
const t = panelTranslator(panel)

const taskOptions = computed(() => buildPeriodTaskOptions(props.preview?.tasks ?? []))
const limits = computed(() => parseTaskLimitOverrides(panel.values.value.Run?.['TaskTimeLimitOverrides']))
const overrideCount = computed(() => Object.keys(limits.value).length)
const defaultMinutes = computed(() => Number(panel.values.value.Run?.['TaskTimeLimit'] ?? 0))
const loopGuard = computed(() => Boolean(panel.values.value.Run?.['LoopGuard']))

const limitModalOpen = ref(false)
const limitSearch = ref('')
const draftLimits = reactive<Record<string, number | null>>({})
const loopGuardDraft = ref(true)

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

const anyDraftChanged = computed(() =>
  taskOptions.value.some(item => typeof draftLimits[item.value] === 'number')
)

watch(limitModalOpen, open => {
  if (!open) return
  limitSearch.value = ''
  for (const key of Object.keys(draftLimits)) delete draftLimits[key]
  for (const item of taskOptions.value) {
    draftLimits[item.value] = item.value in limits.value ? limits.value[item.value] : null
  }
  loopGuardDraft.value = loopGuard.value
})

function periodValues(field: PeriodKey) {
  return parseTaskNameList(panel.values.value['Run']?.[field])
}

function updatePeriod(field: PeriodKey, selected: unknown) {
  const values = Array.isArray(selected) ? selected.map(String) : []
  const known = new Set(taskOptions.value.map(option => option.value))
  const hidden = parseTaskNameList(panel.values.value['Run']?.[field]).filter(name => !known.has(name))
  return run(async () =>
    requireSaved(await panel.saveConfig([{ group: 'Run', field, value: stringifyTaskNameList([...values, ...hidden]) }], 'commit'))
  )
}

function setDraftMinutes(name: string, value: number | string | null) {
  draftLimits[name] = value === null || value === '' ? null : Number(value)
}

function resetAllDrafts() {
  for (const item of taskOptions.value) draftLimits[item.value] = null
}

function saveLimitModal() {
  return run(async () => {
    const next: Record<string, number> = {}
    for (const [name, value] of Object.entries(draftLimits)) {
      if (typeof value === 'number' && !Number.isNaN(value) && value >= 0) {
        next[name] = Math.trunc(value)
      }
    }
    const changes: Array<{ group: string; field: string; value: string | boolean }> = [
      {
        group: 'Run',
        field: 'TaskTimeLimitOverrides',
        value: stringifyTaskLimitOverrides(next),
      },
    ]
    if (loopGuardDraft.value !== loopGuard.value) {
      changes.push({ group: 'Run', field: 'LoopGuard', value: loopGuardDraft.value })
    }
    requireSaved(await panel.saveConfig(changes, 'commit'))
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
            :disabled="disabled || !taskOptions.length"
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
              :disabled="disabled || !taskOptions.length"
              @click="limitModalOpen = true"
            >
              <template #icon><SettingOutlined /></template>
              {{ t('editTask') }}
            </a-button>
          </a-input-group>
        </a-form-item>
      </a-col>
    </a-row>
  </SectionCard>

  <a-modal
    v-model:open="limitModalOpen"
    wrap-class-name="mas-plugin-maafw_adapter"
    :title="t('taskLimits')"
    :width="560"
    :confirm-loading="working"
    @ok="saveLimitModal"
  >
    <div class="maafw-limit-modal">
      <div class="maafw-limit-row maafw-loop-guard-row">
        <span class="maafw-limit-name">{{ t('LoopGuard') }}</span>
        <a-switch v-model:checked="loopGuardDraft" :disabled="disabled" />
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
          :disabled="!anyDraftChanged || disabled"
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
          :class="{ 'maafw-limit-row--changed': typeof draftLimits[item.value] === 'number' }"
        >
          <span class="maafw-limit-name" :title="item.label">{{ item.label }}</span>
          <a
            v-if="typeof draftLimits[item.value] === 'number'"
            class="maafw-limit-reset"
            @click="draftLimits[item.value] = null"
          >
            {{ t('reset') }}
          </a>
          <a-input-number
            :value="draftLimits[item.value] ?? null"
            :min="0"
            :max="9999"
            :precision="0"
            :disabled="disabled"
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
