import { expect, test } from 'vitest'
import { moveSplit, readerColumns, SIDE_SHARE, TEXT_SHARE } from './readerLayout'

test('desktop keeps a 55/45 split and narrow widths use one column', () => {
  expect(TEXT_SHARE).toBe(55)
  expect(SIDE_SHARE).toBe(45)
  expect(readerColumns(1440)).toBe('split')
  expect(readerColumns(1024)).toBe('split')
  expect(readerColumns(1023)).toBe('tabs')
  expect(readerColumns(768)).toBe('tabs')
})

test('the divider moves with the keyboard and stays within bounds', () => {
  expect(moveSplit(55, 'ArrowRight')).toBe(60)
  expect(moveSplit(55, 'ArrowLeft')).toBe(50)
  expect(moveSplit(80, 'ArrowRight')).toBe(80)
  expect(moveSplit(20, 'ArrowLeft')).toBe(20)
  expect(moveSplit(55, 'Enter')).toBe(55)
})
