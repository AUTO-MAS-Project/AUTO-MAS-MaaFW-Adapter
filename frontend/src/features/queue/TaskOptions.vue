<template>
  <div class="maafw-option-editor">
    <div v-if="showOptionToolbar" class="option-toolbar">
      <a-input
        v-model:value="optionSearchQuery"
        allow-clear
        :placeholder="t('searchSettings')"
        class="option-search"
      />
    </div>

    <NoData
      v-if="filteredOptions.length === 0"
      class="option-empty"
      :description="
        optionSearchQuery ? t('maafwNoMatchingSettings') : t('maafwNoConfigurableOptions')
      "
    />

    <!-- 按项目在 interface 里声明的顺序平铺，不按控件类型重新分组 -->
    <template v-else>
      <div v-for="option in filteredOptions" :key="option.name" class="option-item">
        <div class="option-label">
          <img
            v-if="resolveMaaFWAssetUrl(option.icon)"
            :src="resolveMaaFWAssetUrl(option.icon)"
            alt=""
            width="18"
            height="18"
            class="option-icon"
            @error="hideBrokenMaaFWIcon"
            @load="showLoadedMaaFWIcon"
          />
          <span>{{ getOptionLabel(option) }}</span>
        </div>

        <a-radio-group
          v-if="option.type === 'switch'"
          :value="getStringValue(option)"
          :disabled="disabled"
          class="option-radio-group"
          @change="handleChoiceChange(option.name, $event)"
        >
          <a-radio
            v-for="caseItem in getDisplayCases(option)"
            :key="caseItem.name"
            :value="caseItem.name"
          >
            <MaaFWOptionCaseLabel :case-item="caseItem" />
          </a-radio>
        </a-radio-group>

        <a-select
          v-else-if="option.type === 'select' || option.type === 'scan_select'"
          v-bind="selectPopup"
          :value="getStringValue(option)"
          :disabled="disabled"
          class="option-control"
          :placeholder="t('pleaseChoose')"
          @change="handleSelectChange(option.name, $event)"
        >
          <a-select-option
            v-for="caseItem in option.cases"
            :key="caseItem.name"
            :value="caseItem.name"
          >
            <MaaFWOptionCaseLabel :case-item="caseItem" />
          </a-select-option>
        </a-select>

        <a-checkbox-group
          v-else-if="option.type === 'checkbox'"
          :value="getStringListValue(option)"
          :disabled="disabled"
          class="option-checkbox-group"
          @change="handleCheckboxChange(option.name, $event)"
        >
          <a-checkbox
            v-for="caseItem in option.cases"
            :key="caseItem.name"
            :value="caseItem.name"
            :disabled="isCheckboxCaseLocked(option, getStringListValue(option), caseItem.name)"
          >
            <MaaFWOptionCaseLabel :case-item="caseItem" />
          </a-checkbox>
        </a-checkbox-group>

        <div v-else-if="option.type === 'input'" class="input-group">
          <!-- 带说明的字段占满整行：说明跟着选项区宽度排，别挤在半栏里 -->
          <a-form-item
            v-for="inputItem in option.inputs"
            :key="inputItem.name"
            class="input-form-item"
            :class="{ 'input-form-item-wide': Boolean(inputItem.description) }"
          >
            <template #label>
              <span class="input-label">
                <img
                  v-if="resolveMaaFWAssetUrl(inputItem.icon)"
                  :src="resolveMaaFWAssetUrl(inputItem.icon)"
                  alt=""
                  width="18"
                  height="18"
                  class="input-icon"
                  @error="hideBrokenMaaFWIcon"
                  @load="showLoadedMaaFWIcon"
                />
                <span>{{ getInputLabel(inputItem) }}</span>
              </span>
            </template>
            <div v-if="inputItem.password" class="password-field">
              <!-- 草稿只存在本组件里：已保存的值只有密文，不回显，失焦 / 回车才提交 -->
              <a-input-password
                :value="getPasswordDraft(option.name, inputItem.name)"
                :disabled="disabled"
                :placeholder="getPasswordPlaceholder(option, inputItem)"
                autocomplete="new-password"
                class="option-control"
                @update:value="setPasswordDraft(option.name, inputItem.name, $event)"
                @blur="commitPasswordDraft(option.name, inputItem)"
                @press-enter="commitPasswordDraft(option.name, inputItem)"
              />
              <a-button
                v-if="getStoredInputText(option, inputItem.name)"
                type="link"
                size="small"
                :disabled="disabled"
                @click="clearPassword(option.name, inputItem)"
              >
                {{ t('maafwPasswordClear') }}
              </a-button>
            </div>
            <!-- 文件 / 文件夹字段（PI v2.10.5）：路径框可手填，选中的路径与手填一样走草稿提交、
                 过 verify；没有系统对话框（浏览器预览）时只剩路径框 -->
            <div v-else-if="getPathKind(inputItem)" class="path-field">
              <a-input
                :value="getTextInputValue(option, inputItem)"
                :disabled="disabled"
                :placeholder="inputItem.default || inputItem.description || inputItem.name"
                class="option-control"
                @update:value="setInputDraft(option.name, inputItem.name, $event)"
                @blur="commitInputDraft(option.name, inputItem)"
                @press-enter="commitInputDraft(option.name, inputItem)"
              />
              <a-button :disabled="disabled" @click="pickInputPath(option.name, inputItem)">
                {{ getPathKind(inputItem) === 'file' ? t('selectFile') : t('pickFolder') }}
              </a-button>
            </div>
            <!-- 数字与文本字段都先改草稿，失焦 / 回车时校验通过才提交（不是每敲一个字存一次）；
                 没填的字段（含字符串）按项目默认值显示，与运行器的回落一致 -->
            <a-input-number
              v-else-if="isIntegerInput(inputItem)"
              :value="getNumberInputValue(option, inputItem)"
              :precision="0"
              :disabled="disabled"
              class="option-control"
              @change="setInputDraft(option.name, inputItem.name, $event)"
              @blur="commitInputDraft(option.name, inputItem)"
              @press-enter="commitInputDraft(option.name, inputItem)"
            />
            <a-input-number
              v-else-if="isDecimalInput(inputItem)"
              :value="getNumberInputValue(option, inputItem)"
              :disabled="disabled"
              class="option-control"
              @change="setInputDraft(option.name, inputItem.name, $event)"
              @blur="commitInputDraft(option.name, inputItem)"
              @press-enter="commitInputDraft(option.name, inputItem)"
            />
            <a-switch
              v-else-if="isBooleanInput(inputItem)"
              :checked="getBooleanInputValue(option, inputItem)"
              :disabled="disabled"
              :checked-children="t('yes')"
              :un-checked-children="t('no')"
              @change="handleInputBooleanChange(option.name, inputItem, $event)"
            />
            <a-input
              v-else
              :value="getTextInputValue(option, inputItem)"
              :disabled="disabled"
              :placeholder="inputItem.default || inputItem.description || inputItem.name"
              class="option-control"
              @update:value="setInputDraft(option.name, inputItem.name, $event)"
              @blur="commitInputDraft(option.name, inputItem)"
              @press-enter="commitInputDraft(option.name, inputItem)"
            />
            <MaaFWDescriptionView
              v-if="inputItem.description"
              :content="inputItem.description"
              class="input-description"
            />
          </a-form-item>
        </div>

        <a-alert
          v-else
          type="warning"
          show-icon
          :message="
            t('maafwUnsupportedOptionType', {
              type: option.type || t('unknownType'),
            })
          "
        />

        <!-- 勾选数要求、选中 case 的说明、选项说明 -->
        <MaaFWOptionNotes :option="option" :value="getStoredValue(option)" />

        <div
          v-for="nestedOptionNames in getActiveNestedOptionGroups(option)"
          :key="`${option.name}:${nestedOptionNames.join('|')}`"
          class="sub-options"
        >
          <TaskOptions
            :names="nestedOptionNames"
            :options="options"
            :values="values"
            :controller="controller"
            :resource="resource"
            :lineage="[...lineage, option.name]"
            :disabled="disabled"
            :hide-toolbar="true"
            :save="save"
          />
        </div>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { selectPopup } from '../../shared/popup'
import { SECRET_VALUE_PREFIX } from './maafwTaskChanges'
import { useOperationFeedback } from '../../shared/operationFeedback'
import { panelTranslator } from '../../shared/translatePanel'
import { computed, onUnmounted, ref } from 'vue'
import { NoData } from '@auto-mas/ui'
import { useMaaFWAssets } from './queuePanel'
import MaaFWDescriptionView from './MaaFWDescriptionView.vue'
import MaaFWOptionCaseLabel from './MaaFWOptionCaseLabel.vue'
import MaaFWOptionNotes from './MaaFWOptionNotes.vue'
import { isCheckboxCaseLocked } from './maafwOptionConstraints'
import {
  activeMaaFWNestedOptionGroups,
  effectiveMaaFWInputFieldValue,
  isMaaFWBooleanInput,
  isMaaFWDecimalInput,
  isMaaFWIntegerInput,
  isMaaFWOptionActiveFor,
  isMaaFWTruthyInputText,
  maafwInputPathKind,
  checkMaaFWInputValue,
  resolveMaaFWCheckboxValue,
  resolveMaaFWChoiceValue,
  storedMaaFWInputFieldValue,
} from './maafwOptionValues'
import { hideBrokenMaaFWIcon, showLoadedMaaFWIcon } from './maafwIconImage'
import type {
  MaaFWOptionInfo,
  MaaFWOptionInputInfo,
  MaaFWTaskOptionValue,
} from '../../shared/types'

const { panel, assetUrl: resolveMaaFWAssetUrl } = useMaaFWAssets()
const t = panelTranslator(panel)
const { disabled, run } = useOperationFeedback()

defineOptions({
  name: 'TaskOptions',
})

const props = withDefaults(
  defineProps<{
    names: string[]
    options: MaaFWOptionInfo[]
    values: Record<string, MaaFWTaskOptionValue>
    controller?: string
    resource?: string
    lineage?: string[]
    hideToolbar?: boolean
    save: (values: Record<string, MaaFWTaskOptionValue>) => Promise<void>
  }>(),
  {
    controller: '',
    resource: '',
    lineage: () => [],
    hideToolbar: false,
  }
)

type ChoiceChangeEvent = {
  target?: {
    value?: unknown
  }
}

const optionSearchQuery = ref('')
// 密码字段正在输入、还没提交的值，键为 `option\u0000字段`。
const passwordDrafts = ref<Record<string, string>>({})
// 数字 / 文本字段正在输入、还没提交的值，键同上；失焦 / 回车时提交。
const inputDrafts = ref<Record<string, string>>({})
onUnmounted(
  panel.onConfigReloaded(() => {
    inputDrafts.value = {}
    passwordDrafts.value = {}
  })
)

const optionMap = computed(() => {
  const entries = props.options.map(option => [option.name, option] as const)
  return new Map<string, MaaFWOptionInfo>(entries)
})

const isOptionActive = (option: MaaFWOptionInfo) =>
  isMaaFWOptionActiveFor(option, props.controller, props.resource)

const visibleOptions = computed(() => {
  const seen = new Set<string>()
  const result: MaaFWOptionInfo[] = []
  for (const optionName of props.names) {
    if (seen.has(optionName) || props.lineage.includes(optionName)) continue
    seen.add(optionName)

    const option = optionMap.value.get(optionName)
    // Hotkeys are game key bindings shared by every user of the script: they
    // are configured once on the script page (Win32 only, Game.Hotkeys) and
    // overlaid at run time, so the per-task editor leaves them out.
    if (!option || option.type === 'hotkey' || !isOptionActive(option)) continue
    result.push(option)
  }
  return result
})

const filteredOptions = computed(() => {
  const keyword = optionSearchQuery.value.trim().toLowerCase()
  // 搜索框不显示时（子选项、选项不多的任务）不按残留的搜索词过滤
  if (!keyword || props.hideToolbar || visibleOptions.value.length <= 5) {
    return visibleOptions.value
  }
  return visibleOptions.value.filter(option => {
    return [option.name, option.label, option.description]
      .filter((item): item is string => typeof item === 'string')
      .some(item => item.toLowerCase().includes(keyword))
  })
})

const showOptionToolbar = computed(() => !props.hideToolbar && visibleOptions.value.length > 5)

const getOptionLabel = (option: MaaFWOptionInfo) => option.label || option.name

const getInputLabel = (inputItem: MaaFWOptionInputInfo) => inputItem.label || inputItem.name

const isIntegerInput = isMaaFWIntegerInput
const isDecimalInput = isMaaFWDecimalInput
const isBooleanInput = isMaaFWBooleanInput

const getDisplayCases = (option: MaaFWOptionInfo) => {
  const cases = [...option.cases]
  const hasYesNo = cases.some(caseItem => ['Yes', 'No', '是', '否'].includes(caseItem.name))
  if (!hasYesNo) return cases

  return cases.sort((left, right) => {
    const leftIsYes = left.name === 'Yes' || left.name === '是'
    const rightIsYes = right.name === 'Yes' || right.name === '是'
    if (leftIsYes && !rightIsYes) return -1
    if (!leftIsYes && rightIsYes) return 1
    return 0
  })
}

// 显示的值与运行器同一口径（maafwOptionValues）：单选存的 case 已失效时按默认 case，
// 输入字段没填时按项目默认值（字符串只认没存或空串，password 和特调声明的例外不回落）
const getStoredValue = (option: MaaFWOptionInfo): MaaFWTaskOptionValue | undefined =>
  props.values[option.name]

const getStringValue = (option: MaaFWOptionInfo) =>
  resolveMaaFWChoiceValue(option, getStoredValue(option))

const getStringListValue = (option: MaaFWOptionInfo) =>
  resolveMaaFWCheckboxValue(option, getStoredValue(option))

const getInputValueObject = (option: MaaFWOptionInfo): Record<string, string> => {
  const value = getStoredValue(option)
  if (value && !Array.isArray(value) && typeof value === 'object') return value
  return {}
}

const getStoredInputText = (option: MaaFWOptionInfo, inputName: string) =>
  storedMaaFWInputFieldValue(getStoredValue(option), inputName)

const inputDraftKey = (optionName: string, inputName: string) => `${optionName}\0${inputName}`

const getNumberInputValue = (option: MaaFWOptionInfo, inputItem: MaaFWOptionInputInfo) => {
  const draft = inputDrafts.value[inputDraftKey(option.name, inputItem.name)]
  const rawValue = (
    draft ?? effectiveMaaFWInputFieldValue(inputItem, getStoredValue(option))
  ).trim()
  if (!rawValue) return undefined

  const value = Number(rawValue)
  return Number.isFinite(value) ? value : undefined
}

const getBooleanInputValue = (option: MaaFWOptionInfo, inputItem: MaaFWOptionInputInfo) =>
  isMaaFWTruthyInputText(effectiveMaaFWInputFieldValue(inputItem, getStoredValue(option)))

// 没填（存的是空串或没存）时显示项目 default，与运行器回落一致；清空提交存空串，下次仍显示 default
const getTextInputValue = (option: MaaFWOptionInfo, inputItem: MaaFWOptionInputInfo) => {
  const draft = inputDrafts.value[inputDraftKey(option.name, inputItem.name)]
  if (draft !== undefined) return draft
  // 项目撤掉 password 标记后，旧密文仍需随快照保存，但不能作为普通文本或路径显示。
  const value = effectiveMaaFWInputFieldValue(inputItem, getStoredValue(option))
  return value.startsWith(SECRET_VALUE_PREFIX) ? '' : value
}

const saveOptionValue = (optionName: string, value: MaaFWTaskOptionValue) =>
  props.save({ ...props.values, [optionName]: value })

const emitOptionValue = (optionName: string, value: MaaFWTaskOptionValue) =>
  run(() => saveOptionValue(optionName, value))

const saveInputField = async (
  option: MaaFWOptionInfo,
  input: MaaFWOptionInputInfo,
  value: string
) => {
  const problem = checkMaaFWInputValue(input, value)
  if (problem) throw new Error(input.verifyError || input.patternMsg || t(problem))
  await saveOptionValue(option.name, { ...getInputValueObject(option), [input.name]: value })
}

const normalizeCheckboxValue = (value: unknown) => {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === 'string')
    : []
}

const handleChoiceChange = (optionName: string, event: ChoiceChangeEvent) => {
  const value = event.target?.value
  emitOptionValue(optionName, typeof value === 'string' ? value : '')
}

const handleSelectChange = (optionName: string, value: unknown) => {
  emitOptionValue(optionName, value === null || value === undefined ? '' : String(value))
}

const handleCheckboxChange = (optionName: string, value: unknown) => {
  emitOptionValue(optionName, normalizeCheckboxValue(value))
}

const handleInputBooleanChange = (
  optionName: string,
  input: MaaFWOptionInputInfo,
  checked: unknown
) =>
  run(() => saveInputField(optionMap.value.get(optionName)!, input, String(Boolean(checked))))

// a-input-number 清空时给 null：草稿记成空串，提交时按「用项目默认值」处理
const setInputDraft = (optionName: string, inputName: string, value: unknown) => {
  inputDrafts.value = {
    ...inputDrafts.value,
    [inputDraftKey(optionName, inputName)]:
      typeof value === 'string' || typeof value === 'number' ? String(value) : '',
  }
}

const dropInputDraft = (key: string) => {
  const next = { ...inputDrafts.value }
  delete next[key]
  inputDrafts.value = next
}

// 草稿和已存值相同、或和没填时显示的项目默认值相同，都算没改（没填的字段不因此被钉成 default）
const commitInputDraft = (optionName: string, input: MaaFWOptionInputInfo) => {
  const key = inputDraftKey(optionName, input.name)
  const draft = inputDrafts.value[key]
  if (draft === undefined) return
  const option = optionMap.value.get(optionName)!
  if (draft === effectiveMaaFWInputFieldValue(input, getStoredValue(option))) {
    dropInputDraft(key)
    return
  }
  return run(async () => {
    await saveInputField(option, input, draft)
    dropInputDraft(key)
  })
}

const getPathKind = maafwInputPathKind

const pickInputPath = (optionName: string, input: MaaFWOptionInputInfo) =>
  run(async () => {
    const option = optionMap.value.get(optionName)!
    const kind = getPathKind(input)
    if (!kind) return
    const { path } = await panel.pickPath({
      mode: kind === 'file' ? 'file' : 'folder',
      defaultPath: getTextInputValue(option, input),
    })
    if (!path) return
    setInputDraft(optionName, input.name, path)
    await saveInputField(option, input, path)
    dropInputDraft(inputDraftKey(optionName, input.name))
  })

const passwordDraftKey = inputDraftKey

const getPasswordDraft = (optionName: string, inputName: string) =>
  passwordDrafts.value[passwordDraftKey(optionName, inputName)] ?? ''

const setPasswordDraft = (optionName: string, inputName: string, value: unknown) => {
  passwordDrafts.value = {
    ...passwordDrafts.value,
    [passwordDraftKey(optionName, inputName)]: typeof value === 'string' ? value : '',
  }
}

const dropPasswordDraft = (key: string) => {
  const next = { ...passwordDrafts.value }
  delete next[key]
  passwordDrafts.value = next
}

const getPasswordPlaceholder = (option: MaaFWOptionInfo, inputItem: MaaFWOptionInputInfo) =>
  getStoredInputText(option, inputItem.name)
    ? t('maafwPasswordSaved')
    : inputItem.description || inputItem.name

// 只在失焦 / 回车时提交：留空表示不改（已保存的值只有密文，不能拿来回填）；
// 校验不过就把草稿留在框里等用户改。提交的是明文，后端落盘前加密。
const commitPasswordDraft = (optionName: string, inputItem: MaaFWOptionInputInfo) => {
  const key = passwordDraftKey(optionName, inputItem.name)
  const draft = passwordDrafts.value[key]
  if (!draft) return
  return run(async () => {
    await saveInputField(optionMap.value.get(optionName)!, inputItem, draft)
    dropPasswordDraft(key)
  })
}

const clearPassword = (optionName: string, inputItem: MaaFWOptionInputInfo) =>
  run(async () => {
    const option = optionMap.value.get(optionName)!
    await saveOptionValue(optionName, { ...getInputValueObject(option), [inputItem.name]: '' })
    dropPasswordDraft(passwordDraftKey(optionName, inputItem.name))
  })

const getActiveNestedOptionGroups = (option: MaaFWOptionInfo) =>
  activeMaaFWNestedOptionGroups(option, getStoredValue(option))
</script>

<style scoped>
.maafw-option-editor {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.option-empty {
  padding: 24px;
  border: 1px dashed var(--ant-color-border);
  border-radius: 8px;
}

.option-toolbar {
  display: flex;
  justify-content: flex-end;
}

.option-search {
  max-width: 280px;
}

.option-item {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.option-label {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 14px;
  font-weight: 600;
  color: var(--ant-color-text);
}

.option-icon,
.input-icon {
  width: 18px;
  height: 18px;
  object-fit: contain;
  flex: 0 0 auto;
}

.input-description {
  margin-top: 8px;
  color: var(--ant-color-text-secondary);
}

.option-control {
  width: 100%;
}

.option-radio-group,
.option-checkbox-group {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
}

.input-group {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 16px;
}

.input-form-item {
  margin-bottom: 0;
}

.input-form-item-wide {
  grid-column: 1 / -1;
}

.password-field,
.path-field {
  display: flex;
  align-items: center;
  gap: 8px;
}

.path-field > .ant-btn {
  flex: none;
}

.input-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.sub-options {
  margin-top: 4px;
  margin-left: 16px;
  padding-left: 16px;
  border-left: 2px solid var(--ant-color-border-secondary);
}

@media (max-width: 768px) {
  .option-toolbar {
    justify-content: stretch;
  }

  .option-search {
    max-width: none;
  }

  .input-group {
    grid-template-columns: 1fr;
  }
}
</style>
