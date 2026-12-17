import { expect, test } from 'vitest'
import { questionBody } from '../api/qa'
import { qaEntry } from './qa'

test('reader questions keep the existing ask body and add only this document', () => {
  expect(questionBody('什么是学习')).toEqual({ question: '什么是学习' })
  expect(questionBody('这段是什么', 'doc-1')).toEqual({
    question: '这段是什么', document_id: 'doc-1',
  })
})

test('library scope is sent with the question without dropping the document filter', () => {
  expect(questionBody('共享词', undefined, { folder_id: 'folder-1', tags: ['甲', '乙'] })).toEqual({
    question: '共享词', folder_id: 'folder-1', tags: ['甲', '乙'],
  })
  expect(questionBody('这段是什么', 'doc-1', { folder_id: 'uncategorized', tags: ['甲'] })).toEqual({
    question: '这段是什么', document_id: 'doc-1', folder_id: 'uncategorized', tags: ['甲'],
  })
})

test('search opens qa with the same library and question before any send', () => {
  expect(qaEntry('kb-1', ' 什么是学习 ')).toEqual({
    path: '/qa',
    query: { kb_id: 'kb-1', q: '什么是学习' },
    sent: false,
  })
})
