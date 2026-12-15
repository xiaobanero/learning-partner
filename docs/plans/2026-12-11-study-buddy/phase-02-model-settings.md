# 阶段 02 · 模型与系统设置

**Status:** Not Started

**手动验收** · 待确认

**需求依据** · §5.3、§6.12、§8.15、§9、D13。

**Prerequisites:** 阶段 01。自动测试可使用本地提供者替身。

## 交付边界

交付可热更新的 LLM、Embedding、Rerank、Tavily 与时区配置，自检结果可供其他模块直接使用。

## 实施任务

### 02.1 持久化与模型服务接口

**Files:** `backend/app/core/timezone.py`、`backend/app/services/model_clients.py`、`backend/app/services/settings.py`、`backend/app/db/migrations/0002_settings.sql`、`backend/app/api/v1/settings.py`、`backend/tests/test_settings.py`

- [ ] 以配置缺失、掩码回读、错误凭证、超时、维度变化、服务热切换作为失败用例。定义 `get_model_snapshot()` 供长任务固定生效配置，配置密钥用 Fernet 加密并从日志剔除。UTC 入库，浏览器当地时间展示，导出与微信按设置时区输出。
- [ ] 实现 GET/PUT `/api/v1/settings` 与四类 `/test/{service}`。LLM 测试少量生成，Embedding 测探测维度，Rerank 测返回分数契约，Tavily 仅发搜索词且缺密钥为关闭。启用已被现有库使用的 Embedding 新配置时记重建要求，原索引仍使用对应模型。
- [ ] 补全 §6.12 检索高级和系统参数。默认阈值 0.30，接受 0.10–0.90，验证切块长度大于重叠、RRF k、BM25 开关、IANA 时区、语言、日志级别与上传上限。验证失败不得部分生效。LLM 默认超时 60 秒，瞬时失败最多重试 3 次且指数退避，已发正文不得自动重放。导出 settings.json 仅用非敏感字段白名单。

### 02.2 接通设置页的状态和反馈

**Files:** `frontend/src/views/SettingsView.vue`、`frontend/src/components/ModelSettingsForm.vue`、`frontend/src/components/ModelSettingsForm.test.ts`、`frontend/src/api/settings.ts`、`frontend/e2e/phase-02.spec.ts`

- [ ] 实现四组服务表单、连通测试、成功时间、行内错误、测试中和已保存状态。保留未改动的密钥，清除需要独立操作。管理员是配置入口的唯一角色，功能待交付时延续占位状态。
- [ ] 按 §8.15 排列表单。自检结果带 UTC 时间戳，按浏览器时区渲染，供本阶段独立验收。索引重建入口在阶段 05 接通，当前用测试库样例验证提示，真实空环境不显示虚构库。公网认证完成后在阶段 04 回归本模块的管理员权限。
- [ ] 按 §6.12 实测 5 token 生成、单句维度、两句重排及可选联网。检索和系统页展示实际生效值。阶段 03 出现已用模型后，换模型或维度须明确勾选重建确认，阶段 05 接通立即重建。阶段 08 接入评分验证结果。

## 自动验证

- [ ] `python -m pytest backend/tests/test_settings.py`。预期加密、热更新、维度和四类探测用例通过。
- [ ] `npm --prefix frontend run test -- src/components/ModelSettingsForm.test.ts`。预期测试、失败和掩码状态通过。
- [ ] `npm --prefix frontend run e2e -- e2e/phase-02.spec.ts`。预期设置保存、刷新和检测流程通过。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/settings`。

**验收准备与留证** · 在独立环境配置可控的四类测试端点。令一次自检固定为 UTC 09:30，对比上海与 UTC 两种展示，比较 17:30 与 09:30。

- [ ] 进入 `/settings` 输入测试模型，分别测试 LLM、Embedding、Rerank 和 Tavily。用一个无效地址验证行内失败，再换回可用地址。
- [ ] 保存后刷新，密钥仍显示掩码。清除 Tavily 密钥后显示联网关闭。用同一笔自检记录切换浏览器的两个模拟时区，核对展示改变而 UTC 时间戳一致。
- [ ] 在 1440px 和 768px 查看长 Base URL、密钥掩码、禁用及失败提示。
- [ ] 将阈值依次设为 0.09、0.30、0.91，只有 0.30 可保存。固定浏览器时区再改系统时区，核对导出时间和时区标识，页面本地时刻不变。检查配置包、日志与网络回读均无测试密钥。

## 回退与交接

恢复上一份非密钥配置和原模型版本，重启可重新加载。密钥由管理员重新录入。

## Phase Completion Checklist

- [ ] 02.1、02.2 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [ ] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [ ] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

**验收记录** · 尚未验收。执行时按[记录格式](study-buddy.md#验收环境与记录)追加，保留失败和复测历史。
