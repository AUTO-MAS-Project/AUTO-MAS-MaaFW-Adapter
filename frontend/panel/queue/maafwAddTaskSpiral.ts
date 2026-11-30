import type { MaaFWTaskInfo } from '../types'

/** 一个候选任务在转圈菜单里的位置；坐标以搜索框左上角为原点 */
export interface MaaFWAddTaskSpiralSlot {
  /** 左右两边横放，上下两边竖写 */
  kind: 'row' | 'column'
  x: number
  y: number
  width: number
  height: number
}

export interface MaaFWAddTaskSpiralLayout {
  slots: MaaFWAddTaskSpiralSlot[]
  /** 整个菜单的外框（含搜索框），同样以搜索框左上角为原点 */
  box: { left: number; top: number; right: number; bottom: number }
}

export const MAAFW_ADD_TASK_SPIRAL = {
  gap: 4,
  /** 横放的任务 */
  rowWidth: 156,
  rowHeight: 28,
  /** 竖写的任务 */
  columnWidth: 28,
  columnHeight: 156,
  /** 搜索框正下方先接几条横的 */
  core: 5,
  searchWidth: 220,
  searchHeight: 32,
} as const

/**
 * 「添加任务」转圈菜单的排布：搜索框正下方先接一列横的（核心），之后从核心外围顺时针一圈圈往外——
 * 右边横放、下边竖写（从右往左）、左边横放、上边竖写（从左往右）。每条边铺满当前外框的那一侧，
 * 排满一圈接着排下一圈，直到放下全部候选。
 */
export function layoutMaaFWAddTaskSpiral(
  count: number,
  size: typeof MAAFW_ADD_TASK_SPIRAL = MAAFW_ADD_TASK_SPIRAL
): MaaFWAddTaskSpiralLayout {
  const { gap, rowWidth, rowHeight, columnWidth, columnHeight, searchWidth, searchHeight } = size
  const slots: MaaFWAddTaskSpiralSlot[] = []
  const core = Math.min(size.core, count)
  for (let i = 0; i < core; i++) {
    slots.push({
      kind: 'row',
      x: 0,
      y: searchHeight + gap + i * (rowHeight + gap),
      width: searchWidth,
      height: rowHeight,
    })
  }
  const box = {
    left: 0,
    top: 0,
    right: searchWidth,
    bottom: core ? searchHeight + core * (rowHeight + gap) : searchHeight,
  }
  const sides = ['right', 'bottom', 'left', 'top'] as const
  for (let step = 0; slots.length < count; step++) {
    const side = sides[step % 4]
    if (side === 'right' || side === 'left') {
      const x = side === 'right' ? box.right + gap : box.left - gap - rowWidth
      const fit = Math.max(1, Math.floor((box.bottom - box.top + gap) / (rowHeight + gap)))
      for (let i = 0; i < fit && slots.length < count; i++) {
        slots.push({
          kind: 'row',
          x,
          y: box.top + i * (rowHeight + gap),
          width: rowWidth,
          height: rowHeight,
        })
      }
      if (side === 'right') box.right += gap + rowWidth
      else box.left -= gap + rowWidth
    } else {
      const y = side === 'bottom' ? box.bottom + gap : box.top - gap - columnHeight
      const fit = Math.max(1, Math.floor((box.right - box.left + gap) / (columnWidth + gap)))
      for (let i = 0; i < fit && slots.length < count; i++) {
        slots.push({
          kind: 'column',
          x:
            side === 'bottom'
              ? box.right - columnWidth - i * (columnWidth + gap)
              : box.left + i * (columnWidth + gap),
          y,
          width: columnWidth,
          height: columnHeight,
        })
      }
      if (side === 'bottom') box.bottom += gap + columnHeight
      else box.top -= gap + columnHeight
    }
  }
  return { slots, box }
}

/** 转圈的先后：前置任务在最前，其余按 interface 里的顺序 */
export function orderMaaFWAddTaskCandidates(tasks: readonly MaaFWTaskInfo[]) {
  const pretasks = tasks.filter(task => task.entry === 'MXU_PRETASK')
  return [...pretasks, ...tasks.filter(task => task.entry !== 'MXU_PRETASK')]
}

/** 搜索：显示名或任务名含关键词即算命中，不分大小写 */
export function matchesMaaFWAddTaskKeyword(task: MaaFWTaskInfo, keyword: string) {
  const needle = keyword.trim().toLowerCase()
  if (!needle) return true
  return [task.label, task.name].some(text => text?.toLowerCase().includes(needle))
}
