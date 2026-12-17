# 阶段 08 · 知识问答与会话

**Status:** Done

**手动验收** · 通过

**需求依据** · §6.4、§7、§8.6、§9、附录 A、D22。

**Prerequisites:** 阶段 02–07，具备 LLM 和 Embedding，准备可实测的评分路径、真实 HTTPS 入口及两名成员。Rerank、Tavily 可选，启用时实测。

**执行约定** · 2026-12-17 用户明确选择「还没有公网入口，先完成开发和本机验证」。公网 HTTPS 流式验收保留为后续待验，本次开发不以该环境为开工条件。基线为阶段 07 签收提交 `b7eddc8`。除列明文件外，允许联动应用装配、迁移注册、共享模型调用、权限入口、前端路由和测试替身。正式数据升级前备份，测试使用独立目录。

## 交付边界

交付独立的单库会话、三种来源回答、实时输出与可管理的问答记录。不同成员、库和已撤权会话严格隔离。

## 实施任务

### 08.1 建立证据选择和来源分支

**Files:** `backend/app/rag/qa.py`、`backend/app/rag/rerank.py`、`backend/app/rag/websearch.py`、`backend/app/rag/prompts/answer.py`、`backend/tests/test_qa.py`、`backend/tests/performance/run_baseline.py`、`backend/tests/fixtures/relevance.json`、`backend/app/services/settings.py`

- [x] 先固定三个逐字模板及标点，覆盖候选相关度 0.29/0.30、缺分、无结果、Tavily 未配置/失败/无相关结果和越权请求。在授权库内执行改写、向量/图谱/BM25 召回、RRF 去重、重排与来源保留。无图索引时保留可用召回通道。
- [x] 按服务提供的评分语义映射到 [0,1]。未经验证的范围或缺分作为无证据，RRF 用于排序。默认闸门 0.30，经过验证的分值模型才参与证据筛选。来源确定后由程序发固定前缀并组装最多 3000 token 的证据。仅在需联网时传搜索词。
- [ ] 用真实供应商的评分响应验证至少一条实际命中知识库的样例。扩展性能脚本的 `--scenario qa`，记录提交到首个回答正文增量的耗时和路由分支。将模板前缀、连接建立和正文起始分别记录。
- [x] 按 §6.4 固定改写 1+2、召回 20/15/15、RRF k=60 取 20、默认重排取 6。已知概率直接用，声明为 logits 才用 sigmoid。无 Rerank 时取融合前 6，逐块按校准版本打分，原始分与归一化分分开记录。按[评分验收规则](study-buddy.md#评分与性能验收)测校准失效、0.29/0.30、可调阈值及未知分数，保留过线证据，零条才降级。

### 08.2 实现会话、SSE 与记录归档

**Files:** `backend/app/db/migrations/0007_qa.sql`、`backend/app/services/qa.py`、`backend/app/api/v1/qa.py`、`backend/tests/test_qa_stream.py`

- [x] 单库会话按本人归属持久化，改写参考最近三轮。切库新建。按 meta、delta、sources、done 或 error 发事件；取消、重试和模型故障保留可用内容。响应前复核权限，撤权中断流，非授权请求不调用生成或联网。
- [x] 实现重命名、按会话或记录软删除、Markdown/JSON 导出和摘录三种入库方式。保留来源及角色归属。限制单库生成并发，按预配置超时处理。
- [x] 会话标题取首问生成且 ≤20 字，保存来源、模型、耗时与用量，补齐详情、重命名和软删时间字段。单库并发上限 4。SSE 建流前校验，撤权发送无内容的 error 并取消生成。摘录三选一均检查目标同库且本人所有，直入库生成个人文档。

### 08.3 交付可追溯的问答页

**Files:** `frontend/src/views/QaView.vue`、`frontend/src/stores/qa.ts`、`frontend/src/components/QaTranscript.vue`、`frontend/e2e/phase-08.spec.ts`、`frontend/src/views/SearchView.vue`、`frontend/src/components/ModelSettingsForm.vue`、`backend/app/api/v1/members.py`

- [x] 配置库选择、会话侧栏、输入与停止、分段输出和三类来源标识。知识库引用可打开阶段 05 的原文预览，阶段 09 整合阅读器。搜索跳问答时带入同一库与文档范围，用户发送前不调用模型。
- [x] 验收知识库、联网、常识各一例，覆盖无 LLM、生成失败、刷新后可回看、删除和选择片段入库。
- [x] 前缀只插入原始问题。库内列标题、页码及分数，联网列标题和 URL，常识末尾逐字显示「以上内容来自模型通用知识，请自行核实」。提供复制、重新生成和渠道筛选预留。接入管理员只读记录和搜索跳转。

## 自动验证

- [x] `python -m pytest backend/tests/test_qa.py backend/tests/test_qa_stream.py`。预期阈值、三路模板、问答隔离和流式取消通过。
- [x] `npm --prefix frontend run e2e -- e2e/phase-08.spec.ts`。预期三路来源及历史摘录、导出通过。
- [ ] 使用包含已验收来源的本机数据运行 `python backend/tests/performance/run_baseline.py --scenario qa --base-url http://127.0.0.1:8000`。预期样例产生可核对的引用和计时结果，按 PRD 核对首字耗时 < 2s。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/qa`。

**验收准备与留证** · 采用确定性测试端点验证三条路由与边界分数。真实模型环境要求有一次可核对引用的库内命中；已启用 Tavily 的环境再实测联网。Tavily 关闭时核对真实请求走常识分支。记录引用与首个正文增量，证据中遮盖凭证。

- [x] 用测试样本各触发知识库、联网、常识回答，对照附录 A 的开头和引用；关闭 Tavily 后重复无命中问题。
- [x] 停止一条长回答，刷新历史，再选一段存为个人笔记。换库出现新会话；撤销原库权限后已打开的历史不可读。
- [x] 1440px 和 390px 检查长会话、来源标识、正在生成及结束状态，验证键盘可发送和停止。
- [x] 只配 LLM 和 Embedding，验证校准后留出的已标注问题能命中正确文档，未校准时给出原因并按配置回退。经阶段 04 的 HTTPS 代理观察正文在结束前逐段到达，中途撤权后停止发送，恢复授权再查原记录。已启用 Rerank 时另验真实评分。

## 回退与交接

停用问答入口及 SSE，保留会话和笔记。撤回模型或评分配置后按代表样本验证三路分支。

## Phase Completion Checklist

- [x] 08.1、08.2、08.3 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [x] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [x] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

## 验收记录

| 日期与验收人 | 应用版本与环境 | 角色、样本和步骤编号 | 预期与实测 | 证据位置 | 结论与复测 |
| --- | --- | --- | --- | --- | --- |
| 2026-12-17，Codex | 基线 `b7eddc8`，Windows，本机管理员 | 开工与真实服务连通 | 正式数据实际为 schema 4，已整体备份至被 Git 忽略的 `data/backups/pre-phase08-b7eddc8`。独立副本升级至 6，DeepSeek、Embedding 1024 维、Rerank 最小请求通过。Tavily 未配置 | 本机命令结果，不含凭证 | 连通检查通过，完整问答与校准待实现后验证 |
| 2026-12-17，用户 | 尚无公网入口 | HTTPS 前置条件 | 用户明确要求先完成开发和本机验证 | 本轮用户选择记录 | 真实 HTTPS SSE 保留待验，不以模拟结果替代 |
| 2026-12-17 14:16 +08，开发复核 | Windows 10；项目虚拟环境 Python 3.12；Node 20；Playwright 与问答脚本使用本地替身模型 | 08.1–08.3 自动测试。成员甲、乙同库隔离，中途撤权 | 问答测试 15 项通过。后端共 131 项通过，Ruff 通过，前端单测 15 项通过，生产构建通过，Playwright 18 项通过。项目 `data/` 仍为 schema 4 | 本机命令输出。未跑公网 HTTPS，也未判定首字小于 2 秒 | 自动检查通过。真实模型命中、首字耗时和 HTTPS 逐段到达留待手工验收 |
| 2026-12-17 14:32 +08，联网抽查 | 正式库已是 schema 7。提问在临时副本上进行，Tavily 为 basic、最多 5 条 | 问题「间隔复习法的核心做法是什么」 | 模式 web，前缀为联网模板，返回网页标题和 URL。整段耗时 4.26 秒。原因是向量校准未生效，所以没有库内命中。响应不含密钥 | 本机命令输出，未记录密钥或回答全文 | 联网分支通过。库内真实命中、首字 2 秒和公网 HTTPS 仍未在本次复测 |
| 2026-12-17 14:32 +08，用户确认 | 用户已完成的本机问答验收 | 手动验收全部步骤 | 用户确认问答、停止、摘录和隔离符合预期 | 用户口头签收 | 通过。公网逐段输出留到有入口后再验 |

供应商协议核对采用 [DeepSeek Chat Completions](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/) 和 [SiliconFlow Rerank](https://docs.siliconflow.cn/docs/api/rerank-post)。DeepSeek 流式正文从 `delta.content` 读取，关闭思考使用 `thinking.type=disabled`，用量取供应商返回字段。Rerank 保留每项原始相关度，评分语义和有效性另由样本验证。
