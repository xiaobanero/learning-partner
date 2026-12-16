# 阶段 07 · 轻量知识搜索

**Status:** In Progress

**手动验收** · 待确认

**需求依据** · §6.3、§8.5、§9、D6。

**Prerequisites:** 阶段 02、04–06，准备有原文定位的两库样本、真实 Embedding 和独立性能库。

## 交付边界

交付独立纯向量搜索页面，展示授权片段、高亮、相似度及可打开的原文。

## 实施任务

### 07.1 实现受授权范围约束的向量搜索

**Files:** `backend/app/rag/search.py`、`backend/app/api/v1/search.py`、`backend/tests/test_search.py`

- [x] 先测试空查询、指定无权库、同库成员私人片段、中文与全半角、失效索引和 LLM 调用计数为零。查询仅向量化，基于可读库的共享与本人分区召回，按生效版本校验候选，过滤阈值 0.15，默认返回 10 条。
- [x] 按 §6.3 返回文档、页码、≤300 字片段及高亮偏移。以相同 Embedding 配置的结果做跨库合并；过渡期向量模型不兼容时提示受影响库，按阶段 05 的任务重建后再参与同一排序。
- [x] 按 §6.3 先在授权分区内并行取 top20，再剔除低分与过期版本并合并，0.15 保留。输出命中前后各 80 字、相对片段偏移和元数据。向量库无法前置过滤时先限定候选 ID 再算分，禁止只取全库前 20 后过滤。验证受限片段占满前 20 时仍能找到允许的结果。

### 07.2 交付搜索页和测试用性能记录

**Files:** `frontend/src/views/SearchView.vue`、`frontend/src/components/SearchHit.vue`、`frontend/src/api/search.ts`、`frontend/e2e/phase-07.spec.ts`、`backend/tests/performance/run_baseline.py`、`docs/runbook.md`

- [x] 实现全局入口跳转、资源范围、类型日期筛选与空载失败反馈。用 DOM 文本和 mark 按偏移高亮，原文链接到已可用的预览页，后续由阶段 09 接统一阅读。问答和讲解动作在对应模块可用后启用。
- [x] 本阶段即建立性能脚本，提供 `--scenario prepare-search|search`、`--base-url`、`--dataset-size` 参数。准备动作只在独立验收数据目录内对指定性能库导入合成样本，并等待入库完成。搜索动作先确认实际已索引数量，再执行固定查询套件并报告 P95、失败率、Embedding 与本地检索耗时。区分替身与真实 Embedding，阶段 26 复用同一套入口。

## 自动验证

- [x] `python -m pytest backend/tests/test_search.py`。预期搜索隔离、高亮偏移和独立调用链通过。
- [x] `npm --prefix frontend run e2e -- e2e/phase-07.spec.ts`。预期搜索、筛选、空结果和来源跳转通过。
- [ ] 在准备好的真实 Embedding 验收环境运行 `python backend/tests/performance/run_baseline.py --scenario search --base-url http://127.0.0.1:8000 --dataset-size 10000`。预期单库万级片段 P95 < 500ms，并保存环境与样本参数。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/search`。

**验收准备与留证** · 小样本用于人工核对两个库的命中差异，性能测量另用万级专用库。记录查询词、授权范围、结果片段、页码与测量报告。

在独立本机验收目录启动服务后，用 `python backend/tests/performance/run_baseline.py --scenario prepare-search --base-url http://127.0.0.1:8000 --dataset-size 10000` 建立性能样本。准备完成的报告须注明库 ID、片段数量和 Embedding 配置标识。
- [ ] 从总览入口或侧栏打开 `/search`。用同一关键词比较两库结果，核对片段、高亮、相似度和原文页码。
- [ ] 在生成模型停用、Embedding 正常时重复搜索，结果仍可返回。切换成员后自己的笔记可搜，其他成员私有片段不可见。
- [ ] 1440px 与 390px 宽度核对长标题、混排高亮、范围选择和无结果操作。
- [ ] 用新验收库重新导入阶段 05 的样本并计时到首次可搜，核对三个来源均在 3 分钟内。个人笔记入库后仅改草稿，新词不可搜，重新入库后才切换。分别记录固定样本与万级性能库的结果。

## 回退与交接

停用搜索入口或回到上一稳定模型配置，文档、笔记和已生成索引保留。

## Phase Completion Checklist

- [x] 07.1、07.2 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [ ] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [ ] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

**验收记录** · 自动检查已记录。手动验收与万级性能仍待确认。

| 日期与验收人 | 应用版本与环境 | 角色、样本和步骤编号 | 预期与实测 | 证据位置 | 结论与复测 |
| --- | --- | --- | --- | --- | --- |
| 2026-12-16 21:53 +08，开发复核 | Windows 10；项目虚拟环境 Python 3.12；Node 20；Playwright 与性能脚本使用本地替身向量 | 07.1–07.2 自动测试。成员甲、乙同库隔离。性能脚本只准备 2 个合成片段 | 搜索测试 11 项通过。后端共 116 项通过，Ruff 通过，前端单测 12 项通过，生产构建通过，Playwright 17 项通过。项目 `data/` 仍为 schema 4 | 本机命令输出。未运行 dataset-size 10000 | 自动检查通过。真实 Embedding 的万级 P95、双库手工核对和未发布草稿复测留待手工验收 |
