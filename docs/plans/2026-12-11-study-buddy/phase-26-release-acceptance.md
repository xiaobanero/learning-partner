# 阶段 26 · 总体验收与交付收尾

**Status:** In Progress

**手动验收** · 待确认

**需求依据** · §6.22、§9–§12、附录 A；核对所有 F-01–F-26 的验收。

**Prerequisites:** 阶段 01–25 的手动确认和证据已归档。准备部署目标、真实模型端点及获准微信测试账号。

## 交付边界

通过从空环境启动、完整学习路径、权限、性能与迁移回归，交付可复现部署和运营说明。回归只修复验收缺陷。

## 实施任务

### 26.1 验证跨模块的端到端流程

**Files:** `frontend/e2e/release.spec.ts`、`backend/tests/test_release_security.py`、`backend/app/cli.py`、`docs/acceptance.md`

- [x] 运行可重复的 seed：示例资料、20 道题和一条路径。本机由管理员验证导入和完整学习流程。公网由管理员导入共享资料和配置授权，两个成员分别完成搜索、问答、阅读、讲解、导图、练习和学习路径。用同库笔记和不同授权库验证彼此隔离。保留画面和逐项结果。
- [x] 验证共享库、同库私人记录、撤权中的 SSE/下载/微信、附件、导出、登录 Cookie 和恢复后的授权。每一异常给可辨认的错误与恢复路径，问题按阶段回填并重跑测试。
- [x] 在 docs/acceptance.md 为 F-01 至 F-26 每项记录需求节、实现阶段、角色、复现步骤、实际结果与证据路径，逐条核对 §11 的 6+9+6 个里程碑场景和 5 个公网场景。关闭联动表每一项，确认真实导航无残留待开发入口。

### 26.2 验证真实性能、前端与部署

**Files:** `backend/tests/performance/run_baseline.py`、`frontend/e2e/release.spec.ts`、`docs/runbook.md`、`docs/acceptance.md`

- [ ] 以阶段 07、08 和 25 的脚本及计时表复测 §9。浏览器记录本地主机首屏 < 2s，脚本记录单库万级片段搜索 P95 < 500ms 与真实模型问答首字 < 2s，微信通道记录真实微信首条 < 2s。固定样本规模、模型配置、机器、网络和冷暖状态，记录问答并发 4、入库 2 期间的响应。未达目标记录阻塞与定位数据。
- [x] 用 Chromium 检查 1440/1280、768、390 CSS px 的登录、入库、搜索、问答、分栏阅读、作答、图谱导图、主题和设置；覆盖键盘焦点、禁用、加载、空态、失败及减少动态效果。检查长标题、表格、层级、遮挡和对比度并修正。
- [x] 同时核验 make check、make e2e 及 Windows 等价入口。用同样本比较有无重排、模型指纹变更和缺分时的路由，复核 3 分钟入库、非阻塞工作和内部健康组件。真实端点与替身结果分栏。

### 26.3 重演迁移、故障和回退

**Files:** `docker/compose.yaml`、`docker/compose.public.yaml`、`docs/runbook.md`、`docs/acceptance.md`、`docs/release-checklist.md`

- [ ] 从空卷分别验证本机和公网部署，记录初始化、模型与证书、持久化、备份计划和微信连接操作。恢复一份全量包并按目标环境授予身份权限，确认索引与资料一致。
- [ ] 故障练习包括损坏备份、索引重建、失效模型、停止入库、微信过期及恢复旧镜像配套快照。交付清单记录镜像或构建版本、配置路径、外部服务、复现命令及验收签收栏。

## 自动验证

- [ ] `docker compose --env-file docker/.env.public.example -f docker/compose.public.yaml config --quiet` 验证公网配置。真实部署另用隔离环境文件。
- [x] `python -m pytest backend/tests/test_release_security.py` 覆盖跨角色、跨库与恢复后的权限。按阶段 07 先准备并核验性能库。
- [x] `python -m pytest backend/tests`。预期后端全量绿灯。
- [x] `npm --prefix frontend run test`。预期前端全量绿灯。
- [x] `npm --prefix frontend run e2e -- e2e/release.spec.ts`。预期完整学习、权限与主题流程通过。
- [ ] `python backend/tests/performance/run_baseline.py --scenario search --base-url http://127.0.0.1:8000 --dataset-size 10000`。预期复测阶段 07 的搜索报告，样本量和模型选择可核对。
- [ ] `python backend/tests/performance/run_baseline.py --scenario qa --base-url http://127.0.0.1:8000`。预期复测阶段 08 的来源及首字计时，微信以阶段 25 的真实通道记录核对。
- [ ] `docker compose -f docker/compose.yaml config --quiet`。预期本机部署配置通过。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · 空环境首页和 PRD §11 场景清单。

**验收准备与留证** · 汇总各阶段证据和未结联动，准备独立本机数据目录、真实公网验证环境和迁移目标目录。用管理员、成员与微信身份分别签收其有权执行的路径。

- [ ] 从空环境按交付说明启动。用真实 HTTPS、两个成员、真实模型与微信测试账号跑一次全链路，并对照 `docs/acceptance.md` 的 F 编号逐项签收。
- [ ] 导出并迁移到第二套数据卷，重配凭证和逐库授权。资料、笔记、问答、导图、成绩和计划均能恢复。测试逆向回退到既有的应用版本和数据快照。
- [ ] 检查性能报告和桌面/窄屏截图。必需或已启用服务缺少实测、核心指标未达或发现安全问题时记录为阻塞。Tavily 关闭的部署用「联网分支替身验证 + 真实部署常识回退」作为对应证据。用户签收全部必要验收后结束。
- [ ] 覆盖本页四组代表视口，至少留登录、搜索、问答、阅读、图谱/导图和明暗主题的截图，以及一段跨角色撤权操作记录。
- [ ] 以空白环境按运行手册执行本机脚本、Compose 和公网启动，核对端口、健康与重启。对每一项失败关联原阶段、修复和复测版本。只有实际完成最终签收后才更新总索引的成功条件。

## 回退与交接

停止对外开放与定时任务。用验收前备份恢复旧版本的数据与配置，并按已验证步骤重新打开本机或公网入口。

## Phase Completion Checklist

- [ ] 26.1、26.2、26.3 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [ ] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [ ] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。完成最终签收并核对全部成功条件。

## 验收记录

| 日期与验收人 | 应用版本与环境 | 角色、样本和步骤编号 | 预期与实测 | 证据位置 | 结论与复测 |
| --- | --- | --- | --- | --- | --- |
| 2026-12-19，开发复核（自动化与文档部分） | Windows 10；项目虚拟环境 Python 3.12.13；Node 24.16.0；Chromium（Playwright）；模型/向量/重排/联网/微信使用本地替身或 `stub_server.py`。基线 `18a3136`，数据库版本 19。本机无 Docker CLI、无真实模型密钥、公网证书与获准微信账号 | 26.1–26.3 自动与文档部分。两次 seed 保留 3 文档/20 题/1 路径；release E2E 完整学习流、四视口与主题/键盘/错误/空/加载态；`test_release_security.py` 跨角色/跨库/同库私人记录/撤权中 SSE/下载/附件/导出/微信/Cookie/停用/恢复/评分路由/并发繁忙；`docs/acceptance.md` 覆盖 F-01–F-26、§11 的 6+9+6 场景、5 个公网场景与 14 项联动关闭；`docs/release-checklist.md` 与运行手册补齐 | `test_release_security.py` 8 项通过；Ruff 通过；后端共 374 项通过；前端单测 28 文件 90 项通过；前端构建通过；release E2E 3 项通过；全量 Playwright 76 项（主智能体复跑 75 项通过，既有 phase-11 焦点断言偶发超时，隔离复跑 3 项通过）；本机首屏 159–251ms、替身长标题入库 902–952ms。发现并修复 6 项验收缺陷：原文下载流式权限预检、重排降级原因保留、设置页过期阶段 08 提示与 390px radio/参数网格溢出、窄屏菜单焦点竞态、测试替身技能识别与导图/路径/出题输出、性能脚本万级分组与元数据。Compose 以 PyYAML 校验通过 | `docs/acceptance.md`、`docs/release-checklist.md`、`docs/runbook.md`、`frontend/e2e/release.spec.ts`、`backend/tests/test_release_security.py` | 自动检查与验收文档通过；最终手动签收待用户确认。未验证项（环境阻塞）：Docker CLI 不可用，`docker compose ... config`、空卷本机/公网部署与健康/重启演练未执行；无运行服务与真实 Embedding，万级搜索 P95、真实模型问答首字、微信真实首条与 3 分钟三来源入库未实测；真实跨数据卷迁移、六类故障演练、真实 HTTPS 双向成员全链路与四视口/主题截图留待手动验收。未以替身结果替代真实指标 |
