# 学习搭子 · 本机运行与验收手册

## 历史记录、导图和微信文件接收

- 数据库版本 20 在启动时从版本 19 自动增加搜索历史表。升级前备份数据目录，旧版程序只使用升级前的副本。
- 在「知识搜索 → 搜索历史」筛选最近 50 条成功检索的条件。同一组条件只保留最近一次。点选会按当前权限和当前索引重新搜索。搜索条件保存在当前实例，不随知识库迁移包导出。
- 从「深度讲解 → 讲解历史」查看已完成的整篇、片段、选区讲解。回看不调用模型。删除记录不删除已存笔记。原文已删除或库授权已撤销的讲解会隐藏。
- 思维导图生成时若模型输出被截断或结构不合格，系统会要求模型精简后重试一次。若仍触及长度上限，可缩小资料范围或在模型设置中调高输出上限。
- 手机用已绑定的微信账号私聊发送原文件，支持 PDF、DOCX、MD、TXT、HTML、CSV、XLSX、PPTX。只有一个可用库时可直接发送。多个库且无默认库时，先发「#库 名称」。管理员写入共享资料，成员写入个人资料。旧版跳过的文件需重新发送。
- 「正在建立索引」表示上传已受理。等待网页资料页显示就绪，再用「#搜 关键词」验证。无回执时核对微信连接、绑定、库授权和原文件类型。接收失败时核对服务器能否通过 HTTPS 访问 `novac2c.cdn.weixin.qq.com`，不要把临时下载地址或密钥写进问题记录。

打开 [学习搭子](http://127.0.0.1:8000/) 后，从左侧系统设置进入[模型与系统设置](http://127.0.0.1:8000/settings)。本机模式以管理员身份操作，启动无需模型密钥。公网模式的启动、初始化和端口检查见下文「公网模式」。

## 快速启动

以下命令均从项目根目录运行。同一时间只启动一种方式，避免争用 8000 端口或同时写同一数据库。

### Windows 本机

在资源管理器双击 `start.bat`，或在 PowerShell 执行 `.\start.bat`。脚本检查 Python 3.12 与 Node 20，创建 `.venv`、按锁文件安装依赖，缺少前端产物时运行 npm 安装和构建。启动后浏览器打开首页。关闭服务请在启动终端按 Ctrl+C。

本机已准备便携环境。默认目录 `%TEMP%\study-buddy-phase01-runtime` 若已清理，请将 Python 3.12 和 Node 20 加入当前终端 PATH，或设置 `STUDY_RUNTIME` 指向保留同样目录结构的运行时目录。脚本不修改全局 PATH。

### Docker Compose

已安装 Docker Engine 和 Compose 的环境可直接执行下方 Bash 命令。在这台 Windows 电脑上，先在项目根目录的 PowerShell 执行 `wsl.exe -d StudyBuddy -u root`，进入专用 Linux 终端。用 `pwd` 核对工作目录。运行期间保持终端打开。

```bash
docker info --format '{{.OSType}} {{.ServerVersion}}'
docker compose version
docker compose -f docker/compose.yaml config --quiet
docker compose -f docker/compose.yaml up --build -d
docker compose -f docker/compose.yaml ps
```

预期平台为 `linux`。等待服务标记 `healthy`，主机端口应为 `127.0.0.1:8000`。若尚未就绪，执行 `docker compose -f docker/compose.yaml logs --tail=50`。如果专用发行版的 Docker 服务未启动，可在其中执行 `systemctl start docker`。停止并移除当前应用容器时执行 `docker compose -f docker/compose.yaml down`，主机挂载目录继续保留。

构建使用 Node 20 和 Python 3.12。若镜像仓库不可用，可在该终端指定含末尾斜杠的 `IMAGE_PREFIX`，或通过 `NODE_IMAGE` 与 `PYTHON_IMAGE` 分别提供已校验的完整镜像引用。pip 与 npm 默认源分别见 `docker/pip.conf` 和 `frontend/.npmrc`。不需要把主机凭证放入项目。

### Linux 本机

准备 Python 3.12（含 venv）、Node 20 及 npm。执行 `bash start.sh`，默认使用 `.venv-linux`，也可通过 `STUDY_VENV` 指向独立 Linux 虚拟环境。无图形环境可执行 `STUDY_NO_BROWSER=1 bash start.sh`。用 Ctrl+C 停止。

Windows 与 Linux 不共享虚拟环境。两端需要分别重新构建前端时，建议使用独立的源码副本，避免复用不同平台的 `node_modules`。更新前端后先执行 `npm --prefix frontend ci` 和 `npm --prefix frontend run build`，再重新运行本机启动脚本。

## 数据与故障处理

- 默认使用项目根目录 `data/`。Compose 从 `docker/` 解析 `../data` 并挂到容器内 `/app/data`。要更改主机目录，在启动前设置 `APP_DATA_DIR` 为当前运行系统的绝对路径。WSL 使用 Linux 路径。启动与重建时保持该值一致。
- `app.db` 记录本机管理员与迁移版本，SQLite 使用 WAL。`.secret` 仅在首次初始化时生成。`logs/app.log` 为 JSON 行日志，按 UTC 天轮转并保留七份历史文件。日志包含本机路径，分享前请脱敏。
- 如遇初始化失败，先确认数据目录可写、剩余空间充足、未被另一个实例占用。已有数据库缺少密钥时应停止并恢复配套的密钥和数据库。不要手动生成替代密钥。
- 回退前停止服务，将整个数据目录保存到受控位置。需要恢复时使用匹配的应用版本和整套数据副本，另选目录验证，避免直接覆盖原件。请勿将密钥或真实数据放入 Git。

## 阶段 03 多知识库管理

从阶段 02 升级前，停止服务并备份数据目录，保留数据库与配套的 `.secret`。从已有的源码目录更新时按下文准备 Node 环境，运行 `npm --prefix frontend run build` 刷新静态文件，然后重启。首次启动会将数据库从版本 2 升到 3。核对原模型设置是否保留，打开[知识库](http://127.0.0.1:8000/libraries)检查列表。

### 创建与切换

1. 在[系统设置](http://127.0.0.1:8000/settings)填写 Embedding 服务的地址、模型名及密钥。测试并保存，确认页面显示探测到的维度。已有有效配置时直接使用。
2. 在知识库页面创建「前端知识」和「考研英语」。新库的文档、片段和实体数均为零。在顶栏切换当前库，刷新检查选择。浏览器只保留当前库 ID，列表与名称从服务读取。
3. 编辑名称和说明，检查顶栏和详情。新建一个临时库，先取消删除，再确认删除。旧链接应显示不可用，重新使用原名创建的库拥有新 ID。删除后保留旧目录与记录，阶段 13 才进行物理清理。

### 索引参数变化

系统设置的检索参数提供新库切块默认值。修改单个库的切块长度和重叠时，检查受影响的库与预估工作量。更换全局向量模型前先测试新模型。即使向量维度相同，模型变更也需要确认重建。取消时原配置保持有效。确认后可在详情对照当前和待重建参数。阶段 05 接通实际重建，阶段 23 接通按库导出。

### 目录与回退

每个知识库的工作区为 `data/rag/{kb_id}/`，原件存放于 `data/uploads/{kb_id}/`。改名不变更目录。不要根据库名手动移动文件。若需退回阶段 02，先停止服务、完整保存当前 v3 数据目录，然后用独立目录恢复升级前的 v2 备份和配套密钥，按原版本启动。v2 备份不包含升级后新建的库。保留 v3 目录供恢复使用。

### 知识库接口

| 请求 | 用法 |
| --- | --- |
| `GET /api/v1/kb` | 列出当前可访问的库。客户端根据列表校验本地保存的库 ID。 |
| `POST /api/v1/kb` | 提交 `name`，可附 `description`、`chunk_size` 和 `overlap`。服务端生成 ID，成功返回 201。 |
| `GET /api/v1/kb/{id}` | 读取统计与配置。`active` 为当前生效参数，`pending` 为待重建参数。 |
| `PATCH /api/v1/kb/{id}` | 更新名称、说明或切块参数。收到 409 时先核对原因，只有响应包含受影响库且用户已确认重建时，才带 `confirm_rebuild: true` 重试。 |
| `DELETE /api/v1/kb/{id}` | 将库标记为已删除。后续使用该 ID 读取或编辑返回 410。 |

库名重复或缺少有效配置也可能返回 409。检查名称与向量模型后再提交。路径、统计、维度和模型版本由服务端维护。

## 阶段 05 文档导入与索引

从阶段 04 升级前，停止服务并备份数据目录。首次启动会把数据库从版本 4 升到 5，并增加文档、片段和入库任务表。健康检查在本机模式和管理员的公网请求中增加向量库 `vdb` 与图谱 `graph`。普通成员和未登录的公网请求仍只返回空的 `data`，不暴露内部组件。

### 上传、链接、预览、重试和重建

1. 在知识库详情使用「上传文件」。支持 PDF、DOCX、MD、TXT、HTML、CSV、XLSX 和 PPTX。单文件失败不会取消同批的其他文件。扫描件或没有文字层的 PDF 会显示「未检测到文本层，暂不支持 OCR」。
2. 「链接入库」只接受公开的 http 或 https 地址。本机、私网、链路本地、云元数据地址和带账号的地址不会被请求，日志里也不记录链接中的用户名和密码。
3. 列表可按状态、类型和标题筛选。点文档名进入原文预览，能看到抽取文本以及页码或章节。失败行给出失败原因，可单条重试或批量重试。进行中的任务可以取消。
4. 同一知识库、同一可见范围里，内容完全相同的文件不会再次入库，并提示「已存在相同内容，未重复入库」。共享资料和个人资料分开计算。
5. 系统设置里确认模型或切块变更后，页面仍保持「待重建索引」。点击「立即重建」才会开始重建。重建完成前，阅读和检索继续使用原来的索引。图谱抽取失败或开启「仅向量模式」时，状态为「部分就绪」，已经写好的向量会保留。

原件保存在 `data/uploads/{kb_id}/`，文件名由服务端生成。共享索引在 `data/rag/{kb_id}/`，个人索引在 `data/rag/{kb_id}/personal/{user_id}/`。

## 阶段 06 Markdown 笔记

从阶段 05 升级前，停止服务并备份数据目录。首次启动会把数据库从版本 5 升到 6。笔记可以先保存草稿，再手动入库。草稿和已发布文档是两条记录：自动保存只增加草稿版本，检索仍使用最近一次入库完成的内容。

### 编写、保存、入库和导出

1. 打开一篇已授权文档的原文预览，点击「写笔记」。新笔记使用该文档所在的知识库，并在编辑页显示来源标题。来源后来不可读时，笔记仍保留，来源摘要消失。
2. 编辑页可以在编辑、分栏和预览之间切换。1440px 宽度的分栏同时显示两侧；768px 宽度在编辑和预览之间切换，长代码在编辑器内部滚动。
3. 停止输入约 1.5 秒后自动保存，页面显示「保存中」「已保存」或「失败」。也可以点击「保存」，或在编辑区内按 Ctrl+S。保存失败时，已经输入的草稿留在页面上，可以再次保存。
4. Ctrl+P 只在编辑区切换预览。Ctrl+Shift+V 在编辑区粘贴纯文本。预览会去掉脚本、框架和内联事件。
5. 「入库」后徽标为「未入库」「排队中」「已完成」或「失败」。同一内容再次入库时提示「内容无变化」。自动保存不会把未入库的草稿写入检索索引。
6. 「导出 .md」下载当前草稿，文件名会去掉路径和非法字符。「删除」需要确认。删除后笔记、附件、预览和已入库片段立即不可见，记录保留到阶段 13。

两个窗口编辑同一笔记时，后写入的一方如果基于旧版本，会收到冲突提示。页面保留这个窗口里已经输入的文字，并提供「重新加载」。重新加载才会用服务器上的草稿替换当前输入。

笔记和图片附件只对拥有者可见。管理员在成员记录里只读查看该成员的笔记，不能从普通笔记列表或编辑页修改它。撤消知识库授权后，保存会提示「访问受限」，原笔记仍保留；重新授权后可以继续阅读。

图片附件保存在 `data/uploads/{kb_id}/assets/{owner_id}/`，路径由服务端生成。

## 阶段 08 知识问答与会话

本阶段入口为 `/qa`，会话归属于当前用户和一个知识库。首次启动新增版本 7 的问答数据表。升级前停止写入并保存整个数据目录，包含数据库和配套 `.secret`。回退时停止新版本，保留升级后的目录，用升级前副本和对应旧代码另行启动。不能让旧程序直接打开新版本数据库。

阶段 08 的公网 HTTPS 流验证按用户 2026-12-17 的选择留待部署后完成。本机验收只说明本机功能与模型行为。未启用 Tavily 时，资料未命中的问题走常识补充，并显示核实提示。联网分支可在独立测试服务中验证。

正式入口只使用正式数据。开发验收使用独立数据目录、合成文档及模拟账号。真实供应商校准同样使用合成文字，报告只保存模型标识、分数和计时。不要在模拟模型服务的设置页填写真实密钥。

## 阶段 07 轻量搜索

从阶段 06 升级前，停止服务并备份数据目录。本阶段不新增数据库迁移，`user_version` 保持 6。打开左侧「知识搜索」或访问 [搜索页](http://127.0.0.1:8000/search)。搜索只做一次向量化，不调用对话接口。

### 页面

输入搜索内容，可选择检索范围、文档类型和日期，然后点击「搜索」。页面显示结果条数和耗时。命中片段用页面标记高亮，不把原文当作 HTML 插入。每条结果的「定位原文」打开已有的原文预览。「讲解这段」和「以此问题去问答」保持不可用，对应模块交付后再启用。没有命中或请求失败时，页面给出单独说明，不会把失败显示成一条结果。

### 授权

省略知识库范围时，只检索当前身份可以阅读的库。指定一个无权访问的库时，返回 `{"code":2004,"message":"资源不存在","data":null}`，响应里没有该库的标题或片段。每个可读库只打开共享分区和调用者自己的个人分区，路径分别是 `rag/{kb_id}/generations/{n}/` 与 `rag/{kb_id}/personal/{调用者}/generations/{n}/`。不会打开其他成员的 `personal/{user_id}` 目录。相似度低于 0.15 的结果被丢弃，0.15 保留。已删除、非当前版本或未入库的笔记草稿不会出现。同一向量模型和维度的库按分数合并；模型或维度不一致的库只在提示里出现库名，不返回其中的正文。

### 性能命令

先在独立数据目录启动服务并配好 Embedding，不要把命令指向项目里的 `data/`。准备和计时都只通过 HTTP 访问 `--base-url`。

```powershell
.\.venv\Scripts\python.exe backend/tests/performance/run_baseline.py --scenario prepare-search --base-url http://127.0.0.1:8000 --dataset-size 10000
.\.venv\Scripts\python.exe backend/tests/performance/run_baseline.py --scenario search --base-url http://127.0.0.1:8000 --dataset-size 10000
```

`prepare-search` 向名为「性能验收」的库导入合成文档，并等到入库完成。`search` 先核对已索引片段数量。`dataset-size` 为 10000 时预热 5 次、再测 100 次；P95 是排序后的第 95 个样本。超时计入失败并保留在样本里，不能删掉后重算。输出会标明本次是替身还是真实 Embedding。小于验收规模时脚本仍会跑完，但只用 1 次预热和 20 个样本，不能代替验收。真实 Embedding 下单库万级片段的 P95 < 500ms 是手动验收，自动化测试不会执行 `--dataset-size 10000`。阶段 26 起，准备动作对验收规模按每文档 100 个合成片段分组（约 100 份文档达到 10000 片段），小规模冒烟仍是一文档一块；`prepare-search` 输出库 ID、Embedding 模型、维度、文档数与片段数，`search`/`qa` 输出库 ID 与模型标识，便于核对样本与模型选择。

## 阶段 02 升级与回退

从阶段 01 升级前，停止正在使用该数据目录的服务，备份整个目录，包括隐藏的 `.secret`、数据库和可能存在的 WAL 文件。保留可运行的阶段 01 副本。按下文「自动验证」准备 Python 与 Node 环境。已有静态资源的本机安装需先执行以下命令，再用启动脚本启动。Compose 用户按上文重新构建。

```sh
npm --prefix frontend ci
npm --prefix frontend run build
```

首次启动时数据库从版本 1 升至 2，保留本机管理员和配套密钥。切勿把新库直接交给旧版程序。需要回退应用时，停止当前服务，保留升级后的数据，在新目录恢复升级前的整套副本，将旧版的 `APP_DATA_DIR` 指向恢复目录后启动。核对健康接口和管理员记录。旧副本不含升级后新增的设置。

只想撤销一次配置修改时，可在设置页按上一份 `settings.json` 重新填写参数，复核原模型、地址与维度。文件没有密钥，需单独录入。配置导出不能代替完整的数据备份。

## 阶段 02 使用与验收

1. 打开[系统设置](http://127.0.0.1:8000/settings)。在「模型」填写服务根地址、模型标识和密钥。例如使用以 `/v1` 结尾的兼容接口时，地址填写至 `/v1`，不用再附加下表中的路径。只向自己信任的服务输入密钥。
2. 分别测试和保存。测试会向所填服务发送少量请求，保存后新任务使用新配置。刷新核对密钥掩码，未修改时无需再次输入。更换服务地址时如提示重新输入，请使用新服务的密钥。联网可选，清除 Tavily 密钥并保存即可关闭。
3. 在「检索」将相关度阈值依次改为 0.09、0.30 和 0.91，只有 0.30 可以保存。切块长度必须大于重叠。检索和上传等参数供后续业务模块读取。
4. 在「系统」切换 `Asia/Shanghai` 和 `UTC` 后分别导出配置，核对标题和时间。浏览器按本地时区显示同一条成功记录。以 UTC 09:30 为例，浏览器在上海显示 17:30。单独改变应用时区不会改变这条记录的页面时间。

| 服务 | 自检请求 | 成功时检查的内容 |
| --- | --- | --- |
| LLM | `/chat/completions` | 最多生成 5 个 token，有非空正文 |
| Embedding | `/embeddings` | 单句返回非空数值向量，记录维度 |
| Rerank | `/rerank` | 两句各返回一个 0–1 的相关度分数 |
| Tavily | `/search` | 用固定搜索词和搜索参数测试，响应含结果列表 |

自检成功只说明接口满足本次请求的格式要求。知识库联动在阶段 03 复验，索引重建在阶段 05 接通，相关度校准在阶段 08 验证。空环境不展示示例库。

### 不使用真实密钥的本机演示

先完成下文的环境安装和前端构建。在项目根目录打开两个 PowerShell 窗口。第一个只在本机提供演示接口。

```powershell
.\.venv\Scripts\python.exe -m uvicorn stub_server:app --app-dir backend/tests --host 127.0.0.1 --port 18742 --no-access-log
```

在第二个窗口启动独立验收实例，使用新的临时目录，Tavily 请求也指向演示接口。

```powershell
$env:APP_DATA_DIR = Join-Path $env:TEMP ("study-buddy-review-" + [guid]::NewGuid())
$env:TAVILY_BASE_URL = 'http://127.0.0.1:18742'
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --app-dir backend --host 127.0.0.1 --port 18740 --no-access-log
```

进入[离线验收页](http://127.0.0.1:18740/settings)。前三组 Base URL 均填 `http://127.0.0.1:18742/v1`，模型名称可填 `demo`，四组密钥均填 `demo-only`。向量测试应返回 3 维。在地址末尾追加 `/unknown`，应能看到 404 提示。两个窗口分别按 Ctrl+C 停止，再关闭窗口，避免演示地址影响实际配置。演示实例使用模拟结果，真实使用请从常规启动脚本进入 8000 端口。

### 配置接口

本机管理员可在 `/api/v1/settings` 用 GET 读取掩码配置，用 PUT 提交要更新的分组和字段。不传 `api_key` 保留原值，传 `null` 清除。变更地址后请重新输入密钥。服务端整体校验通过才写入。POST `/api/v1/settings/test/{service}` 接收该服务的草稿字段，服务名为 `llm`、`embedding`、`rerank` 或 `tavily`。测试未保存的草稿不会自动替换当前配置。

GET `/api/v1/settings/export` 下载 `settings.json`，只导出白名单中的模型参数、检索和系统字段，省略服务地址及所有密钥。恢复时需另行填写地址和密钥。长任务开始时调用 `app.state.settings.get_model_snapshot(kb_id)` 并持有该快照。已关联旧索引的库在重建前保留原向量配置。

## 阶段 01 基础回归

建议在独立终端使用全新目录。PowerShell 可设置 `$env:APP_DATA_DIR = Join-Path $env:TEMP ("study-buddy-" + [guid]::NewGuid())`。Bash 可执行 `export APP_DATA_DIR="$(mktemp -d)"`。关闭终端后该变量即失效，重用目录请先保存实际路径。

1. 首页可见「学习搭子」与导航。分别打开 [/qa](http://127.0.0.1:8000/qa) 和 [/wechat](http://127.0.0.1:8000/wechat) 并刷新，核对「知识问答」阶段 08、「微信助手」阶段 25。各页均无业务写入操作。
2. 在 1440px 宽度检查侧栏收起和展开、Tab 焦点及 Enter 导航。在 768px 宽度打开菜单，按 Esc 关闭，再打开并选择页面。主体不出现横向滚动条。
3. 访问 [/api/v1/health](http://127.0.0.1:8000/api/v1/health)，正常为 HTTP 200 且 `data.db` 为 `ok`。数据库不可用时返回 503。访问 [/api/v1/not-an-api](http://127.0.0.1:8000/api/v1/not-an-api) 应为 JSON 404。缺失的 `/assets/missing.css` 同样返回 404。
4. Compose 运行后，仅在验收目录执行以下 Bash 命令。记录输出，再执行 `down` 和 `up -d` 重建。服务健康后重复 `inspect_sample`，标记、管理员 ID 和迁移版本应一致。最后停掉容器，切换到另一个空验收目录重新启动，此时不应存在原标记。

```bash
test -n "$APP_DATA_DIR" && test -f "$APP_DATA_DIR/app.db" &&
  cat /proc/sys/kernel/random/uuid > "$APP_DATA_DIR/phase01-marker"
inspect_sample() {
  docker compose -f docker/compose.yaml exec -T study-buddy python - <<'PY'
import sqlite3
from pathlib import Path
folder = Path('/app/data')
print((folder / 'phase01-marker').read_text().strip())
with sqlite3.connect('file:/app/data/app.db?mode=ro', uri=True) as db:
    print(db.execute("SELECT id FROM app_user WHERE role='admin'").fetchone())
    print(db.execute("PRAGMA user_version").fetchone())
PY
}
inspect_sample
```

5. 分别用独立数据目录重启 Windows、Linux 脚本。对每个目录核对服务可用、管理员 ID 和迁移版本稳定。签收步骤见[阶段 01 计划](plans/2026-12-11-study-buddy/phase-01-foundation.md)。

## 公网模式

公网入口只发布 HTTPS。FastAPI 服务名是 `study-buddy`，不映射主机端口，只在 Compose 网络里监听 8000。Caddy 服务名是 `caddy`，发布 443，并在 80 上把请求永久跳转到 HTTPS。反向代理到 `study-buddy:8000`，并立即刷新响应，便于以后的问答流通过。域名、公开地址和证书邮箱都来自环境文件，配置文件里不写死域名或证书。

口令至少 8 个字符，不能为空，也不能只含空白。登录失败不会说明用户名是否存在。邀请默认 24 小时，会话默认 7 天，重置链接默认 24 小时。

下面的顺序使用独立数据目录。不要把下面的命令指向项目里的 `data/` 演示目录。

1. 复制 `docker/.env.public.example` 为 `docker/.env.public`。这个本地文件已被 Git 忽略。把 `PUBLIC_HOST` 改成实例域名，把 `PUBLIC_BASE_URL` 改成对应的 `https://` 地址，并填写 `ACME_EMAIL`。把 `APP_DATA_DIR` 改成本次验收专用的绝对路径。
2. 先构建镜像，再在同一个数据卷上初始化管理员。初始化不会另建管理员，已有口令时会拒绝静默覆盖。

```bash
docker compose --env-file docker/.env.public -f docker/compose.public.yaml build study-buddy
docker compose --env-file docker/.env.public -f docker/compose.public.yaml run --rm study-buddy python -m app.cli init-admin
```

3. 需要更换管理员口令时，在启动前执行 `python -m app.cli reset-admin-password`。它替换同一管理员的口令，并注销该管理员已有的 Web 会话。两条命令都直接打开数据库，不依赖已经运行的网站。
4. 再启动公网配置：

```bash
docker compose --env-file docker/.env.public -f docker/compose.public.yaml up -d --build
```

5. 用浏览器打开 `PUBLIC_BASE_URL`，确认证书有效且能进入登录页。在主机上确认只有 Caddy 发布了 `443` 和用于跳转的 `80`，`study-buddy` 没有主机端口。可以从公网地址访问登录页，但不能直接访问 FastAPI 端口。
6. 配置能否被 Compose 解析，可以用示例文件检查：

```bash
docker compose --env-file docker/.env.public.example -f docker/compose.public.yaml config --quiet
```

真实公网 DNS 和受信任证书需要在目标环境手工验收。本机若没有公网域名，不能把这一步标成已完成。

## 阶段 16 图谱与编辑

正式数据升级前先停写并备份 `data/`，数据库与 `.secret` 必须配套。阶段 16 的迁移为 `0013_graph_edit.sql`，首次启动后数据库版本为 13。当前机器在升级前已保存 `data/backups/pre-phase16-270ece6/`，备份时版本为 12。回退须停止新程序，另选目录用整套版本 12 数据及阶段 15 程序启动，保留版本 13 目录供核对。

从 `/graph` 选择知识库。页面仅展示当前账号有权读取且来源仍有效的节点与关系。管理员可以编辑共享图谱并查看撤销历史。快捷键 Ctrl+Z 撤销、Ctrl+Shift+Z 重做，服务端修订号过期时刷新后重试。重新抽取后检查人工编辑的回放提示；来源已删除的内容不能因编辑历史重新出现。导出的 GraphML 使用当前账号可见范围，PNG 反映当前画布。超过 800 个节点时页面显示抽样，渲染度数较高的 500 个。升级前旧版本抽取的图谱文件若不包含 `source_ids` 证据映射，页面不会展示这些节点；管理员可在 `/graph` 点击「重新抽取」或在对应知识库执行重建，补齐证据映射后再编辑。

## 阶段 17 思维导图

正式数据升级前先停写并备份 `data/`，数据库与 `.secret` 必须配套。阶段 17 的迁移为 `0014_mindmap.sql`，新增 `mindmap` 表与 `document.stale` 标记，首次启动后数据库版本为 14。回退须停止新程序，另选目录用整套版本 13 数据及阶段 16 程序启动，保留版本 14 目录供核对；导图 JSON 可随时通过「导出 JSON」另存。

从 `/mindmap` 选择知识库与单文件文档，或用多文件模式选择整库、目录、标签及指定文档生成导图。生成走 `builtin.mindmap`，要求严格 JSON 树并校验层级、节点数量与来源文档章节。要点不设单条字数上限，长句按实际宽度换行。导图按所有者保存，列表可改名、删除；成员看不到他人的导图，撤权后详情与导出返回 403，恢复授权后顺序与来源保持。导入 JSON 校验文件大小、结构深度、节点数、循环与来源可用性，不可访问的来源在节点上标记不可用。

点击分支旁的加减号展开或折叠，在文字大纲点选节点即可定位。窄屏优先显示主分支。导出 PNG 或 SVG 时保留全部分支，PNG 默认 2 倍分辨率，超大图自动降低倍率，建议使用 SVG 放大阅读。另支持可再导入的 JSON 和 Markdown 大纲。回写字形改名仅对笔记与 Markdown 标题开放，须在确认时版本一致且标题唯一命中；回写会提交新的文档版本并把当前版本标记为 `stale`（页面显示「内容已改，待重新入库」），旧索引在重新入库完成前继续按原版本提供检索，不会自动触发入库。PDF/DOCX 改名只保存别名不改原件，其他类型拒绝回写。误写时在资料版本列表中切回上一版本并按需重新入库。

## 阶段 18 出题、作答与判分

正式数据升级前先停写并备份 `data/`，数据库与 `.secret` 必须配套。阶段 18 的迁移为 `0015_quiz.sql`，复用阶段 10 的 `question` 表（新增 `kb_ids` 列保存单题所需的全部来源库），新增 `exam`、`exam_source`、`exam_question`、`attempt`、`attempt_answer`、`wrong_book` 表，首次启动后数据库版本为 15。旧程序不能直接打开版本 15 数据库；回退须停止新程序，另选目录用整套版本 14 数据及阶段 17 程序启动，保留版本 15 目录供核对。

从 `/quiz` 选择知识库（可多选）与范围（整库、指定文档、指定章节、错题相关），配置五类题型数量（总数 1–50）、难度 1–5 或区间、是否附解析、可选的计时和单题/列表作答模式。出题走 `builtin.quiz`：每 3–5 个资料块出一题且同一场考试不重复用块，模型输出按严格 JSON 校验选项数、答案合法性、去重、简答 3–5 条评分要点以及答案与解析一致性；校验失败重试一次，资料不足或仍不合格时返回具体原因且不落库。阶段 10 示例题可直接组卷。出题记录保存技能 id、版本与来源；启用导入覆盖版后页面显示「导入覆盖」并保存实际使用的版本。试卷、单题与派生错题分别保存各自所需的全部来源库。

作答页是配置、作答和结果三步。答题卡侧栏标出未答，启用计时时显示剩余时间；交卷前提示未答题并要求确认。客观题按全等判分：单选与判断全等，多选要求选项集合完全一致，填空忽略空格、全半角和大小写并支持 `|` 分隔的同义答案。简答交卷后异步调用模型按评分要点判分并给出逐条理由与点评，页面显示「AI 批改，仅供参考」；未配置或批改服务失败时保留待评并提示原因，待评与已跳过判分都不计入错题。可以按题重试批改或跳过判分。交卷幂等，重复或并发提交只登记一次分数与错题；同一异步判分结果重复抵达也不会重复累加错题次数。错题按拥有者、库和题目自动写入 `wrong_book`，记录 `wrong_count`、`consecutive_correct`、`status` 与全部来源库。

已交卷且本人有权查看时可导出 Markdown、A4 打印 HTML 或 PDF（单栏/双栏可选），内容包含题干、你的答案、正确答案与已启用的解析；尚未交卷时导出返回 409 且不泄露答案。成员记录接口的 `type=practice` 只读列出该成员的试卷及已交卷内容。问答消息的「用引用出题」会带着当前知识库、来源文档与片段打开 `/quiz`，页面保留可用来源并预选该文档；来源已撤权时提示不可用。

多库试卷读取、作答、历史列表与导出都会复核全部来源库：任一来源库被撤权即返回 403 并不泄露标题或题干，重新授权后原作答与已提交结果恢复。误操作回退时暂停新试卷生成与判分任务，保留已交卷快照和待评记录；恢复访问后按尝试 ID 对待评简答重试批改。

## 阶段 19 个人题库与错题复练

正式数据升级前先停写并备份 `data/`，数据库与 `.secret` 必须配套。阶段 19 的迁移为 `0016_wrongbook.sql`：为 `question` 增加 `tags` 列，为 `wrong_book` 增加 `mastered_at` 列，新增 `wrong_book_review` 表记录每个错题来自哪些作答的成功提交，并补充错题排序与拥有者索引，首次启动后数据库版本为 16。迁移只新增列、表和索引，不重置阶段 18 已有的 `wrong_count`、`consecutive_correct` 与 `status`。旧程序不能直接打开版本 16 数据库；回退须停止新程序，另选目录用整套版本 15 数据及阶段 18 程序启动，保留版本 16 目录供核对。

从 `/question-bank` 按知识库、题型、难度、来源筛选并搜索题干，分页浏览个人题目。新增和编辑会校验题型、选项、答案、简答评分要点、难度与标签；删除为软删除，历史试卷与作答仍读取各自快照。批量操作支持改难度和删除。导出 JSON 预览后下载当前筛选结果；导入 JSON 先预览，再逐条校验并在本人范围内按题干与答案的归一化哈希去重，无效的库引用、拥有者无权的来源库或字段错误按行给出原因与题键，重复行跳过。详情展示来源片段并可跳转阅读器。阶段 10 的 5 道示例题与 `python -m app.cli seed` 的 20 道演示题在题库中直接可见。

从 `/wrongbook` 查看错题与统计，默认按 `wrong_count` 降序、`last_wrong_at` 升序，状态区分未掌握、已掌握与已剔除。开始重练或单题重练会新建试卷与作答记录；再次答错累加次数并清零连续答对，答对则按成功提交的不同作答记录累加连续答对次数，同一作答重复提交不会重复计数。连续答对达到阈值自动标记为已掌握，阈值在设置页「系统」的「错题掌握所需连对次数」维护（1–10，默认 2）。已剔除错题不再参与重练；原题删除后不再出现在错题列表，单题重练返回 409 并提示原题已删除。统计按库和题型给出正确率，并按题目标签聚合前十个薄弱知识点。

题库、错题列表、统计、导出与重练都逐条复核题目涉及的全部来源库：成员只看自己的个人题目与错题，管理员不查看他人个人题库；任一来源库被撤权后相关题目、错题、统计与导出隐藏且直接操作返回 404，恢复授权后原状态恢复。试卷结果页显示本次错题收录状态与逐题「已收录错题本」标记，并可点击「重做错题」只重练本次答错的题目。回退时暂停错题登记与复练，保留已交卷快照、个人题库与错题状态，修复后按作答标识补建缺失记录。

## 阶段 20 亮暗主题与无障碍样式

本阶段不新增数据库迁移，`user_version` 保持 16。更新源码后重新构建前端即可：

```sh
npm --prefix frontend run build
```

### 偏好与生效规则

- 主题偏好保存在浏览器 `localStorage` 的 `study-buddy.theme`，取值为 `system`（跟随系统）、`light`、`dark`，默认 `system`。顶栏主题按钮与 `/settings` 的「外观主题」共用同一个 Pinia store。
- 手动选择 `light` 或 `dark` 后优先于系统设置；系统 `prefers-color-scheme` 变化只在 `system` 模式下改变页面。刷新与重新打开页面保留手动选择。
- 存储值损坏、读取被拒绝或写入失败时回到可用的跟随系统默认值；当前页面仍可临时切换，不会阻塞操作。
- `index.html` 的启动脚本在样式绘制前按同一键设置 `data-theme`，减少首屏闪色；应用启动后再由 `useTheme().init()` 接管并只注册一次媒体查询监听。
- 顶栏按钮可点击或键盘 Enter 循环 `跟随系统 → 亮色 → 暗色`；设置页提供三个带文字的 radio，可用键盘方向键切换，焦点样式由全局 `:focus-visible` 保持可见。

### 颜色角色（阶段 21–25 沿用）

所有页面和组件只使用 `frontend/src/styles/theme.css` 中定义的颜色角色，不在业务样式里写死明暗色值：

| 角色 | 用途 |
| --- | --- |
| `--bg` / `--surface` / `--surface-muted` / `--surface-subtle` | 页面背景、卡片表面、次级表面、选中/提示底 |
| `--text` / `--text-muted`（兼容别名 `--subtle`）/ `--placeholder` | 正文、辅助文字、占位提示 |
| `--line` / `--line-strong` / `--line-soft` | 分隔线、输入框与可交互边界、弱分隔 |
| `--action` / `--action-hover` / `--action-soft` / `--on-action` | 主操作与链接、悬停、浅色选中底、落在主操作上的文字和图标 |
| `--focus` | 键盘焦点轮廓 |
| `--danger` / `--danger-bg` / `--danger-line`，`--success` / `--success-bg`，`--warning` / `--warning-bg` / `--warning-line` | 错误、成功、警告状态；状态同时提供文本或图标 |
| `--mark-bg`、`--chip-bg` / `--chip-line` / `--chip-text`、`--teal` / `--teal-bg`、`--purple` / `--purple-bg` | 高亮、标签、分类图标 |
| `--overlay` / `--shadow` / `--intro-bg` / `--intro-line` / `--surface-translucent` | 遮罩、阴影、引导卡片 |

- 亮色角色继承白色内容面、浅灰背景 `#f5f7fb` 与蓝色主操作 `#245fdd`。暗色是一套独立色板（深色表面、浅色正文、独立的图表八色序列）。
- 角色同时映射到 Element Plus 变量（`--el-bg-color`、`--el-bg-color-page`、`--el-text-color-primary`、`--el-text-color-secondary`、`--el-border-color`、`--el-color-primary`、`--el-color-danger` 等）；新增 Element Plus 组件时直接继承这些变量。
- 在 `--action` 背景上的文字或图标必须使用 `--on-action`，不要写死白色；暗色下 `--action` 为浅蓝，`--on-action` 为深色，保证按钮对比度。
- 新颜色角色必须在 `:root, [data-theme="light"]` 和 `[data-theme="dark"]` 同步定义，并在 `src/stores/theme.test.ts` 的对比度用例中补充中英文正文至少 4.5:1 的配对。
- Markdown 编辑器使用 `:theme="theme.resolved"`，预览变量由 `theme.css` 覆盖；ECharts 图表通过 `chartColors(theme.resolved)` 读取背景、文字、边、节点边框、提示框和独立色板，导出 PNG/SVG 使用同主题背景。切换主题只重绘，不重新请求数据，也保留笔记草稿、当前选中节点和导图缩放/平移位置。
- 图表同时保留可读文字摘要：导图文字大纲、图谱节点摘要与节点类型图例（含文字、数量和色块）。
- 减少动态效果偏好下，主题过渡和图表动画关闭（`transition-duration: 0s` / 图表 `animation: false`）；正常模式只保留轻量的颜色过渡。

### 验收与回退

1. 在顶栏和 `/settings` 依次设置跟随系统、亮色、暗色并刷新；改变系统外观，确认仅跟随系统模式随之变化，手动选择保持不变。
2. 在笔记输入未保存文字后切换主题，确认草稿、焦点和预览同步换色；重新加载页面不产生额外读取请求。
3. 在导图选中节点并缩放后切换主题，确认节点选中、缩放位置和文字大纲保留；在图谱检查节点类型图例和选中节点。
4. 在 1440px 与 768px 对照亮暗画面，检查正文与背景对比度、焦点轮廓、错误/禁用/悬停状态以及无横向溢出。需要手动留证时保存三组截图与对比度记录。
5. 回退到默认外观：在设置页选择「跟随系统」或清除浏览器 `study-buddy.theme` 即可，业务数据、图谱和导图结构不变。若需回退代码，还原前端 `theme.css` 引用与组件样式并重新执行 `npm --prefix frontend run build`。

### 自动验证命令

```sh
npm --prefix frontend run test -- src/stores/theme.test.ts
npm --prefix frontend run test -- src/components/MindmapTree.test.ts
PATH="$PWD/.venv/Scripts:$PATH" npm --prefix frontend run e2e -- e2e/phase-20.spec.ts
```

## 阶段 21 学习路径与排程

正式数据升级前先停写并备份 `data/`，数据库与 `.secret` 必须配套。阶段 21 的迁移为 `0017_paths.sql`，新增 `learning_path`、`path_stage`、`path_task`、`path_checkin` 表，首次启动后数据库版本为 17。旧程序不能直接打开版本 17 数据库；回退须停止新程序，另选目录用整套版本 16 数据及阶段 20 程序启动，保留版本 17 目录供核对。关闭自动重排只影响后续「重新排程」操作，已有任务、日期和完成状态继续可查看与导出。

从左侧「学习路径」或访问 [路径页](http://127.0.0.1:8000/paths) 填写学习目标、关联知识库、当前水平（入门/有基础/进阶）、每日分钟数、起止日期，并明确是否联动错题本。开始日期不能早于配置时区的今天，计划周期不超过 366 天；预算不足以排下全部任务时返回 422 并提示时间预算不足。生成走 `builtin.pathplan`（启用导入覆盖版时记录实际技能 id、版本与来源），输出按严格 JSON 校验阶段、任务类型和时长，校验失败重试一次且不落库。

排程规则：

- 阅读任务按资料标题与章节顺序分配，每项最多覆盖 2 个章节；练习任务关联章节并按每日分钟数折算题量，从同库题库优先抽取对应章节题目。
- 每天总时长不超过每日分钟数。开启错题联动时每天预留 20% 时间给复习，从拥有者的活跃错题按错次数降序、最近答错升序取 Top N，平摊到剩余计划日；已掌握、已剔除或不在关联库的错题不会排入。
- 关闭联动时不插入复习任务；开启但暂无活跃错题时给出可读空状态，不生成虚假复习任务。
- 固定时钟与时区设置共同决定「今天」和计划日：例如 UTC 18:00 在 `Asia/Shanghai` 已属次日。打卡的连续天数和今日任务均按配置时区计算。

在路径页查看进度环（同时提供文字摘要）、阶段条、今日任务、连续打卡与今日分钟数。完成、跳过、延期会写入打卡记录，同一天重复打卡不增加连签；打卡和重新排程都要携带计划修订号，修订号过期返回 409 且不会覆盖已完成任务。重新排程只调整未开始的 `todo` 任务，已完成或已跳过任务的日期、完成时间与时长保持不变；超前完成时后续错题复习会前移到更早日期。延期默认顺延一天，也可提交 `to_date`，新日期需晚于当前日期且不晚于计划结束日期。

「导出 Markdown」下载带日期、任务状态、关联章节阅读链接、练习与错题本入口及题号的清单。阅读任务跳转 `/reader/{document_id}`，练习跳转 `/quiz?kb_id=`，复习跳转 `/wrongbook?kb_id=`；资料被删除、题目失效或来源授权变动后，页面显示「目标不可用」且不再提供跳转链接。

路径仅拥有者可见；管理员在成员管理的只读记录（`GET /api/v1/members/{id}/records?type=paths`）中可核对成员的计划日期、目标与导出内容。撤销某库授权后成员的路径列表、详情、打卡、重排与导出均返回 404 且不泄露标题，后台记录保留；重新授权后按原归属恢复。`python -m app.cli seed` 在示例库、20 道演示题之外幂等创建固定示例路径，重复运行保留一个示例库、20 题与一条路径。

| 请求 | 用法 |
| --- | --- |
| `GET /api/v1/paths` | 列出本人且关联库仍可访问的学习路径。 |
| `POST /api/v1/paths` | 提交 `goal`、`kb_ids`、`level`、`daily_minutes`、`start_date`、`end_date`、`review_enabled` 生成计划。 |
| `GET /api/v1/paths/{id}` | 读取阶段、任务、进度、连签、今日任务与目标可用性。 |
| `POST /api/v1/paths/{id}/checkin` | 提交 `task_id`、`action`（`done`/`skip`/`postpone`）、`revision`，可选 `duration_s` 或 `to_date`。 |
| `POST /api/v1/paths/{id}/reschedule` | 提交 `revision`，从未开始任务起重排并前移可提前的复习。 |
| `GET /api/v1/paths/{id}/export` | 下载 Markdown 清单。 |

### 自动验证命令

```sh
python -m pytest backend/tests/test_paths.py
npm --prefix frontend run test -- src/views/PathsView.test.ts
PATH="$PWD/.venv/Scripts:$PATH" npm --prefix frontend run e2e -- e2e/phase-21.spec.ts
```

## 阶段 22 学习工作台

本阶段不新增数据库迁移，`user_version` 保持 17。首页 `/` 从占位目录切换为工作台，展示当前库与当前身份范围内的今日任务、统计、最近入库、待复习和状态。回退时停止服务，保留数据目录；可将首页恢复为原先的导航占位或直接访问各模块入口，已有任务、错题、资料与路径数据不受影响。

### 范围与安全

- `GET /api/v1/stats/overview` 接受可选 `kb_id`。省略时汇总当前身份可读的全部知识库；指定无权访问或不存在的库返回 `404`（`code: 2004`），不返回库名或资料标题。
- 统计只计入共享资料和调用者自己的个人资料：文档、当前活跃索引分片的块数、图谱可见实体和本人问答会话数。同一知识库中其他成员的私人文档、块、问答、错题、学习路径与今日任务不会计入，也不会出现在响应文本里。管理员在普通工作台中同样只看到共享资料与自己的记录。
- 今日任务来自本人学习路径中 `due_date` 等于配置时区「今天」的任务，并附带 `path_id`、`path_revision` 供完成、跳过、延期操作；无计划时返回 `plans.has_plan: false`。
- 待复习只取本人 `status='active'` 的错题（按错次降序、最近答错升序，最多展示 5 条，`pending_review` 为总数）。最近入库列出配置时区最近 7 天内更新的共享或本人资料（最多 5 条），按本地日期展示；失败记录返回 `status: "failed"`、`error` 与 `/libraries/{kb_id}` 重试入口。
- `service` 字段仅管理员可见，包含模型自检状态、存储健康、共享资料的失败入库队列与处理入口。成员响应中不包含 `service`、`failed_ingestions`、`storage` 或模型状态字段；顶栏「模型」状态入口也只向管理员显示。
- 响应包含 `features.backup`（未配置，待开发 · 阶段 24）和 `features.wechat`（待开发 · 阶段 25）占位状态，以及 `errors` 区块错误映射。数据库不可用或探测失败返回 `503`（`code: 5002`），与 `state: "empty"` 的空库状态区分；单个区块异常时其他区块仍返回并标记 `errors.<区块>`。
- 今天任务与最近入库的日期边界、本地日期都使用系统设置时区（例如 UTC 18:00 在 `Asia/Shanghai` 已是次日）。切换时区后刷新工作台，今日任务与最近 7 天窗口按新时区重新计算。

### 首页交互

1. 在顶栏切换知识库或直接打开 `/` 后，工作台按当前库重新请求；切库前发出的旧响应即使最后返回也不会覆盖当前库和当前账号的内容，切库时先清除已无权区块的旧数据。
2. 今日任务复用路径页的完成、跳过、延期操作与打卡修订号；「学习路径」链接进入 `/paths` 可重新排程。点击任务目标进入既有阅读、练习或错题页；题目或资料失效时显示「目标不可用」。
3. 最近入库的失败记录与侧栏失败队列均进入 `/libraries/{kb_id}` 的文档列表重试入口；正常资料进入 `/documents/{id}/preview`。待复习条目与「错题本」链接进入 `/wrongbook`。
4. 无授权库时成员看到「暂无可访问的知识库」并引导联系管理员；管理员看到「还没有知识库」并可前往新建。已授权空库显示「当前知识库还没有资料」与导入、制定计划入口。服务不可用时显示错误说明、重试与返回知识库动作；单个区块失败时只在该区块显示重试，其余链接仍可使用。
5. 管理员打开 `/` 进入工作台，点击「首启向导」才进入 `/onboarding`。已保存且自检通过的模型可直接进入建库步骤。成员登录后落在工作台，按授权库展示数据，等待管理员完成设置时保留原有等待提示。
6. 页面仅使用 `theme.css` 的颜色角色，1440px 为任务、统计与双列资料/错题加侧栏状态，768px 折叠为单列且不出现横向滚动；亮暗主题与键盘导航沿用全局样式。

| 请求 | 用法 |
| --- | --- |
| `GET /api/v1/stats/overview?kb_id=` | 汇总授权范围内的今日任务、统计、最近入库、待复习、功能占位状态与管理员服务状态。 |

### 自动验证命令

```sh
python -m pytest backend/tests/test_dashboard.py
python -m ruff check backend
npm --prefix frontend run test -- src/views/DashboardView.test.ts src/router/features.test.ts src/components/CommandPalette.test.ts
PATH="$PWD/.venv/Scripts:$PATH" npm --prefix frontend run e2e -- e2e/phase-22.spec.ts
```

## 阶段 23 数据导出、导入与迁移

本阶段新增 `0018_backup.sql`，数据库版本升至 18，建立 `backup_job`、`restore_job`、`restore_kb_map`、`restore_account_map`、`restore_state` 表。升级前停止写入并保存整个数据目录（包含 `.secret`），使用阶段 22 数据与程序保留可回退副本；旧版程序不得直接打开版本 18 数据库。阶段 24 将复用这些备份/恢复记录表。

管理入口为 [数据管理](http://127.0.0.1:8000/settings/data)（仅管理员），知识库卡片也提供单库「导出」入口。成员访问接口返回 403，页面只显示无操作权限提示。

### 导出

- 支持全量（`scope=full`）或单库（`scope=kb` + `kb_id`）。导出期间持有数据库写锁并采集 SQLite 一致快照，并发写入等待快照完成后继续；逻辑复制白名单表生成干净 `app.db`，打包原件、向量/图谱/KV、归属关系及全量模式下的可导入技能。
- 绝不包含：密码哈希、邀请与重置令牌、登录会话、邀请绑定、应用 `.secret`、`pending_embedding`、设置表中的加密凭证、日志、备份、临时文件、原始 `app.db` 或其 WAL/SHM。`app_user.password_hash` 置空；`settings.json` 使用非密钥白名单字段，不含 `api_key`、`base_url`。
- 单库包只包含所选库的文档、片段、队列、试卷、错题、路径及文件；涉及其他库的跨范围试卷和派生记录（作答、错题、路径）整项排除，并在清单 `excluded` 中给出数量。全量包才携带 `skills/imported/` 与导入技能记录。
- 文件名为 `study-buddy-backup-{YYYYMMDD-HHmm}-{full|kb-<kb_id>}.zip`，位于 `data/exports/{job_id}/`。后台任务记录进度与阶段，下载接口重新校验管理员身份。清单 `manifest.json` 记录格式主版本、应用版本、架构版本、带时区导出时间、范围、库列表、表/文件计数、排除计数与每个文件的 SHA-256 和大小。
- 凭证不会迁移到目标环境：模型、联网、微信等凭证需在目标环境系统设置重新配置。

| 请求 | 用法 |
| --- | --- |
| `POST /api/v1/export/jobs` | 管理员提交 `{ "scope": "full" }` 或 `{ "scope": "kb", "kb_id": "..." }`，返回 202 和任务进度。 |
| `GET /api/v1/export/jobs` | 列出最近导出任务。 |
| `GET /api/v1/export/jobs/{id}` | 读取进度、阶段、错误和清单摘要。 |
| `GET /api/v1/export/jobs/{id}/download` | 下载完成的备份包，再次校验管理员权限。 |

### 导入预检与冲突处理

1. 在 `/settings/data` 选择 ZIP 备份包，服务端写入 `data/imports/{restore_id}/package.zip` 并解包预检。逐项校验：ZIP 可读、清单格式与主版本（仅支持主版本 1，架构版本不得高于当前 18）、路径越界、符号链接条目、重复文件、声明与实际解压字节数/文件数、每个文件大小和 SHA-256、`app.db` 完整性与版本、禁止包含凭证/会话/设置密钥，以及 `settings.json` 不得有敏感字段。失败返回 422，原活动数据不变。
2. 预检预览列出范围、库/文档/片段数量、排除计数、同名库冲突与账号映射。冲突处理可选：
   - 新建副本（默认）：为导入库分配新 ID 并重映射文档、块、笔记、问答、题目、试卷、作答、错题、路径、附件、引用与个人分区；同名冲突时自动追加「(导入)」等后缀，保留目标已有库。
   - 覆盖同名库：需先确认；提交前自动生成并校验 `data/exports/pre-import-*.zip` 恢复前副本，校验失败立即终止且原库可用。覆盖保留目标库现行 `kb_member` 授权，不采用源包授权；源包授权仅出现在报告中作参考。
   - 跳过同名库：仅导入不冲突的库。
3. 导入账号按用户名映射：管理员映射到目标管理员；已有同名成员标记待核对；不存在则新建禁用且无口令的成员账号，标记待核对。管理员在[成员管理](http://127.0.0.1:8000/settings/members)的「导入账号归属」确认或隔离；待核对/已隔离账号即使持有原口令也不能登录，已有会话失效。新库不会自动授予任何成员权限。
4. 新库同时重映射账号、库、文档、块、索引目录、`kv_store_text_chunks.json` 引用、路径任务引用和个人分区目录 `rag/{kb_id}/personal/{user_id}`。无法证明归属的记录或个人分区被移入 `data/imports/{id}/quarantine/`，在报告中计数，相关索引标记待重建。
5. 恢复索引时比较目标环境当前 Embedding 模型与维度：一致则复用，不一致或未配置则标记「待重建」（`pending` 摘要并在报告中给出 `index_rebuild` 入口），可在恢复报告或系统设置触发重建。

### 暂存、切换与断点恢复

- 先在 `data/imports/{id}/stage/` 暂存转换后的数据库与文件；`restore_job` 依次持久化状态 `staged` → `switched` → `verified`。切换阶段持有写锁、清理索引缓存、关闭并重新打开 SQLite 句柄，将库文件与数据库在同一快照标记下原子提交：数据库 `restore_state.committed_snapshot`、原件与索引目录的 `.restore-snapshot` 文件写入同一快照 ID，防止旧数据库搭配新索引。
- 每次切换前在暂存目录保存 `rollback/app.db` 并暂存被覆盖目录。进程在任一节点中断后，下次启动自动执行恢复：
  - `staged`：尚未触碰活动数据，清除暂存并标记失败，原库与索引继续可用。
  - `switched`：校验数据库与原件/索引快照标记一致则继续完成 `verified`；不一致则用回退副本与暂存目录恢复切换前数据并标记失败。
  - `verified`：清理暂存目录，保持已校验数据。
- 不要手工删除 `data/imports/` 中处于 `staged`/`switched` 的目录，否则重启无法完成校验或回退。可先停止服务、整体复制 `data/`，再排查。

| 请求 | 用法 |
| --- | --- |
| `POST /api/v1/export/import/preflight` | 管理员上传 multipart `file`，保存预检并返回 `token`、清单摘要、冲突与账号预览。 |
| `POST /api/v1/export/import/commit` | 提交 `{ "token": "...", "mode": "new|overwrite|skip", "confirm": bool }`。覆盖同名库必须 `confirm: true`。返回持久化恢复任务与报告。 |
| `GET /api/v1/export/import/jobs`、`GET /api/v1/export/import/jobs/{id}` | 查看导入任务状态与报告。 |
| `GET /api/v1/members/ownership` | 管理员查看导入账号归属映射（待核对/已核对/已隔离）。 |
| `POST /api/v1/members/ownership/{id}` | 提交 `{ "verified": true|false }` 确认归属（启用成员）或隔离（停用并撤销会话）。 |

恢复报告包含：导入/跳过库及索引状态、凭证重配提示、成员归属核对链接、索引重建入口、排除计数、隔离计数、恢复前副本文件名和源包授权参考。

### 手动验收与回退步骤

准备三个独立目录：源环境、目标环境和回退副本（各用独立 `APP_DATA_DIR`，不同时写同一目录）。源环境保留管理员和两名成员授权，导入一份带跨库试卷样本的数据。

1. 管理员在 `/settings/data` 执行全量导出，再对单个库执行导出。核对文件名、清单文件数量与 SHA-256；确认单库包内不出现其他库名称、独有标记、另一库附件、凭证或日志。
2. 在目标空数据卷启动并登录，上传全量包查看预检，提交导入；在系统设置重新配置 Embedding 等凭证，在成员页核对归属并授予所需库权限。对照原件预览、搜索命中、试卷、作答记录和学习路径。上传损坏 ZIP 应显示错误且目标原库仍可访问。
3. 在含同名库的测试环境分别预览新建、覆盖、跳过。覆盖必须经过危险操作确认并生成 `data/exports/pre-import-*.zip`；验证目标库 `kb_member` 授权未因源包改变，待核对成员的既有账号不能登录。在 `staged`、`switched`、`verified` 三处模拟中断（自动化测试通过 `crash_point` 覆盖）：重启后分别保持原数据、继续校验或完成清理；篡改快照标记时能回退到切换前数据。
4. 在 1440px 与 768px 检查预检明细、冲突选项、失败反馈、恢复报告与危险操作确认，亮暗主题均使用 `theme.css` 角色且无横向滚动；成员在 `/settings/data` 不看到导入导出控件。
5. 回退：发现问题时停止服务，保留当前数据目录。若处于暂存阶段，重启后自动丢弃暂存并保留原数据；若已覆盖提交，用 `data/exports/pre-import-*.zip` 导入匹配应用版本，或停止服务后用验收前完整数据目录副本恢复，再重新核对授权与凭证。回退操作不应直接覆盖唯一原件。

### 自动验证命令

```sh
./.venv/Scripts/python.exe -m pytest backend/tests/test_backup_export.py backend/tests/test_backup_restore.py
./.venv/Scripts/python.exe -m ruff check backend
./.venv/Scripts/python.exe -m pytest backend/tests
npm --prefix frontend run test
npm --prefix frontend run build
PATH="$PWD/.venv/Scripts:$PATH" npm --prefix frontend run e2e -- e2e/phase-23.spec.ts
```

## 阶段 24 定时备份与恢复

本阶段不新增数据库迁移，`user_version` 保持 18，复用阶段 23 的 `backup_job`、`restore_job`、`restore_state` 等表与设置表键值（`backup_schedule`、`backup_schedule_state`）。未引入外部调度依赖：调度器随应用生命周期在进程内启停，读取应用可控时钟与设置时区，不修改锁文件或 Python 依赖。升级前仍建议停止写入并保留整个 `data/`（含 `.secret`）供回退。

### 调度与留存规则

- 默认每日 03:00（按系统设置时区）执行一次全量备份；可在 `/settings/data` 的「自动备份」或接口关闭、改时间、改计划时区、改目录与保留份数。服务未运行或重启时不会补跑错过的计划，同一天的计划日期作为运行标识，重复触发或重启不会重复生成同一次定时快照。
- 备份包保存在配置目录（默认 `data/backups/{job_id}/`），自动备份命名为 `study-buddy-auto-{YYYYMMDD-HHmm}.zip`，手动备份为 `study-buddy-manual-{YYYYMMDD-HHmm}.zip`，恢复前副本为 `study-buddy-pre-restore-{YYYYMMDD-HHmmss}.zip`。目录必须位于 `data/` 内，且不能使用 `uploads`、`rag`、`skills`、`exports`、`imports`、`logs` 等保留目录。
- 备份前检查数据估算大小与磁盘剩余空间：剩余空间需不小于估算大小的 1.5 倍，且备份不能超过单份上限（默认 2GB，可配置）。不足或超限时任务记为失败并保存原因，页面与工作台显示失败状态，不删除原有可用备份，也不阻塞其他功能。
- 每次备份复用阶段 23 的 SQLite 一致快照与数据库写锁：快照期间写入排队，释放后继续；备份任务持有 `lifecycle_lock`，清理任务在备份期间自动顺延。只在新的自动备份通过 ZIP 清单/哈希与数据库完整性校验后轮转旧备份；新备份失败或校验失败时保留原来的可恢复副本。
- 启动时与每次备份成功后执行留存巡检，仅删除服务标记且登记成功的最旧自动备份（默认保留 7 份，可设 1–30）。手动备份、恢复前副本以及目录中非服务登记的用户文件不会被定时留存删除；目录内容冲突或删除失败时保留该副本并顺延到下次巡检。
- 备份目录不进入任何备份包；备份任务与恢复校验不会递归打包 `data/backups`。

### 从备份恢复

在 `/settings/data` 的备份记录中点击「恢复」，必须输入精确的 `RESTORE` 后才提交；默认按「覆盖同名库」处理。服务端先对所选备份包做与导入相同的预检与完整性校验，再强制生成并校验一份 `pre-restore` 恢复前副本；预检失败或恢复前副本失败时立即终止，活动数据不变。恢复完成后报告包含恢复前副本文件名、导入库与索引重建状态，模型、联网和微信凭证需在目标环境重新配置。恢复前副本不会随定时留存轮转。

### 界面与工作台

- `/settings/data`（仅管理员）提供启用、备份时间、计划时区、备份目录、保留份数设置，展示当前生效时区与目录、最近备份、磁盘剩余与备份占用；列表展示触发方式、时间、大小、耗时、状态与操作（下载、恢复、删除），失败行直接展示失败原因。成员访问接口返回 403，页面不显示备份控件。
- 工作台「功能状态」显示真实备份状态（成功/进行中/失败/尚未备份）；最近一次备份失败时显示「备份失败」徽标、失败原因与「查看失败原因」链接，跳转 `/settings/data`。微信仍显示阶段 25 占位。
- 页面只使用 `frontend/src/styles/theme.css` 颜色角色，1440px 与 768px、亮暗主题下无横向溢出；恢复确认对话框打开时焦点在 `RESTORE` 输入框，未输入正确确认文本前提交按钮禁用。

| 请求 | 用法 |
| --- | --- |
| `GET /api/v1/backups/schedule` | 读取备份计划配置、生效时区、目录、下次运行时间、最近备份与磁盘统计。 |
| `PUT /api/v1/backups/schedule` | 更新 `enabled`、`time`（HH:MM）、`timezone`（留空跟随系统）、`path`、`retention`（1–30）、`max_size_bytes`；非法路径、时区或范围返回 422。 |
| `GET /api/v1/backups` | 列出自动、手动与恢复前备份任务，含触发方式、状态、大小、耗时、计划日期与失败原因。 |
| `POST /api/v1/backups/run` | 立即创建手动全量备份，返回 202 与任务；已有备份或导出锁时返回 409。 |
| `GET /api/v1/backups/{id}` | 读取备份任务进度、状态与结果。 |
| `GET /api/v1/backups/{id}/download` | 下载已完成的备份包，再次校验管理员权限与受管路径。 |
| `DELETE /api/v1/backups/{id}` | 删除服务登记且已完成的备份文件与记录；运行中或受管范围外的路径返回 409/404，不删除数据目录外文件。 |
| `POST /api/v1/backups/{id}/restore` | 提交 `{ "confirm": "RESTORE", "mode": "overwrite|new|skip" }`（默认 `overwrite`）；强制生成恢复前副本并返回恢复任务与报告。 |

### 手动验收与回退步骤

1. 在独立数据目录启动应用，打开 `/settings/data` 的「自动备份」。将计划时间设为临近时点、计划时区与系统时区分别核对、保留份数设为较小值（如 2），准备至少一份校验通过的副本并记录计划时区、触发时间、保留数与恢复前快照。
2. 等待或通过可控时钟推进到计划时间，确认自动生成 `study-buddy-auto-*` 备份并按保留份数清理旧自动包；点击「立即备份」核对 `study-buddy-manual-*` 的命名、状态、大小与耗时；目录中放置的用户文件与手动/恢复前副本不应被留存清理。
3. 选择一份备份点击「恢复」，确认不输入 `RESTORE` 时无法提交；输入后提交，确认列表出现新的 `pre-restore` 副本，恢复报告显示恢复前副本与凭证重配提示。记录恢复前后库与数据变化。
4. 在 1440px 与 768px、亮暗主题下检查长路径、时间字段、失败原因、空间提示与确认焦点，页面无横向滚动。
5. 模拟磁盘不足（剩余空间小于估算 1.5 倍）和超出单份上限：核对任务失败原因、工作台「备份失败」徽标与跳转链接、旧备份仍可下载与恢复、备份期间排队写入继续、清理任务顺延。再以真实定时包恢复到独立数据卷，重新配置凭证，核对授权、文件、检索与学习记录，确认备份目录未被递归打入包内。
6. 回退：停止服务，暂停自动备份计划（关闭启用），保留最后成功的备份与 `pre-restore` 副本；修复空间或配置后从上一份验证通过的备份继续。需要放弃本阶段代码时，保留版本 18 数据目录，按阶段 23 方式用旧程序与数据副本启动；不要手工删除 `data/imports/` 中尚未完成的恢复任务目录。

### 自动验证命令

```sh
./.venv/Scripts/python.exe -m pytest backend/tests/test_backup_scheduler.py
./.venv/Scripts/python.exe -m ruff check backend
./.venv/Scripts/python.exe -m pytest backend/tests
npm --prefix frontend run test
npm --prefix frontend run build
PATH="$PWD/.venv/Scripts:$PATH" npm --prefix frontend run e2e -- e2e/phase-24.spec.ts
```

## 阶段 25 微信助手

本阶段新增迁移 `0019_wechat.sql`，数据库版本升至 19：`qa_session` 增加 `channel`（默认 `web`）与 `wechat_user`，并新增 `wechat_allow`（白名单与绑定应用账号）、`wechat_inbound`（入站消息去重）、`wechat_outbound`（分段发送与确认状态）、`wechat_log`（最近 50 条脱敏日志）和 `wechat_state`（持久化游标与待核对答案等运行状态）。现有 Web 会话默认 `channel='web'`，行为保持不变。升级前停止服务并保留整个 `data/`（含 `.secret`）。

### iLink 协议与连接状态

- 协议基地址默认 `https://ilinkai.weixin.qq.com`，前缀 `/ilink/bot/`，请求体 `base_info.channel_version=2.0.0`；接口：`get_bot_qrcode?bot_type=3`、`get_qrcode_status?qrcode=...`、`getupdates`、`sendmessage`。请求头包含 `AuthorizationType: ilink_bot_token`、登录后的 `Authorization: Bearer <bot_token>` 以及每次随机生成的 `X-WECHAT-UIN`（base64 数字）。协议字段集中在 `backend/app/wechat/ilink_client.py`，可一行调整版本常量。
- 登录状态机：`IDLE → WAITING → SCANED → CONNECTED`，异常时为 `EXPIRED` 或 `ERROR`。扫码状态轮询与消息长轮询是两个独立 asyncio 任务，每个循环持有自己的停止事件；已有健康循环不重复启动。扫码状态请求超时 30 秒，消息长轮询超时 40 秒，发送超时 15 秒；临时网络错误按退避重试，不丢弃凭证。
- 扫码确认后将会话写入受控目录 `data/wechat/ilink_session.json`（`bot_token / base_url / bot_id / user_id / saved_at`，目录权限 0700、文件 0600）。服务重启从该文件恢复为 `CONNECTED` 并直接进入长轮询，**启动时不主动发请求验活**；长轮询或发送返回 `-14` 时转为 `EXPIRED` 并删除会话文件。断开连接同样删除会话文件；重新扫码会清空旧凭证。
- 防自激：跳过 `message_type==2` 的 Bot 消息与自己 `client_id` 前缀（`echo-`）的回送消息。入站消息按 `message_id` 写入 `wechat_inbound` 持久化去重，游标在本批消息处理完成后才持久化，重复投递或重启重放不会重复回复。发送超时或网络错误时保留 `unconfirmed` 待核状态，**不会无条件重发**；`failed` 与 `confirmed` 分段均保留供诊断。
- 凭证只在服务端使用：状态快照、日志和接口响应不返回 token、二维码内容或 `context_token`；日志写入前按 token、`Bearer`、`context_token` 等模式脱敏。通道异常不会阻塞 Web API 或数据库访问。

### 白名单、指令与分段

- 白名单由管理员维护（`wechat_allow`）：微信用户 ID、绑定应用账号、备注、默认库、启用开关。绑定应用账号下拉来自 `GET /api/v1/wechat/accounts`，包含管理员本人与所有已启用的成员账号（本地模式未邀请成员时也可绑定管理员账号）；**不会自动绑定第一个发信人**。未加入白名单、绑定被停用或绑定账号已停用的消息统一回复 `未授权。你的 ID：{user_id}，请让管理员把该 ID 加入白名单`，记录日志但不调用模型、不新建会话。
- 每条入站消息和每个即将发送的分段都会重新核对绑定账号启用状态与该库授权。默认库被撤权时提示 `#库` 选择其他已授权库；回答生成期间若账号或库授权被撤销，后续分段立即停止发送，网页其他库仍可正常使用。
- 指令路由（`backend/app/wechat/dispatcher.py`）：`#搜 关键词`（当前库前 5 条标题与片段）、`#题 5 单选 难度3`（调用 `builtin.quiz` 出题，推送题干与选项并折叠答案，回复 `答案` 揭示）、`#规划`（当前路径今日任务摘要）、`#库 名称`（从已授权库切换默认库并新建会话）、`#记录`（最近 10 条本人微信会话）、`#记录 N`（摘要各截断 300 字）、`#导出` / `#导出 N`（按设置时区与来源生成 Markdown 文本，超长按 6.11 规则切分并在每条前标注 `(i/N)`）、`#帮助`。文件级导出不实现，回复 `完整导出请在网页端：问答 › 记录 › 导出`。
- 普通文本走微信快速问答：跳过 Query 改写（不发起改写请求）、显式关闭思考（请求体 `enable_thinking=false`，DeepSeek 使用等价 `thinking.disabled`）并压低 temperature、`stream=true` 流式生成；句末（`。！？!?`）/换行或累计达到阈值（默认 120 字）即切分成段发送，最多 8 条；超出后第 8 条截断合并并以 `（内容较长，请在网页端查看完整回答）` 结尾，完整回答补 `（完）`。快速模式参数与默认库在 `/wechat` 或 `GET/PUT /api/v1/wechat/settings` 配置。
- 每用户内存锁串行处理，同一用户连发按序排队；全局并发信号量 3。完整回答保存在 `qa_session(channel='wechat')` 与 `qa_message` 中，网页 `/qa` 可按渠道筛选（全部/网页/微信）并受同一账号与库授权约束，即使推送正文被截断，网页仍可查看完整结果与导出。

### 页面、工作台与记录归属

- `/wechat`（仅管理员）：连接状态徽标、本地渲染二维码 PNG（`GET /api/v1/wechat/qr.png` 离线生成，不依赖外网或外部二维码服务）、重新连接/断开、白名单表格维护、默认知识库、推送上限与单条阈值、最近 50 条脱敏日志，以及跳转 `/qa?channel=wechat` 的记录入口。成员打开该页只看到「仅管理员可管理微信连接」，调用 `status/allow/messages/settings` 等接口返回 403。
- 工作台「功能状态」显示真实微信状态（未连接/等待扫码/已连接/会话过期/连接异常），失败或过期时显示原因与 `/wechat` 入口；成员只看到中性的微信助手入口，不包含通道健康信息。顶栏微信状态点显示管理员连接状态并链接到 `/wechat`。
- 微信记录随阶段 23 全量包与阶段 24 自动备份导出和恢复：包含 `qa_session/qa_message` 的渠道字段、`wechat_allow`、`wechat_inbound`、`wechat_outbound`、`wechat_log`，并重映射应用账号、知识库与会话 ID。`data/wechat/` 下的登录凭证、二维码内容与游标不进入任何备份包（`wechat_state` 被排除）。恢复到目标端后，导入的白名单绑定一律置为停用（`enabled=0`），目标端保留自己的 `ilink_session.json`，不会复用源凭证或自动启用绑定，需管理员重新配置和重新启用。

| 请求 | 用法 |
| --- | --- |
| `POST /api/v1/wechat/login` · `POST /api/v1/wechat/logout` | 管理员获取登录二维码并开始扫码轮询 / 断开并清除会话凭证。 |
| `GET /api/v1/wechat/status` · `GET /api/v1/wechat/qr.png` | 管理员读取连接状态快照 / 获取当前登录二维码 PNG（过期或无码返回 404）。 |
| `GET /api/v1/wechat/messages` | 管理员读取最近 50 条脱敏消息日志。 |
| `GET /api/v1/wechat/accounts` | 管理员读取可绑定的启用应用账号（含管理员本人与成员）。 |
| `GET /api/v1/wechat/allow` · `POST /api/v1/wechat/allow` · `PATCH /api/v1/wechat/allow/{user_id}` · `DELETE /api/v1/wechat/allow/{user_id}` | 白名单列表、新增、修改（绑定账号/默认库/备注/启停）与删除。 |
| `GET /api/v1/wechat/settings` · `PUT /api/v1/wechat/settings` | 默认库、推送上限（1–8）、单条阈值（20–1000 字）。 |
| `GET /api/v1/wechat/records` · `GET /api/v1/wechat/records/{session_id}/export?fmt=md` | 当前账号有权的微信会话列表与 Markdown 文本导出（网页 `/qa` 同样按渠道筛选）。 |

### 测试替身边界与真实账号手动验收

- 自动化测试使用 `httpx.MockTransport` 模拟 iLink 协议（`get_bot_qrcode / get_qrcode_status / getupdates / sendmessage`）与模型提供方，以及模拟发送通道；只验证状态机、超时重试、单任务守卫、去重与游标顺序、授权复核、分段规则、脱敏与备份恢复等时序/业务规则，无法替代真实微信端可见时延。`frontend/e2e/phase-25.spec.ts` 拦截 API 验证页面交互，不发起真实微信请求。
- 真实账号验收准备：独立 `APP_DATA_DIR`、获准微信测试账号、支持关闭思考的 LLM、合成资料；绑定两个权限不同的应用账号与一个未绑定身份。记录消息 ID、从收到消息到首条发送确认及手机微信端可见时间，首条应在 2 秒内并按顺序到达；普通长回答验证最多 8 条与「请在网页端查看完整回答」提示；截图与日志遮盖凭证、活动二维码和 `context_token`。
- 手动步骤：在 `/wechat` 扫码连接并绑定普通成员账号，分别发送问答与 `#搜/#库/#题/#规划/#记录/#导出/#帮助`，核对来源、私有记录、`答案` 揭示与首条时延；重启服务、短时断网后复测恢复；模拟会话过期（或等待 `-14`）确认页面提示重扫；撤销某库授权确认微信后续分段停止而网页仍可用；用未绑定身份与停用绑定账号确认拒绝提示且无模型调用/会话新增；在 1440px 与 768px、亮暗主题检查徽标、二维码加载/过期、白名单启停与最近日志。
- 备份恢复演练：源环境准备微信白名单、微信会话/消息与日志，全量导出并核对包内不含 `data/wechat/ilink_session.json`、token 与游标；在独立目标目录恢复，确认微信记录与渠道保留、账号和库 ID 已重映射、导入绑定为停用状态且目标端原有登录会话未被覆盖，重新配置凭证并重新绑定/启用后再验收。回退：在 `/wechat` 断开连接或停止服务，删除/替换受控 `data/wechat/` 凭证文件并切回上一个健康通道配置后重新扫码；Web 问答、历史与授权数据不受影响。回退旧版本时保留版本 19 数据目录并用升级前副本与旧代码另行启动，不要让旧程序直接打开新版本数据库。

### 自动验证命令

```sh
./.venv/Scripts/python.exe -m pytest backend/tests/test_wechat_connection.py backend/tests/test_wechat_dispatcher.py backend/tests/test_backup_restore.py
./.venv/Scripts/python.exe -m ruff check backend
./.venv/Scripts/python.exe -m pytest backend/tests
npm --prefix frontend run test
npm --prefix frontend run build
PATH="$PWD/.venv/Scripts:$PATH" npm --prefix frontend run e2e -- e2e/phase-25.spec.ts
```

## 阶段 26 总体验收与交付

本阶段不新增数据库迁移，数据库版本保持 19。总体验收记录见 [acceptance.md](acceptance.md)，交付清单与签收栏见 [release-checklist.md](release-checklist.md)。后续复核已在 WSL 的 StudyBuddy 发行版中找到 Docker。请查看[手动验收清单](manual-acceptance.md)与[最新复核](acceptance.md)，真实服务和测试替身分别登记。

### 问答评分与图谱排查

在「系统设置 → 检索」保存参数后执行向量校准。若配置了重排服务，按其输出选择 0–1 概率或 logits 并单独校准。校准读取应用内置的 `backend/app/rag/relevance.json`，向对应服务发送三组拟合、三组留出验证样本，不读取用户文档。自定义接口样本的两组都应同时有正负例，问题不重合。更换模型或阈值后应重新校准。校准失败先排查密钥、连接、分数语义和模型适配，不要仅为通过用例而降低阈值。

知识库问答先用已验证的重排结果，缺失时尝试已校准向量分，两者都不满足时按联网和常识顺序回退。RRF 仅排序。图谱需要对话模型，抽取时会将资料片段发送给该模型。旧资料显示部分就绪时，检查是否开启仅向量模式、对话模型是否配置以及是否可输出结构化内容，再按库重新抽取。操作涉及模型费用。

### 自动验证与 Windows 等价入口

```sh
./.venv/Scripts/python.exe -m pytest backend/tests/test_release_security.py
./.venv/Scripts/python.exe -m ruff check backend
./.venv/Scripts/python.exe -m pytest backend/tests
npm --prefix frontend run test
npm --prefix frontend run build
PATH="$PWD/.venv/Scripts:$PATH" npm --prefix frontend run e2e -- e2e/release.spec.ts
PATH="$PWD/.venv/Scripts:$PATH" npm --prefix frontend run e2e
```

`make check` 等价于 ruff + `pytest backend/tests` + `npm --prefix frontend run test`；`make e2e` 等价于 `npm --prefix frontend run e2e`。Windows 无 Make 时执行上述等价命令。`release.spec.ts` 使用独立隔离服务（18746 端口与临时数据目录）执行两次 `python -m app.cli seed`、上传长标题文档、搜索、阅读、讲解、笔记入库、问答、示例题组卷交卷、错题、生成含阅读/练习/复习的路径并打卡、导图生成保存、设置评分验证、主题持久化/对比度/减少动态与四视口（1440/1280/768/390）检查，同时覆盖错误/禁用/空/加载态与公网登录页错误恢复。

### 空卷部署、初始化与运营

1. **本机空卷**：准备空数据目录（独立 `APP_DATA_DIR` 绝对路径），执行 `docker compose -f docker/compose.yaml config --quiet`、`up --build -d`、`ps`；确认仅 `127.0.0.1:8000` 发布且健康检查为 `healthy`。首次启动自动建表、生成本机管理员与 `data/.secret`，在工作台点击「首启向导」，按三步流程配置模型/首库/导入示例库；`python -m app.cli seed` 仅用于专用演示环境，幂等生成示例库（3 文档）、20 道题和一条固定示例路径。
2. **公网空卷**：复制 `docker/.env.public.example` 为 `docker/.env.public`，填写 `PUBLIC_HOST`、`PUBLIC_BASE_URL`（https）、`ACME_EMAIL` 与独立 `APP_DATA_DIR`；确认 `config --quiet` 通过，先 `build study-buddy` 与 `run --rm study-buddy python -m app.cli init-admin`（输入管理员口令），再 `up -d --build`。核对仅 Caddy 发布 443/80、`study-buddy` 无主机端口、证书有效且 HTTP 跳转 HTTPS；管理员登录后从工作台点击「首启向导」完成配置，邀请两名成员并逐库授权。
3. **持久化与备份计划**：`app.db`、`.secret`、`uploads/`、`rag/`、`skills/`、`backups/`、`exports/`、`imports/`、`logs/`、`wechat/` 均在 `/app/data`。在 `/settings/data` 确认自动备份默认 03:00、保留 7 份、单份上限与磁盘空间检查；记录最近成功备份与恢复前副本。备份凭证不随备份迁移，目标环境在 `/settings` 重新配置模型/联网，在 `/wechat` 重新扫码并启用绑定。
4. **微信连接运营**：管理员在 `/wechat` 点击连接生成本地二维码，用获准微信账号扫码确认；在「白名单管理」将微信用户 ID 绑定到应用账号与默认库；核对连接状态、最近 50 条脱敏日志、快速模式默认库/推送上限/阈值；过期或 `-14` 后页面提示重扫，重新连接清除旧凭证。成员只能看到中性入口和自己的微信记录，不返回通道健康。

### 全量包迁移与授权恢复

1. 源环境准备好管理员、两名成员、共享库/专属库、笔记/问答/导图/试卷/错题/路径/微信记录后，管理员在 `/settings/data` 执行全量导出，记录文件名与清单摘要；确认包内不含 `.secret`、密钥、会话、日志、`data/wechat` 凭证或备份本身。
2. 目标空卷启动并登录（公网模式先 `init-admin`），在 `/settings/data` 上传全量包预检，按需选择新建/覆盖/跳过；提交后等待 `verified` 报告。凭证不会迁移，在目标环境重新配置 Embedding/LLM/Rerank/Tavily；若 Embedding 模型或维度不一致，按报告入口或 `/settings` 触发索引重建，重建完成前原索引不可用时保持明确状态。
3. 在 `/settings/members` 的「导入账号归属」逐个确认或隔离导入账号；新导入库默认不授予成员，管理员按目标环境重新逐库授权（覆盖同名库保留目标库既有授权）。对照原件预览、搜索命中、笔记/问答/导图/成绩/路径与微信记录归属，确认索引与资料一致后签收。
4. 回退迁移：不要用旧程序直接打开新版数据库。停止写入，保留当前数据目录与 `data/imports/` 未完成目录；使用 `data/exports/pre-import-*.zip` 或验收前整套数据副本在独立目录启动匹配版本，核对管理员、授权与凭证后重新开放入口。

### 故障演练手册

| 演练场景 | 触发与预期可辨认错误 | 恢复步骤 | 自动化证据 |
| --- | --- | --- | --- |
| 损坏备份 | 上传篡改/非 ZIP/越界/哈希不符包：预检返回 422 且不泄露内部错误；恢复前校验失败终止且活动数据不变 | 换用上一份通过校验的备份包或 `pre-import`/验收前数据副本；停止服务保留现场 | `test_backup_restore.py::test_preflight_rejects_corrupt_traversal_symlink_hash_and_version`、`test_backup_scheduler.py::test_new_backup_integrity_failure_keeps_previous_restorable_copy` |
| 索引重建 | 修改库/Embedding 配置后状态「待重建」；点击立即重建或按接口重建，期间旧索引继续可用，完成后再切换；中断/失败保留可用向量并显示失败原因可重试 | 修复模型凭证/磁盘后重试重建；必要时从备份恢复并标记待重建 | `test_libraries.py`、`test_ingestion.py`、`test_qa_stream.py`（模型/阈值变化校准失效）、`test_backup_restore.py::test_incompatible_embedding_marks_imported_index_for_rebuild` |
| 失效模型 | `/settings` 测试失败返回明确错误不入库；保存非法配置整体不生效，旧有效配置继续服务；问答/入库失败显示原因可重试 | 在 `/settings` 重新填写并测试通过后保存；检查首页/任务错题队列与失败入库重试入口 | `test_settings.py`、`test_qa_stream.py`、`test_release_security.py`（重排异常/缺分降级） |
| 停止入库 | 上传任务取消后状态与原因可见；停止/重启服务后未完成任务恢复队列；失败任务可单条/批量重试；单库串行且解析并发 2 | 重启服务触发 `recover()`，在库详情重试失败任务或重新上传 | `test_ingestion.py`（取消/重试/并发）、`test_foundation.py`（重启持久化） |
| 微信过期 | 长轮询/发送返回 `-14` 或会话文件缺失：状态转 `EXPIRED`，页面提示重扫，删除会话文件，Web 问答/历史与授权不受影响 | 在 `/wechat` 点击重新连接生成新二维码，扫码后恢复长轮询；必要时核对白名单与默认库 | `test_wechat_connection.py`、`test_wechat_dispatcher.py`、`test_dashboard.py`（工作台过期状态） |
| 恢复旧镜像配套快照 | 回退目标版本与旧数据快照匹配时启动成功；混用时启动校验/恢复回退或明确报错，不静默覆盖 | 停止服务→保存当前数据目录→在独立目录放入旧版本整套数据（含 `.secret`）与对应旧版本镜像/提交→核对 `/api/v1/health`、管理员与迁移版本→按验证步骤重新开放入口 | `test_foundation.py`（缺少匹配密钥/持久化）、`test_backup_restore.py`（staged/switched/verified 中断恢复与错配快照回滚） |

### 性能与界面交付核对

- 真实性能：在隔离数据目录与真实模型下执行 `prepare-search → search --dataset-size 10000` 与 `qa`，记录库 ID、模型/维度、机器、网络、冷暖状态、样本量、失败率与 P95/首字；微信在真实账号通道记录首条与发送确认。未达目标或缺少必需实测登记为阻塞，不能用替身输出签收。Tavily 关闭的部署以「联网分支替身验证 + 真实部署常识回退」为证据，启用 Tavily 的环境另行实测。
- 界面与无障碍：在 1440/1280/768/390 CSS px 检查登录、库/入库、搜索、问答、读者、出题、图谱/导图、主题与设置；核对长标题、表格内部滚动、层级/遮挡、对比度 ≥ 4.5:1、键盘焦点、禁用/加载/空态/失败与减少动态效果。阶段 26 已修复设置页主题 radio 窄屏溢出与 LLM 参数网格问题；截图与最终签收留待手动。
- 交接：发布前核对 [release-checklist.md](release-checklist.md) 的版本/配置/外部服务/复现命令与签收栏；最终签收通过后再更新计划索引成功条件。

## 自动验证


激活独立 Python 3.12 虚拟环境并确认 Node 20 在 PATH 中。Windows PowerShell 可先在当前终端执行以下命令。若采用常规安装，只需确保相应版本已在 PATH 中。

```powershell
$t = Join-Path $env:TEMP 'study-buddy-phase01-runtime'
$env:Path = "$t\python\cpython-3.12.13-windows-x86_64-none;$t\node\node-v20.20.2-win-x64;$env:Path"
if (!(Test-Path .venv\Scripts\python.exe)) { python -m venv .venv }
$env:Path = "$PWD\.venv\Scripts;$env:Path"
$env:PIP_CONFIG_FILE = "$PWD\docker\pip.conf"
```

以下命令在 Bash 和已准备的 PowerShell 中均可执行。PowerShell 如受脚本执行策略限制，将 `npm` 写为 `npm.cmd`。

```sh
python -m pip install -r backend/requirements.lock
python -m pip install --no-deps -e "backend[dev]"
python -m pip check
npm --prefix frontend ci
npm --prefix frontend exec -- playwright install chromium
python -m pytest backend/tests/test_foundation.py
python -m pytest backend/tests/test_settings.py
python -m pytest backend/tests/test_libraries.py
npm --prefix frontend run test -- src/router/features.test.ts
npm --prefix frontend run test -- src/components/ModelSettingsForm.test.ts
npm --prefix frontend run e2e -- e2e/phase-01.spec.ts
npm --prefix frontend run e2e -- e2e/phase-02.spec.ts
npm --prefix frontend run e2e -- e2e/phase-03.spec.ts
```

公共回归可运行 `make check` 和 `make e2e`，或执行等价命令。E2E 脚本会自动构建前端，单独验证构建可运行 `npm --prefix frontend run build`。

```sh
python -m ruff check backend
python -m pytest backend/tests
npm --prefix frontend run test
npm --prefix frontend run e2e
```

Playwright 在回环端口 18731 启动基础与设置测试应用，在 18732 启动离线提供者，在 18733 启动知识库测试应用，在 18734 启动独立的公网 HTTPS 测试应用。各应用使用各自的临时目录，避免设置变更互相影响。先确认这些端口空闲。无需提供模型密钥。公网测试在系统临时目录生成证书，不写入仓库。测试失败截图见 `frontend/test-results/`。如本机已装 Edge，可设置 `PLAYWRIGHT_CHANNEL=msedge` 复现浏览器问题。
