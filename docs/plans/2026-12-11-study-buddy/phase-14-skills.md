# 阶段 14 · LangGraph 技能管理

**Status:** Done

**Completion:** √

**手动验收** · 通过（2026-12-17 用户确认）

**需求依据** · §6.10、§8.14、附录 B、D7。

**Prerequisites:** 阶段 02、04、05。

## 交付边界

交付提示词技能目录、可控工作流装配和管理员管理页。讲解、导图、出题和规划随后复用。

## 实施任务

### 14.1 实现技能加载、选择与安全导入

**Files:** `backend/app/skills/loader.py`、`backend/app/skills/builtin/quiz/SKILL.md`、`backend/app/skills/builtin/explain/SKILL.md`、`backend/app/skills/builtin/pathplan/SKILL.md`、`backend/app/skills/builtin/mindmap/SKILL.md`、`backend/app/db/migrations/0011_skills.sql`、`backend/tests/test_skills.py`

- [x] 按 §6.10 校验 frontmatter 的 id、name、version、description、when_to_use、output_format，JSON 技能预先验证 Schema。ZIP 预检目录、真实解压大小、重复文件、路径与链接。仅加载提示词、模板和受支持静态资产，assets 上限 5MB。
- [x] 同 ID 的启用导入版覆盖内置，禁用或删除时恢复内置。通过预检后再发布资源和生效记录，任何一步失败继续使用旧版本。版本在任务启动时固定，生效状态持久化并热加载。测试不合法 ZIP、错误格式、覆盖/撤回、运行中切版本与技能无法访问宿主代码或未授权资料。
- [x] 启动扫描四个内置技能与导入目录，坏包单独标红，合法版本仍可用。校验 semver 与输出契约，拒绝可执行脚本和越权上下文。启停后清缓存，记录实际生效版本、调用次数和末次时间，试运行不写学习数据。

### 14.2 提供试运行和管理页

**Files:** `backend/app/agents/skill_workflow.py`、`backend/app/api/v1/skills.py`、`frontend/src/views/SkillsView.vue`、`frontend/src/components/SkillCard.vue`、`frontend/e2e/phase-14.spec.ts`

- [x] 用 LangGraph 固定输入校验、受权上下文、提示词与输出校验的边界。试运行以样例输入输出，失败显示原因并保留原生效技能。管理页展示来源、覆盖预检、启停、版本、使用次数、详情、编辑与另存导入版。
- [x] 验证管理员可导入和试运行。成员只能用已启用且授权的业务入口，不能改变技能配置。

## 自动验证

- [x] `python -m pytest backend/tests/test_skills.py`。预期技能校验、覆盖、热加载及管理权限通过。
- [x] `npm --prefix frontend run e2e -- e2e/phase-14.spec.ts`。预期导入预检、试运行、启停和恢复内置通过。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/skills`。

**验收准备与留证** · 准备一个可覆盖内置技能的文本 ZIP 和一个无效包。记录导入前后生效 ID、版本、试运行结果和恢复内置时的界面状态。

- [x] 导入一个覆盖 `builtin.explain` 的样例 ZIP，试运行看到导入提示词带来的格式变化。禁用导入版后恢复内置，页面徽标正确。
- [x] 再上传结构无效的 ZIP 或缺字段的技能。页面解释失败原因，当前生效技能仍可试运行。
- [x] 1440px 及 768px 核对来源徽标、覆盖确认、代码块预览、错误与试运行结果。
- [x] 重启后复查覆盖关系，成员无法导入、编辑或试运行。对同一任务中途切换版本，核对旧任务仍用旧版。阶段 15、17、18、21 分别核验四种真实业务输出。

## 回退与交接

停用或移除导入版，恢复到内置技能或上一生效版本。已有业务结果的技能版本标记原样保留。

## Phase Completion Checklist

- [x] 14.1、14.2 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [x] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [x] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

## 验收记录

| 日期与验收人 | 应用版本与环境 | 角色、样本和步骤编号 | 预期与实测 | 证据位置 | 结论与复测 |
| --- | --- | --- | --- | --- | --- |
| 2026-12-17 21:40 +08，开发复核 | Windows 10；项目虚拟环境 Python 3.12；Node 20；Playwright 使用本地替身模型。基线 `8f504c7`。开工前正式库快照在系统临时目录 `study-buddy-phase13-snapshot-20261217-before14`。迁移 0011 先在临时 schema 10 库验证，重启本机应用后正式库为 schema 11 | 14.1、14.2 自动测试，并在本机 `/skills` 看内置技能、详情和试运行。本地管理员，知识库「计算机八股文」 | 技能测试 22 项通过。后端共 201 项通过，Ruff 通过，前端单测 45 项通过，Playwright 32 项通过。页面列出四个内置技能。详情以文本显示 frontmatter。试运行返回讲解提示词和样例「事件循环」，使用次数仍为 0，未写入文档或笔记。原有 3 份文档和「c语言」文件夹仍在。LangGraph 依赖带入 httpx2 后，测试夹具在替换同名会话 Cookie 前先清掉旧值。成员命令面板不显示技能管理 | 本机命令输出和浏览器页面 | 自动检查通过。覆盖 `builtin.explain` 的样例 ZIP、无效包、1440/768、重启保持和成员不能导入、编辑、试运行留待手动验收。讲解、导图、出题和路径规划的真实输出留到阶段 15、17、18、21 |
| 2026-12-17 21:46 +08，用户确认 | 用户已完成的本机技能管理验收 | 手动验收全部步骤 | 用户确认导入覆盖、无效包、窄屏、重启保持和成员限制符合预期 | 用户口头签收 | 通过。四种技能的真实业务输出留到阶段 15、17、18、21 |
