# 阶段 15 · 深度讲解

**Status:** Not Started

**手动验收** · 待确认

**需求依据** · §6.5、§6.15、§8.7、§8.17、D12。

**Prerequisites:** 阶段 05–09、14 的资料、笔记、搜索、问答、阅读器和技能。

## 交付边界

交付整篇、片段和选区讲解，统一五段式输出、原文引用、保存与继续追问。

## 实施任务

### 15.1 实现讲解上下文和输出校验

**Files:** `backend/app/agents/explain.py`、`backend/app/services/explain.py`、`backend/app/api/v1/explain.py`、`backend/tests/test_explain.py`、`backend/app/api/v1/members.py`、`frontend/src/views/LibraryDocumentsView.vue`

- [ ] 按 §6.5 先测 selection/document/chunk 三种输入、不同水平、五段标题、无权资料和单次选区 >12000 字拒绝。保留授权来源与当前技能版本。长文分章节在预算内生成再合并，输出缺段时反馈可重试错误。
- [ ] 使用 `builtin.explain` 或生效导入版。讲解结果附拥有者、库和来源，允许按默认标题另存笔记；继续追问携带同一授权资料范围。
- [ ] `POST /explain` 逐段 SSE 返回，一次调用上限 12000 字。按 §6.5 逐字校验五个标题、至少 2 个类比、3–5 个易错点和 3 个可点击追问。临时结果绑定账号、库、来源与生成 ID，保存笔记前再次验权。

### 15.2 交付独立页和选区讲解

**Files:** `frontend/src/views/ExplainView.vue`、`frontend/src/components/ExplanationResult.vue`、`frontend/src/views/ReaderView.vue`、`frontend/src/views/SearchView.vue`、`frontend/e2e/phase-15.spec.ts`

- [ ] 接通整篇、选区和搜索片段入口，阅读页「讲解」Tab 与独立页复用结果组件。显示入门/进阶/专家、生成中、五段内容、来源、失败重试、复制及存为笔记。
- [ ] 确认生成失败时保留用户所选范围，切换技能后展示实际版本。相关正文中的引用打开有权的阅读位置。

## 自动验证

- [ ] `python -m pytest backend/tests/test_explain.py`。预期输入权限、五段输出和保存通过。
- [ ] `npm --prefix frontend run e2e -- e2e/phase-15.spec.ts`。预期整篇与段落讲解、保存和追问通过。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/explain`、`/reader/:id`。

**验收准备与留证** · 使用已完成入库的讲义、其中一个原文选区和一个搜索片段。保存三种入口的五段标题、引用和生效技能名称。

- [ ] 同一份讲义先整篇讲解，再选中一段打开阅读右栏讲解，核对五段式输出、来源位置与难度选项。
- [ ] 保存为笔记并刷新查看，再切换技能重试。打开一个长于 12000 字的选区，页面提示改选章节。
- [ ] 从阶段 09 的阅读页和阶段 07 的搜索片段分别启动讲解，确认原有原文、笔记和就此提问入口仍可工作，讲解没有改变当前资料范围。
- [ ] 1440px 核对独立页和阅读右栏，768px 检查讲解 Tab、长引用、失败状态和返回焦点。
- [ ] 从文档卡片进入整篇讲解，检查长文分段合并。右栏重新生成并点击延伸追问，定位同文档问答。撤权后停止流且不能保存旧结果。补签阶段 09 的 F-19 讲解联动并复核 M1。

## 回退与交接

关闭讲解入口并将阅读页 Tab 标为暂不可用。保留已存笔记及来源字段，可切回内置技能。

## Phase Completion Checklist

- [ ] 15.1、15.2 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [ ] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [ ] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

**验收记录** · 尚未验收。执行时按[记录格式](study-buddy.md#验收环境与记录)追加，保留失败和复测历史。
