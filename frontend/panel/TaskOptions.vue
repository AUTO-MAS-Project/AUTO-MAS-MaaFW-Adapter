<script setup lang="ts">
import { computed, ref } from 'vue'
import { FolderOpenOutlined } from '@ant-design/icons-vue'
import { NoData } from '@auto-mas/ui'
import type { Panel } from './bridge'
import { getCheckboxCountState, isCheckboxCaseLocked } from './queue/maafwOptionConstraints'
import {
  activeMaaFWNestedOptionGroups,
  checkMaaFWInputValue,
  effectiveMaaFWInputFieldValue,
  isMaaFWBooleanInput,
  isMaaFWChoiceOption,
  isMaaFWOptionActiveFor,
  isMaaFWTruthyInputText,
  maafwInputPathKind,
  resolveMaaFWCheckboxValue,
  resolveMaaFWChoiceValue,
  storedMaaFWInputFieldValue,
} from './queue/maafwOptionValues'
import type { MaaFWOptionInfo, MaaFWOptionInputInfo, MaaFWTaskOptionValue } from './types'

type Values = Record<string, MaaFWTaskOptionValue>
const props = defineProps<{
  panel: Panel
  options: readonly MaaFWOptionInfo[]
  names: readonly string[]
  controller: string
  resource: string
  values: Values
  save: (values: Values) => Promise<void>
  nested?: boolean
}>()

const { panel } = props
const { t } = panel
const searchQuery = ref('')
const inputDrafts = ref<Record<string, string>>({})
const passwordDrafts = ref<Record<string, string>>({})

const optionByName = computed(() => new Map(props.options.map(option => [option.name, option])))

const directOptions = computed(() => {
  const seen = new Set<string>()
  const result: MaaFWOptionInfo[] = []
  for (const name of props.names) {
    const option = optionByName.value.get(name)
    if (
      !option ||
      seen.has(name) ||
      !isMaaFWOptionActiveFor(option, props.controller, props.resource)
    )
      continue
    if (option.type !== 'input' && option.type !== 'checkbox' && !isMaaFWChoiceOption(option))
      continue
    seen.add(name)
    result.push(option)
  }
  return result
})

const filteredOptions = computed(() => {
  const query = searchQuery.value.trim().toLowerCase()
  if (!query || props.nested) return directOptions.value
  return directOptions.value.filter(option => {
    const label = (option.label || option.name).toLowerCase()
    const desc = (option.description || '').toLowerCase()
    return label.includes(query) || option.name.toLowerCase().includes(query) || desc.includes(query)
  })
})

const showToolbar = computed(() => !props.nested && directOptions.value.length >= 6)

const checked = (option: MaaFWOptionInfo) =>
  resolveMaaFWCheckboxValue(option, props.values[option.name])

function choiceCountProblem(option: MaaFWOptionInfo) {
  const state = getCheckboxCountState(option, checked(option))
  if (state?.violation === 'min') return t('checkboxMin', { count: state.min })
  if (state?.violation === 'max' && state.max !== null) return t('checkboxMax', { count: state.max })
  return ''
}

function saveValue(option: MaaFWOptionInfo, value: MaaFWTaskOptionValue) {
  return props.save({ ...props.values, [option.name]: value })
}

function changeCheckboxGroup(option: MaaFWOptionInfo, selected: unknown) {
  const next = Array.isArray(selected) ? selected.map(String) : []
  const ordered = option.cases.filter(item => next.includes(item.name)).map(item => item.name)
  return panel.run(() => saveValue(option, ordered))
}

function draftKey(optionName: string, fieldName: string) {
  return `${optionName}\0${fieldName}`
}

function fieldValue(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo) {
  const value = effectiveMaaFWInputFieldValue(field, props.values[option.name])
  return field.password || value.startsWith('mas-dpapi:') ? '' : value
}

function currentTextValue(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo) {
  const key = draftKey(option.name, field.name)
  return key in inputDrafts.value ? inputDrafts.value[key] : fieldValue(option, field)
}

function setTextDraft(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo, value: string) {
  inputDrafts.value = { ...inputDrafts.value, [draftKey(option.name, field.name)]: value }
}

function clearTextDraft(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo) {
  const next = { ...inputDrafts.value }
  delete next[draftKey(option.name, field.name)]
  inputDrafts.value = next
}

async function saveField(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo, value: string) {
  const problem = checkMaaFWInputValue(field, value)
  if (problem) throw new Error(field.verifyError || field.patternMsg || t(problem))
  const current = props.values[option.name]
  const fields = typeof current === 'object' && !Array.isArray(current) ? current : {}
  await saveValue(option, { ...fields, [field.name]: value })
}

function commitTextField(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo) {
  const key = draftKey(option.name, field.name)
  if (!(key in inputDrafts.value)) return
  const draft = inputDrafts.value[key]
  if (draft === fieldValue(option, field)) {
    clearTextDraft(option, field)
    return
  }
  return panel.run(async () => {
    await saveField(option, field, draft)
    clearTextDraft(option, field)
  })
}

function commitPasswordField(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo) {
  const key = draftKey(option.name, field.name)
  const draft = passwordDrafts.value[key]
  if (!draft) return
  return panel.run(async () => {
    await saveField(option, field, draft)
    const next = { ...passwordDrafts.value }
    delete next[key]
    passwordDrafts.value = next
  })
}

function pick(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo) {
  return panel.run(async () => {
    const mode = maafwInputPathKind(field)
    if (!mode) return
    const path = await panel.pickPath(
      mode === 'directory' ? 'folder' : 'file',
      fieldValue(option, field)
    )
    if (path) {
      await saveField(option, field, path)
      clearTextDraft(option, field)
    }
  })
}

function nestedNames(option: MaaFWOptionInfo) {
  return activeMaaFWNestedOptionGroups(option, props.values[option.name]).flat()
}
</script>

<template>
  <div class="maafw-option-editor">
    <div v-if="showToolbar" class="maafw-option-toolbar">
      <a-input
        v-model:value="searchQuery"
        allow-clear
        :placeholder="t('chooseTask')"
        class="maafw-option-search"
      />
    </div>

    <NoData v-if="!filteredOptions.length && !nested" :description="t('emptySource')" />

    <template v-else>
      <div v-for="option in filteredOptions" :key="option.name" class="maafw-option-item">
        <div class="maafw-option-label">{{ option.label || option.name }}</div>

        <a-radio-group
          v-if="option.type === 'switch'"
          :value="resolveMaaFWChoiceValue(option, values[option.name])"
          :disabled="panel.disabled.value"
          class="maafw-option-radio-group"
          @change="
            (e: { target: { value: string } }) =>
              panel.run(() => saveValue(option, e.target.value))
          "
        >
          <a-radio v-for="item in option.cases" :key="item.name" :value="item.name">
            {{ item.label || item.name }}
          </a-radio>
        </a-radio-group>

        <a-select
          v-else-if="isMaaFWChoiceOption(option)"
          :value="resolveMaaFWChoiceValue(option, values[option.name])"
          :disabled="panel.disabled.value"
          style="width: 100%"
          @change="(val: unknown) => panel.run(() => saveValue(option, String(val ?? '')))"
        >
          <a-select-option v-for="item in option.cases" :key="item.name" :value="item.name">
            {{ item.label || item.name }}
          </a-select-option>
        </a-select>

        <template v-else-if="option.type === 'checkbox'">
          <a-alert
            v-if="choiceCountProblem(option)"
            type="warning"
            show-icon
            :message="choiceCountProblem(option)"
          />
          <a-checkbox-group
            :value="checked(option)"
            :disabled="panel.disabled.value"
            class="maafw-option-checkbox-group"
            @change="(val: unknown) => changeCheckboxGroup(option, val)"
          >
            <a-checkbox
              v-for="item in option.cases"
              :key="item.name"
              :value="item.name"
              :disabled="isCheckboxCaseLocked(option, checked(option), item.name)"
            >
              <a-tooltip v-if="item.description" :title="item.description">
                <span>{{ item.label || item.name }}</span>
              </a-tooltip>
              <span v-else>{{ item.label || item.name }}</span>
            </a-checkbox>
          </a-checkbox-group>
        </template>

        <div v-else class="maafw-input-grid">
          <a-form-item
            v-for="field in option.inputs"
            :key="field.name"
            :label="field.label || field.name"
            :extra="field.description || undefined"
            class="maafw-input-item"
            :class="{ 'maafw-input-item-wide': Boolean(field.description) }"
          >
            <a-switch
              v-if="isMaaFWBooleanInput(field) && !field.password"
              :checked="isMaaFWTruthyInputText(fieldValue(option, field))"
              :disabled="panel.disabled.value"
              @change="
                (val: boolean | string | number) =>
                  panel.run(() => saveField(option, field, String(Boolean(val))))
              "
            />
            <div v-else-if="field.password" class="maafw-inline-field">
              <a-input-password
                :value="passwordDrafts[draftKey(option.name, field.name)] ?? ''"
                :disabled="panel.disabled.value"
                autocomplete="new-password"
                :placeholder="
                  storedMaaFWInputFieldValue(values[option.name], field.name)
                    ? t('configured')
                    : undefined
                "
                @update:value="
                  (val: string) =>
                    (passwordDrafts = { ...passwordDrafts, [draftKey(option.name, field.name)]: val })
                "
                @blur="commitPasswordField(option, field)"
                @press-enter="commitPasswordField(option, field)"
              />
              <a-button
                v-if="storedMaaFWInputFieldValue(values[option.name], field.name)"
                type="link"
                size="small"
                danger
                :disabled="panel.disabled.value"
                @click="panel.run(() => saveField(option, field, ''))"
              >
                {{ t('clear') }}
              </a-button>
            </div>
            <div v-else-if="maafwInputPathKind(field)" class="maafw-inline-field">
              <a-input
                :value="currentTextValue(option, field)"
                :disabled="panel.disabled.value"
                @update:value="(val: string) => setTextDraft(option, field, val)"
                @blur="commitTextField(option, field)"
                @press-enter="commitTextField(option, field)"
              />
              <a-button :disabled="panel.disabled.value" @click="pick(option, field)">
                <template #icon><FolderOpenOutlined /></template>
                {{ t('browse') }}
              </a-button>
            </div>
            <a-input
              v-else
              :value="currentTextValue(option, field)"
              :disabled="panel.disabled.value"
              @update:value="(val: string) => setTextDraft(option, field, val)"
              @blur="commitTextField(option, field)"
              @press-enter="commitTextField(option, field)"
            />
          </a-form-item>
        </div>

        <p v-if="option.description" class="maafw-option-desc">{{ option.description }}</p>

        <div v-if="nestedNames(option).length" class="maafw-sub-options">
          <TaskOptions
            :panel="panel"
            :options="options"
            :names="nestedNames(option)"
            :controller="controller"
            :resource="resource"
            :values="values"
            :save="save"
            nested
          />
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.maafw-option-editor {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.maafw-option-toolbar {
  display: flex;
  justify-content: flex-end;
}

.maafw-option-search {
  max-width: 260px;
}

.maafw-option-item {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.maafw-option-label {
  font-size: 14px;
  font-weight: 600;
  color: var(--ant-color-text);
}

.maafw-option-desc {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--ant-color-text-secondary);
}

.maafw-option-radio-group,
.maafw-option-checkbox-group {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
}

.maafw-input-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 16px;
}

.maafw-input-item {
  margin-bottom: 0 !important;
}

.maafw-input-item-wide {
  grid-column: 1 / -1;
}

.maafw-inline-field {
  display: flex;
  align-items: center;
  gap: 8px;
}

.maafw-sub-options {
  margin-top: 4px;
  margin-left: 14px;
  padding-left: 14px;
  border-left: 2px solid var(--ant-color-border-secondary);
}

@media (max-width: 768px) {
  .maafw-input-grid {
    grid-template-columns: 1fr;
  }
}
</style>
