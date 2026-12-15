# 学习搭子

个人知识库与 AI 学习助手，目前已实现阶段 01 的项目基座和功能占位，等待手动验收。后续业务功能按 26 阶段计划逐步实现。

## 启动

准备 Python 3.12 和 Node.js 20。Windows 在项目根目录运行 `./start.bat`，Linux 运行 `bash start.sh`，然后打开 http://127.0.0.1:8000/ 。Docker Compose 的启动及持久化配置见[运行手册](docs/runbook.md)。

当前服务仅供本机使用，公网邀请与权限控制尚待后续阶段实现。

## 项目文档

- [需求文档](学习搭子-项目需求文档.md)
- [26 阶段开发计划](docs/plans/2026-12-11-study-buddy/study-buddy.md)
- [阶段 01 验收记录与截图](docs/plans/2026-12-11-study-buddy/phase-01-foundation.md#验收记录)
- [运行与测试手册](docs/runbook.md)

代码包含 Vue 前端、FastAPI 后端、SQLite 初始化及迁移、自动化测试和 Docker 配置。依赖目录、运行数据、密钥及本地参考 ZIP 包不纳入版本控制。
