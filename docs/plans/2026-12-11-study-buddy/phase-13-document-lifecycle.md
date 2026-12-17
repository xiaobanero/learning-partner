# 阶段 13 · 文档版本与回收站

**Status:** Blocked

**手动验收** · 待确认

**阻塞原因** · 2026-12-17 20:03。工作区有未提交的知识库弹窗改动，与本阶段 Files 重叠：`frontend/src/views/LibraryDocumentsView.vue`。同一次界面改动还包含 `frontend/src/components/FolderTree.vue`、`frontend/src/components/FolderTree.test.ts`、`frontend/src/views/LibraryDocumentsView.test.ts`、`frontend/e2e/phase-12.spec.ts`。这些文件不能被覆盖、回滚，也不能夹进阶段 13 的提交。

**解除条件** · 用户选择其一后才能开工：先把弹窗改动单独提交；明确要求阶段 13 在保留这些改动的前提下继续，且阶段提交不包含它们；或先把这些改动移出工作区。

**需求依据** · §6.17–§6.18、§8.3、D24、D27、D29。

**Prerequisites:** 阶段 03、05–10、12。使用同名异内容资料和可控时间。

## 交付边界

交付一个完整的文档生命周期模块，从重复识别、版本生效到软删、恢复、清理。

## 实施任务

### 13.1 实现版本生效与切换恢复

**Files:** `backend/app/db/migrations/0010_document_lifecycle.sql`、`backend/app/services/document_versions.py`、`backend/app/api/v1/doc_groups.py`、`backend/app/rag/ingest.py`、`backend/tests/test_document_lifecycle.py`

- [ ] 先验证相同 hash 跳过、同名不同文本在相同权限分区形成 v2、不同拥有者互不暴露。切换时先持久化目标索引，原子改生效指针；失败保留原版，保证任一组只召回一个有效版本。
- [ ] 删除当前版后按规则激活次新版本，历史引用保留版本及可用状态。共享旧版默认保留至管理员清理，个人资料由本人操作。

### 13.2 实现回收站与索引失效

**Files:** `backend/app/services/recycle.py`、`backend/app/api/v1/recycle.py`、`backend/app/core/lifecycle_jobs.py`、`backend/tests/test_recycle.py`

- [ ] 删除先设置 deleted_at 并从可见候选排除，再由同库写队列清理相应向量、图和 KV。按 7 天保留处理；恢复复用解析缓存重排队，恢复中不提前召回。彻底删除清原件和派生项，题目来源标失效。
- [ ] 用可控时钟测试每日清理、正在备份/导出时顺延、重复恢复和服务重启。问答软删清理按 PRD 30 天接同一调度基础。阶段 03 已软删除的整个库由清理任务检查没有待恢复或备份锁后再释放目录，关联记录按库归属处理。
- [ ] 删除确认与在线索引失效同步，清理失败时隔离残留并重试，避免泄漏到命令面板、问答或图谱。每日按设置时区 03:30 扫描，分别验证文档/笔记 7 天、会话 30 天。永久删除置空题目来源并保留题目。显示各组占用、清理旧版及保留 N 版选项，自动保留默认关闭，不能清掉当前检索版。

### 13.3 交付版本组和回收站操作

**Files:** `frontend/src/components/DocumentVersionGroup.vue`、`frontend/src/views/RecycleBinView.vue`、`frontend/src/views/LibraryDocumentsView.vue`、`frontend/e2e/phase-13.spec.ts`

- [ ] 列表折叠显示版本组、当前检索版及下载入口，切换有状态反馈。回收站提供剩余保留、还原、清空、永久删除确认和权限过滤。
- [ ] 验证共享删除仅管理员可操作，成员只处理有权库里的个人笔记，旧引用和原文链接随状态更新。
- [ ] 启用阶段 12 的「连同子项移入回收站」。目录操作复用本阶段的软删除与权限校验，验证已有关联存在时的删除、还原和检索重新可见顺序。

## 自动验证

- [ ] `python -m pytest backend/tests/test_document_lifecycle.py backend/tests/test_recycle.py`。预期版本边界、删除可见性及调度行为通过。
- [ ] `npm --prefix frontend run e2e -- e2e/phase-13.spec.ts`。预期v2 生效、恢复和确认页面通过。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/recycle`、`/libraries/:id`。

**验收准备与留证** · 先停写并复制测试数据目录，准备同名的 v1/v2 和可控时钟。记录删除、恢复和清理前后的版本、原文可见性与可恢复证据。

- [ ] 同名上传两个内容不同的文件，搜索只看见 v2 的关键词。切回 v1 验证相反结果。
- [ ] 先删当前版，独有词立即不可搜，次新版重建后仅命中该版。再删整组，所有版本均不可搜。还原整组并等待索引，核对恰好一版参与召回。用测试环境时间推进核对到期清理，仅限测试数据。
- [ ] 1440px 与 768px 检查版本展开、恢复中、永久删除确认、失效引用和按钮焦点。
- [ ] 整目录移入回收站后还原，核对原层级和个人数据隔离。临界时刻分别检查到期前、到期后、备份占锁及下次扫描。阶段 23–24 再用真实互斥锁复测。

## 回退与交接

先暂停自动清理，再恢复软删记录和上一个生效版本。阶段 13 使用开工前停写后制作的数据目录副本或仍有的原件恢复永久删除样例；阶段 23 交付后可同时验收应用备份恢复路径。

## Phase Completion Checklist

- [ ] 13.1、13.2、13.3 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [ ] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [ ] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

**验收记录** · 尚未验收。执行时按[记录格式](study-buddy.md#验收环境与记录)追加，保留失败和复测历史。
