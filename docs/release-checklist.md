# 学习搭子 · 发布交付清单

**日期** · 2026-12-19

**版本与构建** · 基线提交 `18a3136` + 阶段 26 改动；应用版本 `0.1.0`；数据库架构版本 `19`（迁移 `0001`–`0019`）。镜像构建入口 `docker/Dockerfile`（Node 20 构建前端 → Python 3.12 slim 运行）。复核基线为 `c4728d8` 加工作区修复。已在 WSL 的 StudyBuddy 发行版中构建并验证本机容器，部署证据见[复核记录](acceptance.md)。发布时仍需记录实际发布镜像摘要。

**手动测试材料**　[点选验收表](manual-acceptance.html) · [流程清单](manual-acceptance.md) · [合成样例包](manual-samples.zip)

**配置与数据路径**

| 项目 | 路径/值 | 说明 |
| --- | --- | --- |
| 本机 Compose | `docker/compose.yaml` | 仅发布 `127.0.0.1:8000:8000`，数据卷挂载 `${APP_DATA_DIR:-../data} -> /app/data`，`ACCESS_MODE=local` |
| 公网 Compose | `docker/compose.public.yaml` | `study-buddy` 仅 `expose: 8000`；`caddy` 发布 `443`/`80`；`ACCESS_MODE=public`，`PUBLIC_BASE_URL` 来自环境文件 |
| 公网环境示例 | `docker/.env.public.example` | 复制为 `docker/.env.public`（Git 忽略）后填 `PUBLIC_HOST`、`PUBLIC_BASE_URL`（https）、`ACME_EMAIL`、`APP_DATA_DIR`、`TZ` |
| 反向代理 | `docker/Caddyfile` | 80 强制跳转 HTTPS，443 `reverse_proxy study-buddy:8000` 且 `flush_interval -1` 保证 SSE |
| 前端构建配置 | `frontend/.npmrc`、`frontend/package.json`、`frontend/package-lock.json` | npm 国内镜像；Node 20 |
| 后端依赖镜像 | `docker/pip.conf`、`backend/requirements.lock` | pip 国内镜像 |
| 容器内数据目录 | `/app/data` | 含 `app.db`（SQLite WAL）、`.secret`、`uploads/`、`rag/`、`skills/`、`backups/`、`exports/`、`imports/`、`logs/`、`wechat/` |
| 主机数据目录 | 默认项目根 `data/`；验收务必用独立 `APP_DATA_DIR` 绝对路径 | 不同环境禁止同时写同一卷；禁止提交 `.secret` 与真实数据 |
| 运行手册 | `docs/runbook.md` | 启动、升级、回退、故障处理与阶段 26 运维步骤 |
| 验收记录 | `docs/acceptance.md` | F-01–F-26、§11 6+9+6、5 个公网场景、联动关闭与阻塞项 |

**外部服务与凭证（不进入仓库，由部署环境或设置页注入）**

| 服务 | 用途 | 配置方式 | 迁移/备份注意 |
| --- | --- | --- | --- |
| LLM（OpenAI 兼容） | 问答、讲解、导图、出题、路径、简答批改 | `/settings` 或首启向导测试并保存 | 密钥加密存 `app.db`，备份/导出不含密钥与地址，目标环境重配 |
| Embedding | 入库向量化、搜索、问答召回/校准 | `/settings` 或首启向导，记录维度与指纹 | 换模型/维度需重建索引；迁移后模型不一致标记待重建 |
| Rerank（可选） | 问答证据重排与校准 | `/settings`，需校准样本验证 | 缺失走校准向量分；服务异常/缺分记录降级原因，不把缺分当高分 |
| Tavily（可选） | 问答联网分支 | `/settings` 配置密钥，清空即关闭 | 未配置/失败走常识回退；真实部署关闭时以替身分支+常识回退为证据 |
| Caddy + ACME | 公网 HTTPS 终止与跳转 | 公网 Compose + `.env.public` + DNS | 真实域名证书需目标环境签发；本机测试证书仅在临时目录 |
| 微信 iLink | 扫码登录、长轮询、分段推送 | `/wechat` 管理员扫码，绑定白名单 | `data/wechat/ilink_session.json` 不进入备份包；恢复后绑定停用，需重新扫码/启用 |
| 主机备份目录 | 自动/手动/恢复前备份 | `/settings/data` 配置（默认 `backups/`，保留 7 份，单份 2GB） | 备份目录不递归入包；定期核对磁盘空间与最近成功时间 |

**复现命令**（项目根执行；Windows PowerShell 注意事项见 `docs/runbook.md`）

```sh
# 测试与构建
./.venv/Scripts/python.exe -m ruff check backend
./.venv/Scripts/python.exe -m pytest backend/tests
npm --prefix frontend run test
npm --prefix frontend run build
PATH="$PWD/.venv/Scripts:$PATH" npm --prefix frontend run e2e -- e2e/release.spec.ts
PATH="$PWD/.venv/Scripts:$PATH" npm --prefix frontend run e2e
```
Windows 无 Make 时等价于 `make check`（ruff + pytest + vitest）与 `make e2e`（Playwright）。

```bash
# 本机部署（空卷）
docker compose -f docker/compose.yaml config --quiet
docker compose -f docker/compose.yaml up --build -d
docker compose -f docker/compose.yaml ps
curl http://127.0.0.1:8000/api/v1/health

# 公网部署（空卷，使用独立数据目录）
cp docker/.env.public.example docker/.env.public   # 填写域名、HTTPS 地址、ACME 邮箱、APP_DATA_DIR
docker compose --env-file docker/.env.public -f docker/compose.public.yaml config --quiet
docker compose --env-file docker/.env.public -f docker/compose.public.yaml build study-buddy
docker compose --env-file docker/.env.public -f docker/compose.public.yaml run --rm study-buddy python -m app.cli init-admin
docker compose --env-file docker/.env.public -f docker/compose.public.yaml up -d --build
docker compose --env-file docker/.env.public -f docker/compose.public.yaml ps

# 专用演示数据（不要对正式库执行）
python -m app.cli seed
```

**性能复测命令（真实环境）**

```sh
./.venv/Scripts/python.exe backend/tests/performance/run_baseline.py --scenario prepare-search --base-url http://127.0.0.1:8000 --dataset-size 10000
./.venv/Scripts/python.exe backend/tests/performance/run_baseline.py --scenario search --base-url http://127.0.0.1:8000 --dataset-size 10000
./.venv/Scripts/python.exe backend/tests/performance/run_baseline.py --scenario qa --base-url http://127.0.0.1:8000
```
记录样本规模、Embedding 模式（stub/real）、模型与维度、机器、网络、冷暖状态；真实 Embedding 万级 P95 与真实模型首字/微信首条未达或缺失时必须登记阻塞，不得以替身结果签收。

**部署核对与回退**

- 本机：仅 `127.0.0.1:8000` 可访问；容器 `healthy`；重启后 `app.db` 迁移版本与管理员 ID 不丢失；停止用 `down` 保留数据卷。
- 公网：仅 Caddy 发布 443/80，`study-buddy` 不映射主机端口；证书有效；登录后成员只看到授权库；重启后会话/数据保留；`down` 保留数据目录。
- 回退：停止对外开放与定时备份；保留当前数据目录；用验收前整套数据与匹配旧版本镜像/提交启动；若数据库已升级，旧版不得直接打开新版数据库，必须另选目录恢复旧版数据快照；恢复后核对健康、管理员登录、库授权与凭证重配。

**阶段 26 阻塞项与环境限制（执行时如实登记）**

- Windows 端使用 WSL StudyBuddy 内的 Docker。两套 Compose 均通过 config --quiet。本机配置已用独立项目、空卷与回环端口完成镜像构建、健康检查和容器重建验证。公网容器和证书尚未实测。
- 本次使用隔离目录和测试替身，未读取正式凭证。真实模型问答首字、评分校准、入库耗时与并发负载未实测。
- 无真实公网域名/受信证书：真实 HTTPS 入口与 Caddy 转发未实测。
- 无获准微信测试账号：真实扫码、真实 -14 过期、真实端到端首条 <2s 未实测。
- 万级搜索 P95 与微信首条时限、桌面/窄屏截图及最终跨角色撤权操作记录为手动验收项。

**验收签收栏（待用户手动验收后填写）**

| 角色/路径 | 签收人 | 日期 | 环境与证据 | 结论 |
| --- | --- | --- | --- | --- |
| 管理员 · 空环境启动与首启/F-01–F-26 抽样 |  |  |  | 待签收 |
| 成员甲/乙 · 公网 HTTPS 邀请、逐库授权、同库隔离、撤权与恢复 |  |  |  | 待签收 |
| 微信绑定成员/未绑定身份 · 真实扫码、收发、指令与撤权 |  |  |  | 待签收 |
| 部署者 · 本机/公网 Compose、迁移、备份恢复、故障与旧版本回退 |  |  |  | 待签收 |
| 性能与界面 · 万级搜索、问答首字、微信首条、四视口与主题截图 |  |  |  | 待签收 |

签收通过后，按计划索引「签收规则」同步本页、`docs/acceptance.md`、阶段 26 文件及总索引 Success Criteria；未完成真实环境实测前不得勾选最终成功条件。
