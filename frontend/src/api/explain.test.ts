import { expect, test } from 'vitest'
import { explainBody, explainHref, followupHref, reduceExplain, type ExplainState } from './explain'

const scope = {
  target: 'selection' as const,
  document_id: 'doc-1',
  chunk_id: null,
  level: '进阶' as const,
  text: '选中的原文',
}

test('explain requests keep the selected scope inside the character budget', () => {
  expect(explainHref('doc-1')).toBe('/explain?document_id=doc-1&target=document')
  expect(explainHref('doc-1', 'chunk-1')).toBe(
    '/explain?document_id=doc-1&chunk_id=chunk-1&target=chunk',
  )
  expect(explainBody(scope)).toEqual({
    target: 'selection', document_id: 'doc-1', level: '进阶', text: '选中的原文',
  })
  expect(followupHref('kb-1', 'doc-1', '为什么会这样？')).toBe(
    '/qa?kb_id=kb-1&document_id=doc-1&q=' + encodeURIComponent('为什么会这样？'),
  )
})

test('a failed generation keeps the selected scope and shows the skill version after success', () => {
  const started: ExplainState = {
    level: '进阶', generating: true, error: '', retryable: false, sections: [],
    followups: [], sources: [], skillLabel: '', id: '', kbId: '', scope,
  }
  const failed = reduceExplain(started, 'error', {
    message: '讲解不完整，请重试', retryable: true, scope,
  })
  expect(failed.generating).toBe(false)
  expect(failed.error).toBe('讲解不完整，请重试')
  expect(failed.scope).toEqual(scope)
  const ready = reduceExplain(started, 'meta', {
    id: 'exp-1', skill_id: 'builtin.explain', skill_version: '1.2.0',
  })
  expect(ready.id).toBe('exp-1')
  expect(ready.skillLabel).toBe('builtin.explain 1.2.0')
  expect(ready.scope).toEqual(scope)
})
