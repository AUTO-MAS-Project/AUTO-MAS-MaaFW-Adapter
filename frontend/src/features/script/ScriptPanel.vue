<script setup lang="ts">
import type { PluginPanelContext } from '@auto-mas/host'
import { selectPopup } from '../../shared/popup'
import { provideOperationFeedback } from '../../shared/operationFeedback'
import { panelTranslator } from '../../shared/translatePanel'
import { requestEditor } from '../../shared/requestEditor'
import { requireSaved } from '../../shared/requireSaved'
import { computed, onMounted, ref, shallowRef } from 'vue'
import {
  FolderOpenOutlined,
  ReloadOutlined,
  SearchOutlined,
  SyncOutlined,
  ToolOutlined,
} from '@ant-design/icons-vue'
import { SectionCard } from '@auto-mas/ui'
import ConfigField from './ConfigField.vue'
import ScriptRun from './ScriptRun.vue'
import ScriptHotkeys from './ScriptHotkeys.vue'
import { resolveMaaFWProjectName } from './maafwProjectName'
import { allHotkeyOptions, mergeImportedHotkeys } from './hotkeyImport'
import { parseHotkeyMap } from './hotkeyOptions'
import type {
  MaaFWInterfacePreviewData,
  MaaFWShellInstanceItem,
  MaaFWShellInstanceImportItem,
} from '../../shared/types'

type Context = {
  path: string | null
  preferAdb: boolean
  preview: MaaFWInterfacePreviewData | null
}

const props = defineProps<{ panel: PluginPanelContext }>()
const { panel } = props
const t = panelTranslator(panel)
const { error, disabled, working, run } = provideOperationFeedback(
  () => panel.locked.value || panel.busy.value,
  message => panel.notify('error', message)
)
const { values: config } = panel

const context = shallowRef<Context>()
const loadingContext = ref(true)
const preview = computed(() => context.value?.preview ?? null)
const controllers = computed(() => preview.value?.controllers ?? [])
const supported = (type: string) => type === 'Adb' || type === 'Win32'
const directControllers = computed(() => controllers.value.filter(item => supported(item.type)))

function selectController(name: string) {
  return (
    directControllers.value.find(item => item.name === name) ??
    (context.value?.preferAdb
      ? directControllers.value.find(item => item.type === 'Adb')
      : undefined) ??
    directControllers.value[0]
  )
}

const controller = computed(() => selectController(String(config.value.Info?.Controller ?? '')))
function resourcesFor(name: string) {
  return (
    preview.value?.resources.filter(
      item => !name || !item.controller.length || item.controller.includes(name)
    ) ?? []
  )
}
const resources = computed(() => resourcesFor(controller.value?.name ?? ''))
const desktop = computed(() => controller.value?.type === 'Win32')
const shell = shallowRef<MaaFWShellInstanceItem[]>()
const picked = ref<string[]>([])
const importKeys = ref(false)
const shellResult = shallowRef<MaaFWShellInstanceImportItem[]>([])
const packageCandidates = ref<string[]>([])

const projectSubtitle = computed(() => {
  const project = preview.value?.project
  return [project?.version, project?.description]
    .map(value => value?.trim())
    .filter(Boolean)
    .join(' · ')
})

const interfaceStatsText = computed(() => {
  const data = preview.value
  if (!data) return ''
  return `${t('queue')} ${data.tasks.length} · ${t('presets')} ${data.presets.length} · ${t('controller')} ${data.controllers.length} · ${t('resource')} ${data.resources.length}`
})

async function reload() {
  context.value = await requestEditor<Context>(panel, 'GET')
}

onMounted(async () => {
  loadingContext.value = true
  try {
    await run(reload)
  } finally {
    loadingContext.value = false
  }
})

function importProject() {
  return run(async () => {
    const { path } = await panel.pickPath({ mode: 'folder', defaultPath: context.value?.path ?? undefined })
    if (!path) return
    const result = await requestEditor<{ changed: boolean }>(panel, 'POST', '/project', { path })
    shell.value = undefined
    picked.value = []
    shellResult.value = []
    await reload()
    const project = preview.value?.project
    if (project) {
      const name = resolveMaaFWProjectName(project)
      const current = config.value.Info?.Name
      const changes = [{ group: 'Info', field: 'ProjectLabel', value: name }]
      if (
        !current ||
        current === config.value.Info?.ProjectLabel ||
        current === '新 MFW 托管' ||
        current === '新 MFW 脚本'
      )
        changes.push({ group: 'Info', field: 'Name', value: name })
      requireSaved(await panel.saveConfig(changes, 'commit'))
    }
    panel.notify('success', t(result.changed ? 'imported' : 'unchangedSource'))
  })
}

function action(suffix: string, body?: object) {
  return run(async () => {
    const result = await requestEditor<{ outcome?: string; message?: string; changed?: boolean }>(panel, 'POST',
      suffix,
      body
    )
    await reload()
    panel.notify(
      'success',
      t(result.message || result.outcome || (result.changed ? 'synced' : 'unchangedSource'))
    )
  })
}

function changeController(value: unknown) {
  const name = typeof value === 'string' ? value : ''
  return run(async () => {
    const changes = [{ group: 'Info', field: 'Controller', value: name }]
    const currentResource = config.value.Info?.Resource
    if (
      currentResource &&
      !resourcesFor(selectController(name)?.name ?? '').some(item => item.name === currentResource)
    )
      changes.push({ group: 'Info', field: 'Resource', value: '' })
    requireSaved(await panel.saveConfig(changes, 'commit'))
    packageCandidates.value = []
  })
}

function changeResource(value: unknown) {
  const name = typeof value === 'string' ? value : ''
  return run(async () => requireSaved(await panel.saveConfig([{ group: 'Info', field: 'Resource', value: name }], 'commit')))
}

function detectPackage() {
  return run(async () => {
    const configured = config.value.Info?.Resource
    const resource = resources.value.find(item => item.name === configured) ?? resources.value[0]
    const result = await requestEditor<{ package: string | null; candidates: string[] }>(panel, 'POST',
      '/game-package',
      { resource: resource?.name ?? '' }
    )
    packageCandidates.value = result.candidates
    if (result.package) requireSaved(await panel.saveConfig([{ group: 'Game', field: 'PackageName', value: result.package }], 'commit'))
    else if (!result.candidates.length) panel.notify('info', t('packageMissing'))
  })
}

function scanShell() {
  return run(async () => {
    const result = await requestEditor<{ data: MaaFWShellInstanceItem[] }>(panel, 'POST', '/shell')
    shell.value = result.data
    picked.value = result.data.filter(item => item.active).map(item => item.id)
    shellResult.value = []
  })
}

function importShell() {
  return run(async () => {
    const { data } = await requestEditor<{ data: MaaFWShellInstanceImportItem[] }>(panel, 'POST',
      '/shell/import',
      { instances: picked.value }
    )
    shellResult.value = data
    if (importKeys.value) {
      let keys = parseHotkeyMap(String(panel.values.value.Game?.Hotkeys ?? ''))
      const options = allHotkeyOptions(preview.value)
      for (const item of shell.value ?? []) {
        if (data.some(result => result.instanceId === item.id && result.success) && item.hotkeys)
          keys = mergeImportedHotkeys(keys, options, item.hotkeys)
      }
      requireSaved(await panel.saveConfig([{ group: 'Game', field: 'Hotkeys', value: JSON.stringify(keys) }], 'commit'))
    }
    picked.value = []
  })
}
</script>

<template>
  <a-form layout="vertical" class="maafw-panel">
    <a-alert
      v-if="error"
      type="error"
      show-icon
      closable
      :message="error"
      @close="error = ''"
    />

    <SectionCard variant="plain" :title="t('project')">
      <a-row :gutter="24">
        <a-col :xs="24" :md="preview || context?.path ? 8 : 24">
          <ConfigField :panel="panel" group="Info" field="Name" />
        </a-col>
        <a-col v-if="preview || context?.path" :xs="24" :md="16">
          <a-form-item>
            <template #label>
              <span class="maafw-form-label">{{ t('projectPath') }}</span>
            </template>
            <a-input-group compact class="maafw-path-group">
              <a-input :value="context?.path ?? ''" size="large" readonly />
              <a-button
                size="large"
                class="maafw-path-btn"
                :disabled="disabled"
                :loading="working"
                @click="importProject"
              >
                <template #icon><FolderOpenOutlined /></template>
                {{ t('importProject') }}
              </a-button>
            </a-input-group>
          </a-form-item>
        </a-col>
      </a-row>

      <div v-if="preview" class="maafw-project-summary">
        <div class="maafw-project-head">
          <div class="maafw-project-title-row">
            <span class="maafw-project-title">{{ resolveMaaFWProjectName(preview.project) }}</span>
            <span v-if="projectSubtitle" class="maafw-project-subtitle">{{ projectSubtitle }}</span>
          </div>
          <span class="maafw-project-stats">{{ interfaceStatsText }}</span>
        </div>
        <a-space wrap>
          <a-button size="small" :disabled="disabled" :loading="working" @click="run(reload)">
            <template #icon><ReloadOutlined /></template>
            {{ t('refreshPreview') }}
          </a-button>
          <a-button size="small" :disabled="disabled" :loading="working" @click="action('/sync')">
            <template #icon><SyncOutlined /></template>
            {{ t('syncProject') }}
          </a-button>
          <a-button
            size="small"
            :disabled="disabled"
            :loading="working"
            @click="action('/environment')"
          >
            <template #icon><ToolOutlined /></template>
            {{ t('prepareEnvironment') }}
          </a-button>
        </a-space>
      </div>

      <div v-else-if="!loadingContext" class="maafw-guide-card">
        <FolderOpenOutlined class="maafw-guide-icon" aria-hidden="true" />
        <h4>{{ t('project') }}</h4>
        <p>{{ t('sourceHint') }}</p>
        <a-button type="primary" :disabled="disabled" :loading="working" @click="importProject">
          <template #icon><FolderOpenOutlined /></template>
          {{ t('importProject') }}
        </a-button>
      </div>

      <div v-if="preview" class="maafw-inline-switch">
        <a-switch
          :checked="config.Embedded?.FollowSource === true"
          :disabled="disabled"
          @change="
            (checked: boolean | string | number) =>
              run(async () => requireSaved(await panel.saveConfig([{ group: 'Embedded', field: 'FollowSource', value: Boolean(checked) }], 'commit')))
          "
        />
        <span class="maafw-form-label">{{ t('FollowSource') }}</span>
      </div>
    </SectionCard>

    <SectionCard v-if="preview" variant="plain" :title="t('control')">
      <a-row :gutter="24">
        <a-col :xs="24" :md="12">
          <a-form-item>
            <template #label>
              <span class="maafw-form-label">{{ t('controller') }}</span>
            </template>
            <a-select
              v-bind="selectPopup"
              size="large"
              :value="config.Info?.Controller ? String(config.Info.Controller) : undefined"
              :placeholder="t('automatic')"
              allow-clear
              :disabled="disabled"
              style="width: 100%"
              @change="changeController"
            >
              <a-select-option
                v-for="item in controllers"
                :key="item.name"
                :value="item.name"
                :disabled="!supported(item.type)"
              >
                {{ item.label || item.name }} · {{ item.type }}
                <span v-if="!supported(item.type)"> ({{ t('unsupportedController') }})</span>
              </a-select-option>
            </a-select>
          </a-form-item>
        </a-col>
        <a-col :xs="24" :md="12">
          <a-form-item>
            <template #label>
              <span class="maafw-form-label">{{ t('resource') }}</span>
            </template>
            <a-select
              v-bind="selectPopup"
              size="large"
              :value="config.Info?.Resource ? String(config.Info.Resource) : undefined"
              :placeholder="t('automatic')"
              allow-clear
              :disabled="disabled"
              style="width: 100%"
              @change="changeResource"
            >
              <a-select-option v-for="item in resources" :key="item.name" :value="item.name">
                {{ item.label || item.name }}
              </a-select-option>
            </a-select>
          </a-form-item>
        </a-col>

        <template v-if="!controller || controller.type === 'Adb'">
          <a-col :xs="24" :md="12">
            <ConfigField :panel="panel" group="Device" field="AdbAddress" />
          </a-col>
          <a-col :xs="24" :md="12">
            <ConfigField :panel="panel" group="Device" field="AdbPath" kind="file" />
          </a-col>
          <a-col :xs="24" :md="12">
            <a-form-item>
              <template #label>
                <span class="maafw-form-label">{{ t('PackageName') }}</span>
              </template>
              <a-input-group compact class="maafw-path-group">
                <a-input
                  size="large"
                  :value="String(config.Game?.PackageName ?? '')"
                  :disabled="disabled"
                  allow-clear
                  @change="
                    (e: Event) => {
                      const val = (e.target as HTMLInputElement).value
                      if (!val) void run(async () => requireSaved(await panel.saveConfig([{ group: 'Game', field: 'PackageName', value: '' }], 'commit')))
                    }
                  "
                  @blur="
                    (e: FocusEvent) =>
                      run(async () =>
                        requireSaved(await panel.saveConfig([{ group: 'Game', field: 'PackageName', value: (e.target as HTMLInputElement).value }], 'commit'))
                      )
                  "
                />
                <a-button
                  size="large"
                  class="maafw-path-btn"
                  :disabled="disabled"
                  :loading="working"
                  @click="detectPackage"
                >
                  <template #icon><SearchOutlined /></template>
                  {{ t('detectPackage') }}
                </a-button>
              </a-input-group>
              <a-select
                v-if="packageCandidates.length > 1"
                v-bind="selectPopup"
                size="large"
                :placeholder="t('PackageName')"
                :disabled="disabled"
                style="width: 100%; margin-top: 8px"
                @change="
                  (val: unknown) =>
                    run(async () => requireSaved(await panel.saveConfig([{ group: 'Game', field: 'PackageName', value: String(val ?? '') }], 'commit')))
                "
              >
                <a-select-option v-for="name in packageCandidates" :key="name" :value="name">
                  {{ name }}
                </a-select-option>
              </a-select>
            </a-form-item>
          </a-col>
          <a-col :xs="24" :md="12">
            <ConfigField :panel="panel" group="Game" field="WaitTime" kind="number" :min="0" :max="9999" />
          </a-col>
        </template>

        <template v-else-if="desktop">
          <a-col :xs="24" :md="12">
            <ConfigField
              :panel="panel"
              group="Game"
              field="LaunchMode"
              kind="select"
              :choices="['DirectExe', 'URL', 'AttachOnly']"
            />
          </a-col>
          <a-col :xs="24" :md="12">
            <ConfigField :panel="panel" group="Game" field="LaunchPath" kind="file" />
          </a-col>
          <a-col v-if="config.Game?.LaunchMode === 'DirectExe'" :xs="24" :md="12">
            <ConfigField :panel="panel" group="Game" field="Arguments" />
          </a-col>
          <a-col v-if="config.Game?.LaunchMode === 'URL'" :xs="24" :md="12">
            <ConfigField :panel="panel" group="Game" field="URL" />
          </a-col>
          <template v-if="config.Game?.LaunchMode === 'AttachOnly'">
            <a-col :xs="24" :md="12">
              <ConfigField :panel="panel" group="Game" field="LauncherPath" kind="file" />
            </a-col>
            <a-col :xs="24" :md="12">
              <ConfigField
                :panel="panel"
                group="Game"
                field="CloseMode"
                kind="select"
                :choices="['Script', 'OnFailure', 'Always']"
              />
            </a-col>
          </template>
          <a-col v-else :xs="24" :md="12">
            <ConfigField
              :panel="panel"
              group="Game"
              field="UnityResolution"
              kind="select"
              :choices="['Off', '1920x1080', '1280x720']"
            />
          </a-col>
          <a-col :xs="24" :md="12">
            <ConfigField :panel="panel" group="Device" field="HWnd" kind="number" :min="0" />
          </a-col>
          <a-col :xs="24" :md="12">
            <ConfigField :panel="panel" group="Game" field="WaitTime" kind="number" :min="0" :max="9999" />
          </a-col>
          <a-col :xs="24" :md="12">
            <ScriptHotkeys
              :panel="panel"
              :preview="preview"
              :controller="controller.name"
              :resource="String(config.Info?.Resource || resources[0]?.name || '')"
            />
          </a-col>
        </template>
      </a-row>
    </SectionCard>

    <ScriptRun :panel="panel" :preview="preview" />

    <SectionCard v-if="preview" variant="plain" :title="t('update')">
      <a-space wrap>
        <a-button :disabled="disabled" :loading="working" @click="action('/update', { action: 'check' })">
          {{ t('checkUpdate') }}
        </a-button>
        <a-button
          type="primary"
          :disabled="disabled"
          :loading="working"
          @click="action('/update', { action: 'apply' })"
        >
          {{ t('applyUpdate') }}
        </a-button>
      </a-space>
    </SectionCard>

    <SectionCard v-if="preview" variant="plain" :title="t('shellImport')">
      <a-space wrap style="margin-bottom: 12px">
        <a-button :disabled="disabled" :loading="working" @click="scanShell">
          <template #icon><SearchOutlined /></template>
          {{ t('scanShell') }}
        </a-button>
        <a-button
          type="primary"
          :disabled="disabled || !picked.length"
          :loading="working"
          @click="importShell"
        >
          {{ t('importUsers') }}
        </a-button>
      </a-space>

      <a-alert v-if="shell?.length === 0" type="info" show-icon :message="t('noShell')" />

      <div v-if="shell?.length" class="maafw-shell-list">
        <a-checkbox-group v-model:value="picked" :disabled="disabled" class="maafw-shell-checks">
          <a-checkbox v-for="item in shell" :key="item.id" :value="item.id">
            {{ item.userName }} · {{ item.source }} ({{ item.taskCount ?? 0 }})
          </a-checkbox>
        </a-checkbox-group>
        <a-checkbox v-model:checked="importKeys" :disabled="disabled">
          {{ t('importHotkeys') }}
        </a-checkbox>
      </div>

      <div v-if="shellResult.length" class="maafw-shell-results">
        <a-alert
          v-for="item in shellResult"
          :key="item.instanceId"
          :type="item.success ? 'success' : 'error'"
          show-icon
          :message="`${item.name || item.instanceName} · ${item.success ? item.importedTaskCount : item.error}${item.skipped?.length ? ` · ${t('skipped')} ${item.skipped.join('、')}` : ''}`"
        />
      </div>
    </SectionCard>
  </a-form>
</template>

<style scoped>
.maafw-shell-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.maafw-shell-checks {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
}

.maafw-shell-results {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 12px;
}
</style>
