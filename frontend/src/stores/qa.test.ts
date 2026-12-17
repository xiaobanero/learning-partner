import { expect, test } from 'vitest'
import { qaEntry } from './qa'

test('search opens qa with the same library and question before any send', () => {
  expect(qaEntry('kb-1', ' 什么是学习 ')).toEqual({
    path: '/qa',
    query: { kb_id: 'kb-1', q: '什么是学习' },
    sent: false,
  })
})
