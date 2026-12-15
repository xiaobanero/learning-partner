# 阶段 10 · 首启向导与示例库

**Status:** Not Started

**手动验收** · 待确认

**需求依据** · §6.19、§6.22、§8.18、D26、D32 的演示数据。

**Prerequisites:** 阶段 02–09 的配置、库、账号、导入、搜索和阅读入口。

## 交付边界

交付仅面向管理员的首启流程和可重复管理的示例库。成员登录后看到授权库或等待配置提示。

## 实施任务

### 10.1 提供幂等示例库与引导状态

**Files:** `backend/app/db/migrations/0008_sample_questions.sql`、`backend/app/services/onboarding.py`、`backend/app/api/v1/sample.py`、`backend/app/cli.py`、`backend/app/sample_data/documents`、`backend/app/sample_data/quiz.json`、`backend/tests/test_onboarding.py`

- [ ] 写测试验证模型或建库未完成时的状态、管理员/成员访问差别和重复导入/删除样例。导入 3 篇公开或合成的 Markdown，按样例包中的固定模板和题目结构自动建立 5 道可查询的示例题。新增 PRD §5.2 的 question 表供后续复用。清理只影响专属样例库。
- [ ] 提供 `python -m app.cli seed` 的幂等入口。首启示例默认 5 道题，开发演示 seed 使用扩展样例生成 20 道题。实际作答在阶段 18 接通，阶段 21 增加一条演示学习路径。

### 10.2 交付三步交互与跳过规则

**Files:** `frontend/src/views/OnboardingView.vue`、`frontend/src/router/index.ts`、`frontend/e2e/phase-10.spec.ts`、`frontend/src/views/SettingsView.vue`

- [ ] 第一步分别测试 LLM 与 Embedding，Rerank/Tavily 可跳过。第二步建首库填默认切块参数。第三步导入文件、网页、示例库或稍后操作，完成后设置 `onboarded=true`，阶段 22 前回到可用的库详情，工作台交付后进入首页。
- [ ] 管理员未完成前两步时由路由跳转向导。成员仅进入已授权库或看等待配置说明。提供返回上一步、输入错误、导入中和失败重试状态。
- [ ] 设置中可重开向导、删除示例库。样例主题固定为 RAG 基础、提示词、向量检索。示例库与 seed 使用稳定标识，5 题扩展到 20 题时不重复计数，题目归运行 seed 的管理员。未完成向导时保留登录、重置和管理员恢复入口。

## 自动验证

- [ ] `python -m pytest backend/tests/test_onboarding.py`。预期幂等样例与角色分流通过。
- [ ] `npm --prefix frontend run e2e -- e2e/phase-10.spec.ts`。预期三步及成员等待状态通过。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/onboarding`。

**验收准备与留证** · 用空数据目录测试管理员首启。成员未就绪场景使用已从邀请激活的测试账号，再模拟系统配置未完成；测试不依赖成员自己完成配置。

- [ ] 使用空数据卷打开页面，完成模型测试和建库，导入示例库。重复导入确认不出现副本，校验专属库有 3 份文档和 5 道题记录。删除示例库后自己创建的库仍在。
- [ ] 使用未配置完成环境的成员账号登录。成员看到等待管理员配置提示，无法进入管理员向导。
- [ ] 1440px 和 768px 检查三步骤标签、测试错误、下一步焦点与加载状态。
- [ ] 首两步之间刷新，验证不会重复建库。第三步跳过后能重新打开向导。用专用卷连续执行两次 seed，题总数为 20。阶段 18–19 复验示例题，21 复验路径。

## 回退与交接

关闭自动跳转后保留设置、现有库和任务。通过样例库专用清理入口清除演示数据。

## Phase Completion Checklist

- [ ] 10.1、10.2 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [ ] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [ ] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

**验收记录** · 尚未验收。执行时按[记录格式](study-buddy.md#验收环境与记录)追加，保留失败和复测历史。
