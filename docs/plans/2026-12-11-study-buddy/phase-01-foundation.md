# 阶段 01 · 项目基座与功能占位

**Status:** Done

**手动验收** · 通过

**需求依据** · §4、§7–§10、§6.22。

**Prerequisites:** 已审阅的 PRD v1.1。开发机具备 Python 3.12、Node 20、可用的 Docker Engine 和 Compose。

## 执行前检查

以下为重启前的排查记录。环境问题已解决，见[重启后复核](#重启后复核)。日常启动请按[运行手册](../../runbook.md)操作。

- 已初始化项目 Git 仓库，`HEAD` 尚无提交。计划索引已转换为执行技能要求的标题与文件链接格式。
- 已验证临时目录中的 Python 3.12.13 和 Node 20.20.2。恢复时将这两个便携式运行时用于本阶段命令。
- 2026-12-15 复查时，当前终端找不到 `docker.exe`，尚无法验证 Docker Engine 和 Compose。项目基座要求实际通过 Compose 启动、卷持久化与回环端口验收。待 `docker compose version` 和 `docker info` 均通过后，重新核对 Git 工作区及本次执行授权，满足条件后才能开工。本机脚本和容器各自验收。
- 以实际执行终端运行 `python --version`、`node --version`、`npm --version`、`docker compose version`、`docker info`。前两项必须匹配指定系列，后三项退出码为 0，Docker 服务端可用并支持 Linux 容器。任何一项未通过，保留 Blocked 和失败摘要。

### 2026-12-15 重启前的环境配置与恢复计划

- 已核验 26 个阶段、63 项任务和首次提交前的文件范围。Windows 10 22H2 x64 硬件虚拟化已开启。便携目录 `%TEMP%\study-buddy-phase01-runtime` 的 Python 3.12.13、Node 20.20.2 已验证，主机终端可运行 npm。
- 使用「容器化部署」目录内通过 Microsoft 签名验证的 MSI 安装 WSL 2.7.14.0，安装退出码 0。两个 Windows 可选功能均返回 3010，系统存在 RebootPending，HypervisorPresent 为 False。当前 `wsl --status` 返回 `WSL_E_WSL_OPTIONAL_COMPONENT_REQUIRED`。未自动重启，尚未启动 Linux、安装 Docker 或执行开发任务。
- C 盘空间有限，Ubuntu 24.04.5 镜像和准备脚本放在 `D:\WSL\StudyBuddy-Setup`。镜像与微软 WSL 分发清单 SHA256 一致，值为 `bb415d824822c4b878125729af451a5d18fb13d1cf5cbed9a7393ad64ac6039e`。脚本完成语法检查，实际安装待重启。

恢复时先在 Windows 确认虚拟机平台运行，复核脚本后执行以下命令。安装脚本仅面向 D 盘独立发行版 StudyBuddy，使用 Docker 官方 Ubuntu 软件源。若任一检查失败，保留阻塞状态并记录原因。

```powershell
wsl.exe --status
& 'D:\WSL\StudyBuddy-Setup\Prepare-StudyBuddy.ps1'
wsl.exe -d StudyBuddy -u root --exec docker compose version
wsl.exe -d StudyBuddy -u root --exec docker info --format '{{.OSType}}'
```

预期服务端返回 `linux`。在项目根目录通过同一 WSL 发行版执行 Compose，使用 Linux 可读的路径设置隔离卷。另在 Windows 复核本机脚本。重新核对 Git 和全部前置条件后，同步更新索引及阶段状态，再开始阶段 01。

### 重启后复核

Windows 端 Python 3.12.13、Node 20.20.2 和 npm 可用。已在 D 盘导入 StudyBuddy（Ubuntu 24.04，WSL 2）。Docker 官方源的密钥下载连接重置，改从 Ubuntu 签名软件仓库安装 docker.io、docker-compose-v2 和 docker-buildx。服务端返回 linux 29.1.3，Compose 2.40.3，Buildx 0.30.1。Linux 另备 Python 3.12、venv、Make 与 Node 20.20.2。上方的重启前阻塞已解除，无须重装。

## 交付边界

交付一个可在浏览器打开、能执行基础测试与持久化检查的应用壳。按[索引的页面映射](study-buddy.md#界面实现与手动验收映射)注册入口。未交付的页面共用占位组件，标明待开发阶段。

## 实施任务

### 01.1 搭建可复现的工程与测试入口

**Files:** `backend/pyproject.toml`、`backend/tests/conftest.py`、`frontend/package.json`、`frontend/package-lock.json`、`frontend/vite.config.ts`、`frontend/playwright.config.ts`、`.gitignore`、`backend/requirements.lock`、`Makefile`、`backend/tests/stub_server.py`、`.dockerignore`、`frontend/index.html`、`frontend/tsconfig.json`、`frontend/src/main.ts`、`frontend/src/App.vue`

- [x] 按 PRD 的 Python 3.12、Vue 3.5、Vite 6、TypeScript 和 Element Plus 初始化，将直接依赖和锁定版本写入清单。后端开发依赖包含 pytest、pytest-asyncio、Ruff，前端包含 Vitest 与 Playwright。为 npm 定义 build、test（Vitest run）、e2e（Playwright test）。配置只绑定回环地址的测试服务和每次新建的 APP_DATA_DIR。
- [x] 从根目录用 `python -m pip install -e "backend[dev]"` 安装到干净环境，生成含传递依赖的后端锁文件，在第二个空环境按[公共命令](study-buddy.md#公共验证命令)重装。首次以 `npm --prefix frontend install` 生成前端锁文件。执行 `npm --prefix frontend exec -- playwright install chromium` 准备浏览器。后续安装使用 ci。
- [x] 先建最小工具链并验证测试可发现，此步骤用安装、枚举测试和构建日志留证。其余行为先留失败断言，再让实现通过。固定后端运行及开发依赖到锁文件，前端提交 package-lock。提供 `make check`、`make e2e` 和 Windows 等价命令，测试用 OpenAI 兼容流式替身仅绑定回环，禁止读取真实凭证。忽略数据、环境文件、构建产物和测试报告，镜像构建上下文排除同类文件。

### 01.2 建立单进程服务、迁移与静态托管

**Files:** `backend/app/main.py`、`backend/app/core/config.py`、`backend/app/core/logging.py`、`backend/app/core/errors.py`、`backend/app/db/connection.py`、`backend/app/db/migrations/0001_base.sql`、`backend/tests/test_foundation.py`、`docker/Dockerfile`、`docker/compose.yaml`、`docker/pip.conf`、`frontend/.npmrc`、`start.bat`、`start.sh`

- [x] 先写失败用例验证健康接口、未知 /api 路径 404、前端子路由刷新、重启后迁移版本与管理员 ID 不变。建立配置、SQLite WAL/5000ms busy timeout、单写队列接口及本机管理员标识。Vite 构建输出 `backend/app/static`，FastAPI 挂载静态资源及 SPA fallback，API 返回独立错误响应。
- [x] Compose 默认绑定主机 127.0.0.1:8000、将相对 Compose 文件的 `../data` 挂到 `/app/data`，容器内启动单进程。按 §9 提供国内依赖源与可配置 Docker 镜像源，结构化日志脱敏轮转七天。start.bat/start.sh 共用同一配置，完成依赖检测、前端构建、本机启动。
- [x] 以 `APP_DATA_DIR` 明确区分任意验收目录和日常数据目录。Compose、Windows 和 shell 启动脚本使用同一配置语义。验收工作目录可通过环境变量选择，启动日志记录实际目录、迁移版本和运行模式。阶段 01 只允许本机模式，公网模式在阶段 04 实现。
- [x] 空目录仅创建基础迁移、稳定管理员和 `data/.secret`（只在缺失且未初始化时生成）。初始化失败停止启动，重复启动不覆盖密钥。`GET /api/v1/health` 检查数据库，故障返回 503，组件尚未交付时不报假健康。JSON 成功及错误按 §7 统一，缺失的静态资源保持 404。脚本检查依赖、按锁安装、缺失构建时生成静态资源，健康后打开浏览器。

### 01.3 做可导航的壳和真实的待开发状态

**Files:** `frontend/src/router/index.ts`、`frontend/src/router/features.ts`、`frontend/src/components/AppShell.vue`、`frontend/src/views/PlaceholderView.vue`、`frontend/src/api/client.ts`、`frontend/src/styles/base.css`、`frontend/src/router/features.test.ts`、`frontend/e2e/phase-01.spec.ts`、`docs/runbook.md`

- [x] 在 220px 可折叠侧栏上呈现 PRD 分组。顶栏的库选择器、模型状态、微信状态、命令面板和主题入口按模块完成状态显示。占位只解释页面用途和对应阶段，无成功徽标或可写入口。深链接可打开对应占位页。
- [x] 定义路由注册与切换方式。固定数据样例只注入测试环境。用测试专用路由验证待开发页，或根据注册表分别断言占位和已交付页面，避免后续回归错误地要求真实模块显示占位。键盘可遍历导航和查看占位文字，窄屏菜单可操作。`docs/runbook.md` 记录从零启动、健康检查、测试指令和数据目录。

## 自动验证

- [x] `python -m pytest backend/tests/test_foundation.py`。预期基础接口、迁移和静态路由用例通过。
- [x] `docker compose -f docker/compose.yaml config --quiet`。预期本机配置解析成功。
- [x] `npm --prefix frontend run test -- src/router/features.test.ts` 和 `npm --prefix frontend run e2e -- e2e/phase-01.spec.ts`。预期导航、占位和直接刷新通过。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/`、`/qa`、`/wechat`。

**验收准备与留证** · 使用刚创建的验收数据目录，从项目根用 Compose 启动。记录启动命令、容器状态和仅回环地址上的访问地址。

- [x] 运行 `docker compose -f docker/compose.yaml up --build -d`，用 `docker compose -f docker/compose.yaml ps` 验证服务健康并只发布回环端口。打开 `http://127.0.0.1:8000/` 查看完整导航、阶段占位和健康接口。
- [x] 直接打开 `/qa` 与 `/wechat` 并刷新。页面显示各自待开发状态，浏览器无空白页。访问不存在的 `/api/v1/` 路径得到 API 404。
- [x] 在验收目录写入随机标记文件，记录管理员 ID 和数据库迁移版本。执行 `docker compose -f docker/compose.yaml down` 后用同一目录重新创建容器，从挂载点核对标记内容、ID 和版本一致。换空目录后标记必须消失。
- [x] 检查 1440px 和 768px。侧栏可收起，页面主体无横向溢出，键盘焦点可见。
- [x] 停止 Compose，分别在 Windows 运行 `.\start.bat`、在 Linux 环境运行 `bash start.sh`（可用具备所需运行时的临时 Linux 容器），用独立空目录核对首页、深链接、健康检查及重启持久化。记录系统、命令与结果，无图形界面时用 HTTP 请求核对，浏览器打开行为在桌面端验证。

## 回退与交接

停止本机服务，保留 data。用单独的测试卷重建失败演练，用户数据卷不参与清理。

## Phase Completion Checklist

- [x] 01.1、01.2、01.3 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [x] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [x] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

## 验收记录

**2026-12-15 · Asia/Shanghai · 0.1.0 · 本机模式**。Codex 复测通过，用户手动验收通过。[运行手册](../../runbook.md)含启动、停止、复测和回退步骤。仅测试本机管理员，未接入真实业务、模型或公网。

| 范围 | 检查与结果 |
| --- | --- |
| 01.1 工具链 | 首次搭建采用安装、测试发现和构建验证。Python 3.12 两个 Windows 虚拟环境及独立 Ubuntu 环境依赖核对通过，Node 20 的 npm ci、Vitest、Vite 构建、Playwright Chromium 安装通过。离线替身验证普通与流式响应。 |
| 01.2 服务 | 健康、404、初始化与写入事务测试从失败到 11 项通过。Windows 和 Linux 均实测，Ruff 通过。Starlette TestClient 提示 httpx 将弃用，未影响本次结果。 |
| 01.2 部署 | Compose config、构建、up、ps、down 和重建通过。通过 WSL 对照构建输入文件后使用独立副本，容器 healthy，端口仅 127.0.0.1:8000。重建后随机标记及管理员与密钥组合指纹不变，迁移版本 1、WAL、完整性正常。换空目录指纹变化且无原标记，切回后原数据可用。另用缺少密钥的测试目录验证拒绝启动，原服务保持健康。 |
| 01.2 本机 | start.bat 与 bash start.sh 分别在两个独立目录各启动两次。首页、问答、微信和健康路径可用，管理员和密钥指纹未变。Windows 另启动本机预览。Docker 测试容器已停止。 |
| 01.3 界面 | Vitest 从缺少 26 条路由到映射通过。Playwright 先检出缺少入口、标题和离线提示，修正个位数阶段编号的测试补零后，聚焦与全量均 5 项通过。覆盖键盘折叠、窄屏菜单、刷新、占位、离线故障和流式替身。 |
| 01.3 实际容器 | Windows Chromium 检查全部 26 条路径，另在 768 和 390 宽检查首页、问答和微信。无页面异常、写请求或水平溢出。关闭阶段标签的入场动画后复核截图。 |
| 后续联动 | 02–25 逐步替换待开发入口，04 开放邀请与权限，05 和 25 补内部健康组件，26 完成全链路回归。本次仅签收基座和占位。 |

[桌面首页](../../acceptance/phase-01/home-1440.png) · [桌面问答](../../acceptance/phase-01/qa-1440.png) · [窄屏首页](../../acceptance/phase-01/home-768.png) · [窄屏微信](../../acceptance/phase-01/wechat-768.png) · [手机首页](../../acceptance/phase-01/home-390.png)

2026-12-15（Asia/Shanghai）用户在对话中确认已手动验收阶段 01，要求开始阶段 02。验收基线为 `201b68b`，本机与容器实测结果及截图见上表。
