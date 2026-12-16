# 阶段 02 · 模型与系统设置

**Status:** Done

**手动验收** · 通过

**需求依据** · §5.3、§6.12、§8.15、§9、D13。

**Prerequisites:** 阶段 01。自动测试可使用本地提供者替身。

**执行基线** · 2026-12-15，阶段 01 已在 `d33d2df` 签收，工作区干净。隔离目录中的 v1 快照已通过完整性检查。除下列 Files 外，联动 `backend/app/main.py`、`backend/app/db/connection.py`、`backend/app/core/logging.py`、`backend/tests/`、`backend/pyproject.toml`、`backend/requirements.lock`、`frontend/src/router/`、`frontend/src/components/AppShell.vue`、`frontend/e2e/`、`frontend/playwright.config.ts`、前端依赖清单及锁文件、运行手册和验收截图。

## 交付边界

交付可热更新的 LLM、Embedding、Rerank、Tavily 与时区配置，自检结果可供其他模块直接使用。

## 实施任务

### 02.1 持久化与模型服务接口

**Files:** `backend/app/core/timezone.py`、`backend/app/services/model_clients.py`、`backend/app/services/settings.py`、`backend/app/db/migrations/0002_settings.sql`、`backend/app/api/v1/settings.py`、`backend/tests/test_settings.py`

- [x] 以配置缺失、掩码回读、错误凭证、超时、维度变化、服务热切换作为失败用例。定义 `get_model_snapshot()` 供长任务固定生效配置，配置密钥用 Fernet 加密并从日志剔除。UTC 入库，浏览器当地时间展示，导出与微信按设置时区输出。
- [x] 实现 GET/PUT `/api/v1/settings` 与四类 `/test/{service}`。LLM 测试少量生成，Embedding 测探测维度，Rerank 测返回分数契约，Tavily 仅发搜索词且缺密钥为关闭。启用已被现有库使用的 Embedding 新配置时记重建要求，原索引仍使用对应模型。
- [x] 补全 §6.12 检索高级和系统参数。默认阈值 0.30，接受 0.10–0.90，验证切块长度大于重叠、RRF k、BM25 开关、IANA 时区、语言、日志级别与上传上限。验证失败不得部分生效。LLM 默认超时 60 秒，瞬时失败最多重试 3 次且指数退避，已发正文不得自动重放。导出 settings.json 仅用非敏感字段白名单。

### 02.2 接通设置页的状态和反馈

**Files:** `frontend/src/views/SettingsView.vue`、`frontend/src/components/ModelSettingsForm.vue`、`frontend/src/components/ModelSettingsForm.test.ts`、`frontend/src/api/settings.ts`、`frontend/e2e/phase-02.spec.ts`

- [x] 实现四组服务表单、连通测试、成功时间、行内错误、测试中和已保存状态。保留未改动的密钥，清除需要独立操作。管理员是配置入口的唯一角色，功能待交付时延续占位状态。
- [x] 按 §8.15 排列表单。自检结果带 UTC 时间戳，按浏览器时区渲染，供本阶段独立验收。索引重建入口在阶段 05 接通，当前用测试库样例验证提示，真实空环境不显示虚构库。公网认证完成后在阶段 04 回归本模块的管理员权限。
- [x] 按 §6.12 实测 5 token 生成、单句维度、两句重排及可选联网。检索和系统页展示实际生效值。阶段 03 出现已用模型后，换模型或维度须明确勾选重建确认，阶段 05 接通立即重建。阶段 08 接入评分验证结果。

## 自动验证

- [x] `python -m pytest backend/tests/test_settings.py`。预期加密、热更新、维度和四类探测用例通过。
- [x] `npm --prefix frontend run test -- src/components/ModelSettingsForm.test.ts`。预期测试、失败和掩码状态通过。
- [x] `npm --prefix frontend run e2e -- e2e/phase-02.spec.ts`。预期设置保存、刷新和检测流程通过。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/settings`。

**验收准备与留证** · 在独立环境配置可控的四类测试端点。令一次自检固定为 UTC 09:30，对比上海与 UTC 两种展示，比较 17:30 与 09:30。

- [x] 进入 `/settings` 输入测试模型，分别测试 LLM、Embedding、Rerank 和 Tavily。用一个无效地址验证行内失败，再换回可用地址。
- [x] 保存后刷新，密钥仍显示掩码。清除 Tavily 密钥后显示联网关闭。用同一笔自检记录切换浏览器的两个模拟时区，核对展示改变而 UTC 时间戳一致。
- [x] 在 1440px 和 768px 查看长 Base URL、密钥掩码、禁用及失败提示。
- [x] 将阈值依次设为 0.09、0.30、0.91，只有 0.30 可保存。固定浏览器时区再改系统时区，核对导出时间和时区标识，页面本地时刻不变。检查配置包、日志与网络回读均无测试密钥。

## 回退与交接

恢复上一份非密钥配置和原模型版本，重启可重新加载。密钥由管理员重新录入。

## Phase Completion Checklist

- [x] 02.1、02.2 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [x] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [x] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

## 验收记录

2026-12-15（Asia/Shanghai），阶段 02 工作区基于 `d33d2df`。Windows 10 本机管理员，Python 3.12.13、Node 20.20.2、SQLite WAL。独立验收目录仅含合成配置，模型协议使用本机替身。启动与恢复方法见[运行手册](../../runbook.md)。

| 任务与验收人 | 首次观察 | 修改及复验 |
| --- | --- | --- |
| 02.1 · Codex | 上一版未升级到 v2，设置测试 19 项失败、3 项初始化错误 | 独立环境按锁文件安装，pip check 通过。新增设置表与待重建配置，已验证同一 v1 数据副本两次启动后版本为 2，管理员、密钥和完整性均正常。人为构造第二张表冲突时事务回滚至 v1。旧版本拒绝打开 v2，恢复原快照后可正常读取。 |
| 02.1 · Codex | Windows 系统代理使本机自检返回 HTTP 502。重排结果的索引类型检查过宽 | 复现 3 项失败后，回环请求直连，重排索引限定整数。在原代理环境用独立 HTTP 服务核对 5 token、单句 17 维、双句重排和固定搜索词。25 项定向测试、36 项后端全量测试及 Ruff 通过。Starlette 提示 TestClient 的 httpx 适配将弃用。 |
| 02.1 · Codex | 配置失败、切换与恢复 | 0.09 和 0.91 被拒且其他字段不变，0.10、0.30 和 0.90 通过。重启后原密钥可用，清除联网密钥后保持关闭。数据库、日志、响应及导出未发现测试密钥明文。停用管理员或改为成员后四种设置接口均返回 403。 |
| 02.1 · Codex | 样例库与模型快照 | 同维度连续两次换模型，未确认时返回 409，确认后已用库及重启后的快照仍指向初始模型，软删库排除。恢复原配置并确认后解除待重建标记。 |
| 02.1 · Codex | 非法端口的解析报错可能回显输入 | 改用固定提示。最终复测 26 项设置测试和 37 项全量后端测试均通过，Ruff 通过。 |
| 02.2 · Codex | 最初缺少组件和表单，顶栏无法反映模型状态 | 补齐表单及状态点。独立 npm ci 成功，定向 Vitest 3 项、全量 4 项、生产构建、定向 Playwright 1 项及全量 6 项均通过。 |
| 02.2 · Codex | Chromium 独立验收 | 四组服务均可测试与保存。无效路径返回行内 404，恢复地址可重试成功。刷新显示掩码，清除 Tavily 后联网关闭。阈值 0.09、0.30、0.91 中仅 0.30 可保存。1440、768、390 像素宽度均无横向溢出。 |
| 02.2 · Codex | 同一条自检与时区 | 固定 2026-12-15T09:30:00Z。上海浏览器显示 17:30，UTC 浏览器显示 09:30。将系统时区改为 UTC，导出标题和时刻同步改变，上海浏览器仍显示 17:30。用样例库换模型时未勾选不能保存，确认后刷新仍显示待重建。 |

[初始配置](../../acceptance/phase-02/empty-1440.png) · [上海时间](../../acceptance/phase-02/shanghai-1440.png) · [UTC 时间](../../acceptance/phase-02/utc-768.png) · [手机](../../acceptance/phase-02/mobile-390.png) · [桌面错误](../../acceptance/phase-02/invalid-1440.png) · [窄屏错误](../../acceptance/phase-02/invalid-768.png) · [系统](../../acceptance/phase-02/system-1440.png) · [阈值](../../acceptance/phase-02/retrieval-1440.png) · [示例库重建提示](../../acceptance/phase-02/pending-1440.png)

2026-12-16（Asia/Shanghai）用户在对话中确认阶段 02 手动验收通过。上述四类协议测试均使用回环服务。

同日补测本机正式实例。DeepSeek 的两项开关测试最初因请求缺少 `thinking` 失败，按[官方格式](https://api-docs.deepseek.com/zh-cn/guides/thinking_mode/)适配后，后端全量 39 项和 Ruff 通过。16:25（Asia/Shanghai）通过应用调用 `deepseek-flash`，关闭思考的 5 token 自检返回 HTTP 200。已检查密钥加密、回读、导出与应用日志。硅基流动的嵌入和重排服务待本机管理员补充密钥后再实测。

阶段 03 复验实际知识库，04 接入会话鉴权，05 接入重建任务，08 验证真实评分，20 接通主题，25 接通微信时间展示。
