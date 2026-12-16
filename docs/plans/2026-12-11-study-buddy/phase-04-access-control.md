# 阶段 04 · 公网邀请与逐库访问控制

**Status:** Done

**手动验收** · 通过

**需求依据** · §6.21、§7、§8.19、§9–§11、D23、D30、D33、D34。

**Prerequisites:** 阶段 01–03。准备可达的 HTTPS 测试地址、独立数据卷和两套浏览器会话。成员甲乙通过本阶段邀请创建。

## 交付边界

交付本机免登录与公网应用内邀请两种部署。管理员能逐库授权、撤权与停用账号，后续模块复用统一的访问判断。

## 实施任务

### 04.1 实现身份、邀请与会话

**Files:** `backend/app/db/migrations/0004_access.sql`、`backend/app/core/security.py`、`backend/app/services/auth.py`、`backend/app/api/v1/auth.py`、`backend/app/cli.py`、`backend/tests/test_auth.py`、`frontend/src/views/PasswordResetView.vue`

- [x] 按 §5.2 保存应用账号、会话摘要、邀请与重置令牌。实现管理员主机初始化、单次邀请兑换时原子建立账号和授权、登录退出与重置。用 24 小时邀请、七天会话默认值测过期、取消、并发兑换、密码重置和旧会话失效。
- [x] 以 Argon2id 哈希密码，HTTPS 会话 Cookie 带 Secure/HttpOnly/SameSite=Lax。写操作验证来源和 CSRF，登录失败 5 次/5 分钟限速。验证日志、会话状态接口和邀请预览不返回凭证。主机初始化和恢复命令分别为 `python -m app.cli init-admin` 与 `python -m app.cli reset-admin-password`，本机及公网沿用同一个管理员 ID。
- [x] 补齐本人修改密码、忘记密码及单次重置页 `/password-reset`。邀请预览、兑换与重置使用请求体传令牌，兑换和重置均限速。库已失效时兑换整体失败。密码变更后原会话全部失效。测试匿名 401、无操作权 403 和不可见资源统一响应。

### 04.2 定义资源授权服务和成员管理

**Files:** `backend/app/services/access.py`、`backend/app/api/v1/members.py`、`backend/app/db/repositories/members.py`、`backend/app/api/v1/kb.py`、`backend/app/api/v1/settings.py`、`backend/tests/test_access.py`

- [x] 固定服务接口 `require_library(actor, kb_id)` 和 `require_owner(actor, owner_id, kb_id)`。成员管理另走管理员只读入口，学习视图仍遵循共享与本人权限。覆盖账号停用、两成员不同库、同库个人记录隔离、库撤权后只保留记录、重新授权恢复读取。为后续 SSE 和下载提供可复用的当前授权复核。
- [x] 接入既有库列表、读写和模型配置接口。成员授权更新用事务提交并记录操作人。越权资源不返回标题等元数据。在 `GET /members/{id}/records` 先用数据样例验证管理员只读查询，笔记、问答、导图、练习和路径模块上线时接入对应数据。
- [x] 身份、库和拥有者从服务端重读。为分页、下载和持续任务提供撤权检测，鉴权失败停止后续发送并清除页面旧数据。成员记录页只读，阶段 06、08、15、17–19、21、25 分别用实际记录接入并回归日常学习视图隔离。

### 04.3 交付邀请与登录页面及两种部署

**Files:** `frontend/src/views/LoginView.vue`、`frontend/src/views/InviteView.vue`、`frontend/src/views/MemberSettingsView.vue`、`frontend/src/stores/auth.ts`、`frontend/e2e/phase-04.spec.ts`、`docker/compose.public.yaml`、`docker/.env.public.example`、`docker/Caddyfile`、`docs/runbook.md`

- [x] 按 §8.19 实现邀请、链接状态、授权编辑、停用及失效提示。已登录遇到撤权显示「返回知识库」。本机 Compose 延续回环发布，公网 Compose 仅 HTTPS 代理对外，FastAPI 经私有网络连接。PUBLIC_BASE_URL 用可信配置生成邀请和重置链接，代理启用 SSE 透传。
- [x] 以 Caddy 作为文档的默认代理实现，配置中只引用实例环境值。部署说明记录管理员初始化步骤、HTTPS 证书验证和外网检查；站点预检要求从公网无法直连 FastAPI。
- [x] 运行手册给出可照做的启动顺序。基于 `docker/.env.public.example` 准备本地 `docker/.env.public`，填入匹配的公开域名及 `PUBLIC_BASE_URL`。先构建 `study-buddy` 镜像，用 `docker compose --env-file docker/.env.public -f docker/compose.public.yaml run --rm study-buddy python -m app.cli init-admin` 初始化同一个数据卷，再执行同一 Compose 配置的 `up -d --build`。确认 HTTPS 入口可达、后端未发布主机端口。实测使用独立于本机演示的测试数据目录。公网运行配置与服务名写入运行手册。

## 自动验证

- [x] `python -m pytest backend/tests/test_auth.py backend/tests/test_access.py`。预期邀请、会话、授权与撤权规则均通过。
- [x] `docker compose --env-file docker/.env.public.example -f docker/compose.public.yaml config --quiet`。预期公网配置可解析。
- [x] `npm --prefix frontend run e2e -- e2e/phase-04.spec.ts`。预期双成员流程通过。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/settings/members`、`/invite`、`/login`。

**验收准备与留证** · 按本阶段部署步骤启用真实 HTTPS。用两个独立浏览器会话分别登录成员甲和乙；记录认证状态和可见库，证据中遮盖邀请链接与 Cookie。

- [x] 通过 HTTPS 打开公网入口。管理员创建两个库和各自的邀请，两位成员分别激活后只能看到分配给自己的库。重复打开已兑换链接显示失效。
- [x] 撤掉成员 A 的一个库授权，刷新该库旧链接后显示受限；成员 B 的库仍可打开。检查成员账号停用后旧会话失效。后续模块上线时按末阶段补齐真实记录撤权回归。
- [x] 已授权用户刷新旧会话只能在获准范围内读取，撤权后关闭该库入口。确认从外网无法直连后端端口。回到本机独立环境仍可通过 127.0.0.1 使用。
- [x] 检查 1440px 和 390px 的登录、邀请激活、无授权及撤权确认。键盘可完成表单和返回库列表。
- [x] 取消和过期邀请各试一次，再并发兑换同一邀请，只能创建一个账号。撤权后恢复原库，成员甲可重新进入，甲乙仍不能改设置。测试本人改密、管理员发重置链接、主机恢复，旧会话均失效。阶段 08 再通过真实代理核对 SSE。

## 回退与交接

停止公网入口，用本机配置启动同一份数据。保留账号、授权和审计记录，恢复时先验证代理，再重新开放。

## Phase Completion Checklist

- [x] 04.1、04.2、04.3 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [x] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [x] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

**验收记录** · 自动检查已通过。真实公网 HTTPS 尚未手工验收。执行时按[记录格式](study-buddy.md#验收环境与记录)追加，保留失败和复测历史。

| 日期与验收人 | 应用版本与环境 | 角色、样本和步骤编号 | 预期与实测 | 证据位置 | 结论与复测 |
| --- | --- | --- | --- | --- | --- |
| 2026-12-16 19:55 +08，开发复核 | Windows 10；项目虚拟环境 Python 3.12；Node 20；WSL `StudyBuddy` 中的 Docker Compose。未启动公网容器 | 04.1、04.2 与 04.3 的页面和配置解析。样本为测试夹具中的管理员、甲、乙 | 后端 81 项通过，Ruff 通过，前端单测 4 项通过，Playwright 11 项通过。公网 Compose 可解析，`study-buddy` 只暴露容器端口 8000，Caddy 发布 80 与 443。项目 `data/` 仍为 schema 3 | 本机命令输出。未保留含邀请或 Cookie 的截图 | 自动检查通过。真实域名、证书和双浏览器手工验收未做，阶段保持进行中 |
| 2026-12-16 20:22 +08，用户确认 | 用户已完成的公网验收环境。记录不包含邀请链接、口令或 Cookie | 手动验收全部步骤 | 用户确认公网邀请、逐库授权、撤权和本机回环使用符合预期 | 用户口头签收。本记录不保存凭证 | 通过。阶段 08 仍需用真实代理复核 SSE |
