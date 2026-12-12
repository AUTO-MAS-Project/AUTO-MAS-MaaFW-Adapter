import assert from 'node:assert/strict'
import test from 'node:test'
import {
  buildPeriodTaskOptions,
  periodTaskUpdate,
  visiblePeriodTasks,
} from '../src/features/script/periodTasks.ts'
import {
  parseTaskLimitOverrides,
  taskLimitChanges,
} from '../src/features/script/taskTimeLimits.ts'

test('候选按任务名去重，保留首个标签及同标签的不同任务，排除预任务', () => {
  const options = buildPeriodTaskOptions([
    { name: 'first', label: '领取' },
    { name: 'first', label: '重复' },
    { name: 'second', label: '领取' },
    { name: 'Daily', label: 'Daily' },
    { name: '__proto__' },
    { name: 'constructor' },
    { name: 'prepare', entry: 'MXU_PRETASK' },
    { name: '__MXU_PRETASK__Startup' },
  ])
  assert.deepEqual(options, [
    { value: 'first', label: '领取（first）' },
    { value: 'second', label: '领取（second）' },
    { value: 'Daily', label: 'Daily' },
    { value: '__proto__', label: '__proto__' },
    { value: 'constructor', label: 'constructor' },
  ])
})

test('仅显示当前项目的选项，反复保存和清空选择都保留隐藏 ID 一份', () => {
  const ids = new Set(['A', 'B', '__proto__'])
  const saved = '["A","old","A","old","constructor"]'
  assert.deepEqual(visiblePeriodTasks(saved, ids), ['A'])
  const next = periodTaskUpdate(saved, ['B', 'B', 'old', 'unknown', '__proto__'], ids, false)
  assert.deepEqual(JSON.parse(next), ['B', '__proto__', 'old', 'constructor'])
  assert.equal(periodTaskUpdate(next, visiblePeriodTasks(next, ids), ids, false), next)
  assert.deepEqual(JSON.parse(periodTaskUpdate(next, [], ids, false)), ['old', 'constructor'])
  assert.deepEqual(visiblePeriodTasks(['B', 'A', 'A'], ids), ['B', 'A'])
})

test('锁定、忙碌或无候选时，周期、时限及循环保护都不写入', () => {
  for (const [ids, disabled] of [[new Set(['A']), true], [new Set(), false]]) {
    assert.equal(periodTaskUpdate('["A"]', [], ids, disabled), null)
    assert.deepEqual(taskLimitChanges({ A: 1 }, new Map([['A', 3]]), ids, true, false, disabled), [])
  }
})

test('仅合并显式编辑的时限，0 表示不限，null 恢复默认，隐藏任务保持原值', () => {
  const saved = parseTaskLimitOverrides('{"A":8,"B":4,"old":15,"__proto__":9}')
  const ids = new Set(['A', 'B', 'constructor'])
  const edits = new Map([['A', null], ['B', 0], ['old', null], ['constructor', 11.6]])
  const changes = taskLimitChanges(saved, edits, ids, true, undefined, false)
  assert.equal(changes.length, 1)
  assert.equal(changes[0].field, 'TaskTimeLimitOverrides')
  assert.deepEqual(JSON.parse(changes[0].value), { B: 0, old: 15, ['__proto__']: 9, constructor: 11 })
  assert.equal(saved.A, 8)
  const reset = new Map([...ids].map(name => [name, null]))
  const [resetChange] = taskLimitChanges(saved, reset, ids, true, undefined, false)
  assert.deepEqual(JSON.parse(resetChange.value), { old: 15, ['__proto__']: 9 })
})

test('只更新循环保护时不重写任务时限，原型同名任务可以单独覆盖', () => {
  const ids = new Set(['__proto__', 'toString'])
  assert.deepEqual(taskLimitChanges({}, new Map(), ids, true, false, false), [
    { group: 'Run', field: 'LoopGuard', value: false },
  ])
  const edits = new Map([['__proto__', 2], ['toString', 0]])
  const [change] = taskLimitChanges({}, edits, ids, true, undefined, false)
  assert.deepEqual(JSON.parse(change.value), { ['__proto__']: 2, toString: 0 })
})
