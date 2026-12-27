# Changelog

本文件记录 `dsh-origin-automation`（DSH 插件）的变更。
`skills/origin-automation/` 内的上游 skill 变更见其自带的 `CHANGELOG.md`。

## 1.1.1

适配 DSH 0.4.0-rc.1。

- `package.json` 的 `engines.dsh` 从 `^0.3.0-rc.2` 更新为 `^0.4.0-rc.1`，使 1.1.1 可在
  DSH 0.4.0-rc.1 上安装与加载（旧范围只覆盖 0.3.x，0.4.0-rc.1 会被版本门禁拒绝）。
- 7 个工具、bundled skill、1.1.0 的工程留痕 ToolGuidance 提示词、工具参数/返回结构/错误码、
  Python/COM 出图流程均未改动。
- 测试：`node check.mjs` 包结构与 Python 离线回归通过（`engines.dsh = ^0.4.0-rc.1`）；
  `selftest-origin-automation.mjs` 通过（7 tools + 1 skill, schemas and renderers valid）；
  `runtime-origin-automation.mjs` 的 doctor/env/init/plan 通过；
  `e2e-origin-automation.mjs` 真机出图 QA PASS 28 / WARN 0 / FAIL 0、verify PASS 9 / WARN 0 / FAIL 0；
  `node publish/release.mjs --dry-run` 打包与第三方安装验证通过。

## 1.1.0

新增 Origin 工程留痕基础提示词（模型指导）。

- `origin_render` 与 `origin_batch` 通过 DSH 原生 ToolGuidance 共享一个系统提示 section
  （`origin-automation:project-traceability`，排序槽位 `TOOL_REPORT`）：
  要求模型在 Origin 作图前把本次作图所用的原始数据，以及从原始数据得到实际绘图结果所需的
  全部数据处理过程保存在最终交付的 `.opju` 工程内；原始数据必须原样保留，
  处理步骤必须在工程内可追溯、可复现，做不到时必须明确说明缺口。
- 该 section 仅在 `origin_render` 或 `origin_batch` 对当前 agent 可用时出现，
  随工具注册/卸载由 DSH 自动管理；其余 5 个工具不带 guidance。
- 不改工具名、参数、返回结构、错误码，不改 Python/COM 出图流程、skill 正文与产物格式。
- **仅为模型侧指导，不是产物保证**：现有 `.opju` 仍只包含处理后的绘图工作簿与图，
  不会因本版本自动包含原始数据或可重放的处理步骤；`origin_qa` 也不检查工程内的留痕内容。
- 测试：`node check.mjs` 包结构与 Python 离线回归通过；`selftest-origin-automation.mjs`
  新增 guidance 归属、共享引用、冻结形状、规范文本精确快照、语义锚点、不透出到
  description/parameters/output/render 的断言并全部通过；`runtime-origin-automation.mjs`
  的 doctor/env/init/plan 通过；`e2e-origin-automation.mjs` 真机出图 QA PASS 28 /
  WARN 0 / FAIL 0、verify PASS 9 / WARN 0 / FAIL 0；`test_runtime.py` 4 个用例通过；
  `node publish/release.mjs --dry-run` 打包与第三方安装验证通过。

## 1.0.4

仅移除发布说明文档，无代码变更。

- 删除仓库与 npm 包中的 `PUBLISHING.md`（发布流程与踩坑记录属于维护者内部资料，
  不随分发包提供）；`package.json` 的 `files` 清单同步移除该项。
- 分发包由 37 个文件变为 36 个文件，其余内容与 1.0.3 完全一致。

## 1.0.3

修掉会话守卫的一个真实可用性缺陷：**后台残留的 Origin 进程会让插件永久拒绝工作。**

- 现象：机器上只要有一个 `Origin64.exe`（例如崩溃/被强杀后遗留的 `-Embedding`
  COM 服务器，没有窗口、没人操作），`origin_render` 就固定报 `OriginSessionBusy`
  并以 exit 3 退出。用户既看不到这个进程，也关不掉它，只能去任务管理器手动清。
- 根因：旧守卫用「有没有 Origin64.exe 进程」当判据，只要进程列表非空就拒绝。
  但实测 `Dispatch` 在这种残留实例上通常另起一个新 PID，或者附加到一个无窗口
  的实例——两种情况都完全安全。
- 修法：改为**按实例判定**（`origin_plot.classify_session`）：
  - Dispatch 后出现新 PID → 全新实例，直接出图；
  - 附加到已有实例、且该实例**无可见窗口** → 后台残留，安全接管；
  - 附加到已有实例、且**有可见窗口**（用户正开着） → 仍拒绝，`reuse: true` 才覆盖。
- 新增 `origin_config.visible_origin_pids()`（Win32 `EnumWindows` 判可见窗口）；
  判定失败时保守当作活动实例处理。
- `origin_doctor` 的 `origin_process` 由 WARN 改为 PASS，并说明实际判定发生在连接时。
- 更新 SKILL.md / README / index.js 工具描述里的会话保护说明。
- 新增 `TestSessionGuard` 7 个用例（新实例 / 孤儿在场仍是新实例 / 接管残留 /
  可见实例拒绝 / reuse 覆盖 / adopt 归属 / busy 报 PID），离线套件 34 → 41，全绿。

## 1.0.2

修复数据范围门禁的一个真实缺陷：**「排除这些行」会删掉分类标签行，甚至清空整张表。**

- 现象：首列是分类标签（`Control` / `Drug-1` …）且表尾有 `Mean` / `SD` 行的表，
  确认问题只点名第 5、6 行（表尾统计），但 `drop_suspect` 实际删的是
  「凡含非数值文本的行」，于是 Control/Drug-1/Drug-2 一起被删；数据只有标签行时
  整张表被清空，只报一句「没有数据行」，看不出根因。
- 修法：新增 `origin_confirm.droppable_rows(meta, y_cols)`，确认阶段与
  `origin_nature._select_data` 共用**同一个**可删行集合 —— 只删「Y 列含非数值文本」
  或「识别为表尾统计（Mean/SD/合计/±）」的行；首列分类标签行保留。
- 确认问题的文案、缺省值改为按该集合生成，问的行号与真正删掉的行号一致。
- 兜底：若 `drop` 仍会删光所有行，抛带修复建议的 `ValueError`，不再静默出空图。
- 新增 3 个回归测试（保留标签行 / 问题只点名表尾行 / 绝不静默清空），
  离线套件 31 → 34 个用例，全绿。

## 1.0.1

仅文档更新，无代码变更。仓库内容与 npm 包内容现已完全一致。

- `README.md`：安装章节改为 npm 优先（① 从 npm 安装 → ② 从市场索引 → ③ 本地目录），
  并补充「已发布到 npm」的版本徽标与包链接。
- 新增 `PUBLISHING.md`（发布流程与踩坑记录）与 `check.mjs`（发布前自检）。

## 1.0.0

首个可用版本。把 WorkBuddy 的 `origin-automation` skill（3.3.0，MIT，作者 KWH）
移植为 DSH 原生插件：Python 脚本原样保留，外面套一层原生工具 + bundled skill。

### 工具

- `origin_doctor` — 静态体检：Origin 路径/版本、装了 pywin32+numpy 的 Python。
- `origin_env` — 列出本机所有 Python 解释器并推荐可用者。
- `origin_init` — 生成 `.spec` / `demo.csv` / `batch.json` 脚手架。
- `origin_plan` — dry-run：解析数据、spec、期刊预设、尺寸、dpi 并做数据体检。
- `origin_render` — 真出图 + 自动读回式质量门禁。
- `origin_batch` — 按 manifest 串行出多张图，共用一个 Origin 会话。
- `origin_verify` — 只核验已有 PNG/TIFF，不需要 Origin。

### 移植时做的适配

- **歧义即停**：数据不明确（多工作表、首列非数值、轴标题缺单位、表尾 Mean/SD 行等）
  不启动 Origin、不出图，返回结构化 `questions`，配合 `ask_user_question` 逐条问用户，
  再用 `answers` 回传。对应上游的 `AskUserQuestion`。
- **输出 schema 收窄到 DSH 子集**：只用 `type`/`properties`/`required`/
  `additionalProperties`/`items`/`enum`/`const` 与注解；`type` 必须是单个字符串
  （不能写 `['integer','null']`），因此可空字段一律在 `toolResult()` 里省略。
- **Origin 会话保护**：默认拒绝连接已运行的 Origin（`NewProject` 会清空未保存工程），
  要复用必须显式 `reuse: true`。
- **页面尺寸夹取修正**：写入尺寸时临时关闭 `@PHKAR`（保持宽高比），写完恢复默认 1；
  导出按**读回的真实页面宽**缩放，避免 Origin 夹取页面后把导出图整体放大。
- **配色核验双通道**：Origin 10.x 上 `DataPlots(i).GetNumProp("color")` 读回不可靠
  （写入生效但读回值不区分曲线），因此读回不足时改用导出 PNG 的像素聚类核验；
  纯黑/极暗色无法从像素区分，会在结果里注明不可核验。
- **结果渲染按载荷分派**：`doctor` 与 `verify` 都用 `checks` 承载结论，渲染时按
  `origin`/`python` 字段区分「环境体检」与「图件核验」，不再把 verify 说成体检。

### 已知限制

- 仅 Windows（COM）。
- 需要图形会话；无头/服务会话下 COM 不可用。
- 需要单独的 Python 3 环境装 `pywin32` 与 `numpy`。
- 同一时刻只能有一个 Origin 会话被驱动；`origin_batch` 串行执行。
