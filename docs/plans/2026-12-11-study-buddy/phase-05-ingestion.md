# 阶段 05 · 文档导入与索引

**Status:** Not Started

**手动验收** · 待确认

**需求依据** · §4.4、§5.1、§6.2、§8.3、§9、D6、D9。

**Prerequisites:** 阶段 02–04。自动化用替身，签收准备真实 Embedding 与图谱抽取模型、可访问公开网页。

## 交付边界

交付从上传或公开网页到片段与索引提交的闭环，含文档列表、原文基础预览、任务进度、错误重试与重建。

## 实施任务

### 05.1 实现解析、网页加载和片段定位

**Files:** `backend/app/rag/parsers.py`、`backend/app/rag/web_loader.py`、`backend/app/rag/chunking.py`、`backend/tests/test_ingestion.py`、`backend/tests/fixtures/documents`

- [ ] 按 PDF/Docx/MD/TXT/HTML/CSV/XLSX/PPTX 与公开链接逐样例驱动。校验 MIME 与大小（默认 100MB）、解析存有页码或章节、表格保留行与表头。无文字 PDF 明示暂不支持 OCR，单文件失败不影响批次。
- [ ] URL 校验协议、解析目标及跳转，禁止请求本机、私网和云实例元数据地址，限制大小与超时。资源路径由服务端生成。切块优先保留章节、表格和代码边界，使用 PRD 的 1000 字/120 字重叠默认。
- [ ] 补清洗和元数据步骤。用 UTF-8/GBK、页眉重复、空块、PPT 备注和跨页表格验证标题树、页码与面包屑。清洗失败保留原始抽取结果并警示。设置页可关闭模型补标签，阶段 12 再接标签筛选。文件名净化，下载大小与解析耗时独立限制。

### 05.2 持久化任务与索引提交

**Files:** `backend/app/rag/engine.py`、`backend/app/rag/ingest.py`、`backend/app/services/documents.py`、`backend/app/db/migrations/0005_documents.sql`、`backend/app/api/v1/docs.py`、`backend/app/services/libraries.py`、`frontend/src/views/SettingsView.vue`

- [ ] 建立每库共享与个人分区工作区。原件哈希以库和可见范围为去重边界。解析移出事件循环，跨库最多 2 个入库任务，库内写入串行。保存可恢复阶段、来源定位、文档版本与生效标记。
- [ ] 每次任务固定文档版本及模型/切块指纹。向量、KV 与必要状态持久化后才切换生效版本。新索引构建期间旧索引与旧查询模型配套，失败或取消不切代。重启区分写了一半、已完成但任务状态滞后、尚未领取三种情况，复用同一工作标识重试。图谱抽取失败保留可用向量并明确显示部分就绪。
- [ ] 批量向量化每批 ≤32，瞬时失败最多重试 3 次，维度不符立即停止。验证 LightRAG 1.5.7 库模式与应用块 ID 的映射、仅向量开关、抽取并发 ≤2 及 `indexed_partial` 补建。健康检查纳入向量库和图。补全库重建进度、文档类型/标题筛选、批量重试和取消。

### 05.3 提供导入控制和基础原文入口

**Files:** `frontend/src/views/LibraryDocumentsView.vue`、`frontend/src/views/DocumentPreviewView.vue`、`frontend/src/components/IngestionProgress.vue`、`frontend/src/api/documents.ts`、`frontend/e2e/phase-05.spec.ts`

- [ ] 按 §8.3 实现批量上传、链接导入、状态筛选、SSE 进度、失败详情、取消与重试。显示可读的抽取原文及页码，原件下载和进度事件验证库归属。阶段 02 的重建按钮接到同一任务机制。
- [ ] 覆盖损坏文件、重复上传、图谱部分失败、权限变化和下载中撤权。版本组切换与回收站界面接入阶段 13。

## 自动验证

- [ ] `python -m pytest backend/tests/test_ingestion.py`。预期各格式、幂等、阶段恢复与权限场景通过。
- [ ] `npm --prefix frontend run e2e -- e2e/phase-05.spec.ts`。预期导入、查看原文、失败明示和重试通过。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/libraries/:id`。

**验收准备与留证** · 使用共享验收库和固定文档样本，标记成功、无文本层、解析失败、图谱降级与重试五类任务；保存任务 ID 及终态。

- [ ] 在获准库上传文字 PDF、Markdown、表格和网页各一份，观察解析、切块、向量化、索引状态。打开 PDF 的原文页码。
- [ ] 再上传同一文件和扫描件。重复项给出提示，扫描件显示原因。重启或在测试中断后重试，终态只有一份可见索引。
- [ ] 由成员尝试共享上传入口和他库的原文直链，应用不提供内容。在测试库用同维度新模型触发重建，记录旧索引继续可用、重建成功后切换和失败时保留旧版的结果。
- [ ] 1440px 检查长文件名、批处理和部分失败；768px 核对列表横向滚动限于列表。
- [ ] 在真实端点对固定 PDF、MD、公开网页记录大小、页数、起止和可查询块 ID，逐份核对 §2 的 3 分钟目标。断开图谱抽取后仍能读向量块，再补建。阶段 07 用同样本实测搜索可见时间。

## 回退与交接

先停止新入库，待后台任务完成或取消。重新启用上一索引代，保留原件和失败任务供重建。

## Phase Completion Checklist

- [ ] 05.1、05.2、05.3 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [ ] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [ ] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

**验收记录** · 尚未验收。执行时按[记录格式](study-buddy.md#验收环境与记录)追加，保留失败和复测历史。
