# 阶段 11 · 全局命令面板

**Status:** Not Started

**手动验收** · 待确认

**需求依据** · §6.20、§8.20、D28。

**Prerequisites:** 阶段 03、04、07、09。这些模块提供页面、授权文档与片段。

## 交付边界

交付可键盘操作的统一入口，搜索页面、已授权文档标题和知识片段。

## 实施任务

### 11.1 提供受权聚合搜索

**Files:** `backend/app/services/palette.py`、`backend/app/api/v1/panel.py`、`backend/tests/test_palette.py`

- [ ] 实现 GET `/panel/search`，标题包含匹配最多 6 条、知识片段复用纯向量检索取 5 条。页面结果由前端使用可见路由生成。校验输入长度、访问库和片段权限，服务异常时保留仍可用的结果组。
- [ ] 测试同库私有资料与越权资源不出现、结果限量、停止 Embedding 时页面跳转仍可用，以及全过程零 LLM 调用。

### 11.2 实现面板、快捷键和跳转

**Files:** `frontend/src/components/CommandPalette.vue`、`frontend/src/components/CommandPalette.test.ts`、`frontend/src/components/AppShell.vue`、`frontend/e2e/phase-11.spec.ts`

- [ ] 顶栏、Ctrl+K/Cmd+K 打开面板。300ms 防抖，终止过时请求，按页面/文档/片段分组。↑↓ 选中、Enter 执行、Tab 切组、Esc 关闭和焦点恢复。
- [ ] 按结果类型跳页面、原文并定位或独立搜索带查询。显示加载、无结果及组级失败，导航权限和可搜索内容以当前用户为准。
- [ ] 只显示已开放且当前角色允许的页面，过滤无权命令。输入法组词时不提交，选择后重新校验目标权限。与编辑器快捷键、邀请页和向导的访问限制一并回归。

## 自动验证

- [ ] `python -m pytest backend/tests/test_palette.py`。预期授权、限量和 Embedding 失败降级通过。
- [ ] `npm --prefix frontend run test -- src/components/CommandPalette.test.ts`。预期防抖、键盘与焦点用例通过。
- [ ] `npm --prefix frontend run e2e -- e2e/phase-11.spec.ts`。预期跨页打开和结果定位通过。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · 顶栏 Ctrl+K。

**验收准备与留证** · 使用三个不同查询分别命中一个页面、一个授权标题、一个原文片段。另备查无结果的查询及其他成员的私人标题。

- [ ] 以成员账号 Ctrl+K 打开并仅用键盘打开页面、文档和片段各一次。关闭后回到打开前的焦点。
- [ ] 用其他成员专有标题搜索，面板不显示。关闭 Embedding 后仍能用面板跳页面。
- [ ] 连续输入两个不同查询并让第一次响应晚到，确认列表只显示后一次的结果，关闭面板后不被迟到的结果重新打开。
- [ ] 1440px、768px 检查输入焦点、分组、选中行和错误状态。
- [ ] 面板打开期间撤销库授权，旧结果不能继续打开。运行 M1 串联冒烟，从邀请到导入、搜索、提问及引用定位，按索引分别登记已通过项和待阶段 15 补验的讲解。

## 回退与交接

禁用全局快捷键和面板入口，独立搜索、导航及阅读继续可用。

## Phase Completion Checklist

- [ ] 11.1、11.2 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [ ] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [ ] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

**验收记录** · 尚未验收。执行时按[记录格式](study-buddy.md#验收环境与记录)追加，保留失败和复测历史。
