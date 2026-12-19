import { expect, test } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { createMemoryHistory, createRouter } from 'vue-router'
import ExamResult from './ExamResult.vue'

async function renderExam(props: Record<string, unknown>) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/reader/:id', component: { template: '<div />' } },
    ],
  })
  const app = createSSRApp(ExamResult, props)
  app.use(router)
  await router.push('/')
  await router.isReady()
  return renderToString(app)
}

const singleQuestion = (over: Record<string, unknown> = {}) => ({
  id: 'q1',
  question_id: 'q1',
  seq: 1,
  score: 0,
  max_score: 1,
  type: 'single',
  stem: '检索增强生成第一步是什么？',
  options: [
    { key: 'A', text: '直接编造' },
    { key: 'B', text: '先取回相关片段' },
  ],
  difficulty: 2,
  user_answer: 'A',
  correct_answer: 'B',
  is_correct: false,
  grading_status: 'graded',
  grading_error: '',
  feedback: '正确答案：B',
  llm_comment: '',
  rubric: [],
  rubric_items: [],
  explanation: '正确答案是B，先取回相关片段。',
  sources: [
    { document_id: 'd1', chunk_id: 'c1', title: '讲义.md', section: '第一章', snippet: '先取回片段' },
  ],
  ai_graded: false,
  ...over,
})

const pendingShort = {
  id: 'q5',
  question_id: 'q5',
  seq: 2,
  score: null,
  max_score: 1,
  type: 'short',
  stem: '说明为什么不能编造回答。',
  options: [],
  difficulty: 3,
  user_answer: '因为资料没有写。',
  correct_answer: '回答需要资料依据。',
  is_correct: null,
  grading_status: 'pending',
  grading_error: '简答需配置 LLM',
  feedback: '',
  llm_comment: '',
  rubric: ['提到资料依据', '提到不编造', '提到说明没找到'],
  rubric_items: [],
  explanation: '答到依据与不编造。',
  sources: [],
  ai_graded: false,
}

const gradedShort = {
  ...pendingShort,
  is_correct: false,
  score: 0,
  grading_status: 'graded',
  grading_error: '',
  feedback: '缺少资料依据',
  rubric_items: [
    { point: '提到资料依据', met: false, reason: '没有提到依据' },
    { point: '提到不编造', met: true, reason: '说明了不编造' },
    { point: '提到说明没找到', met: false, reason: '没有说明' },
  ],
  ai_graded: true,
}

test('unsubmitted result hides answers and explanations until submission', async () => {
  const leaked = {
    id: 'a1',
    exam_id: 'e1',
    title: '阶段验收卷',
    status: 'submitted',
    score: 0,
    max_score: 1,
    wrong_count: 1,
    pending_count: 0,
    questions: [singleQuestion()],
  }
  const hidden = await renderExam({ unsubmitted: true, result: leaked })
  expect(hidden).toContain('尚未交卷')
  expect(hidden).not.toContain('正确答案')
  expect(hidden).not.toContain('解析')
  expect(hidden).not.toContain('先取回相关片段')
  const empty = await renderExam({ result: null })
  expect(empty).toContain('尚未交卷')
  const progress = await renderExam({
    result: { ...leaked, status: 'in_progress', questions: [] },
  })
  expect(progress).toContain('尚未交卷')
  expect(progress).not.toContain('正确答案')
})

test('pending short answer is marked pending and not counted as wrong', async () => {
  const html = await renderExam({
    result: {
      id: 'a1',
      exam_id: 'e1',
      title: '阶段验收卷',
      status: 'submitted',
      score: 1,
      max_score: 2,
      duration_s: 65,
      include_explanation: true,
      wrong_count: 0,
      pending_count: 1,
      questions: [singleQuestion({ is_correct: true, user_answer: 'B', score: 1 }), pendingShort],
    },
  })
  expect(html).toContain('待评')
  expect(html).toContain('简答需配置 LLM')
  expect(html).toContain('不计入错题')
  expect(html).toContain('重试批改')
  expect(html).toContain('跳过判分')
  expect(html).not.toContain('AI 批改，仅供参考')
  expect(html).not.toContain('题已加入错题本')
  expect(html).toContain('答到依据与不编造')
})

test('graded result shows rubric reasons, AI note, answers, sources and export actions', async () => {
  const html = await renderExam({
    result: {
      id: 'a1',
      exam_id: 'e1',
      title: '<script>标题</script>',
      status: 'submitted',
      score: 1,
      max_score: 2,
      duration_s: 65,
      include_explanation: true,
      skill_id: 'builtin.quiz',
      skill_version: '2.3.0',
      skill_source: 'imported',
      wrong_count: 1,
      pending_count: 0,
      questions: [
        singleQuestion(),
        gradedShort,
      ],
    },
  })
  expect(html).toContain('1 题已加入错题本')
  expect(html).toContain('正确答案：B')
  expect(html).toContain('正确答案是B，先取回相关片段。')
  expect(html).toContain('AI 批改，仅供参考')
  expect(html).toContain('提到资料依据')
  expect(html).toContain('没有提到依据')
  expect(html).toContain('点评：缺少资料依据')
  expect(html).toContain('来源：')
  expect(html).toContain('href="/reader/d1?chunk=c1"')
  expect(html).toContain('导出 Markdown')
  expect(html).toContain('打印 / 导出 PDF')
  expect(html).toContain('下载 PDF')
  expect(html).toContain('打印版式')
  expect(html).toContain('单栏')
  expect(html).toContain('双栏')
  expect(html).toContain('导入覆盖')
  expect(html).not.toContain('<script')
  expect(html).toContain('&lt;script&gt;')
})

test('wrong answers show wrongbook inclusion status and retry wrong action', async () => {
  const result = {
    id: 'a1',
    exam_id: 'e1',
    title: '阶段验收卷',
    status: 'submitted',
    score: 0,
    max_score: 1,
    include_explanation: true,
    wrong_count: 1,
    pending_count: 0,
    questions: [singleQuestion()],
  }
  const html = await renderExam({ result })
  expect(html).toContain('1 题已加入错题本')
  expect(html).toContain('已收录错题本')
  expect(html).toContain('重做错题')
  const pending = await renderExam({
    result: { ...result, wrong_count: 0, score: 1, questions: [pendingShort] },
  })
  expect(pending).not.toContain('重做错题')
  expect(pending).not.toContain('已收录错题本')
})

test('error state shows the message without leaking result content', async () => {
  const html = await renderExam({
    error: '没有操作权限',
    result: {
      id: 'a1',
      exam_id: 'e1',
      title: '机密试卷',
      status: 'submitted',
      score: 0,
      max_score: 1,
      wrong_count: 1,
      pending_count: 0,
      questions: [singleQuestion({ explanation: '不应出现的解析' })],
    },
  })
  expect(html).toContain('role="alert"')
  expect(html).toContain('没有操作权限')
  expect(html).not.toContain('机密试卷')
  expect(html).not.toContain('不应出现的解析')
})
