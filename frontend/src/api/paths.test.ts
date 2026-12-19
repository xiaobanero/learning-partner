import { expect, test } from 'vitest'
import { stageStatusLabel, taskTypeLabel } from './paths'

test('path labels describe task types and stage statuses', () => {
  expect(taskTypeLabel('read')).toBe('阅读')
  expect(taskTypeLabel('practice')).toBe('练习')
  expect(taskTypeLabel('review')).toBe('复习')
  expect(taskTypeLabel('other')).toBe('other')
  expect(stageStatusLabel('todo')).toBe('未开始')
  expect(stageStatusLabel('doing')).toBe('进行中')
  expect(stageStatusLabel('done')).toBe('已完成')
  expect(stageStatusLabel('unknown')).toBe('unknown')
})
