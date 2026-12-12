import type { MaaFWTaskInfo } from '../../shared/types'

// MaaFW pretask 伪任务：预览接口会把它们混进 tasks[]（entry 固定为 MXU_PRETASK、
// name 带 __MXU_PRETASK__ 前缀），周期跳过下拉不能让用户选到。按 entry 过滤、name 前缀兜底。
const PRETASK_TASK_ENTRY = 'MXU_PRETASK'
const PRETASK_TASK_PREFIX = '__MXU_PRETASK__'
export const isPretaskTask = (task: MaaFWTaskInfo): boolean =>
  task.entry === PRETASK_TASK_ENTRY || task.name.startsWith(PRETASK_TASK_PREFIX)

export const PERIOD_KEYS = ['DailyOnceTasks', 'WeeklyOnceTasks', 'MonthlyOnceTasks'] as const
export type PeriodKey = (typeof PERIOD_KEYS)[number]

/** 周期和时限按任务名保存。相同名称只提供一个选项，标签相同的不同任务仍可分别选择。 */
export function buildPeriodTaskOptions(tasks: MaaFWTaskInfo[]) {
  const options = new Map<string, string>()
  for (const task of tasks) {
    const { name, label } = task
    if (!name || isPretaskTask(task) || options.has(name)) continue
    options.set(name, label && label !== name ? label + '（' + name + '）' : name)
  }
  return Array.from(options, ([value, label]) => ({ value, label }))
}

function taskNames(raw: unknown): string[] {
  let value = raw
  if (typeof value === 'string') {
    try {
      value = JSON.parse(value)
    } catch {
      return []
    }
  }
  if (!Array.isArray(value)) return []
  return [...new Set(value.filter((id): id is string => typeof id === 'string' && id.length > 0))]
}

export function visiblePeriodTasks(raw: unknown, available: ReadonlySet<string>) {
  return taskNames(raw).filter(id => available.has(id))
}

// 预览里找不到的历史任务不交给选择器。保存时仅替换当前可选项，旧 ID 保留一份。
export function periodTaskUpdate(
  raw: unknown,
  selected: unknown,
  available: ReadonlySet<string>,
  disabled: boolean
): string | null {
  if (disabled || !available.size || !Array.isArray(selected)) return null
  const hidden = taskNames(raw).filter(id => !available.has(id))
  return JSON.stringify([...visiblePeriodTasks(selected, available), ...hidden])
}
