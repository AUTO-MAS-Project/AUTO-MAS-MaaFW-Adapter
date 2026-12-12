import { type PanelTranslator } from '../../shared/translatePanel'
import { MAAFW_DUPLICATE_TASK_SEPARATOR } from './maafwTaskInstance'
import type { MaaFWOptionInfo, MaaFWTaskOptionValue } from '../../shared/types'

/** 对不上的实例 id → 原任务名：副本去掉 `__MAS_DUP__` 后缀 */
export const maafwMissingTaskName = (taskId: string) => {
  const separatorIndex = taskId.lastIndexOf(MAAFW_DUPLICATE_TASK_SEPARATOR)
  return separatorIndex > 0 ? taskId.slice(0, separatorIndex) : taskId
}

/** 加密存储的密码字段前缀，与后端 option_secrets 一致；这种值一律不显示 */
export const SECRET_VALUE_PREFIX = 'mas-dpapi:'
const MASKED_VALUE = '******'

export type MaaFWMissingTaskSettingRow = { key: string; label: string; value: string }

const displayName = (item: { name: string; label?: string | null }) => item.label || item.name

const describeValue = (
  value: MaaFWTaskOptionValue,
  option: MaaFWOptionInfo | undefined,
  t: PanelTranslator
): string => {
  const caseLabel = (caseName: string) => {
    const matched = option?.cases.find(item => item.name === caseName)
    return matched ? displayName(matched) : caseName
  }
  if (Array.isArray(value)) return value.map(caseLabel).join(t('missingTaskValueSeparator'))
  if (value && typeof value === 'object') {
    return Object.entries(value)
      .map(([field, fieldValue]) => {
        const input = option?.inputs.find(item => item.name === field)
        const text =
          input?.password || String(fieldValue).startsWith(SECRET_VALUE_PREFIX)
            ? MASKED_VALUE
            : String(fieldValue)
        return option && option.inputs.length <= 1
          ? text
          : `${input ? displayName(input) : field}: ${text}`
      })
      .join(t('missingTaskFieldSeparator'))
  }
  const text = String(value ?? '')
  if (text.startsWith(SECRET_VALUE_PREFIX)) return MASKED_VALUE
  return caseLabel(text)
}

/**
 * 虚影任务原来的设置，给用户对照着在新任务里重设。选项还在 interface 里就用它的显示名、
 * 按 interface 里的顺序排，不在了就原样给键和值、排在后面；密码字段打码。
 */
export const describeMaaFWMissingTaskSettings = (
  values: Record<string, MaaFWTaskOptionValue> | undefined,
  options: readonly MaaFWOptionInfo[],
  t: PanelTranslator
): MaaFWMissingTaskSettingRow[] => {
  if (!values) return []
  const optionByName = new Map(options.map(option => [option.name, option] as const))
  const optionIndex = new Map(options.map((option, index) => [option.name, index] as const))
  const entries = Object.entries(values).sort(
    ([a], [b]) => (optionIndex.get(a) ?? Infinity) - (optionIndex.get(b) ?? Infinity)
  )
  return entries.map(([key, value]) => {
    const option = optionByName.get(key)
    return {
      key,
      label: option ? displayName(option) : key,
      value: describeValue(value, option, t),
    }
  })
}
