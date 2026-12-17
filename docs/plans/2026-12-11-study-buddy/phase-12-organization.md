# 阶段 12 · 资料归类与筛选

**Status:** Blocked

**手动验收** · 待确认

**阻塞原因** · 2026-12-17 18:08。工作区有未提交的问答要点改动，与本阶段 Files 重叠：`backend/app/rag/qa.py`、`frontend/src/views/QaView.vue`、`frontend/src/views/ReaderView.vue`。这些文件不能被覆盖、回滚，也不能夹进阶段 12 的提交。

**解除条件** · 用户选择其一后才能开工：先把要点改动单独提交；明确要求阶段 12 在保留这些改动的前提下继续，且阶段提交不包含它们；或先把这些改动移出工作区。

**需求依据** · §6.16、§8.3、D25。

**Prerequisites:** 阶段 03–09 的库、文档、搜索、问答与阅读器。

## 交付边界

交付多层文件夹和标签管理以及跨入口统一的范围筛选。

## 实施任务

### 12.1 定义树、标签与资料范围

**Files:** `backend/app/db/migrations/0009_organization.sql`、`backend/app/services/organization.py`、`backend/app/api/v1/folders.py`、`backend/app/api/v1/tags.py`、`backend/app/rag/search.py`、`backend/app/rag/qa.py`、`backend/tests/test_organization.py`、`frontend/src/views/ReaderView.vue`

- [ ] 测试深度 5、防循环移动、跨库拒绝、移动/连同子项删除选择、每文档最多 10 标签且单标签最多 20 字。管理员维护共享归类，个人资料元数据只由本人维护。
- [ ] 统一 `folder_id` 和 `tags[]` 范围接口。树变更只更新元数据，按文档可见范围约束标题联想和计数。搜索与问答在召回前使用选择的子树及标签，后续出题与导图复用。
- [ ] 文件夹子树含本级，未分类单列。多选标签默认取交集，与目录条件同时生效。一次移动校验整棵子树最终深度，批量操作先验证全部目标的角色和所属库。将导入生成的标签纳入筛选，阅读器同步展示当前归类。

### 12.2 交付文件夹、标签和多选筛选 UI

**Files:** `frontend/src/components/FolderTree.vue`、`frontend/src/components/TagFilter.vue`、`frontend/src/views/LibraryDocumentsView.vue`、`frontend/src/views/SearchView.vue`、`frontend/src/views/QaView.vue`、`frontend/e2e/phase-12.spec.ts`

- [ ] 库详情显示全部/未分类及文件夹树，状态记忆按当前库。支持创建、重命名、拖动、键盘替代移动与两种删除确认。提供多标签筛选、批量移动和打标签。
- [ ] 删除目录的「保留子项」选择将下级内容移到父级。「连同子项移入回收站」与阶段 13 的文档生命周期成套开放；在本阶段说明何时可用，避免把软删除误当作有恢复入口的回收站。阶段 13 补验该联动。
- [ ] 列表、搜索、问答显示一致的已选范围。成员可见被授权的树和标签，个人笔记不泄露给其他成员。回收站等实际恢复动作接阶段 13。

## 自动验证

- [ ] `python -m pytest backend/tests/test_organization.py`。预期树、标签边界与检索范围通过。
- [ ] `npm --prefix frontend run e2e -- e2e/phase-12.spec.ts`。预期拖动、筛选和非法移动拒绝通过。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/libraries/:id` 的目录与标签。

**验收准备与留证** · 在同一库为一组文档设置不同目录和标签，用相同查询对比过滤前后的文档列表、搜索片段与问答来源。

- [ ] 创建三级目录并把一个文档移动子树，添加标签。列表、搜索和问答选择同样范围，核对来源且观察移文件夹不触发重新向量化。
- [ ] 试图将父目录移进子目录，再以两个成员检查不可见个人标签。
- [ ] 1440px 检查树与筛选条；768px 检查折叠树、长标签、空结果与键盘移动入口。
- [ ] 用仅含标签甲、仅含乙、甲乙兼有的三份文档验证目录内多选只返回第三份。把两层子树移到第五层下应整批失败，原结构和检索范围不变。

## 回退与交接

回退组织界面，保留文件夹和标签关联。恢复时用未分类视图定位仍可访问资料。

## Phase Completion Checklist

- [ ] 12.1、12.2 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [ ] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [ ] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

**验收记录** · 尚未验收。执行时按[记录格式](study-buddy.md#验收环境与记录)追加，保留失败和复测历史。
