# 阶段 19 · 个人题库与错题复练

**Status:** Not Started

**手动验收** · 待确认

**需求依据** · §6.8.3–§6.8.4、§8.11–§8.12、D10、D34。

**Prerequisites:** 阶段 02、09、10、18 的设置、原文定位、示例题与已判分试卷。

## 交付边界

交付可维护的个人题库、自动错题归档、重练和掌握状态。

## 实施任务

### 19.1 维护题库与样例数据

**Files:** `backend/app/services/question_bank.py`、`backend/app/api/v1/bank.py`、`backend/app/cli.py`、`backend/tests/test_question_bank.py`

- [ ] 实现题库检索、筛选、分页、单题和批量增删改难度、JSON 导入/导出。导入以本人范围的 stem+answer 哈希去重并逐条校验；删除后历史作答仍用快照。
- [ ] 接入前阶段示例库的 5 道固定题和 seed 的 20 道演示题，验证已有题可进入题库和用于复练。来源可跳阅读器，模板失败给出行号或题键。

### 19.2 归档错题并实现复练反馈

**Files:** `backend/app/db/migrations/0015_wrongbook.sql`、`backend/app/services/wrongbook.py`、`backend/app/api/v1/wrongbook.py`、`backend/tests/test_wrongbook.py`、`frontend/src/views/SettingsView.vue`、`backend/app/services/settings.py`

- [ ] 复用阶段 18 的错题记录和归档服务，按拥有者、库、题目聚合。扩展复练后更新连续正确次数所需的索引和业务接口。重复错累加，答错清零连续正确。连续答对两次标记 mastered，可设置阈值；剔除时状态为 removed。
- [ ] 复练按错次倒序、最近答错时间顺序选题。正确率按库/题型统计，薄弱知识点按标签前十。测试复练失败、重复提交、原题删除、无权历史和恢复授权。
- [ ] 连续正确次数从成功提交的不同作答记录计算，同一作答重发不增加次数。题库 JSON 导入重新验证引用的库范围和拥有者，引用无效的行标记原因；导出与错题统计逐条应用来源库授权。
- [ ] 强制按 wrong_count 降序、last_wrong_at 升序。removed 不参与复练，mastered 不再排入活跃错题。阈值由设置页维护。补齐题目标签与掌握状态迁移，验证迁移不重置阶段 18 的答错次数。

### 19.3 交付题库管理与错题操作

**Files:** `frontend/src/views/QuestionBankView.vue`、`frontend/src/views/WrongBookView.vue`、`frontend/src/components/ExamResult.vue`、`frontend/e2e/phase-19.spec.ts`

- [ ] 按 §8.11–8.12 交付筛选、详情、批量动作与导出预检、答错次数、剔除、重练、掌握徽标。试卷页的判分结果显示错题收录状态。
- [ ] 任何动作均以个人归属和库授权为准。验收确认删除题库题目与移出错题是独立动作。

## 自动验证

- [ ] `python -m pytest backend/tests/test_question_bank.py backend/tests/test_wrongbook.py`。预期题库导入去重、错题聚合及重练通过。
- [ ] `npm --prefix frontend run e2e -- e2e/phase-19.spec.ts`。预期个人题库、错题收录及连续两次答对通过。

本阶段结束时，再执行[索引中的公共回归命令](study-buddy.md#公共验证命令)。

## 手动验收

**从这里开始** · `/question-bank`、`/wrongbook`。

**验收准备与留证** · 使用阶段 18 的已判分试卷及已登记错题，准备可重复导入的题库文件和另一成员的个人题。记录答错计数和连续答对次数。

- [ ] 新增题目、导入重复 JSON、批量改难度后导出，检查来源定位与数据。交卷答错同题两次，只有一条错题记录且次数正确。
- [ ] 重练连对两次后标为已掌握。再测试剔除错题、删除原题及历史试卷可读。
- [ ] 1440px 查看题库批量工具和错题统计，768px 核对筛选、空态及掌握文字标识。
- [ ] 以同一错题重复提交同一次正确答案，仍只累计一次。换新作答再答对才掌握。切掉多库来源中的一库，核对相关题、统计、JSON 和复练均不再暴露该库内容。

## 回退与交接

暂停错题登记任务，保存交卷事实、个人题库和错题状态。修复后按作答标识补建缺失记录。

## Phase Completion Checklist

- [ ] 19.1、19.2、19.3 逐项留存失败与通过证据或约定的替代检查。定向测试和[公共回归](study-buddy.md#公共验证命令)通过。
- [ ] 复现本页操作与异常路径，核对回退方式，记录实际环境、版本、证据和[联动项](study-buddy.md#跨阶段联动验收)。
- [ ] 用户手动确认通过后，按[签收规则](study-buddy.md#执行和手动确认)同步本页和索引。

**验收记录** · 尚未验收。执行时按[记录格式](study-buddy.md#验收环境与记录)追加，保留失败和复测历史。
