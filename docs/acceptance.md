# 学习搭子 · 阶段 26 总体验收记录

## 最新复核 · 2026-12-19

复核对象为 `c4728d8` 加本次工作区修复。原阶段 26 记录保留在下方，原记录中的测试数与 Docker 可用性只代表当时的环境。最终签收仍需人工确认。

[离线点选表](manual-acceptance.html) · [手动测试步骤](manual-acceptance.md) · [合成资料及异常样例](manual-samples.zip)

| 范围 | 本轮证据 |
| --- | --- |
| 后端 | Ruff 通过。最终全量 pytest 为 379 项通过，12 条警告，用时 251.97 秒。复跑命令为 `python -m pytest backend/tests -q --tb=short --show-capture=no --disable-warnings -o faulthandler_timeout=60`。 |
| 浏览器 | Node 20.20.2，Vitest 28 个文件共 90 项通过。vue-tsc 与 Vite 构建通过，Chromium 全套 77 项通过。构建仍有大体积前端资源提示。 |
| 入库与问答 | 区分向量与对话服务的地址、模型和测试密钥。知识图谱通过对话模型按结构化提示抽取，未配置或出错时保留向量。界面使用内置正负样本执行向量与重排校准，验证后走资料问答。RRF 和 Top N 遵循保存值。外部模型及搜索使用替身。 |
| 手动材料 | 浏览器核验 50 个用例的本地保存、筛选、记录下载、清空、1440 和 390 像素宽度。空目录实测首页显示工作台，点击「首启向导」进入引导页，缺少向量模型时点击校准给出提示。14 个合成文件中，按实际 MIME 类型将 9 份首批正常资料通过上传接口分别写入两个临时库，使用本地模型替身，8 + 1 份全部完成索引。无文本层 PDF 给出暂不支持 OCR 的预期提示。 |
| 本机部署 | WSL StudyBuddy 的 Docker 29.1.3、Compose 2.40.3。两套配置通过 config --quiet。直接跨盘构建遇到 npm 网络超时，独立构建目录首次 pip 下载超时。增加 pip 缓存和超时重试后，用相同构建源在 WSL 临时目录构建成功。本机 Compose 使用独立项目、空命名卷、回环 18827 端口与关闭自动重启的覆盖配置。健康检查通过，空卷确认后执行 seed，强制重建容器后仍有 3 文档、20 题、1 路径。验收镜像 ID 为 `sha256:a167183a84e6a58bbebb9776c1b75c8084e435094baff06246740cba8d99b126`，临时容器、镜像及卷已回收。 |
| 备份与迁移 | 独立临时目录分别作为源与目标，走应用接口。连续执行两次 seed，立即备份并下载，ZIP 完整性检查通过且无 .secret。预检后新建导入，返回 verified 并提示重新配置凭证。目标重开后 1 库、3 文档、20 题、1 路径与源相同。另有 14 项备份调度测试通过，包含清理期间关闭服务后副本仍可下载。 |

**本轮排除的问题**

- 图谱重命名按带作用域的完整节点 ID 检查冲突。避免同名覆盖，保留确认合并途径。
- 修复初次路由跳转抢键盘焦点、等待提示重复和新建会话失败时提交状态错误。搜索结果新增单份资料提问入口，跳转时不自动发送。
- 检索时复用同一授权范围内的文档频率，避免逐结果重复遍历。未校准的相关度不得冒充有效命中。自定义校准要求拟合与验证两组都覆盖正负例。
- 已验证的备份在轮换期间停服时保留。完成状态等清理结束再对外显示。浏览器文件夹移动用例等待保存和刷新完成，微信去重用例等待批次游标入库并确保关闭模拟轮询。
- 测试中曾出现资源繁忙下基准脚本服务启动超时。原时间限制下单测复跑通过。测试使用临时目录，未写入用户正式业务库。

**仍待外部验收**

在真实环境核对模型输出、费用与性能，真实站点 HTTPS 邀请、逐库授权和撤权，微信扫码、消息时延及过期，生产规模备份恢复和跨机器账号归属。详见手动清单 E–H。保留失败或受阻状态，勿用本机替身结果签收。

---

## 原阶段 26 记录

**日期** · 2026-12-19（自动化部分；最终手动签收待用户确认）

**版本** · 基线提交 `18a3136` + 阶段 26 改动；后端/前端版本 `0.1.0`；数据库版本 `19`（迁移 `0001`–`0019`）

**执行环境** · Windows 10；项目虚拟环境 Python 3.12.13；Node 24.16.0；npm 11.15.0；Chromium（Playwright 1.66.0）。自动化模型、向量、重排、联网与微信通道使用本地替身或 `backend/tests/stub_server.py`；**本机没有 Docker CLI**，也没有真实模型密钥、真实公网域名/证书与获准微信测试账号。真实环境项目在本文中明确列为「待手动验收」，不以替身结果代替。

**需求依据** · `学习搭子-项目需求文档.md` §6.22、§9–§12、附录 A；F-01–F-26；计划索引联动表。

## 1. 自动验证结果

| 命令 | 结果 | 说明 |
| --- | --- | --- |
| `./.venv/Scripts/python.exe -m pytest backend/tests/test_release_security.py` | 8 passed | 覆盖跨角色、跨库、同库私人记录、撤权中的 SSE/原文下载/附件/导出、微信记录、登录 Cookie、停用与恢复、重排/向量/模型指纹/缺分路由、并发繁忙提示、可重复 seed |
| `./.venv/Scripts/python.exe -m ruff check backend` | 通过（All checks passed） | 含新增与修改的后端文件 |
| `./.venv/Scripts/python.exe -m pytest backend/tests` | 374 passed | 后端全量回归（最终顺序复跑） |
| `npm --prefix frontend run test` | 28 文件 / 90 tests passed | 前端单测 |
| `npm --prefix frontend run build` | 通过（Vue 类型检查 + Vite 构建） | 生成 `backend/app/static/` |
| `PATH="$PWD/.venv/Scripts:$PATH" npm --prefix frontend run e2e -- e2e/release.spec.ts` | 3 passed | 总体验收 E2E：seed 全流程、主题/键盘/四视口、错误/禁用/空/加载态、公网登录响应式与错误恢复 |
| `PATH="$PWD/.venv/Scripts:$PATH" npm --prefix frontend run e2e` | 75 passed，1 个已知阶段 11 并发焦点抖动（隔离复跑 3 passed） | 76 个 E2E：已有 25 个阶段 + 阶段 26 |
| `docker compose --env-file docker/.env.public.example -f docker/compose.public.yaml config --quiet` | **未执行（阻塞于环境）** | 本机 `docker: command not found`；以 Python PyYAML 校验替代：本地/公网 Compose 结构、端口、卷、环境键与 Caddy/Caddyfile 均通过，未解析到未声明变量 |
| `docker compose -f docker/compose.yaml config --quiet` | **未执行（阻塞于环境）** | 同上；真实空卷启动待手动验收 |
| `./.venv/Scripts/python.exe backend/tests/performance/run_baseline.py --scenario search --base-url http://127.0.0.1:8000 --dataset-size 10000` | **未执行（待真实环境）** | 本机无运行中的 8000 服务、无真实 Embedding；脚本替身冒烟与单位验证通过，真实万级 P95 待手动验收 |
| `./.venv/Scripts/python.exe backend/tests/performance/run_baseline.py --scenario qa --base-url http://127.0.0.1:8000` | **未执行（待真实环境）** | 同上；真实模型首字 <2s 与微信真实通道 <2s 待手动验收；`budget_evaluated: false` 只记录替身时序 |
| Windows 等价入口：`make check` = ruff + pytest + vitest；`make e2e` = Playwright | 等价命令已逐项执行 | 本机无 Make，按索引「Windows 无 Make 时使用表中等价命令」执行上述命令 |

### 1.1 最终复跑记录

- 后端全量：`374 passed`（最终顺序复跑日期 2026-12-19；首次全量与前端单测并行执行时 `test_backup_scheduler.py::test_new_backup_integrity_failure_keeps_previous_restorable_copy` 出现 1 次时序失败，隔离复跑通过，随后两次顺序全量通过；失败历史保留于本节）。
- 前端构建：通过；前端单测 `28 files / 90 tests passed`（最终复跑）。
- Ruff：`All checks passed`（最终复跑）。
- 总体验收 E2E（`e2e/release.spec.ts`）：`3 passed`；本机首屏 `159–251ms`，本机替身入库 `902–952ms`（多次运行范围，阈值断言 <2s / <180s）。
- 全量 Playwright：`75 passed`，仅 `e2e/phase-11.spec.ts:46` 命令面板键盘焦点断言在并发负载下超时；该文件隔离复跑 `3 passed`，确认属于已知阶段 11 并发时序抖动。前一轮全量还出现 `e2e/phase-01.spec.ts:21` 窄屏菜单焦点竞态，已修复 AppShell 过期焦点回调（见 §2）后复跑消失。

### 1.2 本次实测（替身/本机）与待真实环境复测

| 指标 | 本次自动化/替身结果 | 真实环境状态 |
| --- | --- | --- |
| 本机首屏（浏览器导航到工作台可交互） | release E2E 实测 `159–251ms`（阈值断言 <2000ms，三次运行） | 本机替身环境通过；真实部署与网络待手动复核 |
| 单库万级片段搜索 P95 < 500ms | 脚本 `prepare-search` 现按验收规模每文档 100 块分组（10000 块 ≈ 100 文档），输出库 ID、模型、维度、文档数与片段数；自动化仅用替身数据集 2 验证脚本（`embedding_mode: stub`，samples 20） | **待手动验收**：需真实 Embedding，按 `prepare-search → search --dataset-size 10000` 复测并留报告 |
| 真实模型问答首字 < 2s | 脚本 `qa` 记录 connect/prefix/first_body 与路由，`budget_evaluated: false`；替身仅验证时序采集 | **待手动验收**：需配置真实 LLM/Embedding/Rerank 后按同一命令复测 |
| 微信首条 < 2s | 自动化验证状态机、分段顺序、去重与撤权；无真实微信可见时延 | **待手动验收**：需获准微信测试账号，按阶段 25 记录首条与发送确认 |
| 入库 3 分钟固定样本 | release E2E 本机替身长标题 TXT 入库实测 `902–952ms`（阈值断言 <180000ms）；`test_ingestion.py` 覆盖解析/切块/索引与并发上限 | 真实模型/PDF/网页三来源 3 分钟计时 **待手动验收** |
| 问答并发 4、入库 2 | `test_ingestion.py::test_parse_concurrency_is_two_and_a_library_is_serial` 覆盖解析并发 2 与单库串行；`test_release_security.py::test_qa_busy_limit_returns_recognizable_error_and_recovers` 覆盖单库生成满 4 后返回 429 可辨认繁忙提示并可恢复 | 真实负载下响应与排队 **待手动验收** |
| 内部健康组件 | `test_foundation.py` / `test_ingestion.py` / 阶段 26 权限测试核对：管理员健康含 `db/vdb/graph`，成员与匿名公网响应 `data: {}`，数据库不可用 503 | 真实部署经 Caddy 的响应 **待手动验收** |

## 2. 本次发现并修复的验收缺陷

| 发现位置 | 缺陷 | 修复 | 复测 |
| --- | --- | --- | --- |
| `backend/app/api/v1/docs.py` 原文下载 | 流式端点在开始响应后才校验权限，撤权后请求触发「已发送响应头后抛异常」，无法返回可辨认错误 | 返回 `StreamingResponse` 前先校验可见性；流中撤权停止发送并安静结束 | `test_release_security.py::test_revocation_blocks_download_attachment_export_and_restore_recovers` 通过；阶段 05 下载回归通过 |
| `backend/app/rag/qa.py` 评分降级 | 配置了重排但服务异常/缺分时，命中分支丢弃降级原因；缺分与正常完成未区分 | 命中时保留降级原因；重排响应无有效分数记录「重排响应缺少有效相关度分数，改用已校准的向量分」；异常保留「重排服务异常…」 | `test_release_security.py::test_rerank_absent_fingerprint_change_and_missing_score_routing` 与 `test_qa_stream.py` 通过 |
| `frontend/src/views/SettingsView.vue` | 检索页仍显示阶段 02 遗留文案「评分验证将在阶段 08 开放」，真实导航存在过期占位提示 | 接入 `GET /api/v1/qa/calibration`，显示向量/重排评分验证状态与失效原因 | `frontend/e2e/release.spec.ts` 断言无「阶段 08」且显示「评分验证」；SettingsView 回归通过 |
| `frontend/src/views/SettingsView.vue` 样式 | 390px 下 `.settings input:not([type=checkbox])` 命中原生 radio，宽度 100% 将主题选项挤出版面；LLM 参数网格 ID 选择器未被媒体查询覆盖，造成横向溢出 | 文本输入选择器同时排除 `type=radio`；补强窄屏下 `#llm .params` 两列规则 | release E2E 四视口无横向溢出检查通过 |
| `frontend/src/components/AppShell.vue` 窄屏菜单 | 全量并发压力下打开菜单后立即 Esc，较早的打开回调仍聚焦已隐藏的关闭按钮，导致焦点未回到「打开导航」 | `toggleMenu` 在 `nextTick` 后核对当前菜单状态与请求一致才聚焦，丢弃过期回调 | `phase-01.spec.ts` 隔离通过；全量复跑无该失败 |
| `backend/tests/stub_server.py`（测试替身） | 技能提示识别扫描全部消息文本，已入库资料的章节名可能误触发讲解模板，导致路径生成返回非 JSON | 技能识别只看系统提示；显式支持导图/路径规划/出题 JSON 输出 | 多轮 E2E 路径、导图生成通过 |
| `backend/tests/performance/run_baseline.py` | 10000 片段验收会逐个上传 10000 个单块文档；缺少库/模型元数据输出 | 验收规模按每文档 100 块分组（约 100 文档），输出 `library_id` / `embedding_model` / `embedding_dimension` / `documents`；小规模冒烟保持 1 文档 1 块 | `test_search.py::test_baseline_script_groups_acceptance_chunks_into_reasonable_documents`、`test_baseline_script_prepares_and_searches_two_documents` 与 QA 基线测试通过 |

## 3. F-01 至 F-26 验收对照

说明：以下「实际结果」记录阶段已归档的验收结论（阶段 01–25 索引均为 Done 且用户确认）与阶段 26 自动复跑覆盖；真实外部环境（真实模型、公网证书、微信账号、Docker 空卷、万级真实性能）的最终签收见 §8 与手动验收清单。证据路径中的阶段文件均位于 `docs/plans/2026-12-11-study-buddy/`，自动化文件位于 `backend/tests/` 与 `frontend/e2e/`。

| F 编号 | 需求节 | 实现阶段 | 角色 | 复现步骤 | 实际结果 | 证据路径 |
| --- | --- | --- | --- | --- | --- | --- |
| F-01 | §6.1、§8.3 | 阶段 03 | 管理员、成员 | `/libraries` 新建、改名、删除确认并切换库；核对空库统计、独立目录和删除后旧链接失效 | 阶段 03 通过；库隔离与删除回归通过；release E2E 在 4 视口打开库列表/详情 | `phase-03-knowledge-bases.md#验收记录`、`test_libraries.py`、`phase-03.spec.ts`、`release.spec.ts` |
| F-02 | §6.2、§8.4 | 阶段 05 | 管理员 | 上传 PDF/MD/TXT/网页链接，查看解析→切块→向量化→索引状态；坏 PDF 提示 OCR；失败重试 | 阶段 05 通过；`test_ingestion.py` 通过；release E2E 上传长标题文档至已索引/部分就绪并打开原文 | `phase-05-ingestion.md#验收记录`、`test_ingestion.py`、`phase-05.spec.ts`、`release.spec.ts` |
| F-03 | §6.1 | 阶段 06 | 管理员、成员 | `/notes` 编辑/分栏/预览、自动保存、冲突重载、手动入库、导出与图片附件；成员同库隔离 | 阶段 06 通过；`test_notes.py` 与 release E2E 保存讲解为笔记并入库通过 | `phase-06-notes.md#验收记录`、`test_notes.py`、`phase-06.spec.ts`、`release.spec.ts` |
| F-04 | §6.3 | 阶段 07 | 管理员、成员 | `/search` 搜索关键词查看高亮片段、相似度与定位原文；按类型过滤空态与请求失败提示 | 阶段 07 通过（真实万级 P95 待补证）；release E2E 高亮/空态/错误态通过；真实 10000 P95 待手动 | `phase-07-search.md#验收记录`、`test_search.py`、`phase-07.spec.ts`、`release.spec.ts` |
| F-05 | §6.4、附录 A、§9 | 阶段 08 | 管理员、成员 | `/qa` 提问检查 A/B/C 前缀逐字一致、流式中断/停止、刷新保留、导出；比较有无重排/指纹变化/缺分路由 | 阶段 08 通过；`test_qa.py`、`test_qa_stream.py`、`test_release_security.py` 路由与撤权通过；真实模型/HTTPS 逐段待手动 | `phase-08-knowledge-qa.md#验收记录`、`test_qa.py`、`test_qa_stream.py`、`test_release_security.py`、`phase-08.spec.ts` |
| F-06 | §6.12、§8.15 | 阶段 02 | 管理员 | `/settings` 测试并保存四类服务，核对掩码保留、阈值范围、时区导出与评分验证状态 | 阶段 02 通过；设置回归与构建通过；评分验证状态已接入真实校准接口 | `phase-02-model-settings.md#验收记录`、`test_settings.py`、`ModelSettingsForm.test.ts`、`phase-02.spec.ts` |
| F-07 | §10、§9 | 阶段 01、04、26 | 部署者、管理员 | 本机 `docker compose -f docker/compose.yaml up`，公网 `compose.public.yaml` 仅发布 Caddy 443/80；核对健康与持久化 | 阶段 01/04 通过；Compose 结构以 PyYAML 校验通过；**本机 Docker CLI 不可用，空卷 Compose 重演待手动** | `phase-01-foundation.md#验收记录`、`phase-04-access-control.md#验收记录`、`docker/compose.yaml`、`docker/compose.public.yaml` |
| F-08 | §6.6、§8.8 | 阶段 16 | 管理员、成员 | `/graph` 力导向图、类型/度数/关键词过滤、节点证据、管理员编辑确认/撤销重做/重抽取/导出 | 阶段 16 通过；编辑回放与撤权回归通过；release E2E 图谱页与空态通过 | `phase-16-knowledge-graph.md#验收记录`、`test_graph.py`、`test_graph_edits.py`、`phase-16.spec.ts`、`release.spec.ts` |
| F-09 | §6.7、§8.9 | 阶段 17 | 管理员、成员 | `/mindmap` 单/多文件生成 LR 树、查看来源、导出 PNG/SVG/JSON/MD、改名回写确认与导入 JSON | 阶段 17 通过；release E2E 真实接口生成并保存导图/文字大纲通过；回写与隔离测试通过 | `phase-17-mind-maps.md#验收记录`、`test_mindmap.py`、`phase-17.spec.ts`、`release.spec.ts` |
| F-10 | §6.8 | 阶段 18 | 管理员、成员 | `/quiz` 配置题型生成试卷，客观题交卷判分、简答批改/待评、导出 MD/HTML/PDF、多库来源撤权 | 阶段 18 通过；`test_quiz.py`/`test_grading.py` 通过；release E2E 示例题组卷交卷出分通过 | `phase-18-quiz.md#验收记录`、`test_quiz.py`、`test_grading.py`、`phase-18.spec.ts`、`release.spec.ts` |
| F-11 | §6.8 | 阶段 19 | 管理员、成员 | `/question-bank` 维护/筛选/导入导出；`/wrongbook` 错题统计、重练、连对 2 次掌握与剔除 | 阶段 19 通过；题库与错题隔离/掌握测试通过；release E2E 题库与错题本页可打开 | `phase-19-question-bank.md#验收记录`、`test_question_bank.py`、`test_wrongbook.py`、`phase-19.spec.ts`、`release.spec.ts` |
| F-12 | §6.5 | 阶段 15 | 管理员、成员 | `/explain` 整篇/片段/选区讲解，检查五段标题、难度切换、保存笔记、追问跳转与撤权中断 | 阶段 15 通过；release E2E 选区与整篇讲解五段式并保存笔记通过；中途撤权回归通过 | `phase-15-deep-explanation.md#验收记录`、`test_explain.py`、`phase-15.spec.ts`、`release.spec.ts` |
| F-13 | §6.10、§8.14 | 阶段 14 | 管理员 | `/skills` 查看内置/导入状态、导入覆盖 zip、启停与试运行；出题/讲解/导图/路径记录实际技能版本 | 阶段 14 通过；`test_skills.py` 与导入覆盖回归通过 | `phase-14-skills.md#验收记录`、`test_skills.py`、`phase-14.spec.ts` |
| F-14 | §6.9、§8.13 | 阶段 21 | 管理员、成员 | `/paths` 生成含阅读/练习/复习任务并打卡、延期、重排、导出；`seed` 幂等生成 20 题与一条路径 | 阶段 21 通过；release E2E 生成→打卡通过；`test_release_security.py` 两次 seed 断言 20 题与一条路径；撤权隐藏/恢复通过 | `phase-21-learning-paths.md#验收记录`、`test_paths.py`、`phase-21.spec.ts`、`test_release_security.py`、`release.spec.ts` |
| F-15 | §6.11、§8.16 | 阶段 25 | 管理员、绑定成员、未授权微信 | `/wechat` 扫码连接状态/过期重扫、白名单绑定、分段问答与 # 指令、微信记录/导出与撤权恢复 | 阶段 25 通过（模拟通道）；撤权与恢复权限测试通过；**真实扫码、真实首条 <2s 与真实 -14 待手动验收** | `phase-25-wechat.md#验收记录`、`test_wechat_connection.py`、`test_wechat_dispatcher.py`、`test_release_security.py`、`phase-25.spec.ts` |
| F-16 | §6.13 | 阶段 23 | 管理员 | `/settings/data` 全量/按库导出 zip 与清单校验；目标环境预检/导入/冲突/账号归属/逐库授权/索引重建 | 阶段 23 通过；导出一致性、排除敏感项、导入权限与崩溃恢复测试通过；**真实跨卷迁移待手动验收** | `phase-23-data-migration.md#验收记录`、`test_backup_export.py`、`test_backup_restore.py`、`phase-23.spec.ts` |
| F-17 | §8.1、§6.22 | 阶段 22 | 管理员、成员 | `/` 工作台按当前库/身份展示今日任务、统计、最近入库、待复习与功能状态；成员不返回服务详情 | 阶段 22 通过；`test_dashboard.py` 与 release E2E 工作台/加载/错误态通过 | `phase-22-dashboard.md#验收记录`、`test_dashboard.py`、`phase-22.spec.ts`、`release.spec.ts` |
| F-18 | §6.14 | 阶段 24 | 管理员 | `/settings/data` 自动备份时间/时区/目录/保留份数、立即备份、输入 RESTORE 恢复与恢复前副本、失败徽标 | 阶段 24 通过；调度/留存/空间/恢复确认回归通过；**真实定时包恢复待手动验收** | `phase-24-scheduled-backups.md#验收记录`、`test_backup_scheduler.py`、`phase-24.spec.ts` |
| F-19 | §6.15、§8.17 | 阶段 09 | 管理员、成员 | `/reader/:id` 左右 55/45 分栏、键盘调整、768 Tab、选区提问/笔记/讲解/复制、收藏、下载原件与撤权中断 | 阶段 09 通过并由阶段 15 补齐讲解联动；release E2E 分区比例/选区讲解/收藏通过；下载撤权 precheck 修复通过 | `phase-09-reader.md#验收记录`、`test_reader.py`、`phase-09.spec.ts`、`test_release_security.py`、`release.spec.ts` |
| F-20 | §6.20、§8.20 | 阶段 11 | 管理员、成员 | 任意页面 Ctrl+K 打开命令面板，键盘切换页面/文档标题/片段并在当前授权范围执行 | 阶段 11 通过；`test_palette.py` 与 `phase-11.spec.ts` 通过（已知偶发焦点超时，隔离复跑通过） | `phase-11-command-palette.md#验收记录`、`test_palette.py`、`phase-11.spec.ts` |
| F-21 | §6.19、§8.18 | 阶段 10 | 管理员、成员 | 空环境管理员访问 `/` 显示工作台，点击「首启向导」进入三步向导；成员等待提示；导入/删除示例库；seed 幂等 20 题与一条路径 | 阶段 10 通过；release E2E 两次 seed 后示例库 3 文档/20 题/1 路径；向导回归通过 | `phase-10-onboarding.md#验收记录`、`test_onboarding.py`、`phase-10.spec.ts`、`test_release_security.py`、`release.spec.ts` |
| F-22 | §6.21、§8.19 | 阶段 04 | 管理员、成员、未登录 | 公网 HTTPS 邀请/激活/登录 Cookie 属性；逐库授权、撤权与恢复；同库私人记录隔离；停用注销会话与微信绑定 | 阶段 04 通过；`test_auth.py`/`test_access.py`/`test_release_security.py`/`phase-04.spec.ts` 覆盖；真实域名证书待手动 | `phase-04-access-control.md#验收记录`、`test_auth.py`、`test_access.py`、`test_release_security.py`、`phase-04.spec.ts` |
| F-23 | §6.18 | 阶段 13 | 管理员、成员 | 删除文档立即移出检索，回收站查看/还原/彻底删除；清理避让导出与备份 | 阶段 13 通过；`test_recycle.py`/`test_document_lifecycle.py` 通过 | `phase-13-document-lifecycle.md#验收记录`、`test_recycle.py`、`test_document_lifecycle.py`、`phase-13.spec.ts` |
| F-24 | §6.16 | 阶段 12 | 管理员、成员 | 多层文件夹新建/拖拽移动/删除子项、标签维护；在搜索/阅读/出题/导图按目录标签过滤 | 阶段 12 通过；`test_organization.py`、联动阶段回归通过 | `phase-12-organization.md#验收记录`、`test_organization.py`、`phase-12.spec.ts` |
| F-25 | §6.17 | 阶段 13 | 管理员、成员 | 同名二次上传形成版本组 v1/v2 折叠显示，默认仅检索最新版，可切换生效版本并回归旧版引用 | 阶段 13 通过；`test_document_lifecycle.py` 通过 | `phase-13-document-lifecycle.md#验收记录`、`test_document_lifecycle.py`、`phase-13.spec.ts` |
| F-26 | §6.12、§9、§8.15 | 阶段 20 | 全部角色 | 顶栏与 `/settings` 切换跟随系统/亮色/暗色，刷新保持；图表/编辑器同步换色；对比度 ≥ 4.5:1；减少动态效果；四视口检查 | 阶段 20 通过；`theme.test.ts`/`test_mindmap` 主题测试通过；release E2E 持久化、对比度、reduced-motion 与 1440/1280/768/390 检查通过；修复 settings 主题 radio 窄屏溢出 | `phase-20-theme.md#验收记录`、`theme.test.ts`、`phase-20.spec.ts`、`release.spec.ts` |

## 4. PRD §11 里程碑场景（6 + 9 + 6）

### 4.1 M1（P0，6 项）

| 场景 | 预期关键点 | 复跑/对应证据 | 阶段 26 结论 |
| --- | --- | --- | --- |
| ① 上传 PDF+MD+网页均「已索引」 | 三种来源状态可视、失败可重试 | `test_ingestion.py`（PDF/MD/网页、OCR、重试）、`phase-05.spec.ts`、`release.spec.ts` 上传长标题文档至已索引/部分就绪；阶段 05 用户确认 | 自动化复跑通过；真实网页/真实模型最终复跑待手动 |
| ② 搜索高亮且 <500ms | 高亮片段、原文定位；万级 P95 <500ms | `test_search.py`、`release.spec.ts` 高亮与定位原文；阶段 07 通过；万级 P95 自动未执行 | 替身功能通过；真实 P95 **待手动验收** |
| ③ 三问分别命中库/联网/常识，前缀逐字一致 | A→B→C 顺序、附录 A 逐字、common 追加核实提示 | `test_qa.py`、`test_qa_stream.py`、`release.spec.ts` KB 命中与来源；阶段 08 通过；Tavily 关闭时常识回退 | 替身/关闭联网分支通过；真实联网与真实模型分支 **待手动确认** |
| ④ 刷新后记录仍在 | 会话/消息/笔记/学习记录持久化 | `release.spec.ts` QA 刷新后保留；`test_qa_stream.py`、`test_notes.py` 持久化 | 通过 |
| ⑤ 本机 Compose 启动可用，管理员按需点击按钮进入向导 | 回环端口、健康、首启向导 | `phase-01.spec.ts`、`phase-10.spec.ts`、`test_foundation.py`；Compose YAML PyYAML 校验通过；阶段 01 曾真实重建容器 | **Docker CLI 不可用，空卷 Compose 重演待手动** |
| ⑥ 公网真实 HTTPS 完成邀请/逐库授权/撤权/恢复 | 登录 Cookie、成员隔离、撤权与恢复、错误可辨认 | `phase-04.spec.ts`（本地 HTTPS 测试服务器）、`test_auth.py`、`test_access.py`、`test_release_security.py`；阶段 04 用户确认 | 本地 HTTPS 自动化通过；**真实域名/受信证书待手动验收** |

### 4.2 M2（P1，9 项）

| 场景 | 预期关键点 | 复跑/对应证据 | 阶段 26 结论 |
| --- | --- | --- | --- |
| ① 图谱可改名且重抽取后保留 | 人工编辑标记保护、重抽取回放 | `test_graph.py`、`test_graph_edits.py`、`phase-16.spec.ts` | 通过 |
| ② 导图左右布局且导出 PNG 正常 | LR 树、来源、PNG/SVG/JSON/MD 导出 | `test_mindmap.py`、`phase-17.spec.ts`、`release.spec.ts` 生成/保存/文字大纲 | 通过（导出下载在 `phase-17.spec.ts` 与 `release.spec.ts` 组合覆盖） |
| ③ 15 题试卷判分正确、错题入册、连对 2 次掌握 | 客观自动/简答 AI 意见、幂等、掌握阈值 | `test_quiz.py`、`test_grading.py`、`test_wrongbook.py`、`release.spec.ts` 组卷交卷 | 通过 |
| ④ 导入 quiz 技能显示「导入覆盖」并走新提示词 | 版本来源记录、试运行、启停 | `test_skills.py`、`test_quiz.py`、`phase-14.spec.ts`、`phase-18.spec.ts` | 通过 |
| ⑤ 图谱连续 3 次编辑逐步撤销回初始，再重做回最新 | 修订号与整批撤销、过期冲突 | `test_graph_edits.py`、`phase-16.spec.ts` | 通过 |
| ⑥ 导图改名回写生效且文档标记「待重新入库」 | 唯一命中校验、版本提交、stale 标记、手工重新入库 | `test_mindmap.py`、`phase-17.spec.ts` | 通过 |
| ⑦ 删除文档搜索不到，回收站可还原 | 软删隐藏、7 天清理、还原后可读 | `test_recycle.py`、`test_document_lifecycle.py`、`phase-13.spec.ts` | 通过 |
| ⑧ 同名二次上传 v2 且默认只检索最新 | 版本组、当前版本切换、旧版引用 | `test_document_lifecycle.py`、`phase-13.spec.ts` | 通过 |
| ⑨ 文件夹拖拽移动后按文件夹过滤生效 | 目录树、子项移动、搜索/出题/导图范围 | `test_organization.py`、`phase-12.spec.ts` 及联动回归 | 通过 |

### 4.3 M3（P2，6 项）

| 场景 | 预期关键点 | 复跑/对应证据 | 阶段 26 结论 |
| --- | --- | --- | --- |
| ① 路径含 read/practice/review 三类任务且可打卡 | 生成排程、错题复习、打卡与重排 | `release.spec.ts` 生成后断言阅读/练习/复习并完成打卡；`test_paths.py`；`test_release_security.py` seed 一条路径 | 通过（替身计划模型） |
| ② 微信扫码后首条 2s 内、完整答案分条到达 | 真实通道端到端时延、分条顺序与上限 | `test_wechat_connection.py`、`test_wechat_dispatcher.py` 模拟通道时序；阶段 25 用户确认；**真实通道时延未在本环境实测** | 状态机/分段自动通过；**真实扫码与首条 <2s 待手动验收** |
| ③ 全量导出 zip 在空环境导入并核对账号/授权，检索与归属一致 | 预检哈希、账号映射核对、逐库授权、索引重建/复用 | `test_backup_export.py`、`test_backup_restore.py`、`phase-23.spec.ts`；阶段 23 用户确认 | 自动化通过；**真实空卷跨环境迁移待手动验收** |
| ④ 微信 #记录/#导出仅返回本人有权会话 | 按绑定身份与库权限过滤、截断与编号 | `test_wechat_dispatcher.py`、`test_release_security.py` 撤权后记录/导出隐藏与恢复 | 通过（模拟通道） |
| ⑤ 自动备份按计划生成并按保留数清理最旧 | 计划日期去重、留存仅轮转服务自动包、磁盘保护 | `test_backup_scheduler.py`、`phase-24.spec.ts` | 通过（可控时钟）；**真实定时包恢复待手动验收** |
| ⑥ 非白名单/绑定停用账号无法进入模型链路 | 拒绝文案、无模型调用、无会话新增、日志脱敏 | `test_wechat_dispatcher.py`、`test_wechat_connection.py` | 自动通过；真实账号复测并入微信待手动项 |

## 5. 公网访问验收场景（5 项）

| 场景 | 通过条件 | 自动化复跑证据 | 阶段 26 结论 |
| --- | --- | --- | --- |
| 首次访问与邀请 | 未登录可打开登录页读不到资料；邀请激活一次有效，过期/取消/已用不可再激活 | `test_auth.py`、`phase-04.spec.ts`、`release.spec.ts` 公网登录页四视口与错误恢复、登录 Cookie Secure/HttpOnly/SameSite=Lax | 本地 HTTPS 自动化通过；真实公网待手动 |
| 按库授权 | 不同成员只看到各自授权库；越权访问原文/附件/搜索/问答/图谱/导出无内容与元数据 | `test_access.py`、`test_release_security.py::test_cross_role_and_cross_library_isolation...`、`phase-04.spec.ts` | 通过 |
| 同库个人隔离 | 同库成员互相看不到笔记/问答/练习；管理员管理入口只读可核对，日常学习视图不计入他人记录 | `test_notes.py`、`test_dashboard.py`、`test_release_security.py` 同库笔记/附件隔离与管理员只读 | 通过 |
| 撤权及恢复 | 刷新、进行中回答/下载、微信提问与导出受限，其他库可用，恢复后原记录可读 | `test_release_security.py`：SSE 中断、原文下载 precheck 与流中断、附件/笔记导出/会话导出/微信记录、恢复后读取；`test_dashboard.py`、`test_paths.py` 等阶段回归 | 自动化通过；真实 HTTPS 代理下的流式中断并入手动验收 |
| 停用与恢复迁移 | 停用后既有 Web 会话与微信绑定失效；迁移包在新环境核对账号与逐库授权后恢复访问，凭证重配 | `test_release_security.py` 停用/会话失效/重新登录；`test_backup_restore.py` 账号待核对/库授权/微信绑定停用与凭证不入包；`phase-23.spec.ts` | 自动化通过；**真实跨环境迁移与微信重新绑定待手动验收** |

## 6. 跨阶段联动表逐项关闭

| 先行交付 | 后置联动与确认点 | 关闭结论与证据 |
| --- | --- | --- |
| 01 路由、数据库与健康 | 02–25 替换对应占位；04 仅管理员返回内部详情；05 增加向量库/图；25 增加 Bot；26 全查 | 已关闭：`features.ts` 全部路由均指向真实组件；`test_foundation.py`/`test_ingestion.py`/`test_release_security.py` 核对管理员/成员健康差异；release E2E 检查导航无「待开发」 |
| 02 Embedding/保存配置、03 管理库 | 05 按库重建、旧索引继续可用、新索引完成后切换 | 已关闭：`test_libraries.py`、`test_ingestion.py`、`test_settings.py` 覆盖重建提示/旧索引沿用/重建切换 |
| 04 邀请、库授权与撤权 | 05–08 真实入库/笔记/问答；16、18–19、21、23、25 图谱/学习记录/路径/下载/微信权限回归 | 已关闭：`test_release_security.py` 跨角色/跨库/撤权恢复聚合；各阶段回归（`test_graph*`、`test_grading.py`、`test_wrongbook.py`、`test_paths.py`、`test_backup_*`、`test_wechat_*`）通过；真实公网端到端并入手动签收 |
| 07 搜索/08 问答 | 09 对照阅读；15 讲解；18 引用出题 | 已关闭：`test_reader.py`、`test_explain.py`、`test_quiz.py`、`release.spec.ts` 搜索→阅读→讲解→笔记与问答引用 |
| 09 阅读右栏 | 12 文件夹标签；13 旧版引用；15 讲解交互 | 已关闭：`test_reader.py`、`test_organization.py`、`test_document_lifecycle.py`、`phase-15.spec.ts` |
| 05 入库与 06 笔记 | 07 首次可搜与草稿隔离；13 删除恢复；16 图谱证据 | 已关闭：`test_search.py`、`test_notes.py`、`test_recycle.py`、`test_graph.py`（个人/共享证据范围） |
| 10 向导及示例题表 | 18 原题表组卷；19 示例题复练；21 seed 路径；22 管理员完成后首页 | 已关闭：`test_quiz.py`（示例题组卷）、`test_question_bank.py`（示例库题目）、`test_paths.py`（seed 路径）、`test_release_security.py`（两次 seed 20 题一条路径）、`test_dashboard.py` |
| 12 资料归类 | 13 子项移入回收站/恢复/检索范围；17、18 导图与出题来源 | 已关闭：`test_organization.py`、`test_recycle.py`、`test_mindmap.py`、`test_quiz.py` 范围过滤回归 |
| 13 版本、回收站和定时清理 | 16 图谱不复活已删来源；17 回写；18–19 题目引用；23–24 清理避让导出与备份 | 已关闭：`test_graph_edits.py`、`test_mindmap.py`、`test_quiz.py`、`test_wrongbook.py`、`test_backup_export.py`、`test_backup_scheduler.py` |
| 14 提示词技能 | 15/17/18/21 记录 explain/mindmap/quiz/pathplan 实际版本；18 导入覆盖生效 | 已关闭：`test_explain.py`、`test_mindmap.py`、`test_quiz.py`、`test_paths.py` 记录 skill id/version/source；`test_skills.py` 覆盖导入覆盖与版本使用 |
| 18 交卷登记错题 | 19 错题管理/复练/掌握；21 按活跃错题复习 | 已关闭：`test_grading.py`、`test_wrongbook.py`、`test_paths.py`（错题联动复习任务）；`release.spec.ts` 交卷后生成含复习的路径 |
| 20 主题 | 21–25 新增页亮暗检查；26 重验前后模块 | 已关闭：阶段 21–25 验收记录含亮暗与 768/1440 检查；release E2E 在暗色/减少动态下复查库、搜索、问答、阅读、出题、图谱、导图、设置四视口 |
| 22 工作台 | 24 备份状态；25 微信连接/过期 | 已关闭：`test_dashboard.py`、`test_backup_scheduler.py`、`test_wechat_connection.py`、`phase-22.spec.ts`/`phase-24.spec.ts`/`phase-25.spec.ts` |
| 23 手动迁移与恢复 | 24 复用导入导出并增加调度；25 微信记录纳入恢复回归、凭证重配 | 已关闭：`test_backup_restore.py::test_full_backup_includes_wechat_records_but_not_credentials_and_disables_bindings`、`test_backup_scheduler.py`；真实目标环境演练待手动 |

**导航残留检查** · `frontend/src/router/features.ts` 26 个路由均有真实组件，`PlaceholderView.vue` 仅保留为通用兜底且不存在未就绪路由；`release.spec.ts` 检查真实侧栏不含「待开发」并逐一访问主要页面；设置页遗留「阶段 08」提示已修复为真实评分验证状态。

## 7. 阶段 26 自动化与真实环境分栏

| 项目 | 替身/本机自动化 | 真实部署/手动验收 |
| --- | --- | --- |
| seed 与完整学习流 | 两次 `python -m app.cli seed` 后 3 文档/20 题/1 路径；release E2E 完成上传→搜索→阅读→讲解→笔记入库→问答→组卷交卷→错题→路径→图谱/导图→设置/主题 | 在目标数据卷执行同一步骤并留存截图与逐项结果 |
| 权限与撤权恢复 | `test_release_security.py` 8 项覆盖共享库、私人笔记/附件、撤权中 SSE/下载/微信、导出、Cookie、停用、恢复、评分路由与并发繁忙 | 经真实 HTTPS 入口与两名成员、获准微信账号重演 |
| 搜索/问答性能 | 脚本替身跑通并校验样本口径；性能脚本分组准备逻辑已测试 | 真实 Embedding 万级 P95 <500ms、真实模型问答首字 <2s、微信首条 <2s |
| 视觉与无障碍 | Chromium 1440/1280/768/390、主题持久化、对比度 ≥4.5、键盘焦点、禁用/加载/空/错误、减少动态、长标题/表格 | 真实浏览器桌面/窄屏截图与手动键盘走查、Tavily 关闭回退证据 |
| 部署/迁移/故障 | PyYAML 校验 Compose；`test_backup_*`、`test_ingestion.py`、`test_wechat_connection.py` 覆盖迁移/损坏包/重建/失效模型/停止入库/微信过期/回退逻辑 | 空卷 Docker 本机与公网、全量包恢复并重授权、六类故障演练、旧镜像快照回退 |

## 8. 签收状态

- [x] 自动化定向与公共回归命令已执行并记录（见 §1：后端 374、前端 90、Ruff、构建、release E2E 3、全量 E2E 75+已知 phase-11 抖动隔离通过；Docker/真实性能/真实微信/真实 HTTPS 为明确阻塞项，未以替身冒充通过）。
- [x] 阶段 26 任务 26.1–26.3 的自动化部分、缺陷修复与文档已交付。
- [ ] 用户手动验收：空环境部署、真实 HTTPS、两名成员、真实模型与微信测试账号全链路；导出迁移到第二卷并重配凭证/逐库授权；四种视口与主题截图、跨角色撤权记录；性能报告与桌面/窄屏截图核对；实际完成后再按签收规则更新本页与总索引成功条件。
