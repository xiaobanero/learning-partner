# 阶段 03 · 多知识库管理

**Status:** Not Started

**手动验收** · 待确认

**需求依据** · §5.1–§5.2、§6.1、§8.2、D5。

**Prerequisites:** 阶段 02 的模型维度探测。以本机管理员演示。

## 交付边界

交付知识库的增删改查、独立工作目录、当前库切换和模型快照。资料导入由阶段 05 接入。

## 实施任务

### 03.1 定义多库元数据和生命周期

**Files:** `backend/app/db/migrations/0003_libraries.sql`、`backend/app/db/repositories/kb.py`、`backend/app/services/libraries.py`、`backend/app/api/v1/kb.py`、`backend/tests/test_libraries.py`、`backend/app/services/settings.py`、`frontend/src/components/ModelSettingsForm.vue`

- [ ] 先验证重复名称、不同库的目录隔离、修改说明、软删除和删除后明确访问状态。实现 `/api/v1/kb` 及按 ID 读取和更新，持久化 Embedding 模型、维度和切块参数。后续 RAG 工作区按库 ID 生成路径，前端输入不能决定磁盘路径。
- [ ] 软删除时库立即从选择器移除，旧直链显示不可用。物理清理由阶段 13 接入。库记录模型标识、供应商配置版本、维度和切块参数，同维度换模型也显示待重建。
- [ ] 在模型或切块参数变化时保留生效快照和待建参数，展示影响范围、耗时估算依据及确认框。拒绝确认时快照不变。库软删立即禁止新任务，清理前保留库 ID，旧授权不得因同名重建而转移。

### 03.2 交付库列表和当前库切换

**Files:** `frontend/src/views/LibrariesView.vue`、`frontend/src/components/LibrarySwitcher.vue`、`frontend/src/stores/libraries.ts`、`frontend/src/api/libraries.ts`、`frontend/e2e/phase-03.spec.ts`

- [ ] 实现新建、进入、改名、删除确认及空态。卡片显示文档/片段/实体数、索引状态与更新日期，空库为零。进入库 `/libraries/:id` 显示库信息和文档入口，未交付的文档操作显示待开发状态。
- [ ] 当前库来自接口返回的可读列表。所选库删除或失效时清除客户端选择并回到列表，状态持久化只保留库 ID。

## 自动验证

- [ ] `python -m pytest backend/tests/test_libraries.py`。预期多库隔离和删除状态通过。
- [ ] `npm --prefix frontend run e2e -- e2e/phase-03.spec.ts`。预期增删改、空态与库切换通过。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/libraries`。

**验收准备与留证** · 使用本机管理员、有确定维度的 Embedding 配置；新建两个正式验收库和一个可删除的临时库，记录库卡片与切换器截图。

- [ ] 创建「前端知识」「考研英语」两个库，分别切换、改名并查看详情。刷新后保持可用的选择。
- [ ] 删除一个临时库。确认它退出列表和切换器，另一库仍可进入。
- [ ] 1440px 查看库卡片与顶栏切换器。768px 检查空态、重名提示及删除确认的键盘焦点。
- [ ] 修改已用模型和切块参数各一次，分别取消和确认。刷新核对旧快照与待重建状态。阶段 05 验证重建切换，阶段 23 验证库卡片导出。

## 回退与交接

停用库管理入口，保留库元数据与数据目录。软删除记录从备份或后续恢复流程取回。

## Phase Completion Checklist

- [ ] 03.1、03.2 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [ ] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [ ] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

**验收记录** · 尚未验收。执行时按[记录格式](study-buddy.md#验收环境与记录)追加，保留失败和复测历史。
