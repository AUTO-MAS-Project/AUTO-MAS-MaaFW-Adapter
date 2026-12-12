/**
 * 按任务名单独设置的单任务时限（Run.TaskTimeLimitOverrides）：任务名 → 分钟，0 表示该任务不限；
 * 没有这个键就跟随 Run.TaskTimeLimit。配置里以 JSON 字符串保存。
 */
export type TaskTimeLimitOverrides = Record<string, number>

export const normalizeTaskLimitMinutes = (value: unknown): number => {
  const minutes = Math.trunc(Number(value))
  return Number.isFinite(minutes) && minutes > 0 ? minutes : 0
}

// ConfigBase 把 JSON 项以字符串保存、读回也是字符串；兼容后端某天直接返回对象、
// 以及分钟被存成字符串的情况。写坏的分钟数按 0（不限）读，与后端换算一致。
export const parseTaskLimitOverrides = (value: unknown): TaskTimeLimitOverrides => {
  let source: unknown = value
  if (typeof source === 'string') {
    if (!source.trim()) return {}
    try {
      source = JSON.parse(source)
    } catch {
      return {}
    }
  }
  if (!source || typeof source !== 'object' || Array.isArray(source)) return {}
  return Object.fromEntries(
    Object.entries(source as Record<string, unknown>)
      .filter(([name]) => Boolean(name))
      .map(([name, minutes]) => [name, normalizeTaskLimitMinutes(minutes)])
  )
}

// 草稿只记录手动编辑的项。null 恢复默认时限，0 表示不限，两者不能互换。
export function taskLimitChanges(
  limits: TaskTimeLimitOverrides,
  edits: ReadonlyMap<string, number | null>,
  available: ReadonlySet<string>,
  loopGuard: boolean,
  nextGuard: boolean | undefined,
  disabled: boolean
) {
  const changes: Array<{ group: string; field: string; value: string | boolean }> = []
  if (disabled || !available.size) return changes
  // 项目可将 __proto__、constructor 等任意字符串用作任务名。
  const next = new Map(Object.entries(limits))
  let changed = false
  for (const [name, value] of edits) {
    if (!available.has(name)) continue
    if (value === null) {
      if (next.delete(name)) changed = true
    } else if (Number.isFinite(value) && value >= 0 && next.get(name) !== Math.trunc(value)) {
      next.set(name, Math.trunc(value))
      changed = true
    }
  }
  if (changed) {
    changes.push({
      group: 'Run',
      field: 'TaskTimeLimitOverrides',
      value: JSON.stringify(Object.fromEntries(next)),
    })
  }
  if (nextGuard !== undefined && nextGuard !== loopGuard) {
    changes.push({ group: 'Run', field: 'LoopGuard', value: nextGuard })
  }
  return changes
}
