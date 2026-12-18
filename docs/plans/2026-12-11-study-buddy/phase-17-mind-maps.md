# 阶段 17 · 思维导图

**Status:** In Progress

**手动验收** · 待确认

**需求依据** · §6.7、§8.9、D19。

**Prerequisites:** 阶段 05、06、09、12、13、14。

## 交付边界

交付单文件和多文件的左右树状导图，支持来源跳转、改名、有限回写、保存和导入导出。

## 实施任务

### 17.1 校验树结构和资料链接

**Files:** `backend/app/db/migrations/0013_mindmap.sql`、`backend/app/agents/mindmap.py`、`backend/app/services/mindmaps.py`、`backend/app/api/v1/mindmap.py`、`backend/tests/test_mindmap.py`

- [ ] 使用 `builtin.mindmap` 生成严格 JSON，校验节点、深度、数量、来源文档/章节和权限。按单文件标题层次、多文件根内容组织，保存本人拥有的导图。JSON 导入验证大小、树无循环、来源可以访问或标记不可用。
- [ ] 实现改名与独立保存。仅在当前角色有原文写权限、笔记或 Markdown 标题唯一命中且版本与用户确认时一致的情况下回写。提交新版本并标记待重新入库，当前有效索引按原版本读取到重新入库成功。PDF/Docx 保存别名，其余拒绝回写。测试零命中、多命中、确认后版本变化、跨权限及重新入库后的状态。

### 17.2 实现左右树交互和四种输出

**Files:** `frontend/src/views/MindmapView.vue`、`frontend/src/components/MindmapTree.vue`、`frontend/src/components/MindmapTree.test.ts`、`backend/app/api/v1/members.py`、`frontend/e2e/phase-17.spec.ts`、`backend/app/services/notes.py`、`backend/app/services/documents.py`

- [ ] ECharts tree 采用 `orient: 'LR'` 与 `layout: 'orthogonal'`，可折叠、缩放和拖动画布。双击改名，侧栏显示出处和原文链接。回写勾选只出现在适用节点，并显示二次确认。
- [ ] 导出 PNG 2x、SVG、可重新导入的 JSON、Markdown 分级大纲。检查导入后节点顺序、文本、参考来源和再次保存。
- [ ] 单文件按标题层级，抽取要点每节点 ≤20 字。多文件从同库整库或目录与标签筛选，根为主题，第二层为文档。列表支持改名和删除。回写二次确认后更新标题、正文、版本与 stale 状态，不自动入库。提交失败时保持导图与原件一致。

## 自动验证

- [ ] `python -m pytest backend/tests/test_mindmap.py`。预期树、回写安全与权限边界通过。
- [ ] `npm --prefix frontend run test -- src/components/MindmapTree.test.ts`。预期节点编辑和导出转换通过。
- [ ] `npm --prefix frontend run e2e -- e2e/phase-17.spec.ts`。预期布局、回写和 JSON 往返通过。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/mindmap`。

**验收准备与留证** · 准备两份不同章节的资料、一个标题唯一的 Markdown、一个标题重复的 Markdown 和一份 PDF。保留同一导图的四种导出和 JSON 再导入结果。

- [ ] 各生成一张单文件和多文件导图，展开二级节点并跳原文。导出并打开四种格式；用导出的 JSON 新建可编辑导图。
- [ ] 改名并勾选回写一处唯一的 Markdown 标题，检查资料状态为待重新入库。对 PDF 标题改名时原件保持原样。
- [ ] 1440px 检查左右树和来源侧栏，768px 检查缩放、长节点截断、文字替代内容与确认焦点。
- [ ] 重复标题、确认后原文变化、无写权限三种情况都不改原件。手动重新入库后再查新标题。成员乙打不开甲的导图，撤权后甲无法再导出，恢复后顺序和来源保持。

## 回退与交接

暂停标题回写，保留导图 JSON 和原文版本。误写时切回上一个文档版本并按需重新入库。

## Phase Completion Checklist

- [ ] 17.1、17.2 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [ ] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [ ] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

**验收记录** · 尚未验收。执行时按[记录格式](study-buddy.md#验收环境与记录)追加，保留失败和复测历史。
