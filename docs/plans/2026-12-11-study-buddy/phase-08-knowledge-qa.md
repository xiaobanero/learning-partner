# 阶段 08 · 知识问答与会话

**Status:** Not Started

**手动验收** · 待确认

**需求依据** · §6.4、§7、§8.6、§9、附录 A、D22。

**Prerequisites:** 阶段 02–07，具备 LLM 和 Embedding，准备可实测的评分路径、真实 HTTPS 入口及两名成员。Rerank、Tavily 可选，启用时实测。

## 交付边界

交付独立的单库会话、三种来源回答、实时输出与可管理的问答记录。不同成员、库和已撤权会话严格隔离。

## 实施任务

### 08.1 建立证据选择和来源分支

**Files:** `backend/app/rag/qa.py`、`backend/app/rag/rerank.py`、`backend/app/rag/websearch.py`、`backend/app/rag/prompts/answer.py`、`backend/tests/test_qa.py`、`backend/tests/performance/run_baseline.py`、`backend/tests/fixtures/relevance.json`、`backend/app/services/settings.py`

- [ ] 先固定三个逐字模板及标点，覆盖候选相关度 0.29/0.30、缺分、无结果、Tavily 未配置/失败/无相关结果和越权请求。在授权库内执行改写、向量/图谱/BM25 召回、RRF 去重、重排与来源保留。无图索引时保留可用召回通道。
- [ ] 按服务提供的评分语义映射到 [0,1]。未经验证的范围或缺分作为无证据，RRF 用于排序。默认闸门 0.30，经过验证的分值模型才参与证据筛选。来源确定后由程序发固定前缀并组装最多 3000 token 的证据。仅在需联网时传搜索词。
- [ ] 用真实供应商的评分响应验证至少一条实际命中知识库的样例。扩展性能脚本的 `--scenario qa`，记录提交到首个回答正文增量的耗时和路由分支。将模板前缀、连接建立和正文起始分别记录。
- [ ] 按 §6.4 固定改写 1+2、召回 20/15/15、RRF k=60 取 20、默认重排取 6。已知概率直接用，声明为 logits 才用 sigmoid。无 Rerank 时取融合前 6，逐块按校准版本打分，原始分与归一化分分开记录。按[评分验收规则](study-buddy.md#评分与性能验收)测校准失效、0.29/0.30、可调阈值及未知分数，保留过线证据，零条才降级。

### 08.2 实现会话、SSE 与记录归档

**Files:** `backend/app/db/migrations/0007_qa.sql`、`backend/app/services/qa.py`、`backend/app/api/v1/qa.py`、`backend/tests/test_qa_stream.py`

- [ ] 单库会话按本人归属持久化，改写参考最近三轮。切库新建。按 meta、delta、sources、done 或 error 发事件；取消、重试和模型故障保留可用内容。响应前复核权限，撤权中断流，非授权请求不调用生成或联网。
- [ ] 实现重命名、按会话或记录软删除、Markdown/JSON 导出和摘录三种入库方式。保留来源及角色归属。限制单库生成并发，按预配置超时处理。
- [ ] 会话标题取首问生成且 ≤20 字，保存来源、模型、耗时与用量，补齐详情、重命名和软删时间字段。单库并发上限 4。SSE 建流前校验，撤权发送无内容的 error 并取消生成。摘录三选一均检查目标同库且本人所有，直入库生成个人文档。

### 08.3 交付可追溯的问答页

**Files:** `frontend/src/views/QaView.vue`、`frontend/src/stores/qa.ts`、`frontend/src/components/QaTranscript.vue`、`frontend/e2e/phase-08.spec.ts`、`frontend/src/views/SearchView.vue`、`frontend/src/components/ModelSettingsForm.vue`、`backend/app/api/v1/members.py`

- [ ] 配置库选择、会话侧栏、输入与停止、分段输出和三类来源标识。知识库引用可打开阶段 05 的原文预览，阶段 09 整合阅读器。搜索跳问答时带入同一库与文档范围，用户发送前不调用模型。
- [ ] 验收知识库、联网、常识各一例，覆盖无 LLM、生成失败、刷新后可回看、删除和选择片段入库。
- [ ] 前缀只插入原始问题。库内列标题、页码及分数，联网列标题和 URL，常识末尾逐字显示「以上内容来自模型通用知识，请自行核实」。提供复制、重新生成和渠道筛选预留。接入管理员只读记录和搜索跳转。

## 自动验证

- [ ] `python -m pytest backend/tests/test_qa.py backend/tests/test_qa_stream.py`。预期阈值、三路模板、问答隔离和流式取消通过。
- [ ] `npm --prefix frontend run e2e -- e2e/phase-08.spec.ts`。预期三路来源及历史摘录、导出通过。
- [ ] 使用包含已验收来源的本机数据运行 `python backend/tests/performance/run_baseline.py --scenario qa --base-url http://127.0.0.1:8000`。预期样例产生可核对的引用和计时结果，按 PRD 核对首字耗时 < 2s。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/qa`。

**验收准备与留证** · 采用确定性测试端点验证三条路由与边界分数。真实模型环境要求有一次可核对引用的库内命中；已启用 Tavily 的环境再实测联网。Tavily 关闭时核对真实请求走常识分支。记录引用与首个正文增量，证据中遮盖凭证。

- [ ] 用测试样本各触发知识库、联网、常识回答，对照附录 A 的开头和引用；关闭 Tavily 后重复无命中问题。
- [ ] 停止一条长回答，刷新历史，再选一段存为个人笔记。换库出现新会话；撤销原库权限后已打开的历史不可读。
- [ ] 1440px 和 390px 检查长会话、来源标识、正在生成及结束状态，验证键盘可发送和停止。
- [ ] 只配 LLM 和 Embedding，验证校准后留出的已标注问题能命中正确文档，未校准时给出原因并按配置回退。经阶段 04 的 HTTPS 代理观察正文在结束前逐段到达，中途撤权后停止发送，恢复授权再查原记录。已启用 Rerank 时另验真实评分。

## 回退与交接

停用问答入口及 SSE，保留会话和笔记。撤回模型或评分配置后按代表样本验证三路分支。

## Phase Completion Checklist

- [ ] 08.1、08.2、08.3 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [ ] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [ ] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

**验收记录** · 尚未验收。执行时按[记录格式](study-buddy.md#验收环境与记录)追加，保留失败和复测历史。
