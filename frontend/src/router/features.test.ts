import { expect, test } from 'vitest'
import { features } from './features'

const plan: Record<string, number> = {
  '/': 22, '/settings': 2, '/settings/data': 23, '/settings/members': 4,
  '/login': 4, '/invite': 4, '/password-reset': 4, '/libraries': 3,
  '/libraries/:id': 3, '/documents/:id/preview': 5, '/recycle': 13,
  '/notes': 6, '/notes/:id': 6, '/search': 7, '/qa': 8, '/reader/:id': 9,
  '/onboarding': 10, '/skills': 14, '/explain': 15, '/graph': 16,
  '/mindmap': 17, '/quiz': 18, '/question-bank': 19, '/wrongbook': 19,
  '/paths': 21, '/wechat': 25
}

test('dashboard route is delivered in this phase', () => {
  const dashboard = features.find(item => item.path === '/')
  expect(dashboard?.ready).toBe(true)
  expect(dashboard?.title).toBe('工作台')
})

test('search route is delivered in this phase', () => {
  const search = features.find(item => item.path === '/search')
  expect(search?.ready).toBe(true)
  expect(search?.title).toBe('知识搜索')
})

test('qa route is delivered in this phase', () => {
  const qa = features.find(item => item.path === '/qa')
  expect(qa?.ready).toBe(true)
  expect(qa?.title).toBe('知识问答')
})

test('reader route is delivered in this phase', () => {
  const reader = features.find(item => item.path === '/reader/:id')
  expect(reader?.ready).toBe(true)
  expect(reader?.title).toBe('对照阅读')
})

test('recycle route is delivered in this phase', () => {
  const recycle = features.find(item => item.path === '/recycle')
  expect(recycle?.ready).toBe(true)
  expect(recycle?.title).toBe('回收站')
})

test('explain route is delivered in this phase', () => {
  const explain = features.find(item => item.path === '/explain')
  expect(explain?.ready).toBe(true)
  expect(explain?.title).toBe('深度讲解')
})

test('skills route is delivered in this phase', () => {
  const skills = features.find(item => item.path === '/skills')
  expect(skills?.ready).toBe(true)
  expect(skills?.title).toBe('技能管理')
})

test('mindmap route is delivered in this phase', () => {
  const mindmap = features.find(item => item.path === '/mindmap')
  expect(mindmap?.ready).toBe(true)
  expect(mindmap?.title).toBe('思维导图')
})

test('quiz route is delivered in this phase', () => {
  const quiz = features.find(item => item.path === '/quiz')
  expect(quiz?.ready).toBe(true)
  expect(quiz?.title).toBe('自测出题')
})

test('question bank and wrongbook routes are delivered in this phase', () => {
  for (const [path, title] of [['/question-bank', '个人题库'], ['/wrongbook', '错题本']]) {
    const item = features.find(feature => feature.path === path)
    expect(item?.ready).toBe(true)
    expect(item?.title).toBe(title)
  }
})

test('paths route is delivered in this phase', () => {
  const paths = features.find(item => item.path === '/paths')
  expect(paths?.ready).toBe(true)
  expect(paths?.title).toBe('学习路径')
})

test('data settings route is delivered in this phase', () => {
  const item = features.find(feature => feature.path === '/settings/data')
  expect(item?.ready).toBe(true)
  expect(item?.title).toBe('数据管理')
})

test('each planned route maps to one feature and delivery phase', () => {
  const entries = Object.entries(plan)
  expect(features.length).toBeGreaterThanOrEqual(entries.length)
  for (const [path, phase] of entries) {
    const matches = features.filter(f => f.path === path)
    expect(matches).toHaveLength(1)
    expect(matches[0].phase).toBe(phase)
    expect(matches[0].title).toBeTruthy()
    expect(matches[0].description).toBeTruthy()
  }
})
