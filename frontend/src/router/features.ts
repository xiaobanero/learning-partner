import type { RouteComponent } from 'vue-router'

export interface Feature {
  path: string
  title: string
  phase: number
  description: string
  group?: string
  component?: () => Promise<RouteComponent>
  readonly ready: boolean
}

function feature(path: string, title: string, phase: number, description: string,
                 group?: string, component?: Feature['component']): Feature {
  return { path, title, phase, description, group, component,
    get ready() { return !!this.component } }
}

export const features = [
  feature('/', '工作台', 22, '在这里查看今日任务、最近资料和待复习的错题。', '学习',
    () => import('../views/DashboardView.vue')),
  feature('/search', '知识搜索', 7, '查找知识库中的相关片段，定位到原文。', '学习',
    () => import('../views/SearchView.vue')),
  feature('/qa', '知识问答', 8, '围绕资料提问，查看带有出处的回答。', '学习',
    () => import('../views/QaView.vue')),
  feature('/explain', '深度讲解', 15, '逐段理解原文，用例子和追问巩固重点。', '学习',
    () => import('../views/ExplainView.vue')),
  feature('/libraries', '知识库', 3, '创建和切换知识库，管理不同主题的资料。', '知识',
    () => import('../views/LibrariesView.vue')),
  feature('/notes', '我的笔记', 6, '编辑 Markdown 笔记，整理思考并选择是否入库。', '知识',
    () => import('../views/NotesView.vue')),
  feature('/graph', '知识图谱', 16, '探索概念之间的联系，查看对应的原文证据。', '知识',
    () => import('../views/GraphView.vue')),
  feature('/mindmap', '思维导图', 17, '将文档和笔记整理为可展开的横向导图。', '知识',
    () => import('../views/MindmapView.vue')),
  feature('/quiz', '自测出题', 18, '选择资料和题型，完成自测并查看解析。', '练习',
    () => import('../views/QuizView.vue')),
  feature('/question-bank', '个人题库', 19, '分类管理题目，回到资料核对答案。', '练习',
    () => import('../views/QuestionBankView.vue')),
  feature('/wrongbook', '错题本', 19, '重练做错的题目，跟踪掌握情况。', '练习',
    () => import('../views/WrongBookView.vue')),
  feature('/paths', '学习路径', 21, '按目标和时间安排阅读、练习与复习。', '练习',
    () => import('../views/PathsView.vue')),
  feature('/wechat', '微信助手', 25, '连接微信，管理绑定账号和问答记录。', '系统',
    () => import('../views/WechatSettingsView.vue')),
  feature('/skills', '技能管理', 14, '查看、导入和试用学习技能。', '系统',
    () => import('../views/SkillsView.vue')),
  feature('/settings', '系统设置', 2, '设置模型、联网服务和系统参数。', '系统',
    () => import('../views/SettingsView.vue')),
  feature('/libraries/:id', '知识库详情', 3, '查看当前库的资料和索引状态。', undefined,
    () => import('../views/LibrariesView.vue')),
  feature('/documents/:id/preview', '原文预览', 5, '按页码和章节预览抽取的正文。', undefined,
    () => import('../views/DocumentPreviewView.vue')),
  feature('/notes/:id', '笔记编辑', 6, '编辑、预览并保存笔记。', undefined,
    () => import('../components/NoteEditor.vue')),
  feature('/reader/:id', '对照阅读', 9, '在原文旁对照笔记、问答与讲解。', undefined,
    () => import('../views/ReaderView.vue')),
  feature('/recycle', '回收站', 13, '查看、还原或清理最近删除的资料。', '知识',
    () => import('../views/RecycleBinView.vue')),
  feature('/settings/data', '数据管理', 23, '导入、导出和迁移知识库数据。', '系统',
    () => import('../views/DataSettingsView.vue')),
  feature('/settings/members', '成员管理', 4, '发出邀请，按知识库配置访问权限。', undefined,
    () => import('../views/MemberSettingsView.vue')),
  feature('/login', '账号登录', 4, '使用受邀账号访问已授权的知识库。', undefined,
    () => import('../views/LoginView.vue')),
  feature('/invite', '接受邀请', 4, '通过管理员邀请激活账号。', undefined,
    () => import('../views/InviteView.vue')),
  feature('/password-reset', '重置密码', 4, '通过一次性链接更新登录密码。', undefined,
    () => import('../views/PasswordResetView.vue')),
  feature('/onboarding', '首启向导', 10, '配置学习模型并导入第一份资料。', undefined,
    () => import('../views/OnboardingView.vue'))
]

export const groups = ['学习', '知识', '练习', '系统'].map(label => ({
  label, items: features.filter(item => item.group === label)
}))

export const phaseNumber = (value: number) => String(value).padStart(2, '0')
