<script setup lang="ts">
import { computed, ref, shallowRef } from 'vue'
import {
  BookOutlined,
  FolderOpenOutlined,
  ImportOutlined,
  SearchOutlined,
  TeamOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons-vue'
import { ConfirmActionButton, NoData } from '@auto-mas/ui'
import type { Panel } from './bridge'
import {
  buildProjectPresetAppliedSnapshot,
  isPresetAvailableForController,
  selectPresetTemplateQueue,
} from './queue/maafwPresetQueue'
import {
  buildMaaFWQueueReplacement,
  describeMaaFWQueueSource,
  maafwPasswordFields,
} from './queue/maafwQueueSource'
import {
  addMaaFWQueueTemplate,
  buildMaaFWQueueTemplateSnapshot,
  parseMaaFWQueueTemplates,
  removeMaaFWQueueTemplate,
  renameMaaFWQueueTemplate,
  type MaaFWQueueTemplate,
} from './queue/maafwQueueTemplates'
import { resolveMaaFWTaskName } from './queue/maafwTaskInstance'
import { normalizeTaskSnapshot } from './queue/maafwTaskSnapshot'
import type {
  MaaFWInterfacePreviewData,
  MaaFWPresetInfo,
  MaaFWShellInstanceImportItem,
  MaaFWShellInstanceItem,
  MaaFWTaskInfo,
  MaaFWTaskSnapshot,
} from './types'

const props = defineProps<{
  open: boolean
  panel: Panel
  preview: MaaFWInterfacePreviewData
  snapshot: MaaFWTaskSnapshot
  templates: string
  available: MaaFWTaskInfo[]
  controller: string
  resource: string
  save: (snapshot: MaaFWTaskSnapshot, preset: string) => Promise<void>
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  templates: [raw: string]
  imported: [snapshot: MaaFWTaskSnapshot]
}>()

const { panel } = props
const { t, disabled, working } = panel
const activeTab = ref(props.preview.presets.length ? 'presets' : 'templates')
const byName = computed(() => new Map(props.preview.tasks.map(task => [task.name, task])))
const active = computed(() => new Map(props.available.map(task => [task.name, task])))
const nameOf = (id: string) => resolveMaaFWTaskName(id, byName.value)
const pretask = (id: string) => byName.value.get(nameOf(id))?.entry === 'MXU_PRETASK'
const passwords = computed(() => maafwPasswordFields(props.preview.options))
const templates = computed(() => parseMaaFWQueueTemplates(props.templates))
const nextName = ref('')
const renaming = ref<string | null>(null)
const renameDraft = ref('')
const sourceShell = ref('')
const shellPath = ref<string>()
const shell = shallowRef<MaaFWShellInstanceItem[]>()
const users = shallowRef<{ id: string; name: string; snapshot: MaaFWTaskSnapshot }[]>()
const shellResult = shallowRef<MaaFWShellInstanceImportItem>()

function availablePreset(preset: MaaFWPresetInfo) {
  return (
    isPresetAvailableForController(preset, props.controller) &&
    (!preset.resource?.length || preset.resource.includes(props.resource))
  )
}

function taskLabelsFor(snapshot: MaaFWTaskSnapshot) {
  return snapshot.taskOrder
    .filter(id => snapshot.taskChecked[id] !== false)
    .slice(0, 8)
    .map(id => {
      const task = byName.value.get(nameOf(id))
      return snapshot.taskLabels?.[id] || task?.label || task?.name || id
    })
}

function applyPreset(preset: MaaFWPresetInfo) {
  return panel.run(async () => {
    if (!availablePreset(preset)) return
    const source = normalizeTaskSnapshot(preset.snapshot, props.preview)
    const queue = selectPresetTemplateQueue(
      source.taskOrder,
      preset.snapshot,
      active.value,
      byName.value,
      pretask
    )
    if (!queue) throw new Error(t('emptySource'))
    if (!(await panel.confirm(t('confirmReplace')))) return
    const next = buildProjectPresetAppliedSnapshot(
      queue.entries,
      source.taskOptions,
      queue.pretasks,
      queue.pretaskEntries,
      props.snapshot,
      pretask,
      nameOf
    )
    await props.save(
      {
        ...next,
        globalOptions: { ...props.snapshot.globalOptions, ...source.globalOptions },
      },
      preset.name
    )
    emit('update:open', false)
  })
}

function replace(raw: MaaFWTaskSnapshot) {
  return panel.run(async () => {
    const source = describeMaaFWQueueSource(
      normalizeTaskSnapshot(raw, props.preview, { keepMissing: true }),
      {
        taskByName: byName.value,
        availableTaskByName: active.value,
        isManagedTask: task => !!task.unselectableReason || task.entry === 'MXU_PRETASK',
        passwordFields: passwords.value,
        displayName: task => task.label || task.name,
      }
    )
    if (!source.entries.length) throw new Error(t('emptySource'))
    if (!(await panel.confirm(t('confirmReplace')))) return
    const next = buildMaaFWQueueReplacement(source, props.snapshot, pretask, passwords.value)
    await props.save({ ...next, globalOptions: props.snapshot.globalOptions }, '')
    if (source.invalidCount) panel.announce('unavailableSkipped', 'info')
    emit('update:open', false)
  })
}

async function persistTemplates(next: MaaFWQueueTemplate[] | null) {
  if (!next) throw new Error(t('invalidTemplateName'))
  const result = await panel.request<{ templates: string }>('PUT', '/templates', {
    before: props.templates,
    templates: next,
  })
  emit('templates', result.templates)
}

function addTemplate() {
  return panel.run(async () => {
    const { taskOrder, taskOptions, taskLabels, taskChecked, taskSchedules } = props.snapshot
    const entries = taskOrder
      .filter(id => active.value.has(nameOf(id)) && !pretask(id))
      .map(id => ({ id }))
    if (!entries.length) throw new Error(t('emptySource'))
    const snapshot = buildMaaFWQueueTemplateSnapshot(
      entries,
      taskOptions,
      passwords.value,
      taskLabels,
      taskChecked,
      taskSchedules
    )
    const name = nextName.value.trim()
    await persistTemplates(addMaaFWQueueTemplate(templates.value, { name, snapshot }))
    nextName.value = ''
  })
}

function commitRename(oldName: string) {
  return panel.run(async () => {
    const name = renameDraft.value.trim()
    if (!name || name === oldName) {
      renaming.value = null
      return
    }
    await persistTemplates(renameMaaFWQueueTemplate(templates.value, oldName, name))
    renaming.value = null
  })
}

function deleteTemplate(name: string) {
  return panel.run(async () => {
    await persistTemplates(removeMaaFWQueueTemplate(templates.value, name))
  })
}

function loadUsers() {
  return panel.run(async () => {
    users.value = await panel.request<NonNullable<typeof users.value>>('GET', '/queues')
  })
}

function scanShell(pick = false) {
  return panel.run(async () => {
    const path = pick ? await panel.pickPath('folder', shellPath.value) : undefined
    if (pick && !path) return
    const result = await panel.request<{ data: MaaFWShellInstanceItem[] }>('POST', '/shell', {
      path,
    })
    shellPath.value = path ?? undefined
    shell.value = result.data
    sourceShell.value = result.data.find(item => item.active)?.id ?? ''
    shellResult.value = undefined
  })
}

function importShell() {
  return panel.run(async () => {
    if (!(await panel.confirm(t('confirmReplace')))) return
    const { data } = await panel.request<{
      data: { result: MaaFWShellInstanceImportItem | null; snapshot: MaaFWTaskSnapshot | null }
    }>('POST', '/shell/apply', { instance: sourceShell.value, path: shellPath.value })
    if (!data.result?.success || !data.snapshot)
      throw new Error(data.result?.error || t('shellFailed'))
    emit('imported', data.snapshot)
    shellResult.value = data.result
    emit('update:open', false)
  })
}
</script>

<template>
  <a-modal
    :open="open"
    :title="t('queueSources')"
    :footer="null"
    :width="720"
    @update:open="(val: boolean) => emit('update:open', val)"
  >
    <a-tabs v-model:activeKey="activeTab">
      <a-tab-pane v-if="preview.presets.length" key="presets" :tab="t('presets')">
        <div class="maafw-source-list">
          <div
            v-for="preset in preview.presets"
            :key="preset.name"
            class="maafw-source-card"
            :class="{ 'maafw-source-card--disabled': !availablePreset(preset) }"
          >
            <div class="maafw-source-card-head">
              <div class="maafw-source-icon"><ThunderboltOutlined /></div>
              <div class="maafw-source-info">
                <div class="maafw-source-title">{{ preset.label || preset.name }}</div>
                <div v-if="preset.description" class="maafw-source-desc">
                  {{ preset.description }}
                </div>
              </div>
              <a-button
                type="primary"
                size="small"
                :disabled="disabled || !availablePreset(preset)"
                :loading="working"
                @click="applyPreset(preset)"
              >
                {{ t('apply') }}
              </a-button>
            </div>
            <div v-if="taskLabelsFor(preset.snapshot).length" class="maafw-source-chips">
              <a-tag v-for="(label, idx) in taskLabelsFor(preset.snapshot)" :key="idx">
                {{ label }}
              </a-tag>
            </div>
          </div>
        </div>
      </a-tab-pane>

      <a-tab-pane key="templates" :tab="t('templates')">
        <div class="maafw-source-stack">
          <a-input-group compact class="maafw-path-group">
            <a-input
              v-model:value="nextName"
              :placeholder="t('templateName')"
              :disabled="disabled"
              @press-enter="nextName.trim() && addTemplate()"
            />
            <a-button
              type="primary"
              :disabled="disabled || !nextName.trim()"
              :loading="working"
              @click="addTemplate"
            >
              {{ t('saveTemplate') }}
            </a-button>
          </a-input-group>

          <NoData v-if="!templates.length" :description="t('emptySource')" />
          <div v-else class="maafw-source-list">
            <div v-for="template in templates" :key="template.name" class="maafw-source-card">
              <div class="maafw-source-card-head">
                <div class="maafw-source-icon"><BookOutlined /></div>
                <div class="maafw-source-info">
                  <a-input
                    v-if="renaming === template.name"
                    v-model:value="renameDraft"
                    size="small"
                    @blur="commitRename(template.name)"
                    @press-enter="commitRename(template.name)"
                  />
                  <div v-else class="maafw-source-title">{{ template.name }}</div>
                </div>
                <a-space>
                  <a-button
                    type="primary"
                    size="small"
                    :disabled="disabled"
                    @click="replace(template.snapshot)"
                  >
                    {{ t('apply') }}
                  </a-button>
                  <a-button
                    size="small"
                    :disabled="disabled"
                    @click="
                      () => {
                        renaming = template.name
                        renameDraft = template.name
                      }
                    "
                  >
                    {{ t('rename') }}
                  </a-button>
                  <ConfirmActionButton
                    risk="low"
                    tone="danger"
                    size="small"
                    :title="t('confirmRemoveTemplate')"
                    :disabled="disabled"
                    :confirm="() => deleteTemplate(template.name)"
                  >
                    {{ t('remove') }}
                  </ConfirmActionButton>
                </a-space>
              </div>
              <div v-if="taskLabelsFor(template.snapshot).length" class="maafw-source-chips">
                <a-tag v-for="(label, idx) in taskLabelsFor(template.snapshot)" :key="idx">
                  {{ label }}
                </a-tag>
              </div>
            </div>
          </div>
        </div>
      </a-tab-pane>

      <a-tab-pane key="users" :tab="t('otherUsers')">
        <div class="maafw-source-stack">
          <div>
            <a-button :disabled="disabled" :loading="working" @click="loadUsers">
              <template #icon><TeamOutlined /></template>
              {{ t('loadUsers') }}
            </a-button>
          </div>
          <NoData v-if="users && !users.length" :description="t('noOtherUsers')" />
          <div v-else-if="users?.length" class="maafw-source-list">
            <div v-for="user in users" :key="user.id" class="maafw-source-card">
              <div class="maafw-source-card-head">
                <div class="maafw-source-icon"><TeamOutlined /></div>
                <div class="maafw-source-info">
                  <div class="maafw-source-title">{{ user.name }}</div>
                </div>
                <a-button
                  type="primary"
                  size="small"
                  :disabled="disabled"
                  @click="replace(user.snapshot)"
                >
                  {{ t('apply') }}
                </a-button>
              </div>
            </div>
          </div>
        </div>
      </a-tab-pane>

      <a-tab-pane key="shell" :tab="t('shellImport')">
        <div class="maafw-source-stack">
          <a-space wrap>
            <a-button :disabled="disabled" :loading="working" @click="scanShell()">
              <template #icon><SearchOutlined /></template>
              {{ t('scanShell') }}
            </a-button>
            <a-button :disabled="disabled" :loading="working" @click="scanShell(true)">
              <template #icon><FolderOpenOutlined /></template>
              {{ t('browse') }}
            </a-button>
          </a-space>

          <NoData v-if="shell && !shell.length" :description="t('noShell')" />
          <template v-else-if="shell?.length">
            <a-select
              v-model:value="sourceShell"
              :disabled="disabled"
              style="width: 100%"
            >
              <a-select-option v-for="item in shell" :key="item.id" :value="item.id">
                {{ item.name }} · {{ item.source }} ({{ item.taskCount ?? 0 }})
              </a-select-option>
            </a-select>
            <div>
              <a-button
                type="primary"
                :disabled="disabled || !sourceShell"
                :loading="working"
                @click="importShell"
              >
                <template #icon><ImportOutlined /></template>
                {{ t('apply') }}
              </a-button>
            </div>
          </template>
          <a-alert
            v-if="shellResult"
            type="success"
            show-icon
            :message="`${t('shellApplied')} (${shellResult.importedTaskCount ?? 0})${shellResult.skipped?.length ? ` · ${t('skipped')} ${shellResult.skipped.join('、')}` : ''}`"
          />
        </div>
      </a-tab-pane>
    </a-tabs>
  </a-modal>
</template>

<style scoped>
.maafw-source-stack {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.maafw-source-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 52vh;
  overflow-y: auto;
}

.maafw-source-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px;
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 8px;
  background: var(--ant-color-bg-container);
}

.maafw-source-card--disabled {
  opacity: 0.55;
}

.maafw-source-card-head {
  display: flex;
  align-items: center;
  gap: 12px;
}

.maafw-source-icon {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--ant-color-primary);
  background: var(--ant-color-primary-bg);
  font-size: 16px;
  flex: none;
}

.maafw-source-info {
  flex: 1;
  min-width: 0;
}

.maafw-source-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--ant-color-text);
  overflow-wrap: anywhere;
}

.maafw-source-desc {
  margin-top: 2px;
  font-size: 12px;
  color: var(--ant-color-text-secondary);
}

.maafw-source-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
</style>
