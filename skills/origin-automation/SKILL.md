---
name: origin-automation
display_name: Origin 科研绘图自动化
display_name_en: Origin Scientific Plotting Automation
description: >-
  在 Windows 上通过 COM 驱动本机 Origin/OriginPro，把 Excel/CSV 数据变成符合 Nature、ACS、RSC
  规范的图件（TIFF/PDF/EPS/PNG）与可继续精修的 .opju 工程。用 origin_doctor / origin_plan /
  origin_render / origin_batch / origin_verify 这组工具直接出图，内置期刊预设、缺失值对齐、数据体检、
  读回式交付门禁；默认拒绝复用已打开的 Origin，避免清空未保存工程。
  触发词：Origin 绘图、OriginPro 自动化、按这份数据画图、期刊图件、Nature 风格、批量出图、
  生成 opju、科研绘图自动化、origin plot。
description_zh: >-
  在 Windows 上通过 COM 驱动本机 Origin/OriginPro，把 Excel/CSV 数据变成符合 Nature、ACS、RSC
  规范的图件与可精修的 .opju 工程，含期刊预设、缺失值对齐、读回式门禁、批量与 CLI。
description_en: >-
  Drive local Origin/OriginPro on Windows via COM to turn Excel/CSV data into journal-ready
  figures (Nature/ACS/RSC widths, 300-1200 dpi, RGB, TIFF/PDF/EPS) plus editable .opju
  projects, with presets, missing-value alignment, readback QA gates, batch mode and a CLI.
  Refuses to attach to a *visible* Origin session by default to protect unsaved work; background COM leftovers are adopted safely.
category: research
version: 3.3.0-dsh.2
author: KWH (DSH port)
license: MIT
agent_created: true
---

# Origin 科研绘图自动化（DeepSeek Harness 版）

用一组原生工具把数据变成可投稿的图，并给出**可核验**的交付报告。
所有结论在 OriginPro 2021（9.8.0.200）与 Origin 10.4 + Windows 上实测；未实测项明确标注。

## 工具一览

| 工具 | 作用 | 会启动 Origin？ |
|---|---|---|
| `origin_doctor` | 静态体检：Origin 安装路径/版本、装了 pywin32+numpy 的 Python、依赖 | 否 |
| `origin_env` | 列出本机所有 Python 解释器，报告哪个可用，给推荐绝对路径 | 否 |
| `origin_init` | 生成脚手架：`<name>.spec` 模板、`demo.csv`、`batch.json` | 否 |
| `origin_plan` | 预检（dry-run）：解析数据/spec/期刊/尺寸/dpi/格式 + 数据体检，返回执行计划 | 否 |
| `origin_render` | 真出图 + 自动质量门禁 | 是 |
| `origin_batch` | 按 manifest 串行出多张图，共用一个 Origin 会话 | 是 |
| `origin_verify` | 只核验已有 PNG/TIFF 是否满足期刊要求 | 否 |

## 30 秒上手

1. `origin_doctor` —— 有 `[FAIL]` 先修；`[WARN] origin_process` 表示 Origin 正开着（默认会拒绝复用）。
2. `origin_init` —— 在会话工作目录生成 `origin-work/Fig1.spec` 与 `demo.csv`，照抄改数据即可。
3. `origin_plan`（`data` + `spec`）—— 先看计划，不碰 Origin；参数错、数据有歧义都在这步暴露。
4. `origin_render` —— 同一个 `data` + `spec`，真出图并打印门禁报告。
5. 只要可编辑工程、不导图片：`origin_render` 加 `opjuOnly: true`。

参数名：`data`、`spec`、`overrides`（等价 `--set k=v`）、`out`、`project`、`name`、`journal`、
`column`、`width`、`height`、`formats`、`opjuOnly`、`dpi`、`legendPos`、`sheet`、`show`、`close`、
`reuse`、`keepProject`、`allowFormula`、`answers`。相对路径一律按**会话工作目录**解析。

## 强制确认：不明确就停下问，禁止猜

**这是硬规则。** 数据、轴、列、行范围、图型任何一项不明确，都必须先让用户选，
不允许根据列名、数值大小、工作表顺序或“常见做法”替用户决定。

以下情况必须停：

1. Excel 有多个工作表，没指定 `sheet`。
2. 首列表头为空、是 `C1`、是「序号/No./Index」，或首列不是数值。
3. Y 列表头为空，或某列含文本/非数值。
4. X 或 Y 轴标题为空，或标题没有单位括号。
5. `spec` 没有明确写 `plot`。
6. 数据里出现 `Mean / SD / 备注 / 平均 / 合计` 等表尾行，或一个表里有多个数据块。
7. 用户只说「画一下」「看着办」，没有给轴含义、单位或数据范围。

执行方式：

- 先 `origin_plan`。有歧义时工具返回 `needsConfirmation: true` + `questions`，**不要出图**。
- 每个 question 调一次 `ask_user_question`：`header` 用问题主题，`question` 用 `prompt`，
  `options` 用 question 里的 `label`（`description` 放进选项说明）。
- 用户答完后，把 `{ question_id: 用户选择的 value }` 作为 `answers` 传给 `origin_plan` /
  `origin_render` 重跑；也可以用 `overrides` 逐项覆盖。
- 只有用户**明确说“用默认值”**，才允许批量里 `acceptDefaults: true`；否则不要用。
- 答案仍不完整就继续问，不能“先画出来再说”。

问题对象长这样：

```json
{"id": "x_title", "prompt": "X 轴标题写什么？",
 "options": [{"label": "用表头：Concentration (nM)", "value": "Concentration (nM)"}],
 "default": "Concentration (nM)", "why": "轴标题为空，无法判断物理量与单位。"}
```

## 能力边界

| 能力 | 入口 | 状态 |
|---|---|---|
| 折线、线+符号、散点、分组柱、箱线、横向条图 | `overrides.plot` / spec `plot:` | 实测 |
| Excel/CSV 读入、公式列检测、数据体检 | `origin_plan` / `origin_render` | 实测 |
| 缺失值保留行位置（NaN 间隙） | 默认行为 | 实测 |
| Nature / ACS / RSC 栏宽、字号、dpi 预设 | `journal` + `column` | 实测 |
| 逐条曲线配色、线宽、符号大小 | spec `colors`/`line_width`/`symbol_size` | 实测 |
| 页面尺寸与图层占比 | `width`/`height` / spec | 实测 |
| 整套导出 PNG/TIF/PDF/EPS + `.opju` | `origin_render` | 实测 |
| 只出可编辑 `.opju` | `opjuOnly: true` | 实测 |
| 读回式门禁：页面/字号/字体/图例/可见点/文件 | 自动执行 | 实测 |
| 批量出图（串行、首错停止） | `origin_batch` | 实测 |
| 已有 Origin 会话保护 | 附加到用户可见实例才拒绝；后台残留实例安全接管；`reuse: true` 强制覆盖 | 实测 |
| 箱线图 | `plot: box` | 可出图；组件配色需人工复核（QA WARN） |
| 3D 图、等高线、双 Y 轴、多面板拼版、拟合 | — | **未实测，不提供** |
| macOS / Linux | — | 不支持（COM 仅 Windows） |

明确不做：拟合与统计检验、插图、实时数据流、多实例并发。

## 图型与 spec

`plot` 只接受实测过的六种：

| 值 | plotxy | 说明 | 多系列逐条配色 |
|---|---|---|---|
| `line` | 200 | 折线 | 可以 |
| `line_symbol` | 202 | 线 + 符号（默认） | 可以 |
| `scatter` | 201 | 散点 | **不可以**，仅单系列 |
| `column` | 203 | 分组竖柱 | 可以 |
| `box` | 206 | 箱线图（每个 Y 列一个箱） | 部分；见 QA WARN |
| `bar` | 215 | 横向分组条图 | 可以 |

⚠️ 网上流传的「203 线+符号、206 线+符号」是错的。本机逐号出图裁决：
**206 是箱线图**，202 才是线+符号。完整裁决表见 `references/plot_codes.md`。

最小 spec：

```text
x: Concentration (nM)
y: Fluorescence (a.u.)
plot: line_symbol
journal: nature
column: single
```

`spec` 可以给文件路径，也可以直接给这段内联文本。全部键见 `references/spec_reference.md`。
常用的还有 `height`（mm）、`legend`、`legend_pos`、`logx/logy`、`xrange/yrange`、`colors`、
`line_width`、`symbol_size`、`font_axis/font_tick/font_legend`、`font_family`、`formats`。

数据约定：首行表头；第一列 X，其余每列一条 Y；表头会写进 Origin 列长名，
直接成为图例文字。不要用 B/C/D 这种默认名交稿。

## 数据缺失怎么处理

缺失值**不再按列删除**。每列保持原始行数，缺失写成 NaN，Origin 显示为间隙。

- `(1,10) / (2,空) / (3,30) / (4,40)` 会画成 `(1,10)、(3,30)、(4,40)`，
  不会错位成 `(2,30)`。
- 快照 CSV 对应位置写空。
- 每列/每系列至少要有 2 个有限值（散点 1 个）；NaN/Inf 直接拒绝。
- 空值会在 QA 里以 `data_quality` WARN 出现，不会悄悄吞掉。

## 会话保护

判据是**实测拿到的是哪种实例**，不是「有没有 Origin64.exe」：

| 连接结果 | 处理 |
| --- | --- |
| Dispatch 后出现新 PID（全新实例） | 直接出图，不影响任何人 |
| 附加到已有实例，但该实例**没有可见窗口**（后台残留 COM 服务器） | 安全接管，正常出图，结束时关闭 |
| 附加到已有实例，且**有可见窗口**（用户正开着） | 拒绝；`reuse: true` 才覆盖 |

第三行才是真正的风险：出图会新建工程，用户未保存的内容会丢。前两种都能直接出图——
后台残留的 `-Embedding` 孤儿进程没有人操作、没有可丢失的编辑内容，若一律拒绝，
skill 会被一个用户根本看不见、也无从关闭的进程永久堵死。

- 先保存并关闭 Origin，再跑 `origin_render`（仅在用户确实开着窗口时需要）。
- 确需覆盖：`reuse: true`（会新建工程）。
- `close: true` 只关闭本任务启动/接管的 Origin，不会误关用户的活动实例。
- 批量任务串行执行；不要并发跑两个出图任务，会互抢活动窗口。

## 执行流程

### Phase 0 · 环境
`origin_doctor`。有 `[FAIL]` 先修。它只做静态检查，报告会明确写「COM 连接未验证」。
`[WARN] origin_process` 表示 Origin 正在运行：默认会拒绝，先存盘关闭。
多 Python 机器上 `import win32com` 失败时，先 `origin_env` 看推荐解释器。

### Phase 1 · 预检与计划
`origin_plan`（`data` + `spec`，可选 `overrides`）。
它与正式执行共用同一份预检逻辑：解析数据、spec、期刊、尺寸、dpi、格式、颜色数、名称、路径，
并做数据体检。参数错误在启动 Origin 前返回，**不写任何文件、不碰 Origin**。

### Phase 2 · 出图
`origin_render`（同样的参数）。内部顺序固定：预检 → 新建工程 → 独立工作簿（用短名激活）→
写数+列名 → 出图并校验曲线数 → 轴标题/范围/对数 → 字号 → 字体 → 页面 → 图例 →
配色/线宽/符号 → **先保存 `.opju`** → 导出图片（查 mtime）→ 数据快照 → spec 文本 → 质量门禁。

### Phase 3 · 看门禁报告
工具输出的最后几行就是结论。`FAIL` 不要交付；`WARN` 需要判断。
报告同时写进 `<fig_id>.qa.json`。门禁通过只代表**技术项**通过，
图形内容、图注、面板字母仍需人工复核。

### Phase 4 · 交付
**主产物是 `.opju`**（可逐项微调的真源），图片是配套导出。
交付顺序：`.opju` → `tif`（投稿位图）→ `pdf`/`eps`（矢量）→ `png`（预览）
→ `spec`（可编辑复跑凭据）。只想要工程时用 `opjuOnly: true`。

## 期刊预设

| 预设 | 单栏 | 1.5 栏 | 双栏 | PNG dpi | TIFF/线条 dpi | 字号 |
|---|---|---|---|---|---|---|
| `nature`（默认） | 89 mm | 120 mm | 183 mm | 300 | 600 | 7 pt |
| `acs` | 84.6 mm | 120 mm | 177.8 mm | 300 | **1200** | 7 pt |
| `rsc` | 83 mm | 120 mm | 171 mm | 600 | 600 | 7 pt |

`column` 取 `single` / `1.5` / `double`；也可直接给 `width: 89`（mm）。
ACS 线条图要求 1200 dpi，预设默认就是 1200；要降可在 spec 写 `dpi: 600`。
细节与检查单见 `references/journal_figure_specs.md`。

## 图例位置

默认：3–4 个系列时放**图外上方**（`outside-top`），避免盖住右上数据点；
更多系列退回右上角。可显式指定 `legendPos`（或 spec `legend_pos`）：

```text
legend_pos: outside-top   # outside-top / top-right / top-left / bottom-right / bottom-left
```

`legend: false` 会真正删除图例对象（`Destroy`），不是 `legend -r` 重建。
箱线图必须用这个，否则会残留统计图例。

## 质量门禁

交付前自动检查（标准单图约 28 项），关键项：

| 检查 | 判据 | 失败通常意味着 |
|---|---|---|
| `curves` | 曲线数 == 系列数 | 工作表没激活、iy 写错 |
| `colors` | COM 读回唯一色值数 >= 曲线数；读回不足时用导出像素核验（预期 palette 的每种颜色都要在图里出现） | 用了共用颜色的 plot 编号 |
| `page_width/height` | **读回**页面尺寸 ≈ 目标 mm | 单位写错或被静默夹取 |
| `font_axis/tick/legend` | 每项读回值与请求差 ≤0.5 pt | 属性名错、对象不存在 |
| `font_family` | 字体索引 >1 且逐项一致 | 写了字符串而非 `font(Arial)` |
| `legend_inside/removed` | 图例四边在页面内，或已删除 | 越界、`legend -r` 没删掉 |
| `data_visible` | 至少一个点落在坐标范围内 | xrange/yrange 把数据全排除 |
| `png_width_px/height_px` | 像素宽高 ≈ mm/25.4×dpi | 导出宽度或 dpi 写错 |
| `png_rgb` / `tif_rgb` | 源文件模式为 RGB | 灰度/索引色导出 |
| `tif_dpi` / `tif_physical` | X/Y dpi 与物理尺寸都对 | 只写了一个方向或 dpi 错 |
| `png_not_blank` | 墨迹占比 > 0.2% | 空列、公式列、全 NaN |
| `data_quality` | 缺失/同值/非单调等 WARN | 需要作者判断 |

只查已有图片、不启动 Origin：`origin_verify`（`png` 与 `tif` 至少给一个，
可给 `widthMm`/`heightMm`/`dpi`/`tifDpi` 核对）。
文件级检查不验证曲线内容和数据正确性。

## 输出物

```
<out_root>/<project>/<fig_id>/
    <fig_id>.opju        可编辑工程（精修真源）
    <fig_id>.png         预览，预设 dpi
    <fig_id>.tif         投稿位图，TIFF dpi
    <fig_id>.pdf / .eps  矢量
    <fig_id>.spec        可编辑 spec（可直接改完复跑）
    <fig_id>.spec.json   出图规格（含数据快照、几何、图例、版本）
    <fig_id>.qa.json     质量门禁报告
<out_root>/<project>/
    _data/<fig_id>.data.csv   实际画进图的数据快照（缺失写空）
```

`fig_id` 必须匹配 `^[A-Za-z][A-Za-z0-9_-]{0,39}$`：`Fig1`、`Fig2b`、`FigS3`。
项目名允许中文，但拒绝 `..`、路径分隔符和 Windows 保留名。

## 关键实测结论

1. **页面尺寸单位是 mil**：`page.width/height` 用 1/1000 英寸；
   `layer.left/top/width/height` 是页面**百分比**。
2. **206 是箱线图**，不是线+符号。线+符号用 202。
3. **`layer.lwidth` 不存在**：线宽走每条曲线的 `line.width`，1 单位 ≈ 0.66 pt。
4. **轴标题字号是 `xb.fsize` / `yl.fsize`**；`layer.x.label.pt` 控制刻度标签。
5. **图例默认 top 为负值**，缩小字号后前几行会跑到页面外；用 `legend.left/top`（mil）定位。
6. **`legend -r` 在箱线图上会重建统计图例**，必须 `Destroy()`。
7. **字体是数字索引**：`xb.font = "Arial"` 无效，必须 `font(Arial)`。
8. **`newbook name:=X` 的 X 是长名**，`win -a X` 会失败；必须用短名（Book1）。

## 常见故障

| 症状 | 先做什么 |
|---|---|
| 提示 Origin 正在使用中 | 保存并关闭那个 Origin 窗口；或显式 `reuse: true`（会新建工程） |
| `Dispatch` 连不上 | 看错误码：拒绝访问=权限上下文；0x800401F3=未注册；0x80080005=先手动启动 |
| 图总是上一张 | `taskkill /F /IM Origin64.exe`，重跑 `origin_doctor` |
| 曲线数 0 但命令返回 True | 检查工作簿短名激活；多曲线 iy 双括号 |
| 图被压成竖条 | `page.width` 写成了毫米而不是 mil |
| 图例只剩一行 | 用 `legendPos` 或检查 `legend.left/top` |
| 箱线图有巨大图例 | `legend: false`（3.1 会真正删除） |
| 横条图轴标题竖排 | 3.1 已自动设 `xb.rotate=0`；自定义时手动设 |
| 导入 Excel 报公式列 | Excel 里「复制 → 选择性粘贴为值」 |
| 中文标题乱码 | 图内不要放中文标题；标题归图注 |

完整排查见 `references/troubleshooting.md`。

## 命令行兜底

工具不可用（例如在别的机器上手动跑）时，脚本仍可直接调用。
本文提到的 `scripts/...` 路径都相对**本 skill 的 base directory**，
在 skill 内容开头的 Base directory 一行里给出；先 `cd` 进去或拼绝对路径。

```bash
python scripts/origin_kit.py env
python scripts/origin_kit.py doctor
python scripts/origin_kit.py init --dir work
python scripts/origin_kit.py plot --data work/demo.csv --spec work/Fig1.spec \
    --out work/out --project paper1 --name Fig1 --dry-run
python scripts/origin_kit.py plot --data work/demo.csv --spec work/Fig1.spec \
    --out work/out --project paper1 --name Fig1
python scripts/origin_kit.py verify --png out/paper1/Fig1/Fig1.png --width-mm 89
```

退出码：0 成功；1 参数/数据错；2 出图或门禁失败；3 环境不满足（含已有 Origin 会话）；
4 批量有失败项；5 数据有歧义，等待确认。加 `--json` 时 stdout 只有一个 JSON 对象。

> `python` 指**装了 pywin32/numpy 的那个解释器**。不确定就先跑 `env`，
> 用它给出的绝对路径替换。多 Python 机器上这是最常见的「命令能跑但导入失败」原因。

## 文件索引

| 你的任务 | 读 |
|---|---|
| 第一次安装、跑通 | `README.md` |
| 查 spec 全部键 | `references/spec_reference.md` |
| 查某个 plot 编号 | `references/plot_codes.md` |
| 期刊尺寸/字号/格式 | `references/journal_figure_specs.md` |
| 报错排查 | `references/troubleshooting.md` |
| 从 3.0 升级 | `references/migration-3.0-to-3.1.md` |
| 函数与 CLI 速查 | `references/api_cheatsheet.md` |
| 回归测试 | `tests/test_offline.py`、`tests/test_runtime.py` |
| 验收场景 | `test-prompts.json` |

## 限制条件

1. Windows + 已登录图形会话（`Visible=0` 只是隐藏窗口，不是真无头）。
2. Origin 单实例；批量串行。附加到用户**可见**的 Origin 实例时默认拒绝（`reuse: true` 可覆盖）；后台残留的 COM 服务器会被安全接管。
3. 冷启动约 5–6 秒；批量时应复用同一会话。
4. `.opju` 是私有格式，只能由 Origin 保存。
5. 3D / 拟合 / 双 Y 轴 / 多面板未实测，本版不提供。
6. 箱线图的箱体/须线/中位线组件未逐项读回配色，QA 会留 WARN。
7. 图内中文需要中文字体，本版不做自动字体切换；轴标题建议用英文。
8. Origin 10.x 上 `DataPlots(i).GetNumProp("color")` 读回不可靠（多条曲线常读成同一个
   值），但写入是生效的。`colors` 检查因此在读回不足时改用**导出像素**核验：把预期
   palette 的每种颜色拿到 PNG 里找，命中数够才算通过。纯黑/极暗色与坐标轴文字同色，
   像素上无法区分，不计入可核验数。
