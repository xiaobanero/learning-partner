# 学习搭子 · 阶段 01 运行手册

本阶段交付本机应用、基础数据库、导航和功能占位。打开 [学习搭子](http://127.0.0.1:8000/) 后可浏览模块、查看预定开发阶段。首页「工作台」标记为阶段 22。当前无需登录、配置模型或录入任何密钥。请勿将服务转发到公网。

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

## 手动验收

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
npm --prefix frontend run test -- src/router/features.test.ts
npm --prefix frontend run e2e -- e2e/phase-01.spec.ts
```

公共回归可运行 `make check` 和 `make e2e`，或执行等价命令。E2E 脚本会自动构建前端，单独验证构建可运行 `npm --prefix frontend run build`。

```sh
python -m ruff check backend
python -m pytest backend/tests
npm --prefix frontend run test
npm --prefix frontend run e2e
```

Playwright 在回环端口 18731 启动测试应用，在 18732 启动离线流式替身，每次使用独立临时数据目录。先确认这两个端口空闲。无需提供模型密钥。测试失败截图见 `frontend/test-results/`。如本机已装 Edge，可设置 `PLAYWRIGHT_CHANNEL=msedge` 复现浏览器问题。
