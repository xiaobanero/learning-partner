import { expect, test } from 'vitest'
import {
  formatAccuracy, importPreview, originLabel, parseQuestionImport, questionQuery,
  shortDate, wrongStatusLabel,
} from './bank'

test('question query omits empty filters and keeps valid values', () => {
  expect(questionQuery({})).toBe('')
  expect(questionQuery({
    kb_id: 'k1', type: '', origin: 'manual', q: '检索 增强', page: 2, page_size: 20,
  })).toBe(
    '?kb_id=k1&origin=manual&q=%E6%A3%80%E7%B4%A2+%E5%A2%9E%E5%BC%BA&page=2&page_size=20',
  )
  expect(questionQuery({ difficulty: 0, page: undefined })).toBe('?difficulty=0')
})

test('import file parser rejects malformed JSON and missing question list', () => {
  expect(() => parseQuestionImport('not json')).toThrow('题库文件不是有效的 JSON')
  expect(() => parseQuestionImport('{"items": []}')).toThrow('questions')
  expect(() => parseQuestionImport('[]')).toThrow('questions')
  const parsed = parseQuestionImport(JSON.stringify({
    questions: [{ stem: '题一', type: 'single' }, 'bad-row'],
  }))
  expect(parsed.questions).toHaveLength(2)
  const preview = importPreview(parsed.questions)
  expect(preview.total).toBe(2)
  expect(preview.rows[0]).toMatchObject({ row: 1, stem: '题一', type: 'single' })
  expect(preview.rows[1]).toMatchObject({ row: 2, valid: false })
})

test('labels, accuracy and dates are formatted for the views', () => {
  expect(originLabel('generated')).toBe('生成')
  expect(originLabel('manual')).toBe('手动')
  expect(originLabel('imported')).toBe('导入')
  expect(originLabel('other')).toBe('other')
  expect(wrongStatusLabel('active')).toBe('未掌握')
  expect(wrongStatusLabel('mastered')).toBe('已掌握')
  expect(wrongStatusLabel('removed')).toBe('已剔除')
  expect(formatAccuracy(0.683)).toBe('68%')
  expect(formatAccuracy(1)).toBe('100%')
  expect(formatAccuracy(null)).toBe('—')
  expect(shortDate('2026-12-10T08:00:00Z')).toBe('12-10')
  expect(shortDate(null)).toBe('—')
})
